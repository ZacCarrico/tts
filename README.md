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
