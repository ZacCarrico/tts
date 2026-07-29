"""Watch for the Escape key system-wide, only while speech is playing.

A Quartz event tap is the only way to see a plain key press from another app.
Three deliberate choices keep this as unintrusive as possible:

- The tap is enabled only for the duration of an utterance. While the daemon is
  idle it observes nothing at all, which matters when the alternative is a
  process watching every keystroke you type, passwords included.
- While speaking, Escape is *consumed* rather than merely observed. The common
  case is speech playing over a terminal running something that also treats
  Escape as "cancel", and one press should not do both. Consuming it makes
  Escape layer naturally: the first press silences the speech, the second
  reaches the focused app as usual. Set TTS_ESCAPE_PASSTHROUGH=1 to observe
  without consuming instead.
- The callback hands the actual stop off to another thread and returns
  immediately. macOS disables a tap whose callback is slow, and a disabled
  consuming tap would be a keystroke black hole.

Creating the tap requires Accessibility permission. Without it the daemon still
works, it just cannot offer Escape-to-stop, so this module degrades to a no-op
rather than refusing to start.
"""

import os
import threading

ESCAPE_KEYCODE = 53
PASSTHROUGH = os.environ.get("TTS_ESCAPE_PASSTHROUGH", "") not in ("", "0")


class EscapeWatcher:
    """Calls on_escape() when Escape is pressed, while armed."""

    def __init__(self, on_escape, passthrough: bool = PASSTHROUGH):
        self._on_escape = on_escape
        self._passthrough = passthrough
        self._tap = None
        self._armed = False

    @property
    def available(self) -> bool:
        return self._tap is not None

    def install(self) -> bool:
        """Create the tap and attach it to the current thread's run loop.

        Must be called on the thread that will run the run loop. Returns False
        if Accessibility permission has not been granted.
        """
        import Quartz

        option = (
            Quartz.kCGEventTapOptionListenOnly
            if self._passthrough
            else Quartz.kCGEventTapOptionDefault
        )
        tap = Quartz.CGEventTapCreate(
            Quartz.kCGSessionEventTap,
            Quartz.kCGHeadInsertEventTap,
            option,
            Quartz.CGEventMaskBit(Quartz.kCGEventKeyDown),
            self._callback,
            None,
        )
        if tap is None:
            return False

        source = Quartz.CFMachPortCreateRunLoopSource(None, tap, 0)
        Quartz.CFRunLoopAddSource(
            Quartz.CFRunLoopGetCurrent(), source, Quartz.kCFRunLoopCommonModes
        )
        Quartz.CGEventTapEnable(tap, False)  # stays dark until speech starts
        self._tap = tap
        return True

    def arm(self) -> None:
        self._set_enabled(True)

    def disarm(self) -> None:
        self._set_enabled(False)

    def _set_enabled(self, enabled: bool) -> None:
        if self._tap is None:
            return
        import Quartz

        self._armed = enabled
        Quartz.CGEventTapEnable(self._tap, enabled)

    def _callback(self, _proxy, event_type, event, _refcon):
        import Quartz

        # macOS disables a tap that is slow to respond. Re-arm ours, or a
        # consuming tap would keep swallowing Escape without acting on it.
        if event_type in (
            Quartz.kCGEventTapDisabledByTimeout,
            Quartz.kCGEventTapDisabledByUserInput,
        ):
            if self._armed:
                Quartz.CGEventTapEnable(self._tap, True)
            return event

        if not self._armed:
            return event

        keycode = Quartz.CGEventGetIntegerValueField(
            event, Quartz.kCGKeyboardEventKeycode
        )
        if keycode != ESCAPE_KEYCODE:
            return event

        # Off-thread so this callback returns in microseconds.
        threading.Thread(target=self._on_escape, daemon=True).start()
        return event if self._passthrough else None


def has_listen_access() -> bool:
    """True when this process may observe keyboard events."""
    import Quartz

    return bool(Quartz.CGPreflightListenEventAccess())


def request_listen_access() -> bool:
    """Ask macOS to prompt for Accessibility, adding this binary to the list.

    The prompt appears once per binary; afterwards the user has to toggle it in
    System Settings themselves, which is why the daemon also logs the path.
    """
    import Quartz

    return bool(Quartz.CGRequestListenEventAccess())
