"""Wire tts into Claude Code: the pane hook, the summary instruction, tmux keys.

Three separate pieces of other people's configuration get touched, so each one
is marked, idempotent, and individually reversible:

- `~/.claude/settings.json` gains a SessionStart/Stop hook that records which
  transcript each tmux pane is running (see panes.py). Recognised by MARKER in
  the command string, so reinstalling replaces rather than stacks.
- `~/.claude/CLAUDE.md` gains one `@` import line pulling in the spoken-summary
  instruction. A plugin cannot do this: the plugin reference is explicit that a
  plugin's CLAUDE.md is not loaded as context, and a skill loads on demand
  rather than every turn, which is the wrong shape for "end every response
  with a block".
- `~/.tmux.conf` gains a sourced block for the two speak keys.
"""

import json
import os
import shutil
import sys
from pathlib import Path

from tts.ipc import RUNTIME_DIR

HOOK_COMMAND_NAME = "tts-claude-hook"
MARKER = HOOK_COMMAND_NAME

# SessionStart registers the mapping as soon as a pane gets a session, including
# on resume; Stop keeps it current, since compaction can move a live session to
# a new transcript file.
EVENTS = ("SessionStart", "Stop")

CLAUDE_DIR = Path(os.environ.get("TTS_CLAUDE_DIR", Path.home() / ".claude"))
SETTINGS_PATH = CLAUDE_DIR / "settings.json"
CLAUDE_MD_PATH = CLAUDE_DIR / "CLAUDE.md"

SUMMARY_DOC = RUNTIME_DIR / "speak-summary.md"
TMUX_SNIPPET = RUNTIME_DIR / "tts-claude.tmux"
TMUX_CONF = Path(os.environ.get("TTS_TMUX_CONF", Path.home() / ".tmux.conf"))

IMPORT_MARKER = "<!-- tts speak-summary -->"
TMUX_BEGIN = "# >>> tts claude >>>"
TMUX_END = "# <<< tts claude <<<"

_DATA = Path(__file__).parent / "data"


# --- Claude Code settings hook ------------------------------------------------


def _is_ours(group) -> bool:
    if not isinstance(group, dict):
        return False
    hooks = group.get("hooks")
    if not isinstance(hooks, list) or not hooks:
        return False
    return all(
        isinstance(h, dict) and MARKER in (h.get("command") or "") for h in hooks
    )


def add_hook(settings: dict, command: str, events=EVENTS) -> dict:
    """Return `settings` with our hook registered for each event. Pure."""
    out = dict(settings)
    hooks = dict(out.get("hooks") or {})
    for event in events:
        existing = hooks.get(event)
        kept = (
            [g for g in existing if not _is_ours(g)] if isinstance(existing, list) else []
        )
        hooks[event] = kept + [
            {"matcher": "", "hooks": [{"type": "command", "command": command}]}
        ]
    out["hooks"] = hooks
    return out


def remove_hook(settings: dict) -> dict:
    """Return `settings` with every tts hook entry dropped. Pure."""
    out = dict(settings)
    existing = out.get("hooks")
    if not isinstance(existing, dict):
        return out
    hooks = {}
    for event, groups in existing.items():
        if isinstance(groups, list):
            groups = [g for g in groups if not _is_ours(g)]
            if not groups:
                continue
        hooks[event] = groups
    out["hooks"] = hooks
    return out


def _load_settings(path: Path) -> dict:
    if not path.exists():
        return {}
    try:
        settings = json.loads(path.read_text(encoding="utf-8"))
    except ValueError as exc:
        raise RuntimeError(f"{path} is not valid JSON ({exc}); leaving it alone") from exc
    if not isinstance(settings, dict):
        raise RuntimeError(f"{path} is not a JSON object; leaving it alone")
    return settings


