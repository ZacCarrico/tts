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

## Global hotkey

Bind a system-wide key to speak the clipboard from any app, using
[`skhd`](https://github.com/koekeishiya/skhd) (a small, reputable hotkey daemon).

1. Install and start the daemon:

   ```bash
   brew install koekeishiya/formulae/skhd
   skhd --start-service
   ```

2. Grant `skhd` **Accessibility** access (required for any global hotkey), then restart it:

   - System Settings → Privacy & Security → Accessibility → add `/opt/homebrew/bin/skhd` and enable it.
   - `skhd --restart-service`

3. Add a binding to `~/.config/skhd/skhdrc` (full path, since the daemon has a minimal `PATH`):

   ```
   # ctrl + shift + cmd - s  →  speak the clipboard
   ctrl + shift + cmd - s : $HOME/.local/bin/tts
   ```

   Then reload: `skhd --restart-service`.

Copy text anywhere and press the hotkey. The first press after a while has a short pause while the
Kokoro model loads. To change the key or command, edit `skhdrc` and rerun `skhd --restart-service`.

## Roadmap

See `TODO.md` — a `--summarize` mode that summarizes clipboard text (and fetched URLs) before
speaking is planned.
