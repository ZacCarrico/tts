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

    def speak(self, text: str) -> None:
        """Synthesize text and play it. Blocks until playback finishes."""
        from kokoro_onnx import Kokoro  # lazy: keep --help / arg errors fast
        import soundfile as sf

        kokoro = Kokoro(self.model_path, self.voices_path)
        samples, sample_rate = kokoro.create(
            text, voice=self.voice, speed=self.speed, lang="en-us"
        )

        fd, wav_path = tempfile.mkstemp(suffix=".wav", dir="/tmp")
        os.close(fd)
        try:
            sf.write(wav_path, samples, sample_rate)
            subprocess.run(["afplay", wav_path], check=True)
        except (subprocess.CalledProcessError, FileNotFoundError) as exc:
            raise SynthError(f"playback failed: {exc}") from exc
        finally:
            try:
                os.unlink(wav_path)
            except OSError:
                pass
