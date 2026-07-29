import subprocess
import sys
from pathlib import Path
from unittest import mock

import pytest

from tts import agent


@pytest.fixture
def fake_venv(tmp_path, monkeypatch):
    """A stand-in tool venv: bin/python symlinked to a shared interpreter.

    Mirrors the real layout, where libpython sits in the base install's lib/
    alongside the bin/ holding the interpreter.
    """
    base = tmp_path / "base"
    shared = base / "bin" / "python3.11"
    shared.parent.mkdir(parents=True)
    shared.write_bytes(b"#!/bin/sh\nexit 0\n" + b"\0" * 64)
    shared.chmod(0o755)
    (base / "lib").mkdir()
    (base / "lib" / agent.LIBPYTHON).write_bytes(b"\0" * 32)

    venv_bin = tmp_path / "venv" / "bin"
    venv_bin.mkdir(parents=True)
    (venv_bin / "python").symlink_to(shared)
    monkeypatch.setattr(sys, "executable", str(venv_bin / "python"))
    return tmp_path


def test_interpreter_is_a_distinct_binary_not_the_shared_one(fake_venv):
    with mock.patch("tts.agent.subprocess.run") as run:
        run.return_value = subprocess.CompletedProcess([], 0, "", "")
        python = Path(agent.ensure_interpreter())

    shared = (fake_venv / "base" / "bin" / "python3.11").resolve()
    assert python.name == agent.INTERPRETER_NAME
    assert not python.is_symlink()
    assert python.resolve() != shared


def test_libpython_is_linked_where_the_copy_will_look_for_it(fake_venv):
    """The copy loads libpython from @executable_path/../lib, not the original."""
    with mock.patch("tts.agent.subprocess.run") as run:
        run.return_value = subprocess.CompletedProcess([], 0, "", "")
        agent.ensure_interpreter()

    link = fake_venv / "venv" / "lib" / agent.LIBPYTHON
    assert link.is_symlink()
    assert link.resolve() == (fake_venv / "base" / "lib" / agent.LIBPYTHON).resolve()


def test_a_missing_libpython_is_reported(fake_venv):
    (fake_venv / "base" / "lib" / agent.LIBPYTHON).unlink()
    with mock.patch("tts.agent.subprocess.run") as run:
        run.return_value = subprocess.CompletedProcess([], 0, "", "")
        with pytest.raises(RuntimeError, match="libpython"):
            agent.ensure_interpreter()


def test_interpreter_lives_beside_the_venv_python_so_stdlib_resolves(fake_venv):
    """CPython finds its stdlib via pyvenv.cfg one level above the executable."""
    with mock.patch("tts.agent.subprocess.run") as run:
        run.return_value = subprocess.CompletedProcess([], 0, "", "")
        python = Path(agent.ensure_interpreter())

    assert python.parent == Path(sys.executable).parent


def test_interpreter_is_re_signed_with_its_own_identity(fake_venv):
    with mock.patch("tts.agent.subprocess.run") as run:
        run.return_value = subprocess.CompletedProcess([], 0, "", "")
        agent.ensure_interpreter()

    argv = run.call_args.args[0]
    assert argv[0] == "codesign"
    assert "--identifier" in argv
    assert argv[argv.index("--identifier") + 1] != ""


def test_a_signing_failure_leaves_no_unsigned_copy_behind(fake_venv):
    with mock.patch("tts.agent.subprocess.run") as run:
        run.return_value = subprocess.CompletedProcess([], 1, "", "no identity")
        with pytest.raises(RuntimeError, match="sign"):
            agent.ensure_interpreter()

    assert not agent.interpreter_path().exists()


def test_an_existing_copy_is_reused(fake_venv):
    with mock.patch("tts.agent.subprocess.run") as run:
        run.return_value = subprocess.CompletedProcess([], 0, "", "")
        agent.ensure_interpreter()
        first_calls = run.call_count
        agent.ensure_interpreter()
        assert run.call_count == first_calls  # no second copy or re-sign


def test_a_stale_copy_is_replaced_after_the_interpreter_changes(fake_venv):
    with mock.patch("tts.agent.subprocess.run") as run:
        run.return_value = subprocess.CompletedProcess([], 0, "", "")
        agent.ensure_interpreter()
        calls_after_first = run.call_count

        shared = fake_venv / "base" / "bin" / "python3.11"
        shared.write_bytes(b"#!/bin/sh\nexit 0\n" + b"\0" * 128)  # different size
        agent.ensure_interpreter()

    assert run.call_count > calls_after_first


def test_plist_points_at_the_dedicated_interpreter(fake_venv):
    rendered = agent.render("/tmp/venv/bin/tts-daemon-python")
    assert "<string>/tmp/venv/bin/tts-daemon-python</string>" in rendered
    assert "tts.daemon" in rendered


def test_has_access_asks_the_given_interpreter_not_this_one():
    with mock.patch("tts.agent.subprocess.run") as run:
        run.return_value = subprocess.CompletedProcess([], 0, "True\n", "")
        assert agent.has_access("/tmp/other-python") is True
        assert run.call_args.args[0][0] == "/tmp/other-python"


def test_has_access_is_false_when_the_check_fails():
    with mock.patch("tts.agent.subprocess.run") as run:
        run.return_value = subprocess.CompletedProcess([], 1, "", "boom")
        assert agent.has_access("/tmp/other-python") is False


def test_bootstrap_retries_when_launchd_is_still_tearing_down():
    """bootout returns early, and bootstrapping into that window fails with EIO."""
    attempts = [
        subprocess.CompletedProcess([], 5, "", "Bootstrap failed: 5: Input/output error"),
        subprocess.CompletedProcess([], 0, "", ""),
    ]
    with mock.patch("tts.agent.subprocess.run", side_effect=attempts) as run, \
         mock.patch("tts.agent.time.sleep"):
        agent._bootstrap()
    assert run.call_count == 2


def test_bootstrap_gives_up_and_reports_the_error():
    failure = subprocess.CompletedProcess([], 5, "", "Bootstrap failed: 5")
    with mock.patch("tts.agent.subprocess.run", return_value=failure), \
         mock.patch("tts.agent.time.sleep"):
        with pytest.raises(RuntimeError, match="Bootstrap failed"):
            agent._bootstrap()


def test_bootout_waits_for_the_service_to_disappear():
    loaded = [
        subprocess.CompletedProcess([], 0, "", ""),  # the bootout call
        subprocess.CompletedProcess([], 0, "", ""),  # print: still loaded
        subprocess.CompletedProcess([], 1, "", ""),  # print: gone
    ]
    with mock.patch("tts.agent.subprocess.run", side_effect=loaded) as run, \
         mock.patch("tts.agent.time.sleep") as sleep:
        agent._bootout()
    assert run.call_count == 3
    sleep.assert_called_once()


def test_uninstall_removes_the_dedicated_interpreter(fake_venv):
    with mock.patch("tts.agent.subprocess.run") as run:
        run.return_value = subprocess.CompletedProcess([], 0, "", "")
        agent.ensure_interpreter()
        assert agent.interpreter_path().exists()
        agent.uninstall()

    assert not agent.interpreter_path().exists()
