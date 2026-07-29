"""Install the LaunchAgent that keeps the tts daemon resident.

Resident is the point: the daemon exists so the model is already in memory when
a hotkey fires, which only holds if it started at login and stayed up.
"""

import os
import subprocess
import sys
from pathlib import Path

from tts.ipc import LOG_PATH

LABEL = "io.github.zaccarrico.tts"
PLIST_PATH = Path.home() / "Library" / "LaunchAgents" / f"{LABEL}.plist"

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


def render(python: str = "") -> str:
    return _PLIST.format(label=LABEL, python=python or sys.executable, log=LOG_PATH)


def install() -> str:
    """Write the plist and load it, replacing any previous version."""
    PLIST_PATH.parent.mkdir(parents=True, exist_ok=True)
    LOG_PATH.parent.mkdir(parents=True, exist_ok=True)
    PLIST_PATH.write_text(render())

    target = f"gui/{os.getuid()}"
    # bootout first so reinstalling picks up a changed interpreter path; it
    # fails harmlessly when nothing is loaded yet.
    subprocess.run(
        ["launchctl", "bootout", f"{target}/{LABEL}"],
        capture_output=True,
    )
    result = subprocess.run(
        ["launchctl", "bootstrap", target, str(PLIST_PATH)],
        capture_output=True,
        text=True,
    )
    if result.returncode != 0:
        detail = result.stderr.strip() or f"launchctl exited {result.returncode}"
        raise RuntimeError(f"could not load the LaunchAgent: {detail}")
    return str(PLIST_PATH)


def uninstall() -> None:
    subprocess.run(
        ["launchctl", "bootout", f"gui/{os.getuid()}/{LABEL}"],
        capture_output=True,
    )
    PLIST_PATH.unlink(missing_ok=True)
