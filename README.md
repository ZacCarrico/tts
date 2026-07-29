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
tts --stop               # stop speech that is playing (Escape does this too)
tts --voice af_heart     # override the voice
tts --speed 1.15         # override the speed
tts --status             # is the daemon up, and is Escape-to-stop active?
```

Kokoro model files are read from `~/.claude/tts/models/` by default; override with the
`KOKORO_MODEL` and `KOKORO_VOICES` environment variables.

## Stopping speech

Press **Escape** while it is talking. Escape is only intercepted for as long as speech is actually
playing; the rest of the time the daemon is not watching the keyboard at all.

While speaking, Escape is *consumed* rather than passed through, so a single press does not both
silence the speech and cancel whatever your focused app was doing. It layers instead: first press
stops the audio, second press reaches the app as normal. That matters when the speech is playing over
a terminal running something that treats Escape as "interrupt". Set `TTS_ESCAPE_PASSTHROUGH=1` if you
would rather Escape be observed without being consumed.

`tts --stop` does the same thing from a script or a second hotkey, and needs no permissions.

## The daemon

Speech is synthesized by a resident daemon rather than by the `tts` process itself. Kokoro is a 310MB
model, and loading it plus building the runtime session took over a second on every single press —
the daemon pays that once, at login, and each press becomes a few bytes over a unix socket.

It also streams: text is split into chunks, and each chunk plays while the next one is still being
synthesized, so time-to-first-audio barely moves as the input grows.

| Speaking a 2,300-character clipboard | Time before you hear anything |
|---|---|
| Cold process, whole text synthesized up front (the old behavior) | 16.4s |
| Warm daemon, whole text synthesized up front | 15.5s |
| Warm daemon, streamed by chunk | **0.45s** |

Install the LaunchAgent so the daemon starts at login and stays resident:

```bash
tts --install-agent
```

This also prompts for the Accessibility permission that Escape-to-stop needs. Approve it, or add the
interpreter path it prints under System Settings → Privacy & Security → Accessibility, then rerun
`tts --install-agent`. Everything except Escape works without that permission.

Rerunning matters: macOS decides a process's Accessibility rights when it starts, so a grant does
nothing for a daemon that is already running. `tts --status` tells you whether the tap is actually
live, which is the only reliable check — a lost grant fails silently.

### Why the daemon has its own interpreter

macOS grants Accessibility to a *binary*, and in a uv tool venv `bin/python` is a symlink to uv's
shared managed CPython. TCC resolves that symlink, so approving the daemon the obvious way would hand
keyboard-observation rights to every uv tool and virtualenv built on the same interpreter — the entry
in the Accessibility list would just read `python3.11`.

So `--install-agent` copies the interpreter to `tts-daemon-python` inside the tool venv and re-signs
it with its own identity. It gets its own entry in the Accessibility list, and revoking it affects
nothing else. The copy lives in the venv's `bin/` because that is how CPython locates its standard
library (via `pyvenv.cfg` one level up), with `libpython` symlinked into the venv's `lib/` because
the interpreter loads it from a path relative to itself.

A `uv tool upgrade` replaces the venv and takes the copy with it; rerun `tts --install-agent` to
recreate it. The copy's code hash changes when the base interpreter does, so that also means
re-approving.

The daemon costs roughly 400MB of resident memory to keep the model loaded. If you would rather not
pay that, skip `--install-agent`: the first `tts` invocation starts the daemon on demand, and you can
remove it with `tts --uninstall-agent`. `tts --no-daemon` synthesizes in-process and skips the daemon
entirely, at the cost of the old startup delay and no Escape support.

Logs are at `~/.claude/tts/daemon.log`, and the socket is `~/.claude/tts/daemon.sock` (mode 600 —
clipboard contents pass through it).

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

Copy text anywhere and press the hotkey, and press Escape to stop. To change the key or command, edit
`skhdrc` and rerun `skhd --restart-service`.

## Roadmap and history

`TODO.md` has the roadmap and the reasoning behind the design. `LOGS.md` has the measurements and the
things that only turned up by running it for real.