def _save_settings(path: Path, settings: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tts.tmp")
    tmp.write_text(json.dumps(settings, indent=2) + "\n", encoding="utf-8")
    os.replace(tmp, path)


def hook_command() -> str:
    """Absolute path to the installed hook script.

    A separate console script rather than `tts --pane-hook`, because the hook
    runs on every response and the main CLI imports the synthesizer.
    """
    found = shutil.which(HOOK_COMMAND_NAME)
    if found:
        return found
    return str(Path(sys.argv[0]).resolve().parent / HOOK_COMMAND_NAME)


def install_hook(path: Path = SETTINGS_PATH, command: str | None = None) -> bool:
    settings = _load_settings(path)
    updated = add_hook(settings, command or hook_command())
    if updated == settings:
        return False
    _save_settings(path, updated)
    return True


def uninstall_hook(path: Path = SETTINGS_PATH) -> bool:
    if not path.exists():
        return False
    settings = _load_settings(path)
    updated = remove_hook(settings)
    if updated == settings:
        return False
    _save_settings(path, updated)
    return True


def hook_installed(path: Path = SETTINGS_PATH) -> bool:
    try:
        hooks = _load_settings(path).get("hooks")
    except RuntimeError:
        return False
    if not isinstance(hooks, dict):
        return False
    return any(
        any(_is_ours(g) for g in groups)
        for groups in hooks.values()
        if isinstance(groups, list)
    )


# --- the spoken-summary instruction, as a CLAUDE.md @ import ------------------


def install_summary_doc(dest: Path = SUMMARY_DOC) -> Path:
    dest.parent.mkdir(parents=True, exist_ok=True)
    dest.write_text(
        (_DATA / "speak-summary.md").read_text(encoding="utf-8"), encoding="utf-8"
    )
    return dest


def import_line(dest: Path = SUMMARY_DOC) -> str:
    """The `@` import to add to CLAUDE.md.

    Written with `~` so the file stays portable across machines; Claude Code
    expands it, and user-scope imports load without an approval prompt.
    """
    try:
        shown = "~/" + dest.resolve().relative_to(Path.home().resolve()).as_posix()
    except ValueError:
        shown = str(dest)
    return f"@{shown}  {IMPORT_MARKER}"


def add_import(text: str, line: str) -> str:
    """Return CLAUDE.md content with exactly one tts import line. Pure."""
    kept = [ln for ln in text.splitlines() if IMPORT_MARKER not in ln]
    while kept and not kept[-1].strip():
        kept.pop()
    kept.append("")
    kept.append(line)
    return "\n".join(kept).lstrip("\n") + "\n"


def remove_import(text: str) -> str:
    """Return CLAUDE.md content with the tts import line dropped. Pure."""
    kept = [ln for ln in text.splitlines() if IMPORT_MARKER not in ln]
    while kept and not kept[-1].strip():
        kept.pop()
    return "\n".join(kept) + "\n" if kept else ""


def install_import(path: Path = CLAUDE_MD_PATH, dest: Path = SUMMARY_DOC) -> bool:
    before = path.read_text(encoding="utf-8") if path.exists() else ""
    after = add_import(before, import_line(dest))
    if after == before:
        return False
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(after, encoding="utf-8")
    return True


def uninstall_import(path: Path = CLAUDE_MD_PATH) -> bool:
    if not path.exists():
        return False
    before = path.read_text(encoding="utf-8")
    after = remove_import(before)
    if after == before:
        return False
    path.write_text(after, encoding="utf-8")
    return True


# --- tmux bindings ------------------------------------------------------------


def install_tmux(snippet: Path = TMUX_SNIPPET, conf: Path = TMUX_CONF) -> Path:
    snippet.parent.mkdir(parents=True, exist_ok=True)
    template = (_DATA / "tts-claude.tmux").read_text(encoding="utf-8")
    snippet.write_text(template.replace("__TTS__", _tts_command()), encoding="utf-8")

    body = conf.read_text(encoding="utf-8") if conf.exists() else ""
    lines = _without_block(body)
    lines += [TMUX_BEGIN, f"source-file {snippet}", TMUX_END]
    conf.write_text("\n".join(lines).lstrip("\n") + "\n", encoding="utf-8")
    return snippet


def uninstall_tmux(conf: Path = TMUX_CONF) -> bool:
    if not conf.exists():
        return False
    before = conf.read_text(encoding="utf-8")
    lines = _without_block(before)
    after = ("\n".join(lines).lstrip("\n") + "\n") if lines else ""
    if after == before:
        return False
    conf.write_text(after, encoding="utf-8")
    return True


def _without_block(text: str) -> list[str]:
    out, skipping = [], False
    for line in text.splitlines():
        if line.strip() == TMUX_BEGIN:
            skipping = True
            continue
        if line.strip() == TMUX_END:
            skipping = False
            continue
        if not skipping:
            out.append(line)
    while out and not out[-1].strip():
        out.pop()
    return out


def _tts_command() -> str:
    return shutil.which("tts") or str(Path(sys.argv[0]).resolve())
