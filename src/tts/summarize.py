"""Summarize clipboard text, or a copied URL's page, via the headless `claude` CLI.

Shells out to `claude -p --model haiku --effort low`. Low effort keeps a
clipboard summary fast and cheap; Haiku is ample for a one or two sentence gist.
For a URL, Claude reads the page itself with whatever tool fits — WebFetch for a
public page, or an MCP tool (Notion, Linear, ...) for a source that needs one —
so no HTML-extraction dependency lives in this repo.

`--permission-mode bypassPermissions` is required: this is a headless,
hotkey-driven call with no terminal to answer a permission prompt, so tool use
must auto-approve. Without it Claude would stall silently the moment it tried to
fetch a URL or reach an MCP server. The call is read-only summarization, so the
broad permission is acceptable here.
"""

import re
import shutil
import subprocess
from pathlib import Path

DEFAULT_MODEL = "haiku"
DEFAULT_EFFORT = "low"
DEFAULT_TIMEOUT = 90  # seconds; a WebFetch + Haiku summary stays well under this

_URL_RE = re.compile(r"^https?://\S+$", re.IGNORECASE)

_STYLE = (
    "Reply with one or two sentences suitable for reading aloud. "
    "Plain prose only: no markdown, lists, code, or URLs."
)


# Where `claude` commonly installs. A hotkey daemon like skhd runs with a
# minimal PATH that omits ~/.local/bin, so PATH lookup alone isn't enough.
_CLAUDE_DIRS = ("~/.local/bin", "/opt/homebrew/bin", "/usr/local/bin", "~/bin")


class SummarizeError(RuntimeError):
    """Raised when summarization fails."""


def _resolve_claude() -> str | None:
    """Locate the `claude` binary, falling back to common install dirs.

    skhd (and other global-hotkey daemons) launch with a bare PATH, so a plain
    PATH lookup misses `claude` in ~/.local/bin. Check the well-known dirs too.
    """
    found = shutil.which("claude")
    if found:
        return found
    for directory in _CLAUDE_DIRS:
        candidate = Path(directory).expanduser() / "claude"
        if candidate.is_file():
            return str(candidate)
    return None


def is_url(text: str) -> bool:
    """True when the text is a single bare http(s) URL and nothing else."""
    return bool(_URL_RE.match(text.strip()))


def _build_command(claude: str, content: str, model: str, effort: str):
    """Return (argv, prompt) for summarizing a URL's page or raw text."""
    argv = [
        claude, "-p",
        "--permission-mode", "bypassPermissions",  # headless: never prompt for a tool
        "--model", model, "--effort", effort,
    ]
    if is_url(content):
        prompt = (
            f"Read the page at {content} and summarize what it is about. Use "
            f"whatever tool fits the link — web fetch for a public page, or an "
            f"MCP tool such as Notion for a Notion URL. {_STYLE}"
        )
    else:
        prompt = f"Summarize the following. {_STYLE}\n\n{content}"
    return argv, prompt


def summarize(
    text: str,
    model: str = DEFAULT_MODEL,
    effort: str = DEFAULT_EFFORT,
    timeout: float = DEFAULT_TIMEOUT,
) -> str:
    """Return a spoken-style summary of clipboard text or a copied URL's page.

    Raises SummarizeError if the `claude` CLI is missing, times out, exits
    non-zero, or returns nothing.
    """
    content = text.strip()
    claude = _resolve_claude()
    if claude is None:
        raise SummarizeError("claude CLI not found on PATH")

    argv, prompt = _build_command(claude, content, model, effort)
    try:
        completed = subprocess.run(
            argv, input=prompt, capture_output=True, text=True, timeout=timeout
        )
    except FileNotFoundError as exc:
        raise SummarizeError("claude CLI not found") from exc
    except subprocess.TimeoutExpired as exc:
        raise SummarizeError(f"claude timed out after {timeout:g}s") from exc

    if completed.returncode != 0:
        detail = completed.stderr.strip() or f"claude exited {completed.returncode}"
        raise SummarizeError(detail)

    summary = completed.stdout.strip()
    if not summary:
        raise SummarizeError("claude returned an empty summary")
    return summary
