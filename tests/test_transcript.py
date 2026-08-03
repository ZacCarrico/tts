"""Picking the right transcript, and pulling the right text out of it."""

import json

from tts import panes, transcript
from tts.transcript import (
    NO_MESSAGE,
    NO_SUMMARY,
    last_response_text,
    select_transcript,
    speech_text,
)


def _candidate(path, cwd, mtime):
    return {"path": path, "cwd": cwd, "mtime": mtime}


PANE_A = "/proj/a/sess-a.jsonl"
PANE_B = "/proj/b/sess-b.jsonl"


def test_registered_wins_over_everything():
    # What the hook reported beats every heuristic, including a same-cwd
    # sibling that answered more recently.
    candidates = [_candidate(PANE_A, "/proj/a", 100.0), _candidate(PANE_B, "/proj/a", 999.0)]
    chosen = select_transcript(
        candidates, cwd="/proj/a", open_paths=[PANE_B], registered=PANE_A
    )
    assert chosen == PANE_A


def test_registered_used_even_if_not_among_candidates():
    assert select_transcript([], registered=PANE_A) == PANE_A


def test_cwd_beats_a_newer_transcript_from_another_pane():
    candidates = [_candidate(PANE_A, "/proj/a", 100.0), _candidate(PANE_B, "/proj/b", 999.0)]
    assert select_transcript(candidates, cwd="/proj/a") == PANE_A


def test_open_file_beats_a_newer_same_cwd_sibling():
    candidates = [_candidate(PANE_A, "/proj/a", 100.0), _candidate(PANE_B, "/proj/a", 999.0)]
    assert select_transcript(candidates, cwd="/proj/a", open_paths=[PANE_A]) == PANE_A


def test_falls_back_to_newest_without_pane_information():
    candidates = [_candidate(PANE_A, "/proj/a", 100.0), _candidate(PANE_B, "/proj/b", 999.0)]
    assert select_transcript(candidates) == PANE_B
    assert select_transcript(candidates, cwd="/proj/nowhere") == PANE_B


def test_no_candidates_selects_nothing():
    assert select_transcript([], cwd="/proj/a") is None


# --- reading the transcript ---------------------------------------------------


def _write(path, entries):
    path.write_text("\n".join(json.dumps(e) for e in entries) + "\n")
    return str(path)


def _user(text):
    return {"type": "user", "message": {"content": text}}


def _assistant(text):
    return {
        "type": "assistant",
        "message": {"content": [{"type": "text", "text": text}]},
    }


def _tool_result():
    return {
        "type": "user",
        "message": {"content": [{"type": "tool_result", "content": "ok"}]},
    }


def _task_notification(summary=None, task_id="abc123"):
    """A background-agent completion notice as Claude Code actually records it:
    a user entry, with the agent's summary markers HTML-escaped.
    """
    body = f"<task-notification>\n<task-id>{task_id}</task-id>\n<status>completed</status>"
    if summary is not None:
        body += (
            "\n<result>Did the thing.\n\n"
            "&lt;!--speak-summary--&gt;\n"
            f"{summary}\n"
            "&lt;!--/speak-summary--&gt;</result>"
        )
    return {"type": "user", "message": {"content": body + "\n</task-notification>"}}


def test_response_split_by_a_tool_call_is_read_whole(tmp_path):
    path = _write(
        tmp_path / "t.jsonl",
        [_user("go"), _assistant("First half."), _tool_result(), _assistant("Second half.")],
    )
    assert last_response_text(path) == "First half.\n\nSecond half."


def test_only_the_latest_turn_is_read(tmp_path):
    path = _write(
        tmp_path / "t.jsonl",
        [_user("one"), _assistant("Old answer."), _user("two"), _assistant("New answer.")],
    )
    assert last_response_text(path) == "New answer."


def test_summary_mode_reads_the_trailing_block(tmp_path):
    body = "Long detailed answer.\n\n<!--speak-summary-->\nShort spoken recap.\n<!--/speak-summary-->"
    path = _write(tmp_path / "t.jsonl", [_user("go"), _assistant(body)])
    assert speech_text(summarized=True, path=path) == "Short spoken recap."


def test_verbatim_mode_drops_the_summary_block(tmp_path):
    body = "The actual answer.\n\n<!--speak-summary-->\nShort spoken recap.\n<!--/speak-summary-->"
    path = _write(tmp_path / "t.jsonl", [_user("go"), _assistant(body)])
    assert speech_text(summarized=False, path=path) == "The actual answer."


