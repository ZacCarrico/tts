# Clipboard-to-Speech CLI (`tts`) Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** A fully-local macOS CLI (`tts`) that reads the clipboard, strips markdown, and speaks it aloud with Kokoro TTS.

**Architecture:** A `uv`-managed `src/`-layout package with four small modules — `clipboard` (read via `pbpaste`), `text` (markdown stripping), `synth` (Kokoro + `afplay`), and `cli` (wire-up + entry point). One-shot, offline, no daemon or tmux. Structured so a future `--summarize` flag drops into the same speak path.

**Tech Stack:** Python ≥3.10, `uv`, `kokoro-onnx`, `soundfile`, `afplay` (macOS), `pytest`.

**Reference spec:** `docs/superpowers/specs/2026-07-28-clipboard-tts-design.md`

---

## File Structure

```
tts/
  pyproject.toml          # project metadata, deps, [project.scripts] tts entry point
  src/tts/
    __init__.py           # empty package marker
    clipboard.py          # read_clipboard() + ClipboardError
    text.py               # strip_markdown()
    synth.py              # Synthesizer (model load, synthesize, afplay playback) + SynthError
    cli.py                # main(): parse args, wire clipboard -> text -> synth
  tests/
    test_text.py          # strip_markdown unit tests
    test_clipboard.py     # read_clipboard unit tests (pbpaste mocked)
```

Each module has one responsibility and is testable in isolation. `synth.py` playback is verified manually (real audio + 310MB model), not unit-tested.

---

## Task 1: Project scaffolding

**Files:**
- Create: `pyproject.toml`
- Create: `src/tts/__init__.py`
- Create: `.gitignore`

- [ ] **Step 1: Create `.gitignore`**

```
__pycache__/
*.pyc
.venv/
dist/
*.egg-info/
```

- [ ] **Step 2: Create `pyproject.toml`**

```toml
[project]
name = "tts"
version = "0.1.0"
description = "Speak the clipboard aloud with local Kokoro TTS"
requires-python = ">=3.10"
dependencies = [
    "kokoro-onnx",
    "soundfile",
]

[project.scripts]
tts = "tts.cli:main"

[dependency-groups]
dev = [
    "pytest",
]

[build-system]
requires = ["hatchling"]
build-backend = "hatchling.build"

[tool.hatch.build.targets.wheel]
packages = ["src/tts"]
```

- [ ] **Step 3: Create the empty package marker**

Create `src/tts/__init__.py` with a single line:

```python
"""Speak the clipboard aloud with local Kokoro TTS."""
```

- [ ] **Step 4: Sync the environment**

Run: `uv sync`
Expected: creates `.venv`, resolves and installs `kokoro-onnx`, `soundfile`, `pytest`. Ends with a summary of installed packages and no error.

- [ ] **Step 5: Commit**

```bash
git add pyproject.toml src/tts/__init__.py .gitignore uv.lock
git commit -m "Scaffold tts package with uv"
```

---

## Task 2: Clipboard reader

**Files:**
- Create: `src/tts/clipboard.py`
- Test: `tests/test_clipboard.py`

- [ ] **Step 1: Write the failing tests**

Create `tests/test_clipboard.py`:

```python
import subprocess
from unittest import mock

import pytest

from tts.clipboard import ClipboardError, read_clipboard


def test_read_clipboard_returns_stdout():
    completed = subprocess.CompletedProcess(args=["pbpaste"], returncode=0, stdout="hello world")
    with mock.patch("tts.clipboard.subprocess.run", return_value=completed) as run:
        assert read_clipboard() == "hello world"
    run.assert_called_once()
    assert run.call_args.args[0] == ["pbpaste"]


def test_read_clipboard_raises_on_nonzero_exit():
    err = subprocess.CalledProcessError(returncode=1, cmd=["pbpaste"])
    with mock.patch("tts.clipboard.subprocess.run", side_effect=err):
        with pytest.raises(ClipboardError):
            read_clipboard()


def test_read_clipboard_raises_when_pbpaste_missing():
    with mock.patch("tts.clipboard.subprocess.run", side_effect=FileNotFoundError()):
        with pytest.raises(ClipboardError):
            read_clipboard()
```

