"""Strip markdown and normalize text so it reads cleanly aloud."""

import re

_OPEN = r"\b(?:https?|ftp|file)://\S+"

# A spoken-summary block is the final content of a Claude Code response. We
# locate it by its opening marker rather than its close, because the model
# sometimes botches the closing tag (`</parameter>`, `</speak-summary-->`, or
# nothing at all) and a botched close must not leak into speech. The marker has
# to be block-level, on its own line, so that prose *mentioning* the markers --
# this repo talks about them a lot -- is ignored.
_SUMMARY_OPEN_RE = re.compile(r"<!--\s*speak-summary\s*-->", re.IGNORECASE)

_SUMMARY_CLOSE_RES = [
    re.compile(pattern + r"\s*\Z", re.IGNORECASE)
    for pattern in (
        r"<!--\s*/?\s*speak-summary\s*/?-->",  # proper, or slashes misplaced
        r"</\s*speak-summary\s*-->",
        r"</parameter>",  # stray tool close tag
        r"-->",  # a lone dangling close
    )
]


def _last_block_open(text: str):
    """The last block-level summary opener, or None. Inline mentions are skipped."""
    found = None
    for match in _SUMMARY_OPEN_RE.finditer(text):
        before = text[: match.start()]
        if before and not before.rstrip(" \t").endswith("\n"):
            continue
        found = match
    return found


def trailing_summary(text: str) -> str | None:
    """The content of a message-ending spoken-summary block, or None.

    Everything from the opening marker to the end of the message is the summary,
    minus a trailing close if one is recognizable.
    """
    stripped = text.rstrip()
    match = _last_block_open(stripped)
    if not match:
        return None
    tail = stripped[match.end() :].strip()
    for close in _SUMMARY_CLOSE_RES:
        found = close.search(tail)
        if found:
            tail = tail[: found.start()].rstrip()
            break
    return tail or None


_EMBEDDED_CLOSE_RE = re.compile(
    r"<!--\s*/?\s*speak-summary\s*/?-->"
    r"|</\s*speak-summary\s*-->"
    # A botched or missing close must not swallow the wrapper's own XML. These
    # bound the summary even when its close tag never arrives.
    r"|</result>"
    r"|</task-notification>",
    re.IGNORECASE,
)


def embedded_summary(text: str) -> str | None:
    """The content of a spoken-summary block that is *not* at the end of `text`.

    `trailing_summary` only accepts a close anchored to the end of the message,
    which is correct for an assistant response. A background agent's summary
    instead arrives wrapped in the XML of its completion notice, so its close
    sits mid-string and everything after it -- `</result>`, the token and
    tool-use counts -- would otherwise be read aloud as if it were prose.
    """
    match = _last_block_open(text)
    if not match:
        return None
    tail = text[match.end() :]
    close = _EMBEDDED_CLOSE_RE.search(tail)
    if close:
        tail = tail[: close.start()]
    return tail.strip() or None


def strip_trailing_summary(text: str) -> str:
    """Drop a message-ending summary block, however it is closed.

    Used when reading a response verbatim, so the summary is not also read out
    as part of the body.
    """
    stripped = text.rstrip()
    match = _last_block_open(stripped)
    return text if not match else stripped[: match.start()].rstrip()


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
