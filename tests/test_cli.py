from unittest import mock

from tts.cli import EMPTY_FALLBACK, main


def test_main_speaks_stripped_clipboard():
    with mock.patch("tts.cli.read_clipboard", return_value="# Hi there"), \
         mock.patch("tts.cli.Synthesizer") as synth_cls:
        instance = synth_cls.return_value
        assert main([]) == 0
        instance.speak.assert_called_once_with("Hi there")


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
