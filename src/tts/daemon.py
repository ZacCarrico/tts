"""Resident TTS server: holds the Kokoro model in memory and owns playback.

Loading Kokoro costs a 310MB read plus a runtime session build, and the first
synthesis after that is several times slower than later ones. Paying that on
every hotkey press is most of the delay before you hear anything, so the model
lives here instead and each press becomes a few bytes over a unix socket.

Threading: the main thread runs a CFRunLoop, which the Escape event tap
requires. The socket accept loop and playback each get their own thread, so a
long utterance never blocks a `stop` request arriving behind it.
"""

import json
import socket
import sys
import threading

from tts.escape import EscapeWatcher, has_listen_access
from tts.ipc import RUNTIME_DIR, SOCKET_PATH, IPCError, send
from tts.player import StreamingPlayer
from tts.synth import DEFAULT_SPEED, DEFAULT_VOICE, Synthesizer, SynthError


class DaemonRunning(RuntimeError):
    """Raised when another daemon already owns the socket."""


def log(message: str) -> None:
    print(message, flush=True)


class Daemon:
    def __init__(self, synth=None):
        self._synth = synth or Synthesizer()
        self._player = StreamingPlayer(self._synth)
        self._escape = EscapeWatcher(self._on_escape)
        self._server = None
        self._main_loop = None
        self._shutdown = threading.Event()
        # Serializes utterances: a new speak request interrupts the current one
        # rather than queueing behind it, which is what you want from a hotkey.
        self._speak_lock = threading.Lock()

    def _on_escape(self):
        if self._player.is_speaking:
            log("escape: stopping playback")
            self._player.stop()

    def handle(self, request: dict) -> dict:
        command = request.get("cmd")
        if command == "ping":
            return {"ok": True, "escape": self._escape.available}
        if command == "stop":
            self._player.stop()
            return {"ok": True}
        if command == "shutdown":
            self._shutdown.set()
            self._player.stop()
            return {"ok": True}
        if command == "speak":
            return self._speak(request)
        return {"ok": False, "error": f"unknown command: {command!r}"}

    def _speak(self, request: dict) -> dict:
        text = (request.get("text") or "").strip()
        if not text:
            return {"ok": False, "error": "nothing to speak"}

        self._player.stop()  # cut off whatever is playing before taking the lock
        with self._speak_lock:
            self._escape.arm()
            try:
                completed = self._player.play(
                    text,
                    voice=request.get("voice") or DEFAULT_VOICE,
                    speed=request.get("speed") or DEFAULT_SPEED,
                )
            except SynthError as exc:
                return {"ok": False, "error": str(exc)}
            finally:
                self._escape.disarm()
        return {"ok": True, "completed": completed}

    def _serve(self):
        while not self._shutdown.is_set():
            try:
                conn, _ = self._server.accept()
            except OSError:
                return  # socket closed during shutdown
            threading.Thread(
                target=self._handle_conn, args=(conn,), daemon=True
            ).start()

    def _handle_conn(self, conn):
        with conn:
            try:
                buffer = b""
                while b"\n" not in buffer:
                    piece = conn.recv(65536)
                    if not piece:
                        return
                    buffer += piece
                request = json.loads(buffer.split(b"\n", 1)[0].decode())
                reply = self.handle(request)
            except (OSError, json.JSONDecodeError, UnicodeDecodeError) as exc:
                reply = {"ok": False, "error": f"bad request: {exc}"}
            try:
                conn.sendall((json.dumps(reply) + "\n").encode())
            except OSError:
                pass  # client gave up waiting; nothing useful to do

    def _bind(self):
        RUNTIME_DIR.mkdir(parents=True, exist_ok=True)
        if SOCKET_PATH.exists():
            if _daemon_is_live():
                raise DaemonRunning(f"a daemon is already listening on {SOCKET_PATH}")
            SOCKET_PATH.unlink()  # stale file from a crash; bind() would fail on it
        self._server = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        self._server.bind(str(SOCKET_PATH))
        SOCKET_PATH.chmod(0o600)  # clipboard contents are nobody else's business
        self._server.listen(8)

    def run(self):
        """Bind, warm the model, then run the Escape run loop until shutdown."""
        import Quartz

        self._main_loop = Quartz.CFRunLoopGetCurrent()
        self._bind()
        log(f"listening on {SOCKET_PATH}")

        if self._escape.install():
            log("escape-to-stop enabled")
        elif has_listen_access():
            log("escape-to-stop unavailable: could not create the event tap")
        else:
            log(
                "escape-to-stop disabled: grant Accessibility to\n"
                f"  {sys.executable}\n"
                "  System Settings > Privacy & Security > Accessibility"
            )

        try:
            self._synth.warm()
            log("kokoro warm")
        except SynthError as exc:
            log(f"warm-up failed, will retry on first request: {exc}")

        threading.Thread(target=self._serve, daemon=True).start()
        threading.Thread(target=self._wait_for_shutdown, daemon=True).start()
        Quartz.CFRunLoopRun()
        self._cleanup()

    def _wait_for_shutdown(self):
        import Quartz

        self._shutdown.wait()
        Quartz.CFRunLoopStop(self._main_loop)

    def _cleanup(self):
        if self._server is not None:
            self._server.close()
        try:
            SOCKET_PATH.unlink()
        except OSError:
            pass
        log("stopped")


def _daemon_is_live() -> bool:
    """True when something is actually answering on the socket."""
    try:
        return bool(send({"cmd": "ping"}, timeout=2.0).get("ok"))
    except IPCError:
        return False


def main() -> int:
    daemon = Daemon()
    try:
        daemon.run()
    except DaemonRunning as exc:
        log(f"tts-daemon: {exc}")
        return 1
    except SynthError as exc:
        log(f"tts-daemon: {exc}")
        return 1
    except KeyboardInterrupt:
        daemon._cleanup()
    return 0


if __name__ == "__main__":
    sys.exit(main())
