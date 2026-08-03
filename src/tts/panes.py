"""Which Claude Code session transcript belongs to which tmux pane.

Guessing this from the filesystem does not work:

- Claude Code does not hold the transcript open. It appends and closes, so
  `lsof` on the pane's process tree finds nothing to match against.
- Resuming or compacting a session writes a NEW transcript file that copies the
  old history forward, so several files in one project share an identical first
  entry. Neither creation order nor entry timestamps identify the live session.

Two panes running Claude in the same repo are therefore indistinguishable from
outside, which is exactly when "newest transcript wins" picks the wrong one.

The only authoritative source is Claude Code itself. A hook runs inside the
session's own process: it receives that session's `transcript_path` on stdin
and inherits `TMUX_PANE` from the shell Claude was launched in. This module is
both halves of that: `hook_main` writes the mapping, `registered` reads it.

Pane ids are a sound key. tmux keeps `%N` attached to the pane through
swap-pane, break-pane, join-pane and any window reordering (only `pane_index`
is positional), and it never reissues the id of a closed pane. The one place
they repeat is across a tmux server restart, which starts counting at `%0`
again, so entries are filed per server as well as per pane.

The hook has one blind spot, which `latest_fork` below covers: a session run as
a Claude Code background job (what `/fork` creates) lives in a daemon-backed
process with no `TMUX_PANE` in its environment, so its own hook events cannot
name a pane and go unrecorded. Claude Code does record the parentage, in
`~/.claude/jobs/<id>/state.json`, so the pane's entry is followed forward from
there rather than left pointing at the session that was forked away from.

Nothing here may import the synthesizer: this module backs the `tts-claude-hook`
entry point, which runs on every Claude response and has to stay fast.
"""

import glob
import json
import os
import sys
import time
from datetime import datetime
from pathlib import Path

from tts.ipc import RUNTIME_DIR

PANES_DIR = RUNTIME_DIR / "panes"

JOBS_DIR = Path(
    os.environ.get("TTS_CLAUDE_JOBS_DIR", Path.home() / ".claude" / "jobs")
)

# Drop entries for panes that have not reported in this long. Housekeeping only;
# a live pane rewrites its entry on every response.
MAX_AGE = 14 * 24 * 3600


def _key(text: str) -> str:
    """Filename-safe form of a tmux id ('%6' -> '6')."""
    safe = "".join(c if c.isalnum() or c in "-_" else "-" for c in text)
    while "--" in safe:
        safe = safe.replace("--", "-")
    return safe.strip("-") or "unknown"


def server_key(tmux_value: str | None) -> str | None:
    """Identify a tmux server from `$TMUX` ('socket,pid,session'), or from the
    'socket,pid' that `display-message -F '#{socket_path},#{pid}'` prints.
    """
    if not tmux_value:
        return None
    parts = tmux_value.strip().split(",")
    if len(parts) < 2 or not parts[1]:
        return None
    return _key(f"{os.path.basename(parts[0])}-{parts[1]}")


def tmux_server(env=None) -> str | None:
    env = os.environ if env is None else env
    return server_key(env.get("TMUX"))


def entry_path(pane_id: str, server: str | None = None):
    return PANES_DIR / f"{server or 'unknown'}-{_key(pane_id)}.json"


def record(pane_id, transcript, session_id=None, cwd=None, pid=None, server=None):
    """Write the pane's current transcript, replacing any previous entry."""
    PANES_DIR.mkdir(parents=True, exist_ok=True)
    payload = {
        "pane_id": pane_id,
        "server": server,
        "transcript": str(transcript),
        "session_id": session_id,
        "cwd": cwd,
        "pid": pid,
        "updated": time.time(),
    }
    path = entry_path(pane_id, server)
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(payload), encoding="utf-8")
    os.replace(tmp, path)
    prune()
    return path


def _read(path):
    try:
        entry = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return entry if isinstance(entry, dict) else None


# --- background jobs, which the hook cannot see -------------------------------


def _epoch(stamp) -> float | None:
    """Seconds since the epoch for an ISO-8601 timestamp, or None."""
    if not isinstance(stamp, str):
        return None
    try:
        return datetime.fromisoformat(stamp.replace("Z", "+00:00")).timestamp()
    except ValueError:
        return None


