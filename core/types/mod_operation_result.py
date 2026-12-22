"""Core dataclasses for mod operation results and trackers.

These types replace loose tuples and bare lists previously used to propagate
mod operation outcomes across the controller and the GUI, providing a single
source of truth and explicit failure semantics.
"""

from __future__ import annotations

from collections.abc import Iterable, Iterator
from dataclasses import dataclass, field


@dataclass(frozen=True)
class ModOperationResult:
    """Result of a mod batch operation (install / update / repair).

    Attributes:
        success_count: Number of mods that were successfully processed.
        fail_count: Number of mods that failed (validation, download, etc.).
        succeeded_ids: Concrete set of mod IDs that succeeded. Use this
            (not the input list) to drive user-facing feedback so that
            partial failures do not advertise failed mods as installed.
        error_code: Non-zero for global errors (e.g. -1 for insufficient
            disk space) that prevented the batch from running.

    """

    success_count: int = 0
    fail_count: int = 0
    succeeded_ids: frozenset[str] = field(default_factory=frozenset)
    error_code: int = 0

    @classmethod
    def from_ids(
        cls,
        requested: Iterable[str],
        succeeded: Iterable[str],
    ) -> ModOperationResult:
        """Build a result from the requested and the actually-succeeded sets."""
        requested_set: set[str] = {str(m) for m in requested}
        succeeded_set: set[str] = {str(m) for m in succeeded} & requested_set
        failed: set[str] = requested_set - succeeded_set
        return cls(
            success_count=len(succeeded_set),
            fail_count=len(failed),
            succeeded_ids=frozenset(succeeded_set),
        )

    @property
    def is_global_error(self) -> bool:
        """True when the entire batch was aborted (e.g. no disk space)."""
        return self.error_code != 0

    @property
    def has_failures(self) -> bool:
        """Return True when at least one mod failed to install."""
        return self.fail_count > 0

    def __bool__(self) -> bool:
        """Truthy when at least one mod was successfully installed."""
        return self.success_count > 0


class InstalledModsTracker:
    """Mutable tracker for mods installed during the current operation.

    Encapsulates the reset / add / iterate lifecycle that was previously
    spread across the widget and ``mod_operations``. Prevents the failure
    mode where a forgotten reset would surface a previous session's mods.
    """

    def __init__(self) -> None:
        """Initialize the InstalledModsTracker."""
        self._mods: list[str] = []

    def reset(self) -> None:
        """Forget every recorded mod. Call at the start of a new operation."""
        self._mods = []

    def add(self, mod_id: str) -> None:
        """Record a single successfully installed mod (idempotent)."""
        if not isinstance(mod_id, str):  # pyright: ignore[reportUnnecessaryIsInstance]
            raise TypeError(f"mod_id must be str, got {type(mod_id).__name__}")
        if mod_id not in self._mods:
            self._mods.append(mod_id)

    def extend(self, mod_ids: Iterable[str]) -> None:
        """Record multiple mods at once."""
        for mod_id in mod_ids:
            self.add(mod_id)

    def as_list(self) -> list[str]:
        """Snapshot of the currently tracked mods, in insertion order."""
        return list(self._mods)

    def __bool__(self) -> bool:
        """Return True when at least one mod was successfully installed."""
        return bool(self._mods)

    def __len__(self) -> int:
        """Return the number of currently tracked mods."""
        return len(self._mods)

    def __iter__(self) -> Iterator[str]:
        """Iterate over the tracked mod IDs in insertion order."""
        return iter(self._mods)

    def __contains__(self, mod_id: object) -> bool:
        """Return True when the given mod ID is tracked."""
        return str(mod_id) in self._mods
