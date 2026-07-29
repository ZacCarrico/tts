from unittest import mock

from tts.cli import EMPTY_FALLBACK, SUMMARIZE_FALLBACK, main
from tts.ipc import IPCError
from tts.summarize import SummarizeError


def _ok(*_args, **_kwargs):
    return {"ok": True, "completed": True}


def test_main_sends_stripped_clipboard_to_the_daemon():
    with mock.patch("tts.cli.read_clipboard", return_value="# Hi there"), \
         mock.patch("tts.cli.client.request", side_effect=_ok) as request:
        assert main([]) == 0
        assert request.call_args.args[0] == {
            "cmd": "speak", "text": "Hi there", "voice": mock.ANY, "speed": mock.ANY
        }


def test_no_daemon_synthesizes_in_process():
    with mock.patch("tts.cli.read_clipboard", return_value="# Hi there"), \
         mock.patch("tts.cli.client.request") as request, \
         mock.patch("tts.cli.Synthesizer") as synth_cls:
        assert main(["--no-daemon"]) == 0
        synth_cls.return_value.speak.assert_called_once_with("Hi there")
        request.assert_not_called()


def test_main_summarize_speaks_summary():
    with mock.patch("tts.cli.read_clipboard", return_value="a long article body"), \
         mock.patch("tts.cli.summarize", return_value="Short gist.") as summ, \
         mock.patch("tts.cli.client.request", side_effect=_ok) as request:
        assert main(["--summarize"]) == 0
        summ.assert_called_once_with("a long article body")
        assert request.call_args.args[0]["text"] == "Short gist."


def test_main_no_summarize_does_not_call_summarize():
    with mock.patch("tts.cli.read_clipboard", return_value="plain text"), \
         mock.patch("tts.cli.summarize") as summ, \
         mock.patch("tts.cli.client.request", side_effect=_ok):
        assert main([]) == 0
        summ.assert_not_called()


def test_main_summarize_failure_speaks_fallback_and_returns_1():
    with mock.patch("tts.cli.read_clipboard", return_value="some text"), \
         mock.patch("tts.cli.summarize", side_effect=SummarizeError("boom")), \
         mock.patch("tts.cli.client.request", side_effect=_ok) as request:
        assert main(["--summarize"]) == 1
        assert request.call_args.args[0]["text"] == SUMMARIZE_FALLBACK


def test_main_empty_clipboard_speaks_fallback_and_returns_1():
    with mock.patch("tts.cli.read_clipboard", return_value="   "), \
         mock.patch("tts.cli.client.request", side_effect=_ok) as request:
        assert main([]) == 1
        assert request.call_args.args[0]["text"] == EMPTY_FALLBACK


def test_main_clipboard_error_returns_1():
    from tts.clipboard import ClipboardError

    with mock.patch("tts.cli.read_clipboard", side_effect=ClipboardError("boom")), \
         mock.patch("tts.cli.client.request") as request:
        assert main([]) == 1
        request.assert_not_called()


def test_unreachable_daemon_returns_1():
    with mock.patch("tts.cli.read_clipboard", return_value="Hi there"), \
         mock.patch("tts.cli.client.request", side_effect=IPCError("no daemon")):
        assert main([]) == 1


def test_stop_sends_stop_without_starting_a_daemon():
    with mock.patch("tts.cli.client.request", return_value={"ok": True}) as request:
        assert main(["--stop"]) == 0
        assert request.call_args.args[0] == {"cmd": "stop"}
        assert request.call_args.kwargs["autostart"] is False


def test_stop_is_quiet_when_nothing_is_running():
    with mock.patch("tts.cli.client.request", side_effect=IPCError("no daemon")):
        assert main(["--stop"]) == 0


def test_stop_does_not_read_the_clipboard():
    with mock.patch("tts.cli.read_clipboard") as clipboard, \
         mock.patch("tts.cli.client.request", return_value={"ok": True}):
        main(["--stop"])
        clipboard.assert_not_called()


def test_status_reports_a_stopped_daemon():
    with mock.patch("tts.cli.client.is_running", return_value=False):
        assert main(["--status"]) == 1


def test_status_reports_a_running_daemon():
    with mock.patch("tts.cli.client.is_running", return_value=True), \
         mock.patch(
             "tts.cli.client.request", return_value={"ok": True, "escape": True}
         ):
        assert main(["--status"]) == 0


def test_daemon_flag_runs_the_daemon():
    with mock.patch("tts.cli.daemon.main", return_value=0) as daemon_main:
        assert main(["--daemon"]) == 0
        daemon_main.assert_called_once()


def test_install_agent_installs_and_reports():
    with mock.patch("tts.cli.agent.install", return_value="/tmp/x.plist"), \
         mock.patch("tts.cli.has_listen_access", return_value=True):
        assert main(["--install-agent"]) == 0


def test_install_agent_prompts_for_accessibility_when_missing():
    with mock.patch("tts.cli.agent.install", return_value="/tmp/x.plist"), \
         mock.patch("tts.cli.has_listen_access", return_value=False), \
         mock.patch("tts.cli.request_listen_access") as ask:
        assert main(["--install-agent"]) == 0
        ask.assert_called_once()


def test_install_agent_failure_returns_1():
    with mock.patch("tts.cli.agent.install", side_effect=RuntimeError("boom")):
        assert main(["--install-agent"]) == 1