def job_states(jobs_dir=None):
    """Session, fork parent and start time for every background job on disk.

    `created` falls back to the state file's mtime so a job whose state lacks
    `createdAt` still orders against the pane entry rather than being dropped.
    """
    out = []
    for path in glob.glob(str(Path(jobs_dir or JOBS_DIR) / "*" / "state.json")):
        state = _read(Path(path))
        if not state or not state.get("sessionId"):
            continue
        session = state["sessionId"]
        created = _epoch(state.get("createdAt"))
        if created is None:
            try:
                created = os.path.getmtime(path)
            except OSError:
                continue
        out.append(
            {
                "session": session,
                "parent": state.get("forkParentSessionId"),
                "created": created,
            }
        )
    return out


def latest_fork(session_id, since, jobs) -> str | None:
    """The newest session forked from `session_id`, directly or through another
    fork, and started after `since`. Pure.

    `since` is when the pane last reported for itself, which is what keeps this
    one-directional: only a fork that began after the pane's own last hook event
    can take the pane over, and the chain is not followed past one that did not.
    Go back to the forked-from session and answer in it, and that session's next
    event reclaims the pane for good, however long the abandoned fork runs on.
    """
    if not session_id:
        return None
    children = {}
    for job in jobs:
        children.setdefault(job["parent"], []).append(job)
    best, seen, stack = None, {session_id}, [session_id]
    while stack:
        for job in children.get(stack.pop(), []):
            if job["session"] in seen:
                continue  # a cycle in the recorded parentage; do not chase it
            seen.add(job["session"])
            if job["created"] <= since:
                continue  # predates the pane's own last report, as do its forks
            stack.append(job["session"])
            if best is None or job["created"] > best["created"]:
                best = job
    return best["session"] if best else None


def _forked_away(entry, transcript, jobs_dir=None) -> str | None:
    """Where a pane's recorded session has since been forked to, if anywhere.

    A fork keeps the session's cwd, so its transcript is a sibling of the one
    the pane reported; that is derived rather than read out of the job state so
    this depends only on the parentage Claude Code records.
    """
    session = latest_fork(
        entry.get("session_id"), entry.get("updated") or 0, job_states(jobs_dir)
    )
    if not session:
        return None
    path = Path(transcript).with_name(f"{session}.jsonl")
    return str(path) if path.is_file() else None


# --- continuations, which the recorded parentage does not always name ---------


def _lineage_uuid(transcript) -> str | None:
    """The uuid of a transcript's first entry, which names the conversation.

    Continuing a session -- resuming it, or handing it to the background daemon
    -- copies the whole history into a new file, entry uuids included, so every
    file of one conversation opens on the same uuid. Leading entries that carry
    no uuid are session metadata, not history, so they are skipped.
    """
    try:
        handle = open(transcript, encoding="utf-8")
    except OSError:
        return None
    with handle:
        for line in handle:
            line = line.strip()
            if not line:
                continue
            try:
                entry = json.loads(line)
            except ValueError:
                continue
            uuid = entry.get("uuid")
            if uuid:
                return uuid
    return None


def _last_activity(transcript) -> float | None:
    """When a transcript was last written to, by its entries' own clock.

    File mtime does not answer this reliably. Claude Code keeps touching a file
    the conversation has already left: after one `/btw` fork the abandoned
    transcript's mtime advanced four minutes past its final entry, landing 34 ms
    from a write to the live file. Order two files by mtime and the dead one can
    come out on top, which puts the pane back on the stale summary this whole
    path exists to avoid. The entries carry the timestamps that actually describe
    the conversation, so they decide. A file with no timestamped entries -- a
    metadata-only stub -- has nothing to go on and falls back to its mtime.
    """
    latest = None
    try:
        handle = open(transcript, encoding="utf-8")
    except OSError:
        return None
    with handle:
        for line in handle:
            line = line.strip()
            if not line:
                continue
            try:
                stamp = json.loads(line).get("timestamp")
            except ValueError:
                continue
            if not isinstance(stamp, str):
                continue
            try:
                moment = datetime.fromisoformat(stamp.replace("Z", "+00:00")).timestamp()
            except ValueError:
                continue
            if latest is None or moment > latest:
                latest = moment
    if latest is not None:
        return latest
    try:
        return os.path.getmtime(transcript)
    except OSError:
        return None


