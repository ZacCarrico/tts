import subprocess
from unittest import mock

import pytest

from tts.clipboard import ClipboardError, read_clipboard


def test_read_clipboard_returns_stdout():
    completed = subprocess.CompletedProcess(args=["pbpaste"], returncode=0, stdout="hello world")
    with mock.patch("tts.clipboard.subprocess.run", return_value=completed) as run:
        assert read_clipboard() == "hello world"
    run.assert_called_once()
    assert run.call_args.args[0] == ["pbpaste"]


def test_read_clipboard_raises_on_nonzero_exit():
    err = subprocess.CalledProcessError(returncode=1, cmd=["pbpaste"])
    with mock.patch("tts.clipboard.subprocess.run", side_effect=err):
        with pytest.raises(ClipboardError):
            read_clipboard()


def test_read_clipboard_raises_when_pbpaste_missing():
    with mock.patch("tts.clipboard.subprocess.run", side_effect=FileNotFoundError()):
        with pytest.raises(ClipboardError):
            read_clipboard()
