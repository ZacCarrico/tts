"""Wiring tts into Claude Code without trampling the user's own configuration."""

import json

import pytest

from tts import claude_setup

HOOK = "/tools/bin/tts-claude-hook"
THEIRS = {"matcher": "", "hooks": [{"type": "command", "command": "notify-me"}]}


# --- settings.json hook -------------------------------------------------------


def test_registering_is_idempotent():
    settings = {"hooks": {"Stop": [THEIRS]}}
    once = claude_setup.add_hook(settings, HOOK)
    twice = claude_setup.add_hook(once, HOOK)
    assert once == twice
    assert len(twice["hooks"]["Stop"]) == 2  # ours appended, theirs untouched


def test_registering_updates_a_moved_command():
    once = claude_setup.add_hook({}, "/old/tts-claude-hook")
    moved = claude_setup.add_hook(once, "/new/tts-claude-hook")
    commands = [h["command"] for g in moved["hooks"]["Stop"] for h in g["hooks"]]
    assert commands == ["/new/tts-claude-hook"]


def test_removing_leaves_other_hooks_alone():
    settings = claude_setup.add_hook({"hooks": {"Stop": [THEIRS]}}, HOOK)
    assert claude_setup.remove_hook(settings)["hooks"] == {"Stop": [THEIRS]}


def test_hook_install_round_trip(tmp_path):
    path = tmp_path / "settings.json"
    assert claude_setup.install_hook(path, HOOK) is True
    assert claude_setup.install_hook(path, HOOK) is False
    assert claude_setup.hook_installed(path) is True
    assert claude_setup.uninstall_hook(path) is True
    assert claude_setup.hook_installed(path) is False


def test_install_preserves_unrelated_settings(tmp_path):
    path = tmp_path / "settings.json"
    path.write_text(json.dumps({"model": "opus", "env": {"A": "1"}}))
    claude_setup.install_hook(path, HOOK)
    after = json.loads(path.read_text())
    assert after["model"] == "opus" and after["env"] == {"A": "1"}


def test_install_refuses_to_clobber_broken_settings(tmp_path):
    path = tmp_path / "settings.json"
    path.write_text("{not json")
    with pytest.raises(RuntimeError):
        claude_setup.install_hook(path, HOOK)
    assert path.read_text() == "{not json"


# --- the CLAUDE.md @ import ---------------------------------------------------


def test_import_is_added_once(tmp_path):
    line = claude_setup.import_line(tmp_path / "speak-summary.md")
    text = claude_setup.add_import("# My instructions\n\nBe brief.\n", line)
    assert claude_setup.add_import(text, line) == text
    assert text.count(claude_setup.IMPORT_MARKER) == 1
    assert "Be brief." in text


def test_import_is_replaced_when_the_path_moves(tmp_path):
    old = claude_setup.add_import("", claude_setup.import_line(tmp_path / "old.md"))
    new = claude_setup.add_import(old, claude_setup.import_line(tmp_path / "new.md"))
    assert new.count(claude_setup.IMPORT_MARKER) == 1
    assert "new.md" in new and "old.md" not in new


def test_removing_the_import_keeps_the_rest():
    line = claude_setup.import_line()
    text = claude_setup.add_import("# Mine\n\nBe brief.\n", line)
    assert claude_setup.remove_import(text) == "# Mine\n\nBe brief.\n"


def test_import_uses_a_home_relative_path(tmp_path, monkeypatch):
    monkeypatch.setattr(claude_setup.Path, "home", classmethod(lambda cls: tmp_path))
    assert claude_setup.import_line(tmp_path / "x" / "s.md").startswith("@~/x/s.md")


def test_import_round_trip_on_disk(tmp_path):
    path = tmp_path / "CLAUDE.md"
    path.write_text("# Mine\n")
    assert claude_setup.install_import(path, tmp_path / "s.md") is True
    assert claude_setup.install_import(path, tmp_path / "s.md") is False
    assert claude_setup.uninstall_import(path) is True
    assert path.read_text() == "# Mine\n"


def test_summary_doc_is_installed(tmp_path):
    dest = claude_setup.install_summary_doc(tmp_path / "speak-summary.md")
    assert "<!--speak-summary-->" in dest.read_text()


# --- tmux ---------------------------------------------------------------------


def test_tmux_block_is_idempotent_and_removable(tmp_path):
    conf = tmp_path / ".tmux.conf"
    conf.write_text("set -g mouse on\n")
    snippet = tmp_path / "tts-claude.tmux"
    claude_setup.install_tmux(snippet, conf)
    once = conf.read_text()
    claude_setup.install_tmux(snippet, conf)
    assert conf.read_text() == once
    assert once.count(claude_setup.TMUX_BEGIN) == 1
    assert "set -g mouse on" in once

    assert claude_setup.uninstall_tmux(conf) is True
    assert conf.read_text() == "set -g mouse on\n"


def test_tmux_snippet_passes_the_pane_id(tmp_path):
    snippet = claude_setup.install_tmux(tmp_path / "s.tmux", tmp_path / ".tmux.conf")
    body = snippet.read_text()
    assert "--pane #{pane_id}" in body
    assert "__TTS__" not in body
    assert "run-shell -b" in body
