"""tts command: speak the clipboard aloud."""

import argparse
import sys

from tts.clipboard import ClipboardError, read_clipboard
from tts.synth import DEFAULT_SPEED, DEFAULT_VOICE, Synthesizer, SynthError
from tts.text import strip_markdown

EMPTY_FALLBACK = "Nothing on the clipboard to read"


def _parse_args(argv):
    parser = argparse.ArgumentParser(
        prog="tts", description="Speak the clipboard aloud with local Kokoro TTS."
    )
    parser.add_argument("--voice", default=DEFAULT_VOICE, help="Kokoro voice name")
    parser.add_argument(
        "--speed", type=float, default=DEFAULT_SPEED, help="speech speed multiplier"
    )
    return parser.parse_args(argv)


def main(argv=None) -> int:
    args = _parse_args(argv if argv is not None else sys.argv[1:])

    try:
        raw = read_clipboard()
    except ClipboardError as exc:
        print(f"tts: {exc}", file=sys.stderr)
        return 1

    text = strip_markdown(raw)

    try:
        synth = Synthesizer(voice=args.voice, speed=args.speed)
    except SynthError as exc:
        print(f"tts: {exc}", file=sys.stderr)
        return 1

    if not text:
        try:
            synth.speak(EMPTY_FALLBACK)
        except SynthError:
            # best-effort: still report + exit 1 even if the fallback can't be spoken
            pass
        print(f"tts: {EMPTY_FALLBACK.lower()}", file=sys.stderr)
        return 1

    try:
        synth.speak(text)
    except SynthError as exc:
        print(f"tts: {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
