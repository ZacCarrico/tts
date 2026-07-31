"""Read Claude Code session transcripts and pick out the text to speak.

Claude Code writes one JSONL file per session under `~/.claude/projects/`. The
hard part is choosing the right one when several sessions run in several tmux
panes; `panes.py` explains why that cannot be guessed and how the hook solves
it. The heuristics below are the fallback for sessions that started before the
hook was installed.
"""

import glob
import html
import json
import os
import subprocess
from pathlib import Path

from tts import panes
from tts.text import (
    embedded_summary,
    strip_markdown,
    strip_trailing_summary,
    trailing_summary,
)

# A finished background agent is announced by Claude Code as a user-role entry
# wrapping this tag. That entry is the newest thing that happened, and it is
# where the agent's own spoken summary lives.
TASK_NOTIFICATION_MARKER = "<task-notification>"

PROJECTS_GLOB = os.environ.get(
    "TTS_CLAUDE_PROJECTS_GLOB",
    str(Path.home() / ".claude" / "projects" / "**" / "*.jsonl"),
)

NO_TRANSCRIPT = "No Claude transcript found."
NO_MESSAGE = "No recent Claude message to read."
NOTHING_TO_READ = "The last message had nothing to read aloud."
EMPTY_SUMMARY = "The summary was empty."
NO_SUMMARY = "No spoken summary. Reading the message."


def _candidate_paths():
    return glob.glob(PROJECTS_GLOB, recursive=True)


def transcript_cwd(path):
    """The cwd recorded in a transcript. Claude stamps it on every entry."""
    for entry in _iter_entries(path):
        cwd = entry.get("cwd")
        if cwd:
            return cwd
    return None


def _candidates():
    out = []
    for path in _candidate_paths():
        try:
            mtime = os.path.getmtime(path)
        except OSError:
            continue
        out.append({"path": path, "cwd": transcript_cwd(path), "mtime": mtime})
    return out


def select_transcript(candidates, cwd=None, open_paths=(), registered=None):
    """Pure selection. Priority:

    1. What Claude Code's hook recorded for this pane. Authoritative: it came
       from inside the session, so it is right even when two panes share a cwd
       or a resume has moved the session to a new file.
    2. A transcript the pane's process has open.
    3. Newest transcript whose recorded cwd matches the pane's cwd.
    4. Newest transcript overall.

    Everything below (1) is a guess, kept only for sessions that predate the
    hook.
    """
    if registered:
        return registered
    if not candidates:
        return None
    open_set = set(open_paths or ())
    opened = [c for c in candidates if c["path"] in open_set]
    if opened:
        return max(opened, key=lambda c: c["mtime"])["path"]
    if cwd:
        same = [c for c in candidates if c.get("cwd") == cwd]
        if same:
            return max(same, key=lambda c: c["mtime"])["path"]
    return max(candidates, key=lambda c: c["mtime"])["path"]


def _run(cmd):
    try:
        result = subprocess.run(cmd, capture_output=True, text=True, timeout=3)
        return result.stdout if result.returncode == 0 else ""
    except (OSError, subprocess.SubprocessError):
        return ""


def _tmux_server():
    """Which tmux server we are talking to, so a pane id from a previous server
    (ids restart at %0 when the server restarts) is not mistaken for this one.
    """
    return panes.tmux_server() or panes.server_key(
        _run(["tmux", "display-message", "-p", "-F", "#{socket_path},#{pid}"])
    )


def _pane_info(pane_id):
    """(pane_pid, pane_current_path) for a tmux pane, or None."""
    out = _run(
        ["tmux", "display-message", "-p", "-t", pane_id, "-F",
         "#{pane_pid}\t#{pane_current_path}"]
    ).strip()
    if not out or "\t" not in out:
        return None
    pid, cwd = out.split("\t", 1)
    try:
        return int(pid), cwd or None
    except ValueError:
        return None


def _descendant_pids(root_pid):
    """root_pid and all its descendants, from a single ps snapshot."""
    children = {}
    for line in _run(["ps", "-Ao", "pid=,ppid="]).splitlines():
        parts = line.split()
        if len(parts) != 2:
            continue
        try:
            pid, ppid = int(parts[0]), int(parts[1])
        except ValueError:
            continue
        children.setdefault(ppid, []).append(pid)
    seen, stack = set(), [root_pid]
    while stack:
        pid = stack.pop()
        if pid in seen:
            continue
        seen.add(pid)
        stack.extend(children.get(pid, []))
    return seen


def _open_transcripts(pids):
    """Transcripts any of these pids have open. In practice Claude Code keeps
    none open, so this never fires; it is kept in case that ever changes.
    """
    if not pids:
        return []
    out = _run(["lsof", "-p", ",".join(str(p) for p in pids), "-Fn"])
    return [
        line[1:]
        for line in out.splitlines()
        if line.startswith("n") and line.endswith(".jsonl") and "/projects/" in line
    ]


