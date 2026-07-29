"""Play text as it is synthesized, chunk by chunk, and stop on demand.

Synthesizing a whole article before playing anything makes time-to-first-audio
scale with input length. Here a producer thread synthesizes ahead while the
caller plays what is already rendered, so the listener waits only for the first
short chunk no matter how long the text is.
"""

import queue
import subprocess
import threading

from tts.chunk import split_for_speech
from tts.synth import SynthError, _unlink

# Render at most this far ahead. Enough to keep playback gapless without
# synthesizing an entire article that the listener may cut short anyway.
LOOKAHEAD = 2

_SENTINEL = object()


class StreamingPlayer:
    """Speak text in chunks, with a stop() that any thread may call."""

    def __init__(self, synth):
        self._synth = synth
        self._lock = threading.Lock()
        self._stop = threading.Event()
        self._proc = None
        self._speaking = threading.Event()

    @property
    def is_speaking(self) -> bool:
        return self._speaking.is_set()

    def stop(self) -> None:
        """Interrupt playback. Safe to call from any thread, or when idle."""
        self._stop.set()
        with self._lock:
            proc = self._proc
        if proc is not None and proc.poll() is None:
            proc.terminate()

    def play(self, text: str, voice=None, speed=None) -> bool:
        """Speak text, blocking until it finishes. False if it was stopped."""
        chunks = split_for_speech(text)
        if not chunks:
            return True

        self._stop.clear()
        self._speaking.set()
        rendered = queue.Queue(maxsize=LOOKAHEAD)
        failure = []

        producer = threading.Thread(
            target=self._render, args=(chunks, voice, speed, rendered, failure),
            daemon=True,
        )
        producer.start()
        stopped = True
        try:
            self._consume(rendered)
            # Read the flag before the finally below sets it for cleanup, or a
            # normal finish would be indistinguishable from an interruption.
            stopped = self._stop.is_set()
        finally:
            self._stop.set()  # unblock the producer if we exited early
            producer.join(timeout=5)
            self._drain(rendered)
            self._speaking.clear()

        if failure:
            raise failure[0]
        return not stopped

    def _render(self, chunks, voice, speed, rendered, failure):
        try:
            for chunk in chunks:
                if self._stop.is_set():
                    break
                wav_path = self._synth.synth_wav(chunk, voice=voice, speed=speed)
                # A bounded queue blocks here, so a stop during the wait needs a
                # timeout to notice; discard the chunk if nobody wants it.
                while not self._stop.is_set():
                    try:
                        rendered.put(wav_path, timeout=0.1)
                        break
                    except queue.Full:
                        continue
                else:
                    _unlink(wav_path)
                    break
        except SynthError as exc:
            failure.append(exc)
        finally:
            rendered.put(_SENTINEL)

    def _consume(self, rendered):
        while not self._stop.is_set():
            item = rendered.get()
            if item is _SENTINEL:
                return
            self._play_file(item)

    def _play_file(self, wav_path):
        try:
            with self._lock:
                if self._stop.is_set():
                    return
                self._proc = subprocess.Popen(["afplay", wav_path])
            self._proc.wait()
        except (OSError, FileNotFoundError) as exc:
            raise SynthError(f"playback failed: {exc}") from exc
        finally:
            with self._lock:
                self._proc = None
            _unlink(wav_path)

    def _drain(self, rendered):
        while True:
            try:
                item = rendered.get_nowait()
            except queue.Empty:
                return
            if item is not _SENTINEL:
                _unlink(item)
