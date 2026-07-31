"""The pane -> transcript registry written by the Claude Code hook.

This is what makes multi-pane selection exact. The guesses it replaces (open
files, cwd, mtime) all fail when two panes run Claude in the same project.
"""

import io
import json
import time
from datetime import datetime, timezone

import pytest

from tts import panes

SERVER = "/private/tmp/tmux-501/default,12676,0"
OTHER_SERVER = "/private/tmp/tmux-501/default,99999,0"


@pytest.fixture
def paned(tmp_path, monkeypatch):
    monkeypatch.setattr(panes, "PANES_DIR", tmp_path / "panes")
    monkeypatch.setattr(panes, "JOBS_DIR", tmp_path / "jobs")
    return tmp_path


def _transcript(tmp_path, name):
    path = tmp_path / name
    path.write_text("{}\n")
    return str(path)


def _fire(pane, path, tmux=SERVER, **extra):
    env = {"TMUX_PANE": pane}
    if tmux:
        env["TMUX"] = tmux
    payload = {"transcript_path": path, **extra}
    return panes.hook_main(io.StringIO(json.dumps(payload)), env=env)


def test_hook_records_pane_transcript(paned):
    path = _transcript(paned, "sess-a.jsonl")
    _fire("%6", path, session_id="abc", cwd="/proj/a")
    assert panes.registered("%6", panes.server_key(SERVER)) == path


def test_two_panes_in_one_project_stay_separate(paned):
    # The bug this exists for: same cwd, so cwd matching ties and mtime picks
    # whichever session answered last.
    a = _transcript(paned, "sess-a.jsonl")
    b = _transcript(paned, "sess-b.jsonl")
    _fire("%0", a, cwd="/proj/same")
    _fire("%1", b, cwd="/proj/same")
    assert panes.registered("%0") == a
    assert panes.registered("%1") == b


def test_later_event_replaces_the_entry(paned):
    # Compaction can move a live session to a new file.
    old = _transcript(paned, "old.jsonl")
    new = _transcript(paned, "new.jsonl")
    _fire("%6", old)
    _fire("%6", new)
    assert panes.registered("%6") == new


def test_pane_id_from_a_restarted_server_is_not_reused(paned):
    # tmux never reissues a closed pane's id, but a server restart starts over
    # at %0. The old server's entry must not answer for the new server's pane.
    old = _transcript(paned, "old.jsonl")
    _fire("%0", old, tmux=SERVER)
    assert panes.registered("%0", panes.server_key(OTHER_SERVER)) is None
    assert panes.registered("%0", panes.server_key(SERVER)) == old


def test_two_servers_keep_separate_entries_for_the_same_pane_id(paned):
    a = _transcript(paned, "a.jsonl")
    b = _transcript(paned, "b.jsonl")
    _fire("%1", a, tmux=SERVER)
    _fire("%1", b, tmux=OTHER_SERVER)
    assert panes.registered("%1", panes.server_key(SERVER)) == a
    assert panes.registered("%1", panes.server_key(OTHER_SERVER)) == b


def test_pane_ids_do_not_collide_by_prefix(paned):
    six = _transcript(paned, "six.jsonl")
    sixteen = _transcript(paned, "sixteen.jsonl")
    _fire("%6", six)
    _fire("%16", sixteen)
    assert panes.registered("%6") == six
    assert panes.registered("%16") == sixteen


def test_missing_transcript_is_not_registered(paned):
    panes.record("%6", str(paned / "deleted.jsonl"))
    assert panes.registered("%6") is None


def test_unknown_pane_is_not_registered(paned):
    assert panes.registered("%99") is None
    assert panes.registered(None) is None


def test_hook_ignores_events_outside_tmux(paned):
    path = _transcript(paned, "sess-a.jsonl")
    panes.hook_main(io.StringIO(json.dumps({"transcript_path": path})), env={})
    assert panes.registered("%6") is None


def test_hook_survives_garbage_input(paned):
    for payload in ("not json", "[]", "{}", ""):
        assert panes.hook_main(io.StringIO(payload), env={"TMUX_PANE": "%6"}) == 0
    assert panes.registered("%6") is None


# --- forks, which run as background jobs and cannot record themselves --------


