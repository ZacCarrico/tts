"""tts command: speak the clipboard aloud."""

import argparse
import sys

from tts.clipboard import ClipboardError, read_clipboard
from tts.summarize import SummarizeError, summarize
from tts.synth import DEFAULT_SPEED, DEFAULT_VOICE, Synthesizer, SynthError
from tts.text import strip_markdown

EMPTY_FALLBACK = "Nothing on the clipboard to read"
SUMMARIZE_FALLBACK = "Could not summarize the clipboard"


def _speak_best_effort(synth, message):
    """Speak a short status line, ignoring synthesis failures.

    Used for audible fallbacks (empty clipboard, summarize failure) where the
    tool is triggered by a global hotkey with no terminal in view.
    """
    try:
        synth.speak(message)
    except SynthError:
        pass


def _parse_args(argv):
    parser = argparse.ArgumentParser(
        prog="tts", description="Speak the clipboard aloud with local Kokoro TTS."
    )
    parser.add_argument("--voice", default=DEFAULT_VOICE, help="Kokoro voice name")
    parser.add_argument(
        "--speed", type=float, default=DEFAULT_SPEED, help="speech speed multiplier"
    )
    parser.add_argument(
        "--summarize",
        action="store_true",
        help="summarize the clipboard (or a copied URL's page) before speaking",
    )
    return parser.parse_args(argv)


def main(argv=None) -> int:
    args = _parse_args(argv if argv is not None else sys.argv[1:])

    try:
        raw = read_clipboard()
    except ClipboardError as exc:
        print(f"tts: {exc}", file=sys.stderr)
        return 1

    try:
        synth = Synthesizer(voice=args.voice, speed=args.speed)
    except SynthError as exc:
        print(f"tts: {exc}", file=sys.stderr)
        return 1

    # Summarize before stripping markdown: claude returns plain prose, and
    # strip_markdown then still tidies any stray formatting for speech.
    if args.summarize and raw.strip():
        try:
            raw = summarize(raw)
        except SummarizeError as exc:
            print(f"tts: {exc}", file=sys.stderr)
            _speak_best_effort(synth, SUMMARIZE_FALLBACK)
            return 1

    text = strip_markdown(raw)

    if not text:
        _speak_best_effort(synth, EMPTY_FALLBACK)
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
