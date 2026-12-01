"""Pure helpers for favorite server data manipulation.

Qt-free functions operating on plain server dicts: ID extraction,
membership checks, ip:port key derivation, freshness verification and
mod-ID preservation during refresh merges.
"""

from __future__ import annotations

from typing import Any

from core.utils.safe_logging import get_safe_logger

logger = get_safe_logger(__name__)


def extract_server_ids(server: dict[str, Any]) -> set[str]:
    """Extract all possible IDs from a server dict.

    Returns a set of string IDs that can be used to identify the server.
    """
    ids: set[str] = set()

    # Top level IDs
    for key in ("id", "battlemetrics_id", "steam_id"):
        val = server.get(key)
        if val is not None:
            ids.add(str(val))

    # Nested IDs in details
    details = server.get("details")
    if isinstance(details, dict):
        for key in ("steamId", "id"):
            val = details.get(key)
            if val is not None:
                ids.add(str(val))

    return ids


def matches_server_id(server: dict[str, Any], server_id: str) -> bool:
    """Check whether a server dict matches a canonical favorite id.

    The canonical id is ``ip:port`` but API sources use their own id
    schemes (``steam_ip_port``, numeric BattleMetrics ids…), so both
    the ``id`` field and the ``ip:port`` pair are compared.
    """
    if str(server.get("id") or "") == server_id:
        return True
    ip = server.get("ip")
    port = server.get("port")
    return bool(ip and port and f"{ip}:{port}" == server_id)


def exists_by_id(
    fav_id: Any, fav_bm_id: Any, fav_steam_id: Any, current_ids: set[str]
) -> bool:
    """Check if a server exists in the current list by ID."""
    return (
        (fav_id and str(fav_id) in current_ids)
        or (fav_bm_id and str(fav_bm_id) in current_ids)
        or (fav_steam_id and str(fav_steam_id) in current_ids)
    )


def unresolved_key(server: dict[str, Any]) -> str:
    """Return the ip:port key used to match unresolved favorites."""
    ip = server.get("ip")
    port = server.get("port")
    if ip and port:
        return f"{ip}:{port}"
    return str(server.get("id") or "")


def verify_server_consistency(
    fav_server: dict[str, Any],
    fresh_server_data: dict[str, Any],
    server_id: str,
) -> bool:
    """Verify that fresh_server_data corresponds to the expected server.

    Returns True if data is consistent, False otherwise.
    """
    # Check IP:port match if available
    fav_ip = fav_server.get("ip")
    fav_port = fav_server.get("port")
    fresh_ip = fresh_server_data.get("ip")
    fresh_port = fresh_server_data.get("port")

    if (
        fav_ip
        and fav_port
        and fresh_ip
        and fresh_port
        and (fav_ip != fresh_ip or str(fav_port) != str(fresh_port))
    ):
        logger.warning(
            f"Server data mismatch for {server_id}: "
            f"expected {fav_ip}:{fav_port}, got {fresh_ip}:{fresh_port}"
        )
        return False

    return True


def update_with_fresh_data(
    fav_server: dict[str, Any],
    fresh_server_data: dict[str, Any],
    server_id: str,
) -> tuple[dict[str, Any], bool]:
    """Update a favorite server with fresh data, preserving existing mods."""
    updated_fav = fav_server.copy()

    existing_details = fav_server.get("details", {})
    existing_mod_ids = existing_details.get("modIds", [])
    existing_is_modded = fav_server.get("is_modded", False)
    existing_mod_status = fav_server.get("mod_status")

    valid_mod_ids = [
        str(m)
        for m in existing_mod_ids
        if m and str(m) != "modded" and str(m).isdigit()
    ]
    if valid_mod_ids:
        logger.debug(
            f"Preserving {len(valid_mod_ids)} existing mods for server {server_id}"
        )

    fresh_data_clean = fresh_server_data.copy()
    if "id" in fresh_data_clean:
        if str(fresh_data_clean["id"]).isdigit():
            updated_fav["battlemetrics_id"] = fresh_data_clean["id"]
        del fresh_data_clean["id"]

    fresh_details = fresh_data_clean.get("details", {})
    fresh_mod_ids = fresh_details.get("modIds", []) if fresh_details else []

    if not fresh_mod_ids and existing_is_modded and existing_mod_status == "MODDED":
        logger.debug(
            f"Fresh data has no modIds but server is known modded, "
            f"preserving mod status for {server_id}"
        )
        fresh_data_clean["is_modded"] = True
        fresh_data_clean["mod_status"] = "MODDED"

    updated_fav.update(fresh_data_clean)

    if valid_mod_ids:
        restore_mod_ids_to_favorite(
            updated_fav, fresh_server_data, valid_mod_ids, server_id
        )
    elif not fresh_mod_ids and existing_is_modded and existing_mod_status == "MODDED":
        if "details" not in updated_fav:
            updated_fav["details"] = {}
        updated_fav["details"]["modIds"] = []
        logger.debug(f"Preserved modded status for {server_id} with empty modIds")

    return updated_fav, True


def restore_mod_ids_to_favorite(
    updated_fav: dict[str, Any],
    fresh_server_data: dict[str, Any],
    valid_mod_ids: list[str],
    server_id: str,
) -> None:
    """Restore modIds to a favorite server if they were wiped during update.

    Only restores if fresh data has no valid mod IDs, preserving existing
    valid mod IDs when fresh data contains only the "modded" placeholder.
    """
    if "details" not in updated_fav:
        updated_fav["details"] = {}

    fresh_details = fresh_server_data.get("details", {})
    fresh_mod_ids = fresh_details.get("modIds", [])

    # Check if fresh data has only "modded" placeholder (no valid IDs)
    has_valid_mod_ids = any(str(m).isdigit() for m in fresh_mod_ids if m)

    if not has_valid_mod_ids:
        updated_fav["details"]["modIds"] = valid_mod_ids
        logger.debug(
            f"Restored {len(valid_mod_ids)} mods for server {server_id} "
            f"after update (fresh data had only placeholder)"
        )
    else:
        # Fresh data has valid IDs, no need to restore existing IDs
        logger.debug(
            f"Fresh data has valid mod IDs for {server_id}, not restoring "
            f"existing IDs"
        )