def _iso(offset):
    """An ISO-8601 stamp `offset` seconds from now, as Claude Code writes them."""
    stamp = datetime.fromtimestamp(time.time() + offset, timezone.utc)
    return stamp.isoformat().replace("+00:00", "Z")


def _job(paned, session, parent, created):
    """A background job's state file, with the fields Claude Code puts in it."""
    directory = paned / "jobs" / session[:8]
    directory.mkdir(parents=True, exist_ok=True)
    (directory / "state.json").write_text(
        json.dumps(
            {
                "sessionId": session,
                "resumeSessionId": session,
                "forkSessionId": session,
                "forkParentSessionId": parent,
                "backend": "daemon",
                "cwd": "/proj/a",
                "createdAt": created,
            }
        )
    )


def test_a_fork_takes_over_the_pane_it_was_started_from(paned):
    # The bug: `/fork` runs the child as a background job, whose process has no
    # TMUX_PANE, so its hook events name no pane and the entry keeps pointing at
    # the session the user forked away from -- and prefix+S read that session's
    # last message, which was the half-finished one the fork interrupted.
    parent = _transcript(paned, "parent.jsonl")
    fork = _transcript(paned, "fork.jsonl")
    _fire("%29", parent, session_id="parent", cwd="/proj/a")
    _job(paned, "fork", "parent", _iso(60))
    assert panes.registered("%29", panes.server_key(SERVER)) == fork


def test_a_fork_of_a_fork_is_followed_all_the_way(paned):
    parent = _transcript(paned, "parent.jsonl")
    _transcript(paned, "middle.jsonl")
    last = _transcript(paned, "last.jsonl")
    _fire("%29", parent, session_id="parent")
    _job(paned, "middle", "parent", _iso(60))
    _job(paned, "last", "middle", _iso(120))
    assert panes.registered("%29", panes.server_key(SERVER)) == last


def test_a_fork_older_than_the_panes_last_report_is_ignored(paned):
    # Answering in the forked-from session again reclaims the pane: its hook
    # event is newer than the fork, so the fork stops being the pane's session
    # however long it goes on running in the background.
    parent = _transcript(paned, "parent.jsonl")
    _transcript(paned, "fork.jsonl")
    _job(paned, "fork", "parent", _iso(-60))
    _fire("%29", parent, session_id="parent")
    assert panes.registered("%29", panes.server_key(SERVER)) == parent


def test_a_fork_whose_transcript_is_gone_leaves_the_entry_alone(paned):
    parent = _transcript(paned, "parent.jsonl")
    _fire("%29", parent, session_id="parent")
    _job(paned, "fork", "parent", _iso(60))
    assert panes.registered("%29", panes.server_key(SERVER)) == parent


def test_a_job_that_is_not_a_fork_leaves_the_entry_alone(paned):
    parent = _transcript(paned, "parent.jsonl")
    _transcript(paned, "unrelated.jsonl")
    _fire("%29", parent, session_id="parent")
    _job(paned, "unrelated", None, _iso(60))
    assert panes.registered("%29", panes.server_key(SERVER)) == parent


def test_circular_parentage_does_not_hang(paned):
    parent = _transcript(paned, "parent.jsonl")
    fork = _transcript(paned, "fork.jsonl")
    _fire("%29", parent, session_id="parent")
    _job(paned, "fork", "parent", _iso(60))
    _job(paned, "parent", "fork", _iso(90))
    assert panes.registered("%29", panes.server_key(SERVER)) == fork


def test_latest_fork_needs_a_session_to_start_from():
    jobs = [{"session": "fork", "parent": "parent", "created": 10.0}]
    assert panes.latest_fork(None, 0, jobs) is None
    assert panes.latest_fork("parent", 0, []) is None


def test_job_state_without_a_timestamp_falls_back_to_the_files_mtime(paned):
    parent = _transcript(paned, "parent.jsonl")
    fork = _transcript(paned, "fork.jsonl")
    _fire("%29", parent, session_id="parent")
    _job(paned, "fork", "parent", None)
    assert panes.registered("%29", panes.server_key(SERVER)) == fork


def test_server_key_parses_both_tmux_formats():
    assert panes.server_key("/tmp/tmux-501/default,12676,0") == "default-12676"
    assert panes.server_key("/tmp/tmux-501/default,12676") == "default-12676"
    assert panes.server_key("") is None
    assert panes.server_key("garbage") is None
