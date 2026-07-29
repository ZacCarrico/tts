# Clipboard-to-Speech CLI (`tts`) — Design

Date: 2026-07-28
Repo: `github.com/ZacCarrico/tts` (`~/github/tts`)

## Goal

A small, fully-local command-line tool that reads the macOS clipboard and speaks it aloud using
Kokoro TTS. Runs from any terminal — no tmux, no daemon, no network. Structured so a future
`--summarize` mode (summarize clipboard text, or fetch-and-summarize a copied URL) drops in cleanly.

## Non-goals (this iteration)

- Summarization and URL fetching — deferred to a later iteration, tracked in `TODO.md`.
- Cross-platform playback — macOS `afplay` only for now.
- A resident/warm daemon, pause/resume, or tmux status indicators — the existing
  `~/.claude/tts` daemon already covers that use case. This tool is deliberately a one-shot CLI.

## User experience

```
tts                          # speak whatever is on the clipboard
tts --voice af_heart         # override voice
tts --speed 1.15             # override speed
```

- During development: `uv run tts`.
- Installed globally: `uv tool install .` puts `tts` on the PATH.
- Exit code 0 on success; non-zero with a stderr message on failure (empty clipboard, missing
  model files, synthesis error). On empty clipboard the tool also *speaks* a short fallback
  ("Nothing on the clipboard to read") so the failure is audible, consistent with the existing
  daemon's behavior.

## Architecture

A `src/`-layout package with small, single-purpose modules so each is independently testable and
the future summarize mode has obvious seams.

```
tts/
  pyproject.toml
  README.md
  TODO.md
  src/tts/
    __init__.py
    clipboard.py     # read_clipboard() -> str
    text.py          # strip_markdown(text) -> str  (self-contained)
    synth.py         # Synthesizer: load model, synthesize, play
    cli.py           # argument parsing + wiring; entry point main()
  tests/
    test_text.py
    test_clipboard.py
```

### `clipboard.py`

- `read_clipboard() -> str`: runs `pbpaste` via `subprocess.run`, returns its stdout. Raises
  `ClipboardError` (module-level exception) if `pbpaste` is missing or exits non-zero.
- Kept as its own module so it can be mocked in tests and swapped for another backend later.

### `text.py`

- `strip_markdown(text: str) -> str`: a self-contained port of the pipeline in
  `~/.claude/scripts/claude_speak.py` (`strip_markdown` + `normalize_speech`), minus the
  transcript-specific `strip_trailing_summary` step (there is no speak-summary block on the
  clipboard). Ordering preserved:
  1. fenced code blocks -> " code block omitted. "
  2. HTML comments removed
  3. inline code backticks stripped
  4. images removed, links -> label text
  5. headings / bullets / table rows stripped
  6. emphasis markers stripped
  7. `normalize_speech`: URLs -> " link ", paths -> basename
  8. collapse 3+ blank lines
- Copying (rather than importing) keeps the repo free of a hard dependency on files under
  `~/.claude`, per the design decision to make this repo standalone.

### `synth.py`

- `Synthesizer(model_path, voices_path, voice, speed)`:
  - Resolves model/voices paths, defaulting to `~/.claude/tts/models/kokoro-v1.0.onnx` and
    `voices-v1.0.bin`, overridable via `KOKORO_MODEL` / `KOKORO_VOICES` env vars. Raises a clear
    error naming the missing file if either path is absent.
  - `speak(text: str)`: imports `kokoro_onnx` lazily (so `--help` and arg errors stay fast),
    calls `Kokoro.create(text, voice=..., speed=..., lang="en-us")`, writes a temp WAV with
    `soundfile`, plays it with `afplay`, and deletes the temp file in a `finally`.
  - Defaults: `voice="af_heart"`, `speed=1.15`, matching the existing setup.

### `cli.py`

- `main(argv=None) -> int`:
  - `argparse` with `--voice` (default from `KOKORO_VOICE` env or `af_heart`), `--speed` (default
    from `KOKORO_SPEED` env or `1.15`), and a reserved-but-hidden path for the future
    `--summarize` flag (not implemented this iteration; see TODO).
  - Flow: `read_clipboard()` -> `strip_markdown()` -> if empty, speak the fallback line and return
    non-zero; else `Synthesizer(...).speak(text)`.
  - Catches `ClipboardError` and missing-model errors, prints to stderr, returns non-zero.
- `[project.scripts]` maps `tts = "tts.cli:main"`.

## Dependencies (`pyproject.toml`)

- Runtime: `kokoro-onnx`, `soundfile`.
- Dev: `pytest`.
- Managed with `uv` (`uv sync`, `uv run`, `uv tool install .`).
- Python: `>=3.10` (matches the 3.12 interpreter already used by the existing venv).

## Error handling

| Condition | Behavior |
|-----------|----------|
| Empty / whitespace-only clipboard | Speak "Nothing on the clipboard to read"; return 1 |
| `pbpaste` missing or fails | stderr message; return 1 (no audio) |
| Model or voices file missing | stderr message naming the path; return 1 |
| Synthesis/`afplay` failure | stderr message; return 1; temp WAV cleaned up |

## Testing

- `test_text.py`: unit tests for `strip_markdown` — code fences, links, headings, bullets, URL and
  path normalization, and that plain text passes through unchanged.
- `test_clipboard.py`: `read_clipboard` with `pbpaste` mocked (success, non-zero exit, missing
  binary).
- `synth.py` playback is not unit-tested (exercises real audio + model); it is verified manually by
  running `tts` against known clipboard contents.

## Future work (see `TODO.md`)

`--summarize` mode:
- If the clipboard content is a single URL: fetch it, extract readable text (HTML extractor TBD,
  e.g. `trafilatura`/`readability-lxml` + `httpx`), summarize, speak the summary.
- Otherwise: summarize the clipboard text into one or two sentences, speak that.
- Summarization backend: Claude API via the `anthropic` SDK. Open decisions: credential source
  (no `ANTHROPIC_API_KEY` currently in env; the `claude` CLI is installed and could be shelled out
  to as an alternative), model choice, and summary length/prompt. These are resolved when the
  feature is built, not now.
- The `synth.py` / `cli.py` seams already accommodate this: summarize produces a string that flows
  into the same `Synthesizer.speak` path.
