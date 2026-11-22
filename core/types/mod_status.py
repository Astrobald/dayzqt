"""Mod install-status domain type shared by the core and GUI layers.

Defines the canonical ``ModStatus`` enum and the mapping from each status to
the UI action it implies (``install``, ``update`` or ``ready``). The
install-time validator guarantees the mapping can never silently fall back to
``ready`` when a new status is introduced.
"""

from __future__ import annotations

from enum import Enum
from typing import Final

__all__ = [
    "MOD_STATUS_ACTIONS",
    "ModStatus",
    "validate_mod_status_actions",
]


class ModStatus(Enum):
    """Mod installation status enumeration."""

    INSTALLED = "installed"
    NOT_INSTALLED = "not_installed"
    NEEDS_UPDATE = "needs_update"
    VERSION_WARNING = "version_warning"
    UNKNOWN = "unknown"


#: Single source of truth for the action required by each ``ModStatus``.
#:
#: - ``installed`` / ``unknown`` / ``version_warning`` -> ``ready``
#: - ``needs_update`` -> ``update``
#: - ``not_installed`` -> ``install``
MOD_STATUS_ACTIONS: Final[dict[str, str]] = {
    ModStatus.NOT_INSTALLED.value: "install",
    ModStatus.NEEDS_UPDATE.value: "update",
    ModStatus.VERSION_WARNING.value: "ready",
    ModStatus.INSTALLED.value: "ready",
    ModStatus.UNKNOWN.value: "ready",
}


def validate_mod_status_actions() -> None:
    """Fail loudly if ``MOD_STATUS_ACTIONS`` drifts from ``ModStatus``.

    Without this guard, adding a status (e.g. ``REPAIR_REQUIRED``) and
    forgetting to map it would silently enable the Play button for a server
    whose mods cannot be launched.
    """
    missing = sorted(
        member.value for member in ModStatus if member.value not in MOD_STATUS_ACTIONS
    )
    if missing:
        raise RuntimeError(
            f"ModStatus value(s) {missing} have no entry in MOD_STATUS_ACTIONS "
            "(core/types/mod_status.py). Map each new status to an action "
            "('install', 'update' or 'ready')."
        )


validate_mod_status_actions()