def test_summary_mode_says_so_before_falling_back_to_the_message(tmp_path):
    # A /btw answer has no summary block. Reading an older one would describe
    # older work, so the message is read -- but announced, because prose
    # delivered as if it were the summary is indistinguishable from a summary,
    # and that is what hid a message picked out of the wrong session.
    path = _write(tmp_path / "t.jsonl", [_user("go"), _assistant("Just an answer.")])
    assert speech_text(summarized=True, path=path) == f"{NO_SUMMARY} Just an answer."


def test_agent_completion_summary_beats_the_response_above_it(tmp_path):
    """The regression: prefix+S spoke the previous, stale response because the
    completion notice is a user entry and its markers arrive escaped.
    """
    stale = "Answer.\n\n<!--speak-summary-->\nTicket is updated.\n<!--/speak-summary-->"
    path = _write(
        tmp_path / "t.jsonl",
        [_user("go"), _assistant(stale), _task_notification("I was about to relaunch it.")],
    )
    assert speech_text(summarized=True, path=path) == "I was about to relaunch it."


def test_agent_completion_summary_is_spoken_verbatim_too(tmp_path):
    """The rest of the notice is XML, so there is no verbatim form to prefer."""
    path = _write(
        tmp_path / "t.jsonl",
        [_user("go"), _assistant("Answer."), _task_notification("Ladder is running.")],
    )
    assert speech_text(summarized=False, path=path) == "Ladder is running."


def test_a_newer_response_wins_over_an_earlier_completion_notice(tmp_path):
    """Once Claude has reacted to the notice, its own summary is the latest word."""
    reply = "Checked it.\n\n<!--speak-summary-->\nBoth rungs are pending.\n<!--/speak-summary-->"
    path = _write(
        tmp_path / "t.jsonl",
        [_user("go"), _task_notification("Older agent summary."), _assistant(reply)],
    )
    assert speech_text(summarized=True, path=path) == "Both rungs are pending."


def test_a_summaryless_notice_does_not_hijack_the_reading(tmp_path):
    """A killed agent often reports no result at all; there is nothing to speak,
    so fall through to the normal path rather than going silent.
    """
    body = "Answer.\n\n<!--speak-summary-->\nThe recap.\n<!--/speak-summary-->"
    path = _write(
        tmp_path / "t.jsonl",
        [_user("go"), _assistant(body), _task_notification(None)],
    )
    assert speech_text(summarized=True, path=path) == "The recap."


def test_empty_transcript_says_so(tmp_path):
    path = _write(tmp_path / "t.jsonl", [_user("go")])
    assert speech_text(path=path) == NO_MESSAGE


# --- end to end, after a /fork ------------------------------------------------

PREAMBLE = "Fair challenge. Let me check whether there was an actual decision."
FINISHED = (
    "It only exists in this conversation.\n\n"
    "<!--speak-summary-->\nThe agenda is only in our conversation.\n<!--/speak-summary-->"
)


def test_prefix_s_after_a_fork_reads_the_forks_summary(tmp_path, monkeypatch):
    """Pressing the summary key in a pane whose session has been forked.

    Shaped after the real transcripts this went wrong on: the user interrupted a
    turn and ran `/fork`, so the parent's last assistant entry is a preamble
    with no summary, and the answer that does have one lands in the fork. The
    fork is a background job with no TMUX_PANE, so only the parent ever
    registered itself, and both faults compounded -- the wrong file was picked,
    and its summary-less message was read out as though it were the summary.
    """
    project = tmp_path / "projects" / "-proj-a"
    project.mkdir(parents=True)
    monkeypatch.setattr(panes, "PANES_DIR", tmp_path / "panes")
    monkeypatch.setattr(panes, "JOBS_DIR", tmp_path / "jobs")
    monkeypatch.setenv("TMUX", "/private/tmp/tmux-501/default,12676,0")

    history = [_user("where's the agenda?"), _assistant(PREAMBLE)]
    parent = _write(project / "parent.jsonl", history)
    # A fork copies the parent's history forward and answers on top of it.
    _write(project / "fork.jsonl", history + [_assistant(FINISHED)])

    panes.record("%29", parent, session_id="parent", server=panes.tmux_server())
    job = tmp_path / "jobs" / "fork"
    job.mkdir(parents=True)
    (job / "state.json").write_text(
        json.dumps(
            {
                "sessionId": "fork",
                "forkParentSessionId": "parent",
                "backend": "daemon",
                "createdAt": "2099-01-01T00:00:00.000Z",
            }
        )
    )

    assert transcript.transcript_for_pane("%29") == str(project / "fork.jsonl")
    spoken = speech_text(summarized=True, pane_id="%29")
    assert spoken == "The agenda is only in our conversation."
