from unittest import mock

from tts.cli import EMPTY_FALLBACK, SUMMARIZE_FALLBACK, main
from tts.summarize import SummarizeError


def test_main_speaks_stripped_clipboard():
    with mock.patch("tts.cli.read_clipboard", return_value="# Hi there"), \
         mock.patch("tts.cli.Synthesizer") as synth_cls:
        instance = synth_cls.return_value
        assert main([]) == 0
        instance.speak.assert_called_once_with("Hi there")


def test_main_summarize_speaks_summary():
    with mock.patch("tts.cli.read_clipboard", return_value="a long article body"), \
         mock.patch("tts.cli.summarize", return_value="Short gist.") as summ, \
         mock.patch("tts.cli.Synthesizer") as synth_cls:
        instance = synth_cls.return_value
        assert main(["--summarize"]) == 0
        summ.assert_called_once_with("a long article body")
        instance.speak.assert_called_once_with("Short gist.")


def test_main_no_summarize_does_not_call_summarize():
    with mock.patch("tts.cli.read_clipboard", return_value="plain text"), \
         mock.patch("tts.cli.summarize") as summ, \
         mock.patch("tts.cli.Synthesizer"):
        assert main([]) == 0
        summ.assert_not_called()


def test_main_summarize_failure_speaks_fallback_and_returns_1():
    with mock.patch("tts.cli.read_clipboard", return_value="some text"), \
         mock.patch("tts.cli.summarize", side_effect=SummarizeError("boom")), \
         mock.patch("tts.cli.Synthesizer") as synth_cls:
        instance = synth_cls.return_value
        assert main(["--summarize"]) == 1
        instance.speak.assert_called_once_with(SUMMARIZE_FALLBACK)


def test_main_empty_clipboard_speaks_fallback_and_returns_1():
    with mock.patch("tts.cli.read_clipboard", return_value="   "), \
         mock.patch("tts.cli.Synthesizer") as synth_cls:
        instance = synth_cls.return_value
        assert main([]) == 1
        instance.speak.assert_called_once_with(EMPTY_FALLBACK)


def test_main_clipboard_error_returns_1():
    from tts.clipboard import ClipboardError
    with mock.patch("tts.cli.read_clipboard", side_effect=ClipboardError("boom")), \
         mock.patch("tts.cli.Synthesizer") as synth_cls:
        assert main([]) == 1
        synth_cls.assert_not_called()