- [ ] **Step 2: Run tests to verify they fail**

Run: `uv run pytest tests/test_clipboard.py -v`
Expected: FAIL — `ModuleNotFoundError: No module named 'tts.clipboard'`.

- [ ] **Step 3: Implement `clipboard.py`**

Create `src/tts/clipboard.py`:

```python
"""Read the macOS clipboard via pbpaste."""

import subprocess


class ClipboardError(RuntimeError):
    """Raised when the clipboard cannot be read."""


def read_clipboard() -> str:
    """Return the current clipboard text, or raise ClipboardError."""
    try:
        completed = subprocess.run(
            ["pbpaste"], capture_output=True, text=True, check=True
        )
    except FileNotFoundError as exc:
        raise ClipboardError("pbpaste not found (macOS only)") from exc
    except subprocess.CalledProcessError as exc:
        raise ClipboardError(f"pbpaste failed with exit code {exc.returncode}") from exc
    return completed.stdout
```

- [ ] **Step 4: Run tests to verify they pass**

Run: `uv run pytest tests/test_clipboard.py -v`
Expected: PASS — 3 passed.

- [ ] **Step 5: Commit**

```bash
git add src/tts/clipboard.py tests/test_clipboard.py
git commit -m "Add clipboard reader"
```

---

## Task 3: Markdown stripping

**Files:**
- Create: `src/tts/text.py`
- Test: `tests/test_text.py`

- [ ] **Step 1: Write the failing tests**

Create `tests/test_text.py`:

```python
from tts.text import strip_markdown


def test_plain_text_passes_through():
    assert strip_markdown("Just a sentence.") == "Just a sentence."


def test_code_fence_omitted():
    text = "before\n```python\nprint('x')\n```\nafter"
    assert "code block omitted" in strip_markdown(text)
    assert "print" not in strip_markdown(text)


def test_inline_code_backticks_removed():
    assert strip_markdown("run `pbpaste` now") == "run pbpaste now"


def test_link_becomes_label():
    assert strip_markdown("see [the docs](https://example.com)") == "see the docs"


def test_heading_and_bullets_stripped():
    text = "# Title\n- item one\n- item two"
    out = strip_markdown(text)
    assert "#" not in out
    assert "item one" in out
    assert out.count("-") == 0


def test_emphasis_stripped():
    assert strip_markdown("this is **bold** and *italic*") == "this is bold and italic"


def test_bare_url_becomes_link_word():
    out = strip_markdown("visit https://example.com/page today")
    assert "https" not in out
    assert "link" in out


def test_absolute_path_becomes_basename():
    assert strip_markdown("open /Users/zac/notes/report.txt please") == "open report.txt please"
```

- [ ] **Step 2: Run tests to verify they fail**

Run: `uv run pytest tests/test_text.py -v`
Expected: FAIL — `ModuleNotFoundError: No module named 'tts.text'`.

- [ ] **Step 3: Implement `text.py`**

Create `src/tts/text.py` (self-contained port of the pipeline in `~/.claude/scripts/claude_speak.py`, without the transcript-only summary handling):

```python
"""Strip markdown and normalize text so it reads cleanly aloud."""

import re

_OPEN = r"\b(?:https?|ftp|file)://\S+"


def _basename(match: re.Match) -> str:
    return match.group(0).rstrip("/").rsplit("/", 1)[-1]


def normalize_speech(text: str) -> str:
    """Make paths and URLs listenable: URLs -> 'link', paths -> filename only."""
    text = re.sub(_OPEN, " link ", text)
    text = re.sub(r"(?:~|\.\.?)/[\w.\-/]+", _basename, text)
    text = re.sub(r"/[\w.\-]+(?:/[\w.\-]+)+/?", _basename, text)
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
    text = re.sub(r"[*_~]{1,3}([^*_~]+)[*_~]{1,3}", r"\1", text)
    text = normalize_speech(text)
    text = re.sub(r"\n{3,}", "\n\n", text)
    return text.strip()
```

