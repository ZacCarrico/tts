# tts

Speak the macOS clipboard aloud with local Kokoro TTS. Fully offline.

## Install

```bash
uv tool install .
```

## Usage

```bash
tts                      # speak whatever is on the clipboard
tts --summarize          # summarize the clipboard (or a copied URL's page), then speak
tts --voice af_heart     # override the voice
tts --speed 1.15         # override the speed
```

Kokoro model files are read from `~/.claude/tts/models/` by default; override with the
`KOKORO_MODEL` and `KOKORO_VOICES` environment variables.

## Summarize mode

`tts --summarize` summarizes before speaking instead of reading verbatim:

- If the clipboard holds a single URL, it reads that page and summarizes what it is about. Public
  pages are read with `claude`'s WebFetch tool; sources that need an MCP server (a Notion or Linear
  URL, for example) are read through whatever MCP server `claude` already has configured.
- Otherwise it summarizes the clipboard text into a sentence or two.

Summarization shells out to the [`claude`](https://docs.claude.com/en/docs/claude-code/overview) CLI
in headless mode (`claude -p --model haiku --effort low`), so there is no extra HTML-fetching
dependency. It runs with `--permission-mode bypassPermissions` because a hotkey-driven headless call
has no terminal to answer a tool-permission prompt; the call only ever reads and summarizes. Requires
`claude` on your `PATH` and signed in — there is no fallback to reading the clipboard verbatim if the
summary fails, it just reports the error (and speaks a short failure line, since the tool is usually
driven by a hotkey with no terminal in view).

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
   # ctrl + shift + cmd - d  →  summarize the clipboard (or a copied URL), then speak
   ctrl + shift + cmd - d : $HOME/.local/bin/tts --summarize
   ```

   Then reload: `skhd --restart-service`.

Copy text anywhere and press the hotkey. The first press after a while has a short pause while the
Kokoro model loads. To change the key or command, edit `skhdrc` and rerun `skhd --restart-service`.

## Roadmap

See `TODO.md`.
