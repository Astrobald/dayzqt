"""Map Filter Service Module.

This module provides comprehensive map filtering capabilities for DayZQt,
including normalization of map names, handling of multiple naming variations from
different APIs (DayZSA, Steam, BattleMetrics), and filtering out unpopular or
development maps.

Classes:
    MapFilterService: Service for handling map filtering and normalization.

Functions:
    get_map_filter_service: Get the global map filter service instance.

Note:
    The service uses generated constants from map_filter_constants for
    normalization rules, excluded maps, official maps, and filter options.

"""

import re
from typing import Any

# Import the generated constants
from core.constants.map_filter_constants import (
    EXCLUDED_MAPS,
    MAP_FILTER_OPTIONS,
    MAP_NORMALIZATION,
    OFFICIAL_MAPS,
)


class MapFilterService:
    """Service for handling map filtering and normalization."""

    def __init__(self) -> None:
        """Initialize the MapFilterService."""
        self.map_normalization = MAP_NORMALIZATION
        self.excluded_maps = EXCLUDED_MAPS
        self.official_maps = OFFICIAL_MAPS
        self.filter_options = MAP_FILTER_OPTIONS
        # Create a lowercased version of the normalization map for case-insensitive lookups
        self.lower_map_normalization = {
            key.lower(): value for key, value in self.map_normalization.items()
        }
        # Separator-insensitive lookup: "Chernarus Plus", "Chernarus_Plus"
        # and "ChernarusPlus" all resolve to the same canonical name, while
        # distinct custom maps ("TakistanHardcore") are left untouched.
        self._stripped_map_normalization = {
            re.sub(r"[^a-z0-9]", "", key.lower()): value
            for key, value in self.map_normalization.items()
        }

    def normalize_map_name(self, map_name: str) -> str:
        """Normalize a map name to its canonical form.

        Handles specific naming patterns from different APIs (DayZSA, Steam, BattleMetrics).

        Args:
            map_name: The original map name from server data

        Returns:
            The normalized map name for filtering

        """
        if not map_name:
            return ""

        lower_name = map_name.lower().strip()

        # 1. Check direct case-insensitive mapping
        if lower_name in self.lower_map_normalization:
            return self.lower_map_normalization[lower_name]

        # 2. Check mapping ignoring separators (spaces, underscores, ...)
        stripped_name = re.sub(r"[^a-z0-9]", "", lower_name)
        if stripped_name and stripped_name in self._stripped_map_normalization:
            return self._stripped_map_normalization[stripped_name]

        # 3. Fallback for names that didn't match any mapping
        # Use title case as a default but replace underscores with spaces
        return map_name.title().replace("_", " ")

    def should_include_map(self, map_name: str) -> bool:
        """Determine if a map should be included in filtering.

        Args:
            map_name: The map name to check

        Returns:
            True if the map should be included, False if it should be excluded

        """
        if not map_name:
            return False

        return map_name.lower() not in self.excluded_maps

    @staticmethod
    def _prettify_map_display(name: str) -> str:
        """Clean up raw API names for display.

        Generated display names may be all-lowercase or contain underscores.
        Underscores become spaces and casing is title-cased only when the
        name carries no deliberate casing (acronyms like ``AOCZone`` or
        ``DayZ24`` are preserved).
        """
        if not name:
            return name
        if "_" not in name and name != name.lower():
            return name
        pretty = name.replace("_", " ").strip()
        if pretty == pretty.lower():
            pretty = pretty.title()
        return pretty

    def get_filter_options(self) -> list[tuple[str, str]]:
        """Get the available filter options for the UI.

        Returns:
            List of (display_name, internal_value) tuples

        """
        return [
            (self._prettify_map_display(display_name), internal_value)
            for display_name, internal_value in self.filter_options
        ]

    def get_dynamic_filter_options(
        self, servers: list[dict[str, Any]]
    ) -> list[tuple[str, str]]:
        """Build map filter options from the maps present in server data.

        Official maps are listed first, followed by community maps; both
        groups are sorted by descending server count. Display names reuse
        the curated names from the static filter options when available.

        Args:
            servers: List of server dictionaries

        Returns:
            List of (display_name, internal_value) tuples

        """
        stats = self.get_map_statistics(servers)

        def sort_key(item: tuple[str, int]) -> tuple[bool, int, str]:
            name, count = item
            return (not self.is_official_map(name), -count, name.lower())

        return [
            (self.get_map_display_name(name), name)
            for name, _count in sorted(stats.items(), key=sort_key)
            if name
        ]

    def get_map_display_name(self, normalized_map: str) -> str:
        """Get the display name for a normalized map.

        Args:
            normalized_map: The normalized map name

        Returns:
            Display name for the map

        """
        for display_name, internal_value in self.filter_options:
            if internal_value == normalized_map:
                return self._prettify_map_display(display_name)
        return self._prettify_map_display(normalized_map)

    def get_map_statistics(self, servers: list[dict[str, Any]]) -> dict[str, int]:
        """Get statistics about map usage from server data.

        Args:
            servers: List of server dictionaries

        Returns:
            Dictionary mapping normalized map names to server counts

        """
        map_counts: dict[str, int] = {}
        for server in servers:
            map_name = server.get("map", "")
            if not map_name or not self.should_include_map(map_name):
                continue

            normalized_map = self.normalize_map_name(map_name)
            map_counts[normalized_map] = map_counts.get(normalized_map, 0) + 1

        return map_counts

    def is_official_map(self, map_name: str) -> bool:
        """Check if a map is an official DayZ map.

        Args:
            map_name: The map name to check

        Returns:
            True if the map is official, False otherwise

        """
        normalized_map = self.normalize_map_name(map_name)
        return normalized_map in self.official_maps


# Global instance for easy access
map_filter_service: MapFilterService | None = None


def get_map_filter_service() -> MapFilterService:
    """Get the global map filter service instance."""
    global map_filter_service
    if map_filter_service is None:
        map_filter_service = MapFilterService()
    return map_filter_service