- [ ] **Step 4: Run tests to verify they pass**

Run: `uv run pytest tests/test_text.py -v`
Expected: PASS — 8 passed.

- [ ] **Step 5: Commit**

```bash
git add src/tts/text.py tests/test_text.py
git commit -m "Add markdown stripping for speech"
```

---

## Task 4: Synthesizer

**Files:**
- Create: `src/tts/synth.py`

No unit test — this loads a 310MB model and plays real audio. Verified manually in Task 6.

- [ ] **Step 1: Implement `synth.py`**

Create `src/tts/synth.py`:

```python
"""Synthesize speech with Kokoro and play it via afplay."""

import os
import subprocess
import tempfile
from pathlib import Path

_MODELS = Path.home() / ".claude" / "tts" / "models"
DEFAULT_MODEL = os.environ.get("KOKORO_MODEL", str(_MODELS / "kokoro-v1.0.onnx"))
DEFAULT_VOICES = os.environ.get("KOKORO_VOICES", str(_MODELS / "voices-v1.0.bin"))
DEFAULT_VOICE = os.environ.get("KOKORO_VOICE", "af_heart")
DEFAULT_SPEED = float(os.environ.get("KOKORO_SPEED", "1.15"))


class SynthError(RuntimeError):
    """Raised when synthesis or playback fails."""


class Synthesizer:
    def __init__(
        self,
        model_path: str = DEFAULT_MODEL,
        voices_path: str = DEFAULT_VOICES,
        voice: str = DEFAULT_VOICE,
        speed: float = DEFAULT_SPEED,
    ):
        for label, path in (("model", model_path), ("voices", voices_path)):
            if not Path(path).exists():
                raise SynthError(f"Kokoro {label} file not found: {path}")
        self.model_path = model_path
        self.voices_path = voices_path
        self.voice = voice
        self.speed = speed

    def speak(self, text: str) -> None:
        """Synthesize text and play it. Blocks until playback finishes."""
        from kokoro_onnx import Kokoro  # lazy: keep --help / arg errors fast
        import soundfile as sf

        kokoro = Kokoro(self.model_path, self.voices_path)
        samples, sample_rate = kokoro.create(
            text, voice=self.voice, speed=self.speed, lang="en-us"
        )

        fd, wav_path = tempfile.mkstemp(suffix=".wav", dir="/tmp")
        os.close(fd)
        try:
            sf.write(wav_path, samples, sample_rate)
            subprocess.run(["afplay", wav_path], check=True)
        except (subprocess.CalledProcessError, FileNotFoundError) as exc:
            raise SynthError(f"playback failed: {exc}") from exc
        finally:
            try:
                os.unlink(wav_path)
            except OSError:
                pass
```

- [ ] **Step 2: Sanity-check the import**

Run: `uv run python -c "from tts.synth import Synthesizer, SynthError; print('ok')"`
Expected: prints `ok` (no model load happens at import time).

- [ ] **Step 3: Commit**

```bash
git add src/tts/synth.py
git commit -m "Add Kokoro synthesizer with afplay playback"
```

---

## Task 5: CLI wiring

**Files:**
- Create: `src/tts/cli.py`

- [ ] **Step 1: Implement `cli.py`**

Create `src/tts/cli.py`:

