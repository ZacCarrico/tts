"""tts command: speak the clipboard, or the last Claude Code response, aloud."""

import argparse
import sys

from tts import agent, claude_setup, client, daemon, transcript
from tts.clipboard import ClipboardError, read_clipboard
from tts.ipc import LOG_PATH, IPCError
from tts.summarize import SummarizeError, summarize
from tts.synth import DEFAULT_SPEED, DEFAULT_VOICE, Synthesizer, SynthError
from tts.text import strip_markdown

EMPTY_FALLBACK = "Nothing on the clipboard to read"
SUMMARIZE_FALLBACK = "Could not summarize the clipboard"


def _speak(text, voice, speed, direct):
    """Speak via the daemon, or in this process when the daemon is opted out."""
    if direct:
        Synthesizer(voice=voice, speed=speed).speak(text)
        return
    reply = client.request(
        {"cmd": "speak", "text": text, "voice": voice, "speed": speed}
    )
    if not reply.get("ok"):
        raise SynthError(reply.get("error", "daemon refused the request"))


def _speak_best_effort(text, voice, speed, direct):
    """Speak a short status line, ignoring any failure.

    Used for audible fallbacks (empty clipboard, summarize failure) where the
    tool is triggered by a global hotkey with no terminal in view.
    """
    try:
        _speak(text, voice, speed, direct)
    except (SynthError, IPCError):
        pass


def _parse_args(argv):
    parser = argparse.ArgumentParser(
        prog="tts", description="Speak the clipboard aloud with local Kokoro TTS."
    )
    parser.add_argument("--voice", default=DEFAULT_VOICE, help="Kokoro voice name")
    parser.add_argument(
        "--speed", type=float, default=DEFAULT_SPEED, help="speech speed multiplier"
    )
    parser.add_argument(
        "--summarize",
        action="store_true",
        help="summarize the clipboard (or a copied URL's page) before speaking",
    )
    parser.add_argument(
        "--stop", action="store_true", help="stop speech that is currently playing"
    )
    parser.add_argument(
        "--claude",
        action="store_true",
        help="speak the last Claude Code response in this tmux pane",
    )
    parser.add_argument(
        "--claude-summary",
        action="store_true",
        help="speak that response's spoken-summary block, or the response itself",
    )
    parser.add_argument(
        "--pane",
        help="tmux pane id to read Claude from (the bindings pass #{pane_id})",
    )
    parser.add_argument(
        "--install-claude",
        action="store_true",
        help="wire up the Claude Code pane hook, summary instruction, and tmux keys",
    )
    parser.add_argument(
        "--uninstall-claude", action="store_true", help="undo --install-claude"
    )
    parser.add_argument(
        "--no-daemon",
        action="store_true",
        help="synthesize in this process instead of the daemon (slower to start)",
    )
    parser.add_argument(
        "--daemon", action="store_true", help="run the daemon in the foreground"
    )
    parser.add_argument(
        "--status", action="store_true", help="report whether the daemon is running"
    )
    parser.add_argument(
        "--install-agent",
        action="store_true",
        help="install and start the LaunchAgent that keeps the daemon resident",
    )
    parser.add_argument(
        "--uninstall-agent", action="store_true", help="remove the LaunchAgent"
    )
    return parser.parse_args(argv)


def _install_agent() -> int:
    try:
        path, python = agent.install()
    except RuntimeError as exc:
        print(f"tts: {exc}", file=sys.stderr)
        return 1
    print(f"installed {path}")
    print(f"daemon interpreter: {python}")

    if agent.has_access(python):
        # A grant only takes effect for a process started after it, so the
        # daemon launchctl just started may still be running without it.
        agent.restart()
        print(f"escape-to-stop: {'on' if _daemon_escape_state() else 'off'}")
        return 0

    agent.request_access(python)
    print(
        f"\nEscape-to-stop needs Accessibility for {agent.INTERPRETER_NAME}.\n"
        "Approve the prompt, or add this path under\n"
        "System Settings > Privacy & Security > Accessibility:\n"
        f"  {python}\n"
        "Then rerun `tts --install-agent`. Everything else already works."
    )
    return 0


