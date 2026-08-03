# Logs

A running record of what changed and, more usefully, what turned out to be true. `TODO.md` holds the
roadmap and the design decisions; this file holds the findings — measurements, surprises, and the
things that were only discovered by running the real thing.

## 2026-07-31 — `prefix + S` read the wrong session after a `/fork`

Pressing the summary key spoke a stale, unrelated line: "Fair challenge — I inferred that from one
line in the transcript." Two independent faults lined up to produce it, and neither one alone would
have been audible.

The pane's registry entry was 1h45m old and pointed at the session the user had forked away from. The
hook that keeps that entry current needs `$TMUX_PANE`, and `/fork` continues the conversation in a
Claude Code background job — a daemon-backed process that has no `$TMUX_PANE` at all, so the forked
session's Stop events reached the hook and were dropped for want of a pane to file them under. The
forked-from session's last assistant entry was a preamble from the turn the fork interrupted, which
is what got read.

Worth remembering: the entry's own `updated` field is the tell. It was two hours behind the file it
named, which was itself two hours behind the session the user was actually looking at. A registry
entry that Claude Code wrote is authoritative about *what it says*, not about *when*, and the code
was reading it as both.

Claude Code does record fork parentage — `forkParentSessionId` and `createdAt` in
`~/.claude/jobs/<id>/state.json` — so the entry is now followed forward through forks started after
the pane last reported. Deriving the fork's transcript as a sibling of the parent's (same cwd, so
same project directory) rather than reading a path out of the job state keeps the dependency down to
the parentage itself.

The second fault is why nobody noticed for a while: the message it landed on had no spoken-summary
block, and summary mode quietly read the message body instead. Body prose delivered in the summary's
place is indistinguishable from a summary, so a wrong-session answer sounded like a right-session
one. It now says "no spoken summary" first. Reading the body is still the right fallback — an older
summary describes older work — but it has to be audible that it is a fallback.

## 2026-07-29 — Scoped the Accessibility grant

Approving Escape-to-stop turned out to grant much more than intended. The Accessibility entry read
`python3.11`, not anything named `tts`.

macOS grants Accessibility to a **binary**, and `bin/python` in a uv tool venv is a symlink to uv's
shared managed CPython, which TCC resolves. Measured consequence: this repo's own `.venv/bin/python`
reported no keyboard access before the grant and full access after it, without being granted anything.
The `keyring` tool installed on the same interpreter was in scope too. Any script on that interpreter
could observe every keystroke system-wide, synthesize input, and read other apps' windows.

Fixed by giving the daemon a private copy of the interpreter, re-signed with its own identity, so it
holds an Accessibility entry that can be revoked in isolation.

Three things only surfaced by doing the real install rather than testing the pieces:

- `uv tool install . --force` served a **cached build**, so the first install silently ran the
  previous version's code. Bumping the version and passing `--no-cache` fixed it. Worth remembering:
  a `--force` install is not a guarantee that the new source is what runs.
- The copied interpreter would not start at all: it loads `libpython` from
  `@executable_path/../lib/`, a path that only exists in the original Python install. It needs a
  symlink into the venv's `lib/`.
- `launchctl bootout` returns **before** launchd finishes tearing the service down, and bootstrapping
  into that window fails with a bare `Bootstrap failed: 5: Input/output error`. The fix is to wait for
  the service to disappear from `launchctl print` and retry.

Also learned that a permission preflight run from a terminal can be attributed to the *terminal*
rather than to the binary being asked about, which made `--install-agent` report Escape as working
when the daemon did not have the grant. It now asks the running daemon instead.

Two failure modes to remember, because neither announces itself:

- A grant applies only to processes started **after** it, so granting while the daemon is running
  changes nothing until it restarts.
- The copy's code hash changes when the base interpreter does, and a `uv tool upgrade` deletes the
  copy with the venv. Both silently disable Escape. `tts --status` is the check.

## 2026-07-28 — Escape-to-stop and low-latency playback

Escape now stops playback, and startup latency went from unusable-on-long-text to imperceptible.

The latency work was worth measuring before touching anything, because the obvious culprit was not
the real one. Time before any audio, same 2,300-character clipboard:

| | Time to first audio |
|---|---|
| Cold process, whole text synthesized up front (original) | 16.4s |
| Warm resident daemon, whole text synthesized up front | 15.5s |
| Warm resident daemon, streamed by chunk | **0.45s** |

So the resident daemon — the thing that looked like the fix — was worth about **1 second**. The other
15 were spent synthesizing the entire clipboard before playing a single sample. Streaming chunk by
chunk was the actual win, and it makes time-to-first-audio roughly flat as input grows.

Component costs on a warm page cache, for reference: Python plus `kokoro_onnx` import 0.27s, loading
the 310MB ONNX model and building the runtime session 0.33s, first synthesis 0.88s, later syntheses
0.32s. The first synthesis is ~3x slower than the rest while the runtime allocates its arenas, which
is why the daemon warms itself at startup.

Design consequence of running under Claude Code: a listen-only event tap would stop the speech *and*
let Escape through to interrupt whatever the terminal was doing, both from one press. The tap consumes
Escape instead, so it layers — first press silences audio, second reaches the app.

One bug worth recording: the streaming player initially reported every successful utterance as
interrupted, because the cleanup path that unblocks the producer thread set the same flag used to
signal a stop. Caught by a test asserting the return value, not by listening to it.

## 2026-07-28 — `--summarize` mode

Summarize the clipboard, or a copied URL's page, before speaking it.

Shelling out to the `claude` CLI in headless mode avoided two dependencies at once: no
`ANTHROPIC_API_KEY` to manage (it reuses the existing Claude Code login), and no HTML-extraction
library, since Claude reads the page itself with whatever tool fits — WebFetch for a public page, or a
configured MCP server for a Notion or Linear URL.

Needs `--permission-mode bypassPermissions`: a hotkey-driven headless call has no terminal to answer a
tool-permission prompt, so without it Claude stalls silently the moment it tries to fetch anything.

## 2026-07-28 — Clipboard-to-speech CLI

Initial version: read the clipboard, strip markdown, speak it with local Kokoro via `afplay`. Fully
offline.

Text normalization needed more care than expected — an early version mangled dates and `snake_case`
identifiers while trying to turn paths and URLs into something listenable.