```python
"""tts command: speak the clipboard aloud."""

import argparse
import sys

from tts.clipboard import ClipboardError, read_clipboard
from tts.synth import DEFAULT_SPEED, DEFAULT_VOICE, Synthesizer, SynthError
from tts.text import strip_markdown

EMPTY_FALLBACK = "Nothing on the clipboard to read"


def _parse_args(argv):
    parser = argparse.ArgumentParser(
        prog="tts", description="Speak the clipboard aloud with local Kokoro TTS."
    )
    parser.add_argument("--voice", default=DEFAULT_VOICE, help="Kokoro voice name")
    parser.add_argument(
        "--speed", type=float, default=DEFAULT_SPEED, help="speech speed multiplier"
    )
    return parser.parse_args(argv)


def main(argv=None) -> int:
    args = _parse_args(argv if argv is not None else sys.argv[1:])

    try:
        raw = read_clipboard()
    except ClipboardError as exc:
        print(f"tts: {exc}", file=sys.stderr)
        return 1

    text = strip_markdown(raw)

    try:
        synth = Synthesizer(voice=args.voice, speed=args.speed)
    except SynthError as exc:
        print(f"tts: {exc}", file=sys.stderr)
        return 1

    if not text:
        try:
            synth.speak(EMPTY_FALLBACK)
        except SynthError:
            pass
        print(f"tts: {EMPTY_FALLBACK.lower()}", file=sys.stderr)
        return 1

    try:
        synth.speak(text)
    except SynthError as exc:
        print(f"tts: {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
```

- [ ] **Step 2: Verify `--help` works without loading the model**

Run: `uv run tts --help`
Expected: prints usage with `--voice` and `--speed`, exits 0, no model load.

- [ ] **Step 3: Commit**

```bash
git add src/tts/cli.py
git commit -m "Add tts CLI entry point"
```

---

## Task 6: End-to-end manual verification

**Files:** none (verification only).

- [ ] **Step 1: Run the full test suite**

Run: `uv run pytest -v`
Expected: PASS — 11 passed (3 clipboard + 8 text).

- [ ] **Step 2: Speak known clipboard text**

Run:
```bash
printf 'Hello from the clipboard. This is a test of local text to speech.' | pbcopy
uv run tts
```
Expected: exit 0, and you hear the sentence spoken in the default voice.

- [ ] **Step 3: Verify markdown is stripped aloud**

Run:
```bash
printf '# Heading\n\nSee [the docs](https://example.com) and run `pbpaste`.' | pbcopy
uv run tts
```
Expected: you hear "Heading. See the docs and run pbpaste." — no "hash", no URL, no backticks.

- [ ] **Step 4: Verify empty-clipboard fallback**

Run:
```bash
printf '' | pbcopy
uv run tts; echo "exit=$?"
```
Expected: you hear "Nothing on the clipboard to read"; prints `exit=1`.

- [ ] **Step 5: Update README with usage**

Replace `README.md` contents with:

```markdown
# tts

Speak the macOS clipboard aloud with local Kokoro TTS. Fully offline.

## Install

```bash
uv tool install .
```

## Usage

```bash
tts                      # speak whatever is on the clipboard
tts --voice af_heart     # override the voice
tts --speed 1.15         # override the speed
```

Kokoro model files are read from `~/.claude/tts/models/` by default; override with the
`KOKORO_MODEL` and `KOKORO_VOICES` environment variables.

## Roadmap

See `TODO.md` — a `--summarize` mode that summarizes clipboard text (and fetched URLs) before
speaking is planned.
```

- [ ] **Step 6: Commit**

```bash
git add README.md
git commit -m "Document usage in README"
```

---

## Self-Review Notes

- **Spec coverage:** clipboard reader (Task 2), full markdown strip (Task 3), Kokoro+afplay synth with env-overridable model paths (Task 4), single `tts` entry point with `--voice`/`--speed` and empty-clipboard spoken fallback (Task 5), tests + manual E2E (Tasks 2/3/6). `--summarize` is intentionally deferred to `TODO.md`.
- **Type consistency:** `read_clipboard`/`ClipboardError`, `strip_markdown`, `Synthesizer.speak`/`SynthError`, and `main` names are identical across every task that references them.
- **No placeholders:** every code and command step is complete.
