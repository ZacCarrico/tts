# TODO

## Done: clipboard-to-speech CLI
- [x] `tts` — read clipboard, strip markdown, speak with local Kokoro.

## Done: `--summarize` mode
Summarize before speaking, instead of reading verbatim. Implemented in `src/tts/summarize.py`.

- [x] If the clipboard holds a single URL: fetch it, summarize, speak the summary.
- [x] Otherwise: summarize the clipboard text into one or two sentences and speak that.

### Decisions made
- Backend: shell out to the installed `claude` CLI in headless mode
  (`claude -p --model haiku --effort low`), not the `anthropic` SDK — no `ANTHROPIC_API_KEY` needed,
  and it reuses the existing Claude Code login.
- URL handling: `claude` reads the page itself — WebFetch for a public page, or a configured MCP
  server (Notion, Linear, ...) for sources that need one — so no HTML-extraction library
  (`trafilatura` / `readability-lxml` / `httpx`) is pulled in. The headless call runs with
  `--permission-mode bypassPermissions` so tool use never blocks on a prompt that can't appear.
- Prompt asks for one or two spoken-style sentences, plain prose only.

## Done: Escape-to-stop, and low-latency playback
Speech now comes from a resident daemon that streams chunk by chunk. Time to first audio on a
2,300-character clipboard went from 16.4s to 0.45s.

- [x] Resident daemon (`src/tts/daemon.py`) holding the Kokoro model in memory, kept alive by a
      LaunchAgent (`tts --install-agent`).
- [x] Chunked streaming (`src/tts/chunk.py`, `src/tts/player.py`) so chunk N+1 synthesizes while
      chunk N plays.
- [x] Escape stops playback (`src/tts/escape.py`), plus `tts --stop`.

### Decisions made
- The three wins are independent and all needed: the daemon removes the 310MB model load, warming
  removes the first-synthesis penalty, and streaming removes the "synthesize the whole article
  first" wait, which dominates everything else on long text.
- The first chunk is deliberately short (~120 chars) and later chunks are larger. Short chunks start
  fast; large chunks synthesize more efficiently and give Kokoro more context for prosody, and by
  then there is already audio playing to hide the cost.
- Escape is caught with a Quartz event tap, armed only while speech is playing. Idle, the daemon
  observes no keystrokes at all.
- The tap consumes Escape rather than passing it through. The usual case is speech playing over a
  terminal that also treats Escape as "cancel", and one press should not do both; consuming it makes
  the first press stop the audio and the second reach the app. `TTS_ESCAPE_PASSTHROUGH=1` opts out.
- The tap callback dispatches the stop to another thread and returns immediately, because macOS
  disables a slow tap and a disabled consuming tap would swallow Escape without acting on it.
- Playback stays on `afplay` per chunk rather than a CoreAudio queue: process spawn is ~50ms against
  chunks that are seconds long, and killing a process is a reliable way to stop instantly.
- The daemon runs under its own copy of the interpreter, re-signed with a distinct identity. macOS
  grants Accessibility per binary, and a uv tool venv's `bin/python` is a symlink to uv's shared
  managed CPython, so the naive approach grants keyboard access to every uv tool and virtualenv on
  that interpreter. The copy has to sit in the venv's `bin/` for `pyvenv.cfg` stdlib resolution, with
  `libpython` symlinked into the venv's `lib/`.
- `--install-agent` reports Escape state by asking the running daemon rather than preflighting
  locally: macOS can attribute a permission check to the terminal that launched the command instead
  of to the binary being asked about.
- `launchctl bootout` returns before teardown finishes, so install waits for the service to
  disappear and retries `bootstrap`, which otherwise fails with a bare I/O error.

## Ideas
- Rewind / skip-back-a-sentence while playing, now that chunks are addressable.
- Pause and resume, rather than only stop.
