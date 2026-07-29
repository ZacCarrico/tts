"""Strip markdown and normalize text so it reads cleanly aloud."""

import re

_OPEN = r"\b(?:https?|ftp|file)://\S+"


def _basename(match: re.Match) -> str:
    return match.group(0).rstrip("/").rsplit("/", 1)[-1]


def normalize_speech(text: str) -> str:
    """Make paths and URLs listenable: URLs -> 'link', paths -> filename only."""
    text = re.sub(_OPEN, " link ", text)
    text = re.sub(r"(?:~|\.\.?)/[\w.\-/]+", _basename, text)
    text = re.sub(r"(?<!\w)/[A-Za-z][\w.\-]*(?:/[\w.\-]+)+/?", _basename, text)
    return text


def strip_markdown(text: str) -> str:
    text = re.sub(r"```.*?```", " code block omitted. ", text, flags=re.DOTALL)
    text = re.sub(r"<!--.*?-->", "", text, flags=re.DOTALL)
    text = re.sub(r"`([^`]*)`", r"\1", text)
    text = re.sub(r"!\[[^\]]*\]\([^)]*\)", "", text)
    text = re.sub(r"\[([^\]]+)\]\([^)]*\)", r"\1", text)
    text = re.sub(r"^\s{0,3}#{1,6}\s*", "", text, flags=re.MULTILINE)
    text = re.sub(r"^\s*[-*+]\s+", "", text, flags=re.MULTILINE)
    text = re.sub(r"^\s*\|.*\|\s*$", "", text, flags=re.MULTILINE)
    text = re.sub(r"[*~]{1,3}([^*~]+)[*~]{1,3}", r"\1", text)
    text = re.sub(r"(?<!\w)_{1,3}([^_]+?)_{1,3}(?!\w)", r"\1", text)
    text = normalize_speech(text)
    text = re.sub(r"\n{3,}", "\n\n", text)
    return text.strip()
