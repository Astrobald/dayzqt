"""Mod count extraction and formatting utilities."""

from typing import Any

from core.i18n import _, ngettext


def extract_mod_count(server: dict[str, Any]) -> int | None:
    """Extract mod count from server dict with priority ordering.

    Priority:
        1. server["mods"]      — mods list from A2S
        2. server["modIds"]    — top-level mod IDs from A2S
        3. server["details"]["modIds"] — A2S mod IDs from detail dict

    Args:
        server: Server data dictionary.

    Returns:
        The mod count if any mod source is available (0 for vanilla),
        or None if no mod information is present.

    """
    mods = server.get("mods", []) if "mods" in server else None
    mod_ids = server.get("modIds", []) if "modIds" in server else None
    details = server.get("details") if "details" in server else None
    details_mod_ids = details.get("modIds", []) if isinstance(details, dict) else None

    if isinstance(mods, list):
        return len(mods)
    if isinstance(mod_ids, list):
        return len(mod_ids)
    if isinstance(details_mod_ids, list):
        return len(details_mod_ids)
    return None


def format_mod_count_label(count: int | None, source: str = "A2S") -> str:
    """Format mod count for display in a label.

    Args:
        count: The mod count, or None if unknown.
        source: The mod source identifier (e.g. "A2S", "DZSA").

    Returns:
        "N mods (source)" if count > 0, "Vanilla" if count == 0,
        or "-" if count is None.

    """
    if count is None:
        return "-"
    if count > 0:
        return ngettext("%d mod (%s)", "%d mods (%s)", count) % (count, source)
    return _("Vanilla")


def format_mod_count_text(count: int | None) -> str:
    """Format mod count for table cell display.

    Args:
        count: The mod count, or None if unknown.

    Returns:
        str(count) if count is not None, "N/A" otherwise.

    """
    return str(count) if count is not None else _("N/A")