def _daemon_escape_state() -> bool:
    """Ask the daemon whether its tap is live.

    More trustworthy than preflighting here: macOS can attribute a permission
    check to the terminal that launched this command rather than to the binary
    being asked about, and the daemon is the process that actually matters.
    """
    if not client.wait_until_ready(client.STARTUP_TIMEOUT):
        return False
    try:
        return bool(client.request({"cmd": "ping"}, autostart=False).get("escape"))
    except IPCError:
        return False


def _status() -> int:
    if not client.is_running():
        print(f"daemon: not running (log: {LOG_PATH})")
        return 1
    escape = client.request({"cmd": "ping"}, autostart=False).get("escape")
    print(f"daemon: running, escape-to-stop {'on' if escape else 'off'}")
    return 0


def _install_claude() -> int:
    try:
        hooked = claude_setup.install_hook()
        doc = claude_setup.install_summary_doc()
        imported = claude_setup.install_import()
        snippet = claude_setup.install_tmux()
    except (RuntimeError, OSError) as exc:
        print(f"tts: {exc}", file=sys.stderr)
        return 1

    print(f"pane hook:   {'registered' if hooked else 'already registered'} in "
          f"{claude_setup.SETTINGS_PATH}")
    print(f"summary doc: {doc}")
    print(f"claude.md:   {'imported' if imported else 'already imported'} into "
          f"{claude_setup.CLAUDE_MD_PATH}")
    print(f"tmux keys:   {snippet} (sourced from {claude_setup.TMUX_CONF})")
    print(
        "\nReload tmux:  tmux source-file ~/.tmux.conf\n"
        "Restart any Claude sessions already running -- the hook only applies to\n"
        "sessions started after it was registered, and until then those panes fall\n"
        "back to guessing which transcript is theirs.\n"
        "\nThen: prefix + V speaks the last response, prefix + S its summary."
    )
    return 0


def _uninstall_claude() -> int:
    try:
        hooked = claude_setup.uninstall_hook()
        imported = claude_setup.uninstall_import()
        tmuxed = claude_setup.uninstall_tmux()
    except (RuntimeError, OSError) as exc:
        print(f"tts: {exc}", file=sys.stderr)
        return 1
    print(f"pane hook:   {'removed' if hooked else 'not present'}")
    print(f"claude.md:   {'import removed' if imported else 'no import present'}")
    print(f"tmux keys:   {'block removed' if tmuxed else 'no block present'}")
    return 0


def _speak_claude(args) -> int:
    text = transcript.speech_text(
        summarized=args.claude_summary, pane_id=args.pane
    )
    try:
        _speak(text, args.voice, args.speed, args.no_daemon)
    except (SynthError, IPCError) as exc:
        print(f"tts: {exc}", file=sys.stderr)
        return 1
    return 0


def _stop() -> int:
    try:
        client.request({"cmd": "stop"}, autostart=False, timeout=5.0)
    except IPCError:
        pass  # nothing listening means nothing to stop
    return 0


def main(argv=None) -> int:
    args = _parse_args(argv if argv is not None else sys.argv[1:])

    if args.daemon:
        return daemon.main()
    if args.install_agent:
        return _install_agent()
    if args.uninstall_agent:
        agent.uninstall()
        print("removed the LaunchAgent")
        return 0
    if args.install_claude:
        return _install_claude()
    if args.uninstall_claude:
        return _uninstall_claude()
    if args.status:
        return _status()
    if args.stop:
        return _stop()
    if args.claude or args.claude_summary:
        return _speak_claude(args)

    try:
        raw = read_clipboard()
    except ClipboardError as exc:
        print(f"tts: {exc}", file=sys.stderr)
        return 1

    # Summarize before stripping markdown: claude returns plain prose, and
    # strip_markdown then still tidies any stray formatting for speech.
    if args.summarize and raw.strip():
        try:
            raw = summarize(raw)
        except SummarizeError as exc:
            print(f"tts: {exc}", file=sys.stderr)
            _speak_best_effort(
                SUMMARIZE_FALLBACK, args.voice, args.speed, args.no_daemon
            )
            return 1

    text = strip_markdown(raw)

    if not text:
        _speak_best_effort(EMPTY_FALLBACK, args.voice, args.speed, args.no_daemon)
        print(f"tts: {EMPTY_FALLBACK.lower()}", file=sys.stderr)
        return 1

    try:
        _speak(text, args.voice, args.speed, args.no_daemon)
    except (SynthError, IPCError) as exc:
        print(f"tts: {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
