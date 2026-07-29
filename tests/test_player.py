import os
import tempfile
import threading
import time
from unittest import mock

from tts.chunk import split_for_speech
from tts.player import StreamingPlayer
from tts.synth import SynthError


class FakeSynth:
    """Stands in for Kokoro: records what it was asked to render."""

    def __init__(self, delay=0.0, fail_on=None):
        self.delay = delay
        self.fail_on = fail_on
        self.rendered = []
        self.lock = threading.Lock()

    def synth_wav(self, text, voice=None, speed=None):
        if self.delay:
            time.sleep(self.delay)
        if self.fail_on is not None and self.fail_on in text:
            raise SynthError("boom")
        with self.lock:
            self.rendered.append(text)
        fd, path = tempfile.mkstemp(suffix=".wav")
        os.close(fd)
        return path


class FakePlayback:
    """Replaces afplay: each 'playback' takes a fixed time and can be killed."""

    def __init__(self, duration=0.05):
        self.duration = duration
        self.played = []
        self.lock = threading.Lock()

    def popen(self, argv):
        with self.lock:
            self.played.append(argv[1])
        return FakeProc(self.duration)


class FakeProc:
    def __init__(self, duration):
        self._done = threading.Event()
        self._timer = threading.Timer(duration, self._done.set)
        self._timer.start()

    def poll(self):
        return 0 if self._done.is_set() else None

    def terminate(self):
        self._timer.cancel()
        self._done.set()

    def wait(self):
        self._done.wait()
        return 0


def run_player(synth, playback, text):
    player = StreamingPlayer(synth)
    with mock.patch("tts.player.subprocess.Popen", side_effect=playback.popen):
        completed = player.play(text)
    return player, completed


def test_plays_every_chunk_in_order():
    synth, playback = FakeSynth(), FakePlayback(duration=0.0)
    text = "One sentence here. " * 20
    _, completed = run_player(synth, playback, text)
    assert completed
    assert len(playback.played) == len(synth.rendered) > 1


def test_synthesis_runs_ahead_of_playback():
    """The point of streaming: chunk N+1 renders while chunk N plays."""
    synth, playback = FakeSynth(), FakePlayback(duration=0.15)
    text = "One sentence here. " * 20
    player = StreamingPlayer(synth)

    with mock.patch("tts.player.subprocess.Popen", side_effect=playback.popen):
        thread = threading.Thread(target=player.play, args=(text,))
        thread.start()
        time.sleep(0.1)  # first chunk is still playing
        with synth.lock:
            rendered_early = len(synth.rendered)
        player.stop()
        thread.join(timeout=5)

    assert rendered_early > 1


def test_stop_ends_playback_early():
    """Escape's whole job: cut a long utterance off mid-flight."""
    synth, playback = FakeSynth(), FakePlayback(duration=10.0)
    text = "One sentence here. " * 20
    total_chunks = len(split_for_speech(text))
    player = StreamingPlayer(synth)

    with mock.patch("tts.player.subprocess.Popen", side_effect=playback.popen):
        thread = threading.Thread(target=player.play, args=(text,))
        thread.start()
        time.sleep(0.2)
        player.stop()
        thread.join(timeout=5)
        assert not thread.is_alive()

    assert total_chunks > 1
    assert len(playback.played) < total_chunks
    assert not player.is_speaking


def test_play_returns_false_when_stopped():
    synth, playback = FakeSynth(), FakePlayback(duration=10.0)
    player = StreamingPlayer(synth)
    result = {}

    with mock.patch("tts.player.subprocess.Popen", side_effect=playback.popen):
        thread = threading.Thread(
            target=lambda: result.update(done=player.play("A. " * 40))
        )
        thread.start()
        time.sleep(0.2)
        player.stop()
        thread.join(timeout=5)

    assert result["done"] is False


def test_is_speaking_tracks_playback():
    synth, playback = FakeSynth(), FakePlayback(duration=0.3)
    player = StreamingPlayer(synth)
    assert not player.is_speaking

    with mock.patch("tts.player.subprocess.Popen", side_effect=playback.popen):
        thread = threading.Thread(target=player.play, args=("Hello there.",))
        thread.start()
        time.sleep(0.1)
        assert player.is_speaking
        thread.join(timeout=5)

    assert not player.is_speaking


def test_stop_while_idle_is_harmless():
    StreamingPlayer(FakeSynth()).stop()


def test_empty_text_plays_nothing():
    synth, playback = FakeSynth(), FakePlayback()
    _, completed = run_player(synth, playback, "   ")
    assert completed
    assert playback.played == []


def test_synth_failure_propagates():
    synth, playback = FakeSynth(fail_on="One"), FakePlayback(duration=0.0)
    player = StreamingPlayer(synth)
    with mock.patch("tts.player.subprocess.Popen", side_effect=playback.popen):
        try:
            player.play("One sentence here.")
        except SynthError:
            pass
        else:
            raise AssertionError("expected SynthError")
    assert not player.is_speaking


def test_temp_files_are_cleaned_up():
    synth, playback = FakeSynth(), FakePlayback(duration=0.0)
    _, _ = run_player(synth, playback, "One sentence here. " * 20)
    assert not any(os.path.exists(path) for path in playback.played)
