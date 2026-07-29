"""Synthesize speech with Kokoro and play it via afplay."""

import os
import subprocess
import tempfile
from pathlib import Path

_MODELS = Path.home() / ".claude" / "tts" / "models"
DEFAULT_MODEL = os.environ.get("KOKORO_MODEL", str(_MODELS / "kokoro-v1.0.onnx"))
DEFAULT_VOICES = os.environ.get("KOKORO_VOICES", str(_MODELS / "voices-v1.0.bin"))
DEFAULT_VOICE = os.environ.get("KOKORO_VOICE", "af_heart")
DEFAULT_SPEED = float(os.environ.get("KOKORO_SPEED", "1.15"))


class SynthError(RuntimeError):
    """Raised when synthesis or playback fails."""


class Synthesizer:
    def __init__(
        self,
        model_path: str = DEFAULT_MODEL,
        voices_path: str = DEFAULT_VOICES,
        voice: str = DEFAULT_VOICE,
        speed: float = DEFAULT_SPEED,
    ):
        for label, path in (("model", model_path), ("voices", voices_path)):
            if not Path(path).exists():
                raise SynthError(f"Kokoro {label} file not found: {path}")
        self.model_path = model_path
        self.voices_path = voices_path
        self.voice = voice
        self.speed = speed
        self._kokoro = None

    def _model(self):
        """Return the Kokoro model, loading it at most once per process.

        Loading re-reads a 310MB ONNX file and rebuilds the runtime session, so
        doing it per utterance was most of the startup delay. The daemon holds
        one Synthesizer for its lifetime and pays this once.
        """
        if self._kokoro is None:
            from kokoro_onnx import Kokoro  # lazy: keep --help / arg errors fast

            try:
                self._kokoro = Kokoro(self.model_path, self.voices_path)
            except Exception as exc:  # kokoro raises assorted library errors
                raise SynthError(f"loading Kokoro failed: {exc}") from exc
        return self._kokoro

    def warm(self) -> None:
        """Load the model and run a throwaway synthesis.

        The first create() call is ~3x slower than later ones while the runtime
        allocates its arenas, so the daemon absorbs that at startup instead of
        on the first hotkey press.
        """
        try:
            self._model().create(".", voice=self.voice, speed=self.speed, lang="en-us")
        except SynthError:
            raise
        except Exception as exc:  # kokoro raises assorted library errors
            raise SynthError(f"warm-up failed: {exc}") from exc

    def synth_wav(self, text: str, voice=None, speed=None) -> str:
        """Synthesize text to a temp wav file and return its path.

        The caller owns the file and is responsible for deleting it.
        """
        import soundfile as sf

        try:
            samples, sample_rate = self._model().create(
                text,
                voice=voice or self.voice,
                speed=speed or self.speed,
                lang="en-us",
            )
        except SynthError:
            raise
        except Exception as exc:  # kokoro raises assorted library errors
            raise SynthError(f"synthesis failed: {exc}") from exc

        fd, wav_path = tempfile.mkstemp(suffix=".wav")
        os.close(fd)
        try:
            sf.write(wav_path, samples, sample_rate)
        except Exception as exc:
            _unlink(wav_path)
            raise SynthError(f"writing audio failed: {exc}") from exc
        return wav_path

    def speak(self, text: str) -> None:
        """Synthesize text and play it. Blocks until playback finishes."""
        wav_path = self.synth_wav(text)
        try:
            subprocess.run(["afplay", wav_path], check=True)
        except (subprocess.CalledProcessError, FileNotFoundError) as exc:
            raise SynthError(f"playback failed: {exc}") from exc
        finally:
            _unlink(wav_path)


def _unlink(path) -> None:
    try:
        os.unlink(path)
    except OSError:
        pass
