"""Progress bar rendering for CLI mod operations."""

from __future__ import annotations

import sys
from collections.abc import Callable
from typing import TextIO

from core.types.mod_progress import ModDownloadPhase, ModProgress


def _human_size(num: float) -> str:
    """Format a byte count as a human-readable size."""
    for unit in ("B", "KiB", "MiB", "GiB", "TiB"):
        if abs(num) < 1024.0:
            return f"{num:.1f} {unit}"
        num /= 1024.0
    return f"{num:.1f} PiB"


_BAR_FILLED = "\u2588"
_BAR_EMPTY = "\u2591"


def render_bar(percent: int, width: int = 30) -> str:
    """Render a visual progress bar string.

    Args:
        percent: Progress percentage (0-100).
        width: Total character width of the bar (excluding brackets).

    Returns:
        A bracketed progress bar string (filled and empty glyphs).
    """
    percent = max(0, min(100, percent))
    filled = int(width * percent / 100)
    return "[" + _BAR_FILLED * filled + _BAR_EMPTY * (width - filled) + "]"


class ModProgressRenderer:
    """Render per-mod download progress as an updating bar on one line.

    Each call rewrites the current line with a fresh bar. When the phase
    reaches a terminal state (completed / failed / integrity_error) the
    cursor moves to the next line so subsequent output starts cleanly.
    """

    def __init__(self, file: TextIO | None = None, width: int = 30) -> None:
        """Initialize the renderer with an output stream and bar width.

        Args:
            file: Writable text stream (defaults to ``sys.stdout``).
            width: Total character width of the bar (excluding brackets).
        """
        self._file = file or sys.stdout
        self._width = width
        self._active = False

    def __call__(self, progress: ModProgress) -> None:
        """Render ``progress`` on the current line."""
        phase = progress.phase
        # ``percent`` may carry the -1 failure sentinel; the rendered
        # text must stay in sync with the clamped bar.
        percent = max(0, min(100, progress.percent))
        progress_bar = render_bar(percent, self._width)
        parts = [progress_bar, f"{percent}%"]

        if progress.downloaded and progress.total:
            parts.append(
                f"{_human_size(progress.downloaded)}/{_human_size(progress.total)}"
            )
        elif progress.downloaded:
            parts.append(_human_size(progress.downloaded))

        status = progress.status
        if status:
            parts.append(status)

        text = " ".join(parts)
        self._file.write("\r" + text)
        self._file.flush()
        self._active = True

        if phase in (
            ModDownloadPhase.COMPLETED,
            ModDownloadPhase.FAILED,
            ModDownloadPhase.INTEGRITY_ERROR,
        ):
            self._file.write("\n")
            self._file.flush()
            self._active = False

    def finish(self) -> None:
        """Move to the next line if a bar is currently being rendered."""
        if self._active:
            self._file.write("\n")
            self._file.flush()
            self._active = False


def mod_progress_callback(
    file: TextIO | None = None, width: int = 30
) -> Callable[[ModProgress], None]:
    """Return a callback rendering per-mod download progress on one line."""
    renderer = ModProgressRenderer(file=file, width=width)
    return renderer