def _continued_in(transcript) -> str | None:
    """A newer transcript carrying on the conversation in `transcript`, or None.

    `_forked_away` cannot see every handover. A pane's conversation moved into
    the background daemon is recorded as a job with no `forkParentSessionId` at
    all, so there is no parentage to follow, and the new session has no
    TMUX_PANE and never registers itself -- leaving the pane pointing at a file
    nothing will ever append to again. `prefix + S` then read that file's last
    message, a summary of work several turns old.

    The files themselves are the evidence the job state lacks: the continuation
    opens on the same uuid. Matching on that also keeps this one-directional the
    way the fork chain is, because answering in the older session again makes it
    the newer file and it stops being continued anywhere.

    The anchor is the *first* uuid rather than the whole history, because a fork
    does not copy the history exactly -- one observed `/btw` dropped three of the
    parent's entries -- so a continuation is not a superset of what it continues.
    """
    anchor = _lineage_uuid(transcript)
    if not anchor:
        return None
    since = _last_activity(transcript)
    if since is None:
        return None
    best = None
    # `transcript` itself is excluded by the recency test: `since` is its own.
    for candidate in glob.glob(str(Path(transcript).parent / "*.jsonl")):
        # Cheap check first: the uuid is on the candidate's first entry, while
        # dating it means reading the whole file.
        if _lineage_uuid(candidate) != anchor:
            continue
        activity = _last_activity(candidate)
        if activity is None or activity <= since or (best and activity <= best[0]):
            continue
        best = (activity, candidate)
    return best[1] if best else None


def registered(pane_id, server=None) -> str | None:
    """The transcript Claude Code last reported for this pane, if it still exists.

    With no server to match on (the CLI run outside tmux), fall back to the most
    recent entry for that pane id on any server.
    """
    if not pane_id:
        return None
    if server:
        paths = [entry_path(pane_id, server)]
    else:
        matches = glob.glob(str(PANES_DIR / f"*-{_key(pane_id)}.json"))
        paths = [Path(p) for p in sorted(matches, key=os.path.getmtime, reverse=True)]
    for path in paths:
        entry = _read(path)
        transcript = entry.get("transcript") if entry else None
        if transcript and os.path.isfile(transcript):
            # Recorded parentage first, then follow the file itself forward, so a
            # fork that has since been continued lands on its newest file.
            live = _forked_away(entry, transcript) or transcript
            return _continued_in(live) or live
    return None


def prune(max_age: float = MAX_AGE) -> None:
    cutoff = time.time() - max_age
    try:
        entries = list(PANES_DIR.iterdir())
    except OSError:
        return
    for path in entries:
        try:
            if path.stat().st_mtime < cutoff:
                path.unlink()
        except OSError:
            pass


def hook_main(stream=None, env=None) -> int:
    """Claude Code hook entry point: read the event payload, record the mapping.

    Deliberately swallows everything. This runs in the middle of someone's
    session on every response; a traceback here would be noise at best and a
    blocked turn at worst.
    """
    try:
        payload = json.load(stream if stream is not None else sys.stdin)
    except (OSError, ValueError):
        return 0
    if not isinstance(payload, dict):
        return 0
    env = os.environ if env is None else env
    pane_id = env.get("TMUX_PANE")
    transcript = payload.get("transcript_path")
    if not pane_id or not transcript:
        return 0  # not running under tmux, or an event without a transcript
    try:
        pid = int(env.get("CLAUDE_PID", ""))
    except ValueError:
        pid = None
    try:
        record(
            pane_id,
            transcript,
            payload.get("session_id"),
            payload.get("cwd"),
            pid,
            tmux_server(env),
        )
    except OSError:
        pass
    return 0


def hook_entry() -> int:
    """Console-script wrapper. Always exits 0, never prints."""
    try:
        return hook_main()
    except BaseException:  # noqa: BLE001 - a hook must never disturb the session
        return 0
