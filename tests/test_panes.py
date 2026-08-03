"""The pane -> transcript registry written by the Claude Code hook.

This is what makes multi-pane selection exact. The guesses it replaces (open
files, cwd, mtime) all fail when two panes run Claude in the same project.
"""

import io
import json
import os
import time
from datetime import datetime, timezone

import pytest

from tts import panes, transcript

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


# --- continuations, which no recorded parentage names -------------------------


def _answer(uuid, summary, at=None):
    """An assistant turn ending in a spoken-summary block.

    `at` stamps the entries the way Claude Code does, which is how two files of
    one conversation are ordered when their mtimes disagree with reality.
    """
    body = f"Here is the answer about {summary}."
    text = f"{body}\n\n<!--speak-summary-->\n{summary}\n<!--/speak-summary-->"
    stamp = {"timestamp": at} if at else {}
    return [
        {"type": "user", "uuid": f"{uuid}-q", "message": {"content": f"ask {summary}"}, **stamp},
        {
            "type": "assistant",
            "uuid": uuid,
            "message": {"content": [{"type": "text", "text": text}]},
            **stamp,
        },
    ]


def _conversation(tmp_path, name, entries, age=0):
    """A transcript file, aged so mtime ordering is not left to the filesystem."""
    path = tmp_path / name
    path.write_text("".join(json.dumps(e) + "\n" for e in entries))
    stamp = time.time() - age
    os.utime(path, (stamp, stamp))
    return str(path)


def _handover(paned, first, second):
    """A pane whose conversation has moved to a second file, as the daemon does.

    The second file copies the history forward, uuids included, and the job state
    Claude Code writes for it records no parent -- which is what left the pane
    pointing at the first file.
    """
    history = _answer("a1", "the first summary")
    old = _conversation(paned, "old.jsonl", history, age=600)
    new = _conversation(paned, "new.jsonl", history + _answer("a2", "the newest summary"))
    _fire("%29", old, session_id=first, cwd="/proj/a")
    _job(paned, second, None, _iso(60))
    return old, new


def test_a_conversation_continued_in_a_new_file_takes_over_the_pane(paned):
    _, new = _handover(paned, "old-session", "new-session")
    assert panes.registered("%29", panes.server_key(SERVER)) == new


def test_the_newest_summary_is_spoken_after_a_handover(paned, monkeypatch):
    # The bug: two files hold one conversation, each ending in its own
    # spoken-summary block, and prefix+S read the older file's -- a summary of
    # work several turns old, presented as if it described what just happened.
    monkeypatch.setenv("TMUX", SERVER)
    _handover(paned, "old-session", "new-session")
    spoken = transcript.speech_text(summarized=True, pane_id="%29")
    assert spoken == "the newest summary"


def test_an_unrelated_session_in_the_same_project_is_not_followed(paned):
    # Two panes working in one project: the sibling is a different conversation,
    # so it opens on a different uuid however much newer it is.
    old = _conversation(paned, "old.jsonl", _answer("a1", "mine"), age=600)
    _conversation(paned, "other.jsonl", _answer("b1", "someone else's"))
    _fire("%29", old, session_id="mine")
    assert panes.registered("%29", panes.server_key(SERVER)) == old


def _btw_fork(paned, old_mtime_age, new_mtime_age):
    """A `/btw` fork: the pane's conversation moves, and mtimes lie about it.

    Claude Code keeps touching the abandoned file afterwards, so the caller sets
    the two files' mtimes to whatever the filesystem would have shown. Only the
    entry timestamps say which file the conversation is actually in. The fork
    also drops one of the parent's entries, as a real `/btw` was seen to do.
    """
    shared = _answer("a1", "the first summary", at="2026-08-03T22:00:00.000Z")
    dropped = _answer("a2", "a slash command", at="2026-08-03T22:05:00.000Z")
    old = _conversation(paned, "old.jsonl", shared + dropped, age=old_mtime_age)
    new = _conversation(
        paned,
        "new.jsonl",
        shared + _answer("a3", "the newest summary", at="2026-08-03T22:30:00.000Z"),
        age=new_mtime_age,
    )
    _fire("%29", old, session_id="old-session")
    return old, new


def test_a_fork_is_followed_even_when_the_abandoned_file_was_touched_later(paned):
    # Claude Code advanced an abandoned transcript's mtime four minutes past its
    # last entry, to within 34 ms of a write to the live file. Ranking the two by
    # mtime put the pane back on the dead one, and prefix+S spoke a summary of
    # work several turns old.
    _, new = _btw_fork(paned, old_mtime_age=0, new_mtime_age=1)
    assert panes.registered("%29", panes.server_key(SERVER)) == new


def test_a_fork_is_followed_when_both_files_share_an_mtime(paned):
    # The same collision, landing exactly on a tie rather than an inversion.
    _, new = _btw_fork(paned, old_mtime_age=60, new_mtime_age=60)
    assert panes.registered("%29", panes.server_key(SERVER)) == new


def test_the_newest_summary_is_spoken_after_a_fork_that_touched_the_old_file(paned, monkeypatch):
    # End to end, the way the user meets it: the hotkey must read the live file.
    monkeypatch.setenv("TMUX", SERVER)
    _btw_fork(paned, old_mtime_age=0, new_mtime_age=1)
    assert transcript.speech_text(summarized=True, pane_id="%29") == "the newest summary"


def test_a_fork_that_dropped_entries_is_still_followed(paned):
    # A fork is not a superset of what it continues: the observed `/btw` dropped
    # three of the parent's entries. Anchoring on the first uuid tolerates that;
    # requiring the history to be a prefix would not.
    old, new = _btw_fork(paned, old_mtime_age=600, new_mtime_age=0)
    assert "a slash command" in open(old).read()
    assert "a slash command" not in open(new).read()
    assert panes.registered("%29", panes.server_key(SERVER)) == new


def test_an_untimestamped_conversation_still_orders_by_mtime(paned):
    # Nothing in a metadata-only stub says when it was written, so mtime remains
    # the only evidence available and stays in use.
    old = _conversation(paned, "old.jsonl", _answer("a1", "the first summary"), age=600)
    history = _answer("a1", "the first summary")
    new = _conversation(paned, "new.jsonl", history + _answer("a2", "newer"))
    _fire("%29", old, session_id="old-session")
    assert panes.registered("%29", panes.server_key(SERVER)) == new


def test_answering_in_the_older_session_again_reclaims_the_pane(paned):
    # One-directional, like the fork chain: going back to the original session
    # makes its file the newer one, so the abandoned continuation is dropped.
    history = _answer("a1", "the first summary")
    new = _conversation(paned, "new.jsonl", history + _answer("a2", "abandoned"), age=600)
    old = _conversation(paned, "old.jsonl", history)
    _fire("%29", old, session_id="old-session")
    assert new != old
    assert panes.registered("%29", panes.server_key(SERVER)) == old


def test_a_transcript_with_no_entry_uuids_is_left_alone(paned):
    # Nothing to match a continuation on, so the recorded entry stands.
    old = _conversation(paned, "old.jsonl", [{"type": "summary"}], age=600)
    _conversation(paned, "new.jsonl", _answer("a1", "unrelated"))
    _fire("%29", old, session_id="old-session")
    assert panes.registered("%29", panes.server_key(SERVER)) == old


def test_server_key_parses_both_tmux_formats():
    assert panes.server_key("/tmp/tmux-501/default,12676,0") == "default-12676"
    assert panes.server_key("/tmp/tmux-501/default,12676") == "default-12676"
    assert panes.server_key("") is None
    assert panes.server_key("garbage") is None
