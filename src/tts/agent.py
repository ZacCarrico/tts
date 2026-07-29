"""Install the LaunchAgent that keeps the tts daemon resident.

Resident is the point: the daemon exists so the model is already in memory when
a hotkey fires, which only holds if it started at login and stayed up.

The daemon runs under its own private copy of the interpreter rather than the
shared one. macOS grants Accessibility to a binary, and `bin/python` in a uv
tool venv is a symlink to uv's shared managed CPython, which TCC resolves. So
approving the daemon would otherwise hand keyboard-observation rights to every
uv tool and virtualenv built on that same interpreter, which is far more than
this needs. A distinct binary with its own code signature gets its own entry in
the Accessibility list, and revoking it affects nothing else.

The copy lives inside the tool venv's bin/ because that is how CPython finds
its standard library: it reads `pyvenv.cfg` from the directory above the
executable. A copy anywhere else would look for a stdlib that is not there.
It also needs libpython linked into the venv, since the interpreter loads it
from a path relative to itself that only exists in the original install.
"""

import os
import shutil
import subprocess
import sys
import time
from pathlib import Path

from tts.ipc import LOG_PATH

LABEL = "io.github.zaccarrico.tts"
PLIST_PATH = Path.home() / "Library" / "LaunchAgents" / f"{LABEL}.plist"
INTERPRETER_NAME = "tts-daemon-python"
LIBPYTHON = f"libpython{sys.version_info.major}.{sys.version_info.minor}.dylib"
_SIGNING_IDENTIFIER = f"{LABEL}.python"

_PLIST = """<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN"
  "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0">
<dict>
  <key>Label</key><string>{label}</string>
  <key>ProgramArguments</key>
  <array>
    <string>{python}</string>
    <string>-m</string>
    <string>tts.daemon</string>
  </array>
  <key>RunAtLoad</key><true/>
  <key>KeepAlive</key><true/>
  <key>ProcessType</key><string>Interactive</string>
  <key>StandardOutPath</key><string>{log}</string>
  <key>StandardErrorPath</key><string>{log}</string>
</dict>
</plist>
"""

_PREFLIGHT = "import Quartz; print(Quartz.CGPreflightListenEventAccess())"
_REQUEST = "import Quartz; Quartz.CGRequestListenEventAccess()"


def interpreter_path() -> Path:
    return Path(sys.executable).parent / INTERPRETER_NAME


def ensure_interpreter() -> str:
    """Return the daemon's private interpreter, creating it if needed.

    Recreated whenever the base interpreter changes, which is also what makes a
    `uv tool upgrade` recover on the next --install-agent: the upgrade replaces
    the venv and takes the copy with it.
    """
    target = interpreter_path()
    source = Path(sys.executable).resolve()

    if _is_current(target, source):
        return str(target)

    target.unlink(missing_ok=True)
    shutil.copy2(source, target)
    target.chmod(0o755)
    _link_libpython(source)
    # Re-sign so the copy is a distinct code identity, not a byte-identical
    # twin of the shared interpreter. Ad-hoc is all an unsigned CPython can be.
    signed = subprocess.run(
        ["codesign", "--force", "--sign", "-",
         "--identifier", _SIGNING_IDENTIFIER, str(target)],
        capture_output=True, text=True,
    )
    if signed.returncode != 0:
        target.unlink(missing_ok=True)
        detail = signed.stderr.strip() or f"codesign exited {signed.returncode}"
        raise RuntimeError(f"could not sign the daemon interpreter: {detail}")
    return str(target)


def _link_libpython(source: Path) -> None:
    """Make libpython reachable at the path the copied interpreter expects.

    The interpreter loads it from `@executable_path/../lib/`, which resolves
    inside the venv once it is running from there rather than from the original
    Python install. A symlink is enough; only the main executable's signature
    matters for the Accessibility grant.
    """
    library = source.parent.parent / "lib" / LIBPYTHON
    if not library.exists():
        raise RuntimeError(f"could not find {LIBPYTHON} beside {source}")

    link = Path(sys.executable).parent.parent / "lib" / LIBPYTHON
    link.parent.mkdir(parents=True, exist_ok=True)
    if link.is_symlink() or link.exists():
        link.unlink()
    link.symlink_to(library)


def _is_current(target: Path, source: Path) -> bool:
    """True when target is an up-to-date copy of source."""
    return (
        target.exists()
        and target.stat().st_size == source.stat().st_size
        and target.stat().st_mtime >= source.stat().st_mtime
    )


def has_access(python: str) -> bool:
    """True when that interpreter may observe keyboard events.

    Asked in a subprocess because Accessibility is a property of the binary, so
    the answer for the daemon's interpreter is not the answer for this one.
    """
    result = subprocess.run(
        [python, "-c", _PREFLIGHT], capture_output=True, text=True
    )
    return result.stdout.strip() == "True"


def request_access(python: str) -> None:
    """Prompt for Accessibility, registering that interpreter as the requester."""
    subprocess.run([python, "-c", _REQUEST], capture_output=True, text=True)


def render(python: str = "") -> str:
    return _PLIST.format(label=LABEL, python=python or sys.executable, log=LOG_PATH)


def install() -> tuple:
    """Write the plist and load it, replacing any previous version.

    Returns (plist path, daemon interpreter path).
    """
    PLIST_PATH.parent.mkdir(parents=True, exist_ok=True)
    LOG_PATH.parent.mkdir(parents=True, exist_ok=True)
    python = ensure_interpreter()
    PLIST_PATH.write_text(render(python))

    _bootout()
    _bootstrap()
    return str(PLIST_PATH), python


def _domain() -> str:
    return f"gui/{os.getuid()}"


def _is_loaded() -> bool:
    result = subprocess.run(
        ["launchctl", "print", f"{_domain()}/{LABEL}"], capture_output=True
    )
    return result.returncode == 0


def _bootout(timeout: float = 10.0) -> None:
    """Unload any previous version and wait for it to actually be gone.

    bootout returns before launchd finishes tearing the service down, and
    bootstrapping into that window fails with a bare I/O error.
    """
    subprocess.run(
        ["launchctl", "bootout", f"{_domain()}/{LABEL}"], capture_output=True
    )
    deadline = time.monotonic() + timeout
    while _is_loaded() and time.monotonic() < deadline:
        time.sleep(0.2)


def _bootstrap(attempts: int = 5) -> None:
    detail = "launchctl was never run"
    for attempt in range(max(1, attempts)):
        result = subprocess.run(
            ["launchctl", "bootstrap", _domain(), str(PLIST_PATH)],
            capture_output=True,
            text=True,
        )
        if result.returncode == 0:
            return
        detail = result.stderr.strip() or f"launchctl exited {result.returncode}"
        time.sleep(0.5)
    raise RuntimeError(f"could not load the LaunchAgent: {detail}")


def restart() -> None:
    """Restart the daemon so it picks up a newly granted permission.

    Accessibility is evaluated when a process starts, so a grant does nothing
    for the daemon that is already running.
    """
    subprocess.run(
        ["launchctl", "kickstart", "-k", f"gui/{os.getuid()}/{LABEL}"],
        capture_output=True,
    )


def uninstall() -> None:
    subprocess.run(
        ["launchctl", "bootout", f"gui/{os.getuid()}/{LABEL}"], capture_output=True
    )
    PLIST_PATH.unlink(missing_ok=True)
    interpreter_path().unlink(missing_ok=True)
    (Path(sys.executable).parent.parent / "lib" / LIBPYTHON).unlink(missing_ok=True)
