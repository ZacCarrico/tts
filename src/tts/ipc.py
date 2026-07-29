"""Newline-delimited JSON over a unix socket, shared by the client and daemon."""

import json
import os
import socket
from pathlib import Path

RUNTIME_DIR = Path(
    os.environ.get("TTS_RUNTIME_DIR", Path.home() / ".claude" / "tts")
)
SOCKET_PATH = RUNTIME_DIR / "daemon.sock"
LOG_PATH = RUNTIME_DIR / "daemon.log"


class IPCError(RuntimeError):
    """Raised when the daemon cannot be reached or replies with nonsense."""


def send(payload: dict, timeout: float = 300.0) -> dict:
    """Send one request to the daemon and return its reply.

    The timeout is generous because a speak request blocks until playback
    finishes, and that is legitimately minutes for a long article.
    """
    try:
        conn = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        conn.settimeout(timeout)
        conn.connect(str(SOCKET_PATH))
    except OSError as exc:
        raise IPCError(f"daemon not reachable: {exc}") from exc

    with conn:
        try:
            conn.sendall((json.dumps(payload) + "\n").encode())
            reply = _read_line(conn)
        except OSError as exc:
            raise IPCError(f"daemon connection failed: {exc}") from exc

    if not reply:
        raise IPCError("daemon closed the connection without replying")
    try:
        return json.loads(reply)
    except json.JSONDecodeError as exc:
        raise IPCError(f"daemon sent a malformed reply: {reply!r}") from exc


def _read_line(conn) -> str:
    buffer = b""
    while b"\n" not in buffer:
        piece = conn.recv(4096)
        if not piece:
            break
        buffer += piece
    return buffer.split(b"\n", 1)[0].decode()
