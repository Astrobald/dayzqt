"""Pure mod-state helpers shared by the mod list widget and core services.

These helpers operate only on plain mod dictionaries so they can be unit-tested
independently of the Qt widget layer and reused by non-GUI callers.

"""

from __future__ import annotations

from typing import Any

from core.types.mod_status import MOD_STATUS_ACTIONS, ModStatus

__all__ = [
    "compute_overall_mod_status",
    "filter_mods_by_text",
    "find_stale_cached_mods",
    "get_mod_timestamp",
    "get_mods_needing",
    "has_version_warnings",
]


def get_mod_timestamp(mod: dict[str, Any]) -> int:
    """Safely extract the Workshop update timestamp from mod data.

    Args:
        mod: Mod dictionary possibly containing a ``time_updated`` field.

    Returns:
        The update timestamp as an integer, or ``0`` when the field is
        absent or cannot be parsed as an integer.
    """
    try:
        return int(mod.get("time_updated") or 0)
    except (ValueError, TypeError):
        return 0


def get_mods_needing(mods: list[dict[str, Any]], status_value: str) -> list[str]:
    """Return the mod IDs whose ``status`` equals ``status_value``.

    Args:
        mods: List of mod dictionaries holding ``mod_id`` and ``status`` keys.
        status_value: Status string to match (e.g. ``"not_installed"``).

    Returns:
        The matching mod IDs coerced to strings, in list order. Mods without a
        ``mod_id`` are skipped.
    """
    return [
        str(mod.get("mod_id"))
        for mod in mods
        if mod.get("status") == status_value and mod.get("mod_id") is not None
    ]


def filter_mods_by_text(mods: list[dict[str, Any]], query: str) -> list[dict[str, Any]]:
    """Filter mods by a case-insensitive match on ``mod_name`` or ``mod_id``.

    Args:
        mods: List of mod dictionaries.
        query: Search text entered by the user.

    Returns:
        A new list containing the matching mods. An empty (or whitespace-only)
        query returns a copy of all mods.
    """
    term = query.strip().lower()
    if not term:
        return list(mods)
    return [
        mod
        for mod in mods
        if term in str(mod.get("mod_name", "")).lower()
        or term in str(mod.get("mod_id", "")).lower()
    ]


def compute_overall_mod_status(mods: list[dict[str, Any]]) -> str:
    """Return the aggregate mod action for a mod list.

    Maps each mod status to an action via ``MOD_STATUS_ACTIONS`` and returns the
    worst action among all mods: ``install`` > ``update`` > ``ready``. When both
    an install and an update are needed, ``install_and_update`` is returned.

    Args:
        mods: List of mod dictionaries holding a ``status`` key.

    Returns:
        One of ``install``, ``update``, ``install_and_update`` or ``ready``.
    """
    has_install = False
    has_update = False
    for mod in mods:
        action = MOD_STATUS_ACTIONS.get(mod.get("status", ""), "ready")
        if action == "install":
            has_install = True
        elif action == "update":
            has_update = True
    if has_install and has_update:
        return "install_and_update"
    if has_install:
        return "install"
    if has_update:
        return "update"
    return "ready"


def has_version_warnings(mods: list[dict[str, Any]]) -> bool:
    """Return ``True`` when at least one mod has a version warning.

    Args:
        mods: List of mod dictionaries holding a ``status`` key.

    Returns:
        ``True`` if any mod status equals ``ModStatus.VERSION_WARNING.value``.
    """
    return any(mod.get("status") == ModStatus.VERSION_WARNING.value for mod in mods)


def find_stale_cached_mods(
    mod_ids: list[str],
    mod_details: dict[str, Any],
    local_timestamps: dict[str, int],
    installed_mods: set[str],
) -> list[str]:
    """Find mods whose cached ``time_updated`` may be stale.

    A cached ``time_updated`` is potentially stale when it equals the local
    timestamp: the mod was up-to-date when the cache was written, but the
    Workshop item may have been updated since then.

    Args:
        mod_ids: All mod IDs being checked.
        mod_details: Cached mod details (may be partially populated).
        local_timestamps: Local timestamp cache from workshop_versions.txt.
        installed_mods: Set of mod IDs physically installed on disk.

    Returns:
        List of mod IDs that should be re-fetched to verify freshness.
    """
    stale: list[str] = []
    for mod_id in mod_ids:
        if mod_id not in installed_mods:
            continue
        cached_details = mod_details.get(mod_id)
        if not cached_details:
            continue
        try:
            cached_ts = int(cached_details.get("time_updated", 0))
        except (ValueError, TypeError):
            continue
        local_ts = int(local_timestamps.get(mod_id, 0))
        if cached_ts > 0 and local_ts == cached_ts:
            stale.append(mod_id)
    return stale
