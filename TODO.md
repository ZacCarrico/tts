# TODO

## Now
- [ ] Clipboard-to-speech CLI (`tts`) — read clipboard, strip markdown, speak with local Kokoro.
      See `docs/superpowers/specs/2026-07-28-clipboard-tts-design.md`.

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
