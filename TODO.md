# TODO

## Now
- [ ] Clipboard-to-speech CLI (`tts`) — read clipboard, strip markdown, speak with local Kokoro.
      See `docs/superpowers/specs/2026-07-28-clipboard-tts-design.md`.

## Next: `--summarize` mode
Summarize before speaking, instead of reading verbatim.

- [ ] If the clipboard holds a single URL: fetch it, extract the readable text, summarize, speak
      the summary.
- [ ] Otherwise: summarize the clipboard text into one or two sentences and speak that.

### Open decisions (resolve when building)
- Summarization backend: Claude API via the `anthropic` SDK, or shell out to the installed
  `claude` CLI. No `ANTHROPIC_API_KEY` is currently in the environment.
- HTML extraction library for URLs (candidates: `trafilatura`, `readability-lxml` + `httpx`).
- Model choice, summary length, and prompt.
