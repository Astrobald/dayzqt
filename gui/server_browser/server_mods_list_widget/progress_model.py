"""Progress state model for mod download cells.

``DownloadProgressModel`` holds the last emitted progress state of every mod
in the current batch. ``ProgressHandlers`` widgets stay pure views and the
global progress bar is computed from this model instead of reading
``QProgressBar.value()`` back from the display widgets.
"""

from __future__ import annotations

import time
from collections.abc import Collection
from dataclasses import dataclass

_PERCENT_MAX = 100

# A throttled update is dropped when the percentage moved by less than 1 and
# the byte count by less than this threshold. Near completion (percent >= 95)
# the threshold is lowered so the final megabytes are still reported instead
# of leaving the bar frozen at 99 %.
_SIZE_THRESHOLD = 1024 * 1024
_FINALIZING_SIZE_THRESHOLD = 256 * 1024
_FINALIZING_PERCENT = 95


@dataclass
class ModProgressEntry:
    """Last emitted progress state for a single mod."""

    percentage: int = 0
    message: str = ""
    current_size: int = 0
    total_size: int = 0
    is_error: bool = False
    completed: bool = False
    finalizing: bool = False
    reported: bool = False
    last_emitted_percentage: int | None = None
    last_emitted_size: int = 0
    last_seen_size: int = 0
    last_size_change_time: float = 0.0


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
        emissions require at least a 1% change or a transferred-data change
        of ``_SIZE_THRESHOLD`` (``_FINALIZING_SIZE_THRESHOLD`` once
        ``percentage >= _FINALIZING_PERCENT``). A change of display message
        always passes (a phase transition such as DOWNLOADING → INSTALLING
        carries the same percentage and byte counts) and an unchanged 0%
        ("Steam has not started yet") is emitted only once.  Repeated
        identical 100% reports are throttled too: the temp-folder probe
        holds 100% for the whole INSTALLING phase, so letting every cycle
        through would spam the UI and the logs.

        The byte-change timestamp is refreshed on every call, even when the
        emission is throttled, so callers can detect a stalled final percent.
        """
        entry = self._entries.get(mod_id)
        now = time.monotonic()
        if entry is None:
            entry = self.entry(mod_id)
            entry.last_seen_size = current_size
            entry.last_size_change_time = now
        else:
            if current_size != entry.last_seen_size:
                entry.last_size_change_time = now
                entry.last_seen_size = current_size
            last_percentage = entry.last_emitted_percentage
            last_size = entry.last_emitted_size
            size_threshold = (
                _FINALIZING_SIZE_THRESHOLD
                if percentage >= _FINALIZING_PERCENT
                else _SIZE_THRESHOLD
            )
            if (
                last_percentage is not None
                and message == entry.message
                and abs(percentage - last_percentage) < 1
                and abs(current_size - last_size) < size_threshold
            ):
                return None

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
        entry = self.entry(mod_id)
        entry.completed = True
        entry.finalizing = False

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

    def _counted_entries(
        self, active_ids: Collection[str]
    ) -> list[ModProgressEntry | None]:
        """Entries contributing to the global progress, in batch order.

        Active mods without a reported entry count as ``None`` (0%); errored
        mods are excluded; completed mods keep counting as 100% even after
        their cell widget is removed.
        """
        counted: list[ModProgressEntry | None] = []
        for mod_id in active_ids:
            entry = self._entries.get(mod_id)
            if entry is not None and entry.is_error:
                continue
            counted.append(entry)
        active = set(active_ids)
        for mod_id, entry in self._entries.items():
            if entry.completed and not entry.is_error and mod_id not in active:
                counted.append(entry)
        return counted

    @staticmethod
    def _mean_percent(counted: list[ModProgressEntry | None]) -> int:
        """Unweighted mean of per-mod percentages over ``counted``."""
        total = 0
        for entry in counted:
            if entry is None:
                continue
            if entry.completed:
                total += _PERCENT_MAX
            else:
                total += max(0, min(_PERCENT_MAX, entry.percentage))
        return int(total / len(counted))

    def global_average(self, active_ids: Collection[str]) -> int | None:
        """Mean progress over the batch, or ``None`` when nothing counts."""
        counted = self._counted_entries(active_ids)
        if not counted:
            return None
        return self._mean_percent(counted)

    def global_progress(self, active_ids: Collection[str]) -> int | None:
        """Batch progress weighted by downloaded bytes.

        Mods have wildly different sizes, so an unweighted mean of
        percentages overstates progress while a large mod still downloads.
        When every counted mod reports a known total size, the result is
        ``sum(downloaded) / sum(total)``; otherwise it falls back to the
        per-mod mean.
        """
        counted = self._counted_entries(active_ids)
        if not counted:
            return None
        if all(entry is not None and entry.total_size > 0 for entry in counted):
            downloaded = sum(
                (
                    entry.total_size
                    if entry.completed
                    else min(max(entry.current_size, 0), entry.total_size)
                )
                for entry in counted
                if entry is not None
            )
            total_bytes = sum(entry.total_size for entry in counted if entry)
            return int(downloaded * _PERCENT_MAX / total_bytes)
        return self._mean_percent(counted)
