"""Picking the right transcript, and pulling the right text out of it."""

import json

from tts.transcript import (
    NO_MESSAGE,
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


def test_summary_mode_falls_back_to_the_message(tmp_path):
    # A /btw answer has no summary block; reading an older one would be wrong.
    path = _write(tmp_path / "t.jsonl", [_user("go"), _assistant("Just an answer.")])
    assert speech_text(summarized=True, path=path) == "Just an answer."


def test_empty_transcript_says_so(tmp_path):
    path = _write(tmp_path / "t.jsonl", [_user("go")])
    assert speech_text(path=path) == NO_MESSAGE
