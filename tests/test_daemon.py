import json
import shutil
import socket
import tempfile
import threading
from pathlib import Path
from unittest import mock

import pytest

from tts.daemon import Daemon, _daemon_is_live
from tts.ipc import IPCError
from tts.synth import SynthError


@pytest.fixture
def short_tmp_dir():
    """A short-pathed directory: AF_UNIX socket paths cap out around 104 bytes,
    and pytest's tmp_path is comfortably longer than that."""
    path = tempfile.mkdtemp(dir="/tmp", prefix="tts")
    try:
        yield Path(path)
    finally:
        shutil.rmtree(path, ignore_errors=True)


@pytest.fixture
def daemon():
    with mock.patch("tts.daemon.Synthesizer"), \
         mock.patch("tts.daemon.StreamingPlayer"), \
         mock.patch("tts.daemon.EscapeWatcher"):
        instance = Daemon()
        # Readable aliases for the collaborators the fixture mocked out.
        instance.player = instance._player
        instance.watcher = instance._escape
        yield instance


def test_ping_reports_escape_availability(daemon):
    daemon.watcher.available = True
    assert daemon.handle({"cmd": "ping"}) == {"ok": True, "escape": True}


def test_speak_plays_the_text(daemon):
    daemon.player.play.return_value = True
    reply = daemon.handle({"cmd": "speak", "text": "Hello there."})
    assert reply == {"ok": True, "completed": True}
    assert daemon.player.play.call_args.args[0] == "Hello there."


def test_speak_arms_escape_only_for_the_utterance(daemon):
    order = []
    daemon.watcher.arm.side_effect = lambda: order.append("arm")
    daemon.watcher.disarm.side_effect = lambda: order.append("disarm")
    daemon.player.play.side_effect = lambda *a, **k: order.append("play") or True

    daemon.handle({"cmd": "speak", "text": "Hello there."})
    assert order == ["arm", "play", "disarm"]


def test_escape_stays_disarmed_when_synthesis_fails(daemon):
    daemon.player.play.side_effect = SynthError("boom")
    reply = daemon.handle({"cmd": "speak", "text": "Hello there."})
    assert reply == {"ok": False, "error": "boom"}
    daemon.watcher.disarm.assert_called_once()


def test_a_new_speak_request_interrupts_the_current_one(daemon):
    daemon.player.play.return_value = True
    daemon.handle({"cmd": "speak", "text": "Hello there."})
    daemon.player.stop.assert_called_once()


def test_speak_rejects_empty_text(daemon):
    reply = daemon.handle({"cmd": "speak", "text": "  "})
    assert reply["ok"] is False
    daemon.player.play.assert_not_called()


def test_stop_stops_the_player(daemon):
    assert daemon.handle({"cmd": "stop"}) == {"ok": True}
    daemon.player.stop.assert_called_once()


def test_escape_key_stops_only_while_speaking(daemon):
    daemon.player.is_speaking = False
    daemon._on_escape()
    daemon.player.stop.assert_not_called()

    daemon.player.is_speaking = True
    daemon._on_escape()
    daemon.player.stop.assert_called_once()


def test_unknown_command_is_rejected(daemon):
    reply = daemon.handle({"cmd": "fly"})
    assert reply["ok"] is False
    assert "fly" in reply["error"]


def test_shutdown_sets_the_flag(daemon):
    assert daemon.handle({"cmd": "shutdown"}) == {"ok": True}
    assert daemon._shutdown.is_set()


def test_daemon_is_live_false_when_nothing_listens():
    with mock.patch("tts.daemon.send", side_effect=IPCError("nope")):
        assert _daemon_is_live() is False


def test_socket_round_trip(short_tmp_dir, monkeypatch):
    """End to end over a real unix socket, with playback stubbed out."""
    socket_path = short_tmp_dir / "daemon.sock"
    monkeypatch.setattr("tts.daemon.SOCKET_PATH", socket_path)
    monkeypatch.setattr("tts.daemon.RUNTIME_DIR", short_tmp_dir)
    monkeypatch.setattr("tts.ipc.SOCKET_PATH", socket_path)

    with mock.patch("tts.daemon.Synthesizer"), \
         mock.patch("tts.daemon.StreamingPlayer") as player_cls, \
         mock.patch("tts.daemon.EscapeWatcher"):
        player_cls.return_value.play.return_value = True
        server = Daemon()
        server._bind()
        threading.Thread(target=server._serve, daemon=True).start()

        conn = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        conn.settimeout(5)
        conn.connect(str(socket_path))
        conn.sendall(json.dumps({"cmd": "speak", "text": "Hi there."}).encode() + b"\n")
        reply = json.loads(conn.recv(4096).decode().strip())
        conn.close()
        server._shutdown.set()
        server._cleanup()

    assert reply["ok"] is True


def test_bind_refuses_to_replace_a_live_daemon(short_tmp_dir, monkeypatch):
    socket_path = short_tmp_dir / "daemon.sock"
    socket_path.touch()
    monkeypatch.setattr("tts.daemon.SOCKET_PATH", socket_path)
    monkeypatch.setattr("tts.daemon.RUNTIME_DIR", short_tmp_dir)

    from tts.daemon import DaemonRunning

    with mock.patch("tts.daemon.Synthesizer"), \
         mock.patch("tts.daemon.StreamingPlayer"), \
         mock.patch("tts.daemon.EscapeWatcher"), \
         mock.patch("tts.daemon._daemon_is_live", return_value=True):
        with pytest.raises(DaemonRunning):
            Daemon()._bind()


def test_bind_clears_a_stale_socket(short_tmp_dir, monkeypatch):
    socket_path = short_tmp_dir / "daemon.sock"
    socket_path.touch()
    monkeypatch.setattr("tts.daemon.SOCKET_PATH", socket_path)
    monkeypatch.setattr("tts.daemon.RUNTIME_DIR", short_tmp_dir)

    with mock.patch("tts.daemon.Synthesizer"), \
         mock.patch("tts.daemon.StreamingPlayer"), \
         mock.patch("tts.daemon.EscapeWatcher"), \
         mock.patch("tts.daemon._daemon_is_live", return_value=False):
        server = Daemon()
        server._bind()
        server._cleanup()
