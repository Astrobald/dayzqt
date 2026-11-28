"""Immutable events for the ServerModsListWidget actor.

The widget runs a single consumer task that drains an ``asyncio.Queue`` of
these events. All external triggers (cleanup, install, server selection)
post events to the queue instead of launching their own fetch tasks. This
makes concurrent writes to the underlying ``QTableWidget`` structurally
impossible: there is exactly one writer.

The events are frozen dataclasses so they can be safely stored, compared,
and passed across asyncio boundaries without defensive copying.
"""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(frozen=True)
class RefreshEvent:
    """Request to refresh the mod table.

    Attributes:
        mod_ids: Mod IDs to display, in the order they should appear.
        force_refresh: Bypass the metadata cache.
        reason: Human-readable tag for logs (e.g. "server_selected",
            "unused_mods_cleaned", "install_completed").

    """

    mod_ids: tuple[str, ...] = field(default_factory=tuple)
    force_refresh: bool = False
    reason: str = ""

    @classmethod
    def from_list(
        cls,
        mod_ids: list[str],
        force_refresh: bool = False,
        reason: str = "",
    ) -> RefreshEvent:
        """Build a RefreshEvent from a plain list, deduping while preserving order."""
        seen: set[str] = set()
        deduped: list[str] = []
        for mod_id in mod_ids:
            key = str(mod_id)
            if key in seen:
                continue
            seen.add(key)
            deduped.append(key)
        return cls(
            mod_ids=tuple(deduped),
            force_refresh=force_refresh,
            reason=reason,
        )


@dataclass(frozen=True)
class InvalidateEvent:
    """Request to invalidate caches without an immediate refresh.

    Useful when an external service (e.g. cleanup) has changed state and
    we want the next ``RefreshEvent`` to bypass the cache, without forcing
    a refresh right now.
    """

    reason: str = ""
