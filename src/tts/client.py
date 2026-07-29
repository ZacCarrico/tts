"""Talk to the tts daemon, starting it if it is not already up."""

import subprocess
import sys
import time

from tts.ipc import LOG_PATH, RUNTIME_DIR, SOCKET_PATH, IPCError, send

# Generous because a cold start reads a 310MB model before it can answer.
STARTUP_TIMEOUT = 30.0
POLL_INTERVAL = 0.1


def request(payload: dict, autostart: bool = True, timeout: float = 300.0) -> dict:
    """Send a request, spawning the daemon first if nothing is listening."""
    try:
        return send(payload, timeout=timeout)
    except IPCError:
        if not autostart:
            raise
    spawn()
    return send(payload, timeout=timeout)


def spawn() -> None:
    """Launch the daemon detached and block until it answers a ping.

    Detached because the caller is a hotkey-driven process that exits
    immediately; the daemon must outlive it.
    """
    RUNTIME_DIR.mkdir(parents=True, exist_ok=True)
    with open(LOG_PATH, "a") as logfile:
        subprocess.Popen(
            [sys.executable, "-m", "tts.daemon"],
            stdin=subprocess.DEVNULL,
            stdout=logfile,
            stderr=subprocess.STDOUT,
            start_new_session=True,
        )
    if not wait_until_ready(STARTUP_TIMEOUT):
        raise IPCError(
            f"daemon did not come up within {STARTUP_TIMEOUT:g}s; see {LOG_PATH}"
        )


def wait_until_ready(timeout: float) -> bool:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        try:
            if send({"cmd": "ping"}, timeout=2.0).get("ok"):
                return True
        except IPCError:
            time.sleep(POLL_INTERVAL)
    return False


def is_running() -> bool:
    if not SOCKET_PATH.exists():
        return False
    try:
        return bool(send({"cmd": "ping"}, timeout=2.0).get("ok"))
    except IPCError:
        return False
