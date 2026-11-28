"""Game AppID resolution utility.

Provides a single source of truth for resolving the *runtime* Steam Game AppID
that DayZQt should target (workshop content, ACF files, ownership checks, ...).

The DayZ default AppID (``221100``) is exposed as :data:`DefaultConfig.GAME_APP_ID`.
However, an advanced/experimental preference allows targeting another Steam game
that also uses the Workshop. To keep the launcher safe out of the box, the custom
value is **only** honored when the user has explicitly opted in via the
``game_app_id_editable`` flag — otherwise the DayZ default is always returned, so
a stale or manually-edited preference can never leak into the runtime without
intent.

Functions:
    get_game_app_id: Resolve the effective Game AppID from preferences.
"""

from __future__ import annotations

from typing import Any, Protocol

from core.config.default_config import DefaultConfig
from core.utils.safe_logging import get_safe_logger

logger = get_safe_logger(__name__)

#: Preference key for the opt-in flag tied to the experimental "Enable custom
#: Game AppID" checkbox in the Mod settings page.
APP_ID_EDITABLE_PREF = "game_app_id_editable"


class _SupportsGet(Protocol):
    """Minimal protocol for a preferences/config controller."""

    def get(self, key: str, default: Any = None) -> Any: ...


#: Cache of already-resolved AppIDs keyed on the resolved inputs
#: ``(enabled, raw_custom_value)``. The result is a pure function of these
#: inputs, so memoization only suppresses duplicate debug emission — it never
#: changes the value returned. Keying on values (not the controller object)
#: keeps it correct even if the same controller mutates in place (e.g. the user
#: toggling the experimental checkbox), since that yields a different key and is
#: re-resolved + re-logged.
_app_id_cache: dict[tuple[bool, str], str] = {}


def clear_app_id_cache() -> None:
    """Clear the memoized game AppID resolutions."""
    _app_id_cache.clear()


def get_game_app_id(preferences_controller: _SupportsGet | None) -> str:
    """Resolve the effective Steam Game AppID used by the runtime.

    The DayZ AppID (``221100``) is always used unless the user has explicitly
    enabled the experimental custom-AppID option (the ``game_app_id_editable``
    preference is truthy). When enabled, the value stored under
    ``DefaultConfig.GAME_APP_ID`` is honored.

    Args:
        preferences_controller: Object exposing ``get(key, default)`` —
            typically the :class:`IPreferencesController`. Any object with a
            compatible ``get`` is accepted (duck-typed).

    Returns:
        The resolved Game AppID as a string. Always a non-empty string:
            * ``"221100"`` when the option is disabled or unset,
            * the user-configured AppID when the option is enabled.

    """
    default = DefaultConfig.GAME_APP_ID
    prefs = preferences_controller

    if prefs is None:
        logger.debug("No preferences controller; forcing default AppID %s", default)
        return default

    enabled = bool(prefs.get(APP_ID_EDITABLE_PREF, False))
    custom = prefs.get(default, default)
    cache_key = (enabled, str(custom).strip())
    cached = _app_id_cache.get(cache_key)
    if cached is not None:
        return cached

    if not enabled:
        logger.debug("Custom Game AppID disabled; forcing default AppID %s", default)
        _app_id_cache[cache_key] = default
        return default

    app_id = str(custom).strip() or default
    if not app_id.isdigit():
        logger.warning(
            "Custom Game AppID %r is not numeric; falling back to default %s",
            app_id,
            default,
        )
        _app_id_cache[cache_key] = default
        return default

    logger.debug("Using custom Game AppID %s", app_id)
    _app_id_cache[cache_key] = app_id
    return app_id