def transcript_for_pane(pane_id):
    """Resolve the transcript belonging to a specific tmux pane."""
    known = panes.registered(pane_id, _tmux_server())
    if known:
        return known  # skip the ps/lsof sweep entirely when we already know
    candidates = _candidates()
    if not candidates:
        return None
    cwd, open_paths = None, ()
    info = _pane_info(pane_id) if pane_id else None
    if info:
        pane_pid, cwd = info
        open_paths = _open_transcripts(_descendant_pids(pane_pid))
    return select_transcript(candidates, cwd=cwd, open_paths=open_paths)


def newest_transcript():
    paths = _candidate_paths()
    return max(paths, key=os.path.getmtime) if paths else None


def resolve_transcript(pane_id=None):
    return transcript_for_pane(pane_id) if pane_id else newest_transcript()


def _iter_entries(path):
    try:
        handle = open(path, encoding="utf-8")
    except OSError:
        return
    with handle:
        for line in handle:
            line = line.strip()
            if not line:
                continue
            try:
                yield json.loads(line)
            except json.JSONDecodeError:
                continue


def _assistant_text(entry):
    if entry.get("type") != "assistant":
        return None
    content = entry.get("message", {}).get("content")
    if not isinstance(content, list):
        return None
    texts = [
        block.get("text", "")
        for block in content
        if isinstance(block, dict) and block.get("type") == "text"
    ]
    joined = "\n".join(t for t in texts if t.strip())
    return joined if joined.strip() else None


def _notification_summary(entry):
    """The spoken summary a background agent embedded in its completion notice.

    Two things hide it from the normal path. The notice arrives as a *user*
    entry, so `_assistant_text` never returns it and `_is_turn_boundary` treats
    it as a fresh human prompt -- which is what made `prefix + S` skip straight
    past it and speak the previous, now-stale, response. And the agent's
    `<!--speak-summary-->` markers arrive HTML-escaped, so nothing can see them
    until they are unescaped.

    `embedded_summary` rather than `trailing_summary` because the summary is not
    last here: `</result>` and the run's token counts follow it.

    Returns None for anything that is not a completion notice, and for notices
    that carry no summary (a killed agent often has no result at all).
    """
    if entry.get("type") != "user":
        return None
    content = entry.get("message", {}).get("content")
    if not isinstance(content, str) or TASK_NOTIFICATION_MARKER not in content:
        return None
    return embedded_summary(html.unescape(content))


def _is_turn_boundary(entry):
    """True at the start of a human turn: a real prompt, or a /btw question.

    One response can span several assistant entries (text, a tool call, more
    text). Those are one turn, and the tool-result user entries between them are
    not boundaries. Only a genuine prompt ends the turn going backwards.
    """
    kind = entry.get("type")
    if kind == "queue-operation":
        return bool(entry.get("content"))
    if kind == "user":
        if entry.get("isMeta"):
            return False
        content = entry.get("message", {}).get("content")
        if isinstance(content, str):
            return bool(content.strip())
        if isinstance(content, list):
            return any(
                not (isinstance(b, dict) and b.get("type") == "tool_result")
                for b in content
            )
    return False


def last_response(path):
    """`(text, is_agent_summary)` for the newest thing worth speaking.

    Walks backwards collecting assistant text until a turn boundary. Without
    this, only the final entry is read and a long or tool-using answer loses its
    beginning.

    A background agent's completion notice, if it is newer than any assistant
    text, wins: at that instant it *is* the latest development, and speaking the
    response above it would describe work that has since been superseded.
    """
    collected = []
    for entry in reversed(list(_iter_entries(path))):
        if not collected:
            summary = _notification_summary(entry)
            if summary:
                return summary, True
        if _is_turn_boundary(entry):
            if collected:
                break
            continue  # a boundary with nothing collected yet: keep looking back
        text = _assistant_text(entry)
        if text:
            collected.append(text)
    collected.reverse()
    return ("\n\n".join(collected) if collected else None), False


def last_response_text(path):
    """The most recent assistant response as plain text."""
    return last_response(path)[0]


def speech_text(summarized=False, path=None, pane_id=None):
    """The text to speak for a pane, with spoken fallbacks for every failure.

    Both modes work off the latest assistant message, so this follows whatever
    just happened in the pane -- a normal turn, or a `/btw` side thread, which
    Claude Code records inline in the same transcript.

    Summary mode speaks that message's trailing spoken-summary block if it has
    one. If it has none it still reads the message, because an older summary
    describes older work and speaking it as if it were the answer is worse than
    hearing too much. But it says so first: an unannounced switch to the body
    sounds exactly like a summary, which is how a message from the wrong session
    got read out for a while without anyone noticing it was the wrong one.
    """
    path = path or resolve_transcript(pane_id)
    if not path:
        return NO_TRANSCRIPT
    raw, is_agent_summary = last_response(path)
    if not raw:
        return NO_MESSAGE
    if is_agent_summary:
        # Already a summary, and the rest of the notice is machine-readable XML,
        # so there is no useful verbatim form to offer -- speak it in both modes.
        return strip_markdown(raw) or EMPTY_SUMMARY
    if summarized:
        summary = trailing_summary(raw)
        if summary:
            return strip_markdown(summary) or EMPTY_SUMMARY
    body = strip_markdown(strip_trailing_summary(raw)) or NOTHING_TO_READ
    return f"{NO_SUMMARY} {body}" if summarized else body
