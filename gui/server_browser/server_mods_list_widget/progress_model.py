"""Progress state model for mod download cells.

``DownloadProgressModel`` holds the last emitted progress state of every mod
in the current batch. ``ProgressHandlers`` widgets stay pure views and the
global progress bar is computed from this model instead of reading
``QProgressBar.value()`` back from the display widgets.
"""

from __future__ import annotations

from collections.abc import Collection
from dataclasses import dataclass

_PERCENT_MAX = 100


@dataclass
class ModProgressEntry:
    """Last emitted progress state for a single mod."""

    percentage: int = 0
    message: str = ""
    current_size: int = 0
    total_size: int = 0
    is_error: bool = False
    completed: bool = False
    reported: bool = False
    last_emitted_percentage: int | None = None
    last_emitted_size: int = 0


class DownloadProgressModel:
    """Per-mod progress state for the current download batch."""

    def __init__(self) -> None:
        """Initialize an empty model."""
        self._entries: dict[str, ModProgressEntry] = {}

    def entry(self, mod_id: str) -> ModProgressEntry:
        """Return the entry for ``mod_id``, creating it if needed."""
        entry = self._entries.get(mod_id)
        if entry is None:
            entry = ModProgressEntry()
            self._entries[mod_id] = entry
        return entry

    def get(self, mod_id: str) -> ModProgressEntry | None:
        """Return the entry for ``mod_id`` or ``None`` if absent."""
        return self._entries.get(mod_id)

    def record(
        self,
        mod_id: str,
        percentage: int,
        message: str = "",
        current_size: int = 0,
        total_size: int = 0,
    ) -> ModProgressEntry | None:
        """Store an emitted progress update for ``mod_id``.

        Returns the updated entry, or ``None`` when the update is throttled:
        emissions require at least a 1% change or 1 MiB of transferred data.
        A change of display message always passes (a phase transition such
        as DOWNLOADING → INSTALLING carries the same percentage and byte
        counts), the 100% completion always passes and an unchanged 0%
        ("Steam has not started yet") is emitted only once.
        """
        entry = self._entries.get(mod_id)
        if entry is not None:
            last_percentage = entry.last_emitted_percentage
            last_size = entry.last_emitted_size
            if (
                last_percentage is not None
                and percentage != 100
                and message == entry.message
                and abs(percentage - last_percentage) < 1
                and abs(current_size - last_size) < 1024 * 1024
            ):
                return None

        entry = self.entry(mod_id)
        entry.percentage = percentage
        entry.message = message
        entry.current_size = current_size
        entry.total_size = total_size
        entry.is_error = percentage < 0
        entry.reported = True
        entry.last_emitted_percentage = percentage
        entry.last_emitted_size = current_size
        return entry

    def mark_completed(self, mod_id: str) -> None:
        """Mark ``mod_id`` as completed; it keeps counting as 100%."""
        self.entry(mod_id).completed = True

    def clear_error(self, mod_id: str) -> None:
        """Clear the error flag of ``mod_id`` if it has an entry."""
        entry = self._entries.get(mod_id)
        if entry is not None:
            entry.is_error = False

    def clear_completed(self) -> None:
        """Drop completed entries when a new batch starts.

        In-flight entries (reported but not completed) belong to the
        ongoing batch and must survive so ``setup_mod_progress`` can replay
        them.
        """
        for mod_id in [
            mod_id for mod_id, entry in self._entries.items() if entry.completed
        ]:
            del self._entries[mod_id]

    def clear(self) -> None:
        """Drop all entries (end of an operation)."""
        self._entries.clear()

    def global_average(self, active_ids: Collection[str]) -> int | None:
        """Mean progress over the batch, or ``None`` when nothing counts.

        Completed mods count as 100% even after their cell widget is
        removed; errored mods are excluded entirely; active mods without a
        reported entry count as 0% (indeterminate cells).
        """
        total = 0
        count = 0
        for mod_id in active_ids:
            entry = self._entries.get(mod_id)
            if entry is not None and entry.is_error:
                continue
            if entry is not None and entry.completed:
                total += _PERCENT_MAX
            elif entry is not None:
                total += max(0, min(_PERCENT_MAX, entry.percentage))
            count += 1
        for mod_id, entry in self._entries.items():
            if entry.completed and not entry.is_error and mod_id not in active_ids:
                total += _PERCENT_MAX
                count += 1
        if not count:
            return None
        return int(total / count)
