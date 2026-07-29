import subprocess
from unittest import mock

import pytest

from tts.summarize import SummarizeError, is_url, summarize

_FAKE_CLAUDE = "/usr/bin/claude"


def _completed(stdout="", stderr="", returncode=0):
    return subprocess.CompletedProcess(
        args=["claude"], returncode=returncode, stdout=stdout, stderr=stderr
    )


def _resolves(path: "str | None" = _FAKE_CLAUDE):
    return mock.patch("tts.summarize._resolve_claude", return_value=path)


def test_is_url_matches_bare_url():
    assert is_url("https://example.com/page")
    assert is_url("  http://example.com  ")


def test_is_url_rejects_text_and_embedded_urls():
    assert not is_url("visit https://example.com today")
    assert not is_url("just some prose")


def test_summarize_returns_claude_stdout():
    with _resolves(), \
         mock.patch("tts.summarize.subprocess.run", return_value=_completed(stdout="A gist.\n")) as run:
        assert summarize("some long text") == "A gist."
    argv = run.call_args.args[0]
    assert argv[0] == _FAKE_CLAUDE and argv[1] == "-p"
    # headless: tool use must auto-approve so MCP/WebFetch never blocks on a prompt
    assert "--permission-mode" in argv and "bypassPermissions" in argv
    assert "--model" in argv and "haiku" in argv
    assert "--effort" in argv and "low" in argv
    assert "Summarize the following." in run.call_args.kwargs["input"]


def test_summarize_url_passes_url_in_prompt():
    url = "https://example.com/article"
    with _resolves(), \
         mock.patch("tts.summarize.subprocess.run", return_value=_completed(stdout="Page gist.")) as run:
        assert summarize(url) == "Page gist."
    argv = run.call_args.args[0]
    assert "--permission-mode" in argv and "bypassPermissions" in argv
    assert url in run.call_args.kwargs["input"]


def test_summarize_raises_when_claude_missing():
    with _resolves(None):
        with pytest.raises(SummarizeError):
            summarize("text")


def test_summarize_raises_on_nonzero_exit():
    with _resolves(), \
         mock.patch("tts.summarize.subprocess.run", return_value=_completed(stderr="boom", returncode=2)):
        with pytest.raises(SummarizeError):
            summarize("text")


def test_summarize_raises_on_empty_output():
    with _resolves(), \
         mock.patch("tts.summarize.subprocess.run", return_value=_completed(stdout="   ")):
        with pytest.raises(SummarizeError):
            summarize("text")


def test_summarize_raises_on_timeout():
    err = subprocess.TimeoutExpired(cmd=["claude"], timeout=90)
    with _resolves(), \
         mock.patch("tts.summarize.subprocess.run", side_effect=err):
        with pytest.raises(SummarizeError):
            summarize("text")
