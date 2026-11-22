"""Mod Filter Service Module.

This module provides functionality to filter DayZ servers based on the mods they use,
allowing users to find servers running specific mods or mod combinations.

Classes:
    ModFilterService: Service for filtering servers by mods.

Functions:
    get_mod_filter_service: Get the global mod filter service instance.
    reset_mod_filter_service: Reset the global mod filter service instance.

Features:
    - Filter by mod name (partial matching, case-insensitive)
    - Filter by Steam Workshop ID (exact matching)
    - Filter servers by mod (single)

"""

from typing import Any


class ModFilterService:
    """Service for filtering servers by mods.

    Provides a method to filter server lists based on mod requirements.
    Matching relies on the mod data already present on each server dict:

    - ``mods`` entries (workshop ID strings, or dicts with
      ``steamWorkshopId``/``name``)
    - ``mod_names`` resolved names
    - ``details.modIds`` workshop IDs

    Name-based matching only produces results for sources that carry mod
    names (e.g. DayZ SALauncher); ID-based matching works for any source
    exposing workshop IDs (e.g. BattleMetrics ``details.modIds`` or
    A2S-probed servers).

    """

    @staticmethod
    def filter_servers_by_mod(
        servers: list[dict[str, Any]], mod_filter: str
    ) -> list[dict[str, Any]]:
        """Filter servers by mod name or workshop ID.

        Matches against:
        - ``mods`` (workshop IDs or name dicts)
        - ``mod_names`` (resolved mod names)
        - ``details.modIds`` (workshop IDs)

        Args:
            servers: List of server dictionaries to filter
            mod_filter: Mod name or workshop ID to filter by

        Returns:
            Filtered list of servers

        """
        if not mod_filter:
            return servers

        mod_filter = mod_filter.strip().lower()
        if not mod_filter:
            return servers

        filtered_servers = []

        for server in servers:
            candidate_names: list[str] = []
            candidate_ids: list[str] = []

            mods_field = server.get("mods")
            if isinstance(mods_field, list):
                for mod in mods_field:
                    if isinstance(mod, dict):
                        wid = str(mod.get("steamWorkshopId", ""))
                        if wid:
                            candidate_ids.append(wid)
                        mod_name = mod.get("name")
                        if mod_name:
                            candidate_names.append(str(mod_name).lower())
                    elif isinstance(mod, str):
                        candidate_ids.append(mod)

            mod_names_field = server.get("mod_names")
            if isinstance(mod_names_field, list):
                for mod_name in mod_names_field:
                    if isinstance(mod_name, str):
                        candidate_names.append(mod_name.lower())

            details = server.get("details")
            if isinstance(details, dict) and isinstance(details.get("modIds"), list):
                for mid in details["modIds"]:
                    candidate_ids.append(str(mid))

            matched = any(cid == mod_filter for cid in candidate_ids) or any(
                mod_filter in name for name in candidate_names
            )
            if matched:
                filtered_servers.append(server)

        return filtered_servers


# Global service instance
mod_filter_service: ModFilterService | None = None


def get_mod_filter_service() -> ModFilterService:
    """Get the global mod filter service instance.

    Returns:
        ModFilterService instance

    """
    global mod_filter_service
    if mod_filter_service is None:
        mod_filter_service = ModFilterService()
    return mod_filter_service


def reset_mod_filter_service() -> None:
    """Reset the global mod filter service instance."""
    global mod_filter_service
    mod_filter_service = None
