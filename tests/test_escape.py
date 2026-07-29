import sys
import time
from unittest import mock

import pytest

from tts.escape import ESCAPE_KEYCODE, EscapeWatcher


class FakeQuartz:
    """Just enough of Quartz to exercise the tap callback's decisions."""

    kCGSessionEventTap = 1
    kCGHeadInsertEventTap = 0
    kCGEventTapOptionDefault = 0
    kCGEventTapOptionListenOnly = 1
    kCGEventKeyDown = 10
    kCGEventTapDisabledByTimeout = 0xFFFFFFFE
    kCGEventTapDisabledByUserInput = 0xFFFFFFFF
    kCGKeyboardEventKeycode = 9
    kCFRunLoopCommonModes = object()

    def __init__(self, tap=object()):
        self.tap = tap
        self.enabled = []
        self.option = None

    def CGEventMaskBit(self, bit):
        return 1 << bit

    def CGEventTapCreate(self, location, place, option, mask, callback, refcon):
        self.option = option
        return self.tap

    def CFMachPortCreateRunLoopSource(self, allocator, port, order):
        return object()

    def CFRunLoopGetCurrent(self):
        return object()

    def CFRunLoopAddSource(self, loop, source, mode):
        pass

    def CGEventTapEnable(self, tap, enabled):
        self.enabled.append(enabled)

    def CGEventGetIntegerValueField(self, event, field):
        return event


@pytest.fixture
def quartz():
    fake = FakeQuartz()
    with mock.patch.dict(sys.modules, {"Quartz": fake}):
        yield fake


def wait_for(predicate, timeout=2.0):
    """The callback dispatches the stop off-thread, so poll for it."""
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if predicate():
            return True
        time.sleep(0.01)
    return False


def test_tap_starts_disabled(quartz):
    watcher = EscapeWatcher(lambda: None)
    assert watcher.install() is True
    assert watcher.available is True
    assert quartz.enabled == [False]


def test_install_reports_failure_without_accessibility(quartz):
    quartz.tap = None
    watcher = EscapeWatcher(lambda: None)
    assert watcher.install() is False
    assert watcher.available is False


def test_arm_and_disarm_toggle_the_tap(quartz):
    watcher = EscapeWatcher(lambda: None)
    watcher.install()
    watcher.arm()
    watcher.disarm()
    assert quartz.enabled == [False, True, False]


def test_escape_while_armed_triggers_the_callback(quartz):
    fired = []
    watcher = EscapeWatcher(lambda: fired.append(True))
    watcher.install()
    watcher.arm()
    watcher._callback(None, quartz.kCGEventKeyDown, ESCAPE_KEYCODE, None)
    assert wait_for(lambda: fired)


def test_escape_while_idle_is_ignored(quartz):
    fired = []
    watcher = EscapeWatcher(lambda: fired.append(True))
    watcher.install()
    result = watcher._callback(None, quartz.kCGEventKeyDown, ESCAPE_KEYCODE, None)
    assert not wait_for(lambda: fired, timeout=0.2)
    assert result == ESCAPE_KEYCODE  # passed through untouched


def test_other_keys_pass_through_while_armed(quartz):
    fired = []
    watcher = EscapeWatcher(lambda: fired.append(True))
    watcher.install()
    watcher.arm()
    other_key = 4
    assert watcher._callback(None, quartz.kCGEventKeyDown, other_key, None) == other_key
    assert not wait_for(lambda: fired, timeout=0.2)


def test_escape_is_consumed_so_the_focused_app_does_not_also_cancel(quartz):
    watcher = EscapeWatcher(lambda: None)
    watcher.install()
    watcher.arm()
    assert quartz.option == quartz.kCGEventTapOptionDefault
    assert watcher._callback(None, quartz.kCGEventKeyDown, ESCAPE_KEYCODE, None) is None


def test_passthrough_mode_leaves_the_keystroke_alone(quartz):
    watcher = EscapeWatcher(lambda: None, passthrough=True)
    watcher.install()
    watcher.arm()
    assert quartz.option == quartz.kCGEventTapOptionListenOnly
    result = watcher._callback(None, quartz.kCGEventKeyDown, ESCAPE_KEYCODE, None)
    assert result == ESCAPE_KEYCODE


def test_a_timed_out_tap_is_re_enabled_while_armed(quartz):
    watcher = EscapeWatcher(lambda: None)
    watcher.install()
    watcher.arm()
    quartz.enabled.clear()
    watcher._callback(None, quartz.kCGEventTapDisabledByTimeout, 0, None)
    assert quartz.enabled == [True]


def test_a_timed_out_tap_stays_off_while_idle(quartz):
    watcher = EscapeWatcher(lambda: None)
    watcher.install()
    quartz.enabled.clear()
    watcher._callback(None, quartz.kCGEventTapDisabledByTimeout, 0, None)
    assert quartz.enabled == []


def test_arm_without_a_tap_is_harmless(quartz):
    quartz.tap = None
    watcher = EscapeWatcher(lambda: None)
    watcher.install()
    watcher.arm()
    assert quartz.enabled == []
