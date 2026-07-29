"""Read the macOS clipboard via pbpaste."""

import subprocess


class ClipboardError(RuntimeError):
    """Raised when the clipboard cannot be read."""


def read_clipboard() -> str:
    """Return the current clipboard text, or raise ClipboardError."""
    try:
        completed = subprocess.run(
            ["pbpaste"], capture_output=True, text=True, check=True
        )
    except FileNotFoundError as exc:
        raise ClipboardError("pbpaste not found (macOS only)") from exc
    except subprocess.CalledProcessError as exc:
        raise ClipboardError(f"pbpaste failed with exit code {exc.returncode}") from exc
    return completed.stdout
