#!/usr/bin/env python3
"""
Comprehensive map listing script for DayZQt.

This script fetches and analyzes map data from multiple APIs:
- DayZSALauncher API (dzsa)
- Steam API (steam)
- BattleMetrics API (battlemetrics)

It provides a unified view of all maps available across these sources,
with statistics and categorization for better understanding of the
DayZ server ecosystem.
"""

import argparse
import json
import logging
import os
import sys
from datetime import datetime
from pathlib import Path
from typing import Any

# Add project root to path for imports
sys.path.insert(0, str(Path(__file__).parent.parent.parent))

from core.config.app_config import AppConfig
from core.config.default_config import DefaultConfig

# Add the project root to the python path
sys.path.append(os.path.abspath(os.path.join(os.path.dirname(__file__), "../..")))

from PyQt6.QtCore import QObject
from PyQt6.QtCore import pyqtSignal as Signal

from core.async_runtime import async_runtime
from core.interfaces.infrastructure_interfaces import (
    ICacheService,
    IPreferencesController,
)
from core.interfaces.server_interfaces import (
    IBattleMetricsAPIClientAsync,
    IBattleMetricsResponseParser,
)
from core.services.cache.servers_cache_service import ServersCacheService
from core.services.infra.secure_config_storage import SecureConfigStorage
from core.services.map_filter_service import MapFilterService
from core.services.servers.battlemetrics_server_source import (
    BattleMetricsServerSource,
)
from core.services.servers.dayz_sa_launcher_server_source import (
    DayZSALauncherServerSource,
)
from core.services.servers.steam_api_server_source import (
    SteamAPIServerSource,
)
from core.types.server import Server


def get_map_filter_service() -> MapFilterService:
    """Return a fresh MapFilterService instance.

    The script only needs its normalization and official-maps data.
    """
    return MapFilterService()


class MockSignals(QObject):
    config_saved = Signal()


# Mock interfaces for dependencies
class MockPreferencesController(IPreferencesController):
    def __init__(self) -> None:
        self._signals = MockSignals()
        self._secure_storage: SecureConfigStorage | None = None

    @property
    def config_saved(self) -> Any:
        return self._signals.config_saved

    def _get_secure_key(self, key: str) -> str | None:
        """Read a sensitive value from the app's secure storage."""
        if self._secure_storage is None:
            try:
                self._secure_storage = SecureConfigStorage(
                    AppConfig.get_user_config_dir()
                )
            except Exception:
                return None
        try:
            return self._secure_storage.get_secure_value(key)
        except Exception:
            return None

    def get(self, key: str, default: Any = None) -> Any:
        # Default preferences for API keys and cache settings
        if key == "server_cache_enabled":
            return False  # Disable cache for fresh data
        elif key == "server_cache_ttl":
            return 300  # 5 minutes
        elif key == "steam_api_key":
            return os.getenv("STEAM_API_KEY") or self._get_secure_key("steam_api_key")
        elif key == "battlemetrics_api_key":
            return os.getenv("BATTLEMETRICS_API_KEY") or self._get_secure_key(
                "battlemetrics_api_key"
            )
        return default

    def set(self, key: str, value: Any) -> None:
        pass

    def save_config(self) -> bool:
        self.config_saved.emit()
        return True

    def get_all(self) -> dict[str, Any]:
        return {}

    def get_config(self) -> dict[str, Any]:
        return {}

    def mark_first_run_shown(self) -> None:
        pass


class MockBattleMetricsAPIClient(IBattleMetricsAPIClientAsync):
    def __init__(self, api_key: str | None = None) -> None:
        self._api_key = api_key

    @property
    def api_key(self) -> str:
        return self._api_key or ""

    @property
    def subscription_blocked(self) -> bool:
        return False

    def make_request(self, url: str, params: dict[str, str] | None = None) -> Any:
        import requests

        headers = {}
        if self._api_key:
            headers["Authorization"] = f"Bearer {self._api_key}"

        response = requests.get(
            url,
            params=params,
            headers=headers,
            timeout=DefaultConfig.HTTP_REQUEST_TIMEOUT,
        )
        response.raise_for_status()
        return response

    async def make_request_async(
        self, url: str, params: dict[str, Any] | None = None
    ) -> dict[str, Any]:
        """Async version - returns parsed JSON data directly."""
        response = self.make_request(url, params)
        data = response.json()
        assert isinstance(data, dict), "API response must be a dictionary"
        return data

    async def get_server_details_by_ip(
        self, ip: str, port: int, server_name: str | None = None
    ) -> dict[str, Any] | None:
        """Mock version of get_server_details_by_ip."""
        return None

    async def test_api_key_async(self) -> bool:
        """Async version of test_api_key."""
        return self.test_api_key()

    def test_api_key(self) -> bool:
        if not self._api_key:
            return False
        try:
            # Simple test request
            import requests

            headers = {"Authorization": f"Bearer {self._api_key}"}
            response = requests.get(
                "https://api.battlemetrics.com/identity", headers=headers, timeout=10
            )
            return response.status_code == 200
        except Exception as e:
            logging.error(f"BattleMetrics API key test failed: {e}")
            return False


class MockBattleMetricsResponseParser(IBattleMetricsResponseParser):
    def parse_server_data(
        self, server_data: dict[str, Any], included_data: list[dict[str, Any]]
    ) -> Server | None:
        """
        Parses the server data from a BattleMetrics API response.
        The map name is located in server_data['attributes']['details']['map'].
        """
        attributes = server_data.get("attributes", {})
        ip = attributes.get("ip")
        port = attributes.get("port")
        if not ip or not port:
            return None

        # Correct location for the map name
        details = attributes.get("details", {})
        map_name = details.get("map")

        server_info = {
            "id": server_data.get("id"),
            "name": attributes.get("name", ""),
            "ip": ip,
            "port": port,
            "players": attributes.get("players", 0),
            "maxPlayers": attributes.get("maxPlayers", 0),
            "map": map_name or "",
            "version": attributes.get("version", ""),
            "country": attributes.get("country", ""),
        }
        return Server(server_info)


def fetch_maps_from_dzsa(
    cache_service: ICacheService, preferences: IPreferencesController
) -> tuple[set[str], int]:
    """Fetch maps from DayZSALauncher API."""
    print("Fetching maps from DayZSALauncher API...")

    server_source = DayZSALauncherServerSource(cache_service, preferences)

    all_maps: set[str] = set()
    total_servers: int = 0

    try:
        for batch in server_source.get_servers_paginated(force_refresh=True):
            total_servers += len(batch)
            for server in batch:
                map_name = server.get("map")
                if map_name:
                    all_maps.add(map_name)
    except Exception as e:
        print(f"Error fetching from DayZSALauncher: {e}")

    return all_maps, total_servers


def fetch_maps_from_steam(
    cache_service: ICacheService, preferences: IPreferencesController
) -> tuple[set[str], int]:
    """Fetch maps from Steam API."""
    print("Fetching maps from Steam API...")

    # Check if Steam API key is available
    steam_api_key = preferences.get("steam_api_key")
    if not steam_api_key:
        print("Steam API key not found. Skipping Steam API fetch.")
        return set(), 0

    # Create mock cache service for Steam (not used in this context)
    from core.interfaces.infrastructure_interfaces import ICacheService

    class MockCacheService(ICacheService):
        def get_domain(
            self,
            domain: str,
            key: str,
            include_expired: bool = False,
            delete_expired: bool = False,
        ) -> Any | None:
            return None

        def set_domain(
            self,
            domain: str,
            key: str,
            value: Any,
            ttl: int | None = None,
            auto_save: bool = True,
        ) -> None:
            pass

        def clear_domain(self, domain: str) -> None:
            pass

        def clear_all(self) -> None:
            pass

        def get(self, key: str) -> Any | None:
            return None

        def set(self, key: str, value: Any, ttl: int | None = None) -> None:
            pass

        def delete(self, key: str) -> None:
            return None

        def get_many_domain(
            self,
            domain: str,
            keys: list[str],
            include_expired: bool = False,
            delete_expired: bool = True,
        ) -> dict[str, Any]:
            return {}

        def set_many(
            self, domain: str, items: dict[str, Any], ttl: int | None = None
        ) -> None:
            pass

        def delete_domain(self, domain: str, key: str) -> None:
            pass

        def save_domain(self, domain: str) -> None:
            pass

        def get_cache_age(self, cache_key: str) -> int | None:
            return None

        def get_domain_stats(self, domain: str) -> dict[str, Any]:
            return {}

        def get_cache_stats(self) -> dict[str, Any]:
            return {}

        def configure_domain(self, domain: str, config: Any) -> None:
            pass

        def cleanup_all_domains(
            self,
        ) -> int:
            return 0

    server_source = SteamAPIServerSource(
        cache_service=MockCacheService(),
        preferences_controller=preferences,
        favorites_store=None,
    )

    all_maps: set[str] = set()
    total_servers: int = 0

    try:
        for batch in server_source.get_servers_paginated(force_refresh=True):
            total_servers += len(batch)
            for server in batch:
                map_name = server.get("map")
                if map_name:
                    all_maps.add(map_name)
    except Exception as e:
        print(f"Error fetching from Steam API: {e}")

    return all_maps, total_servers


def fetch_maps_from_battlemetrics(
    cache_service: ICacheService, preferences: IPreferencesController
) -> tuple[set[str], int]:
    """Fetch maps from BattleMetrics API."""
    print("Fetching maps from BattleMetrics API...")

    # Check if BattleMetrics API key is available
    battlemetrics_api_key = preferences.get("battlemetrics_api_key")
    if not battlemetrics_api_key:
        print("BattleMetrics API key not found. Skipping BattleMetrics API fetch.")
        return set(), 0

    api_client = MockBattleMetricsAPIClient(battlemetrics_api_key)
    response_parser = MockBattleMetricsResponseParser()

    server_source = BattleMetricsServerSource(
        api_client=api_client,
        response_parser=response_parser,
        cache_service=cache_service,
        preferences_controller=preferences,
    )

    all_maps: set[str] = set()
    total_servers: int = 0

    try:
        print("Starting BattleMetrics server fetch...")
        for batch in server_source.get_servers_paginated(force_refresh=True):
            total_servers += len(batch)
            for server in batch:
                map_name = server.get("map")
                if map_name and map_name.lower() != "unknown":
                    all_maps.add(map_name)

    except Exception as e:
        print(f"Error fetching from BattleMetrics: {e}")

    print(
        f"BattleMetrics fetch completed. Found {len(all_maps)} unique maps from {total_servers} servers"
    )
    return all_maps, total_servers


def analyze_maps(
    all_maps_data: dict[str, set[str]], all_server_counts: dict[str, int]
) -> dict[str, Any]:
    """Analyze maps across all APIs."""
    # Combine all maps
    all_unique_maps: set[str] = set()
    for maps in all_maps_data.values():
        all_unique_maps.update(maps)

    # Count maps per API
    api_map_counts = {api: len(maps) for api, maps in all_maps_data.items()}

    # Find maps unique to each API
    unique_maps = {}
    for api, maps in all_maps_data.items():
        other_maps = set()
        for other_api, other_api_maps in all_maps_data.items():
            if other_api != api:
                other_maps.update(other_api_maps)
        unique_maps[api] = maps - other_maps

    # Find maps common to all APIs
    common_maps = set.intersection(*all_maps_data.values()) if all_maps_data else set()

    # Categorize maps
    map_categories = categorize_maps(all_unique_maps)

    return {
        "total_unique_maps": len(all_unique_maps),
        "api_map_counts": api_map_counts,
        "unique_maps": {api: sorted(list(maps)) for api, maps in unique_maps.items()},
        "common_maps": sorted(list(common_maps)),
        "map_categories": map_categories,
        "server_counts": all_server_counts,
        "all_maps": sorted(list(all_unique_maps)),
    }


def categorize_maps(maps: set[str]) -> dict[str, list[str]]:
    """Categorize maps into official, popular, and other."""
    service = get_map_filter_service()
    official_maps = service.official_maps

    popular_maps = ["ChernarusPlus", "Namalsk", "Enoch"]

    categorized: dict[str, list[str]] = {
        "official": [],
        "popular": [],
        "community": [],
        "unknown": [],
    }

    service = get_map_filter_service()
    for map_name in maps:
        # Normalize the map name before checking against official/popular lists
        normalized_map = service.normalize_map_name(map_name)

        # Check official maps
        if normalized_map in official_maps:
            categorized["official"].append(map_name)
        # Check popular maps
        elif normalized_map in popular_maps:
            categorized["popular"].append(map_name)
        # Check for community indicators
        elif any(
            indicator in map_name.lower()
            for indicator in ["mod", "custom", "community"]
        ):
            categorized["community"].append(map_name)
        else:
            categorized["unknown"].append(map_name)

    # Sort each category
    for category in categorized:
        categorized[category].sort()

    return categorized


def generate_map_filter_constants(maps: set[str]) -> dict[str, Any]:
    """Generate constants for map filtering."""
    service = get_map_filter_service()

    # Normalize map names to get a unique set of display names.
    # Iterate in sorted order so the generated file is deterministic.
    normalized_maps = {}
    for map_name in sorted(maps):
        normalized = service.normalize_map_name(map_name)
        if normalized not in normalized_maps:
            normalized_maps[normalized] = map_name

    # Create filter options from the unique normalized maps
    filter_options = []
    for normalized, display in normalized_maps.items():
        filter_options.append((display, normalized))

    # Create normalization mappings for all found map names
    normalization_mappings = {}
    for map_name in maps:
        normalized = service.normalize_map_name(map_name)
        normalization_mappings[map_name] = normalized

    # Define excluded maps (development/test maps)
    excluded_maps = {"null", "test", "dev", "development", "beta", "alpha", "sandbox"}

    official_maps_set = set(service.official_maps)

    # Separate official maps to display them first in the list
    official_list = []
    other_list = []
    for option in filter_options:
        # option is a tuple: (display_name, normalized_name)
        normalized_name = option[1]
        if normalized_name in official_maps_set:
            official_list.append(option)
        else:
            other_list.append(option)

    # Sort both lists alphabetically by display name
    official_list.sort()
    other_list.sort()

    # Start with the "All Maps" option
    final_options = [("All Maps", "")]

    # Add the sorted official maps
    final_options.extend(official_list)

    # Add a separator and the other maps if both lists have content
    if official_list and other_list:
        final_options.append(("──────────", ""))
        final_options.extend(other_list)
    else:
        final_options.extend(other_list)

    return {
        "MAP_FILTER_OPTIONS": final_options,
        "MAP_NORMALIZATION": normalization_mappings,
        "EXCLUDED_MAPS": excluded_maps,
        "OFFICIAL_MAPS": official_maps_set,
    }


def save_analysis_report(analysis: dict[str, Any], output_file: Path) -> None:
    """Save analysis report to file."""
    with open(output_file, "w", encoding="utf-8") as f:
        f.write("# DayZ Map Analysis Report\n\n")
        f.write("Generated from multiple API sources\n")
        f.write(f"Total unique maps found: {analysis['total_unique_maps']}\n\n")

        f.write("## API Coverage\n\n")
        for api, count in analysis["api_map_counts"].items():
            f.write(f"- {api}: {count} maps\n")
        f.write("\n")

        f.write("## Map Categories\n\n")
        for category, maps in analysis["map_categories"].items():
            f.write(f"### {category.title()}\n\n")
            for map_name in maps:
                f.write(f"- {map_name}\n")
            f.write("\n")

        f.write("## Server Counts\n\n")
        for api, count in analysis["server_counts"].items():
            f.write(f"- {api}: {count} servers\n")
        f.write("\n")

        f.write("## All Maps\n\n")
        for map_name in analysis["all_maps"]:
            f.write(f"- {map_name}\n")


def _format_string(value: str) -> str:
    """Return a double-quoted Python string literal for the given value."""
    return json.dumps(value, ensure_ascii=False)


def save_map_constants(constants: dict[str, Any], output_file: Path) -> None:
    """Save map constants to a Python file matching core/constants style."""
    with open(output_file, "w", encoding="utf-8") as f:
        f.write(
            '"""Map Filter Constants - DayZ Map Options.\n\n'
            "This module provides comprehensive map filter constants for DayZQt\n"
            "server browser. It includes all available maps for filtering, "
            "normalization\n"
            "mappings for consistent map name handling, and lists of official "
            "and excluded maps.\n\n"
            "Constants:\n"
            "    MAP_FILTER_OPTIONS: List of (display_name, filter_value) "
            "tuples for UI dropdown.\n"
            "    MAP_NORMALIZATION: Dictionary mapping map names to canonical "
            "names.\n"
            "    EXCLUDED_MAPS: Set of map names to exclude from filtering "
            "(dev/test maps).\n"
            "    OFFICIAL_MAPS: Set of officially supported DayZ maps.\n"
            '"""\n\n'
        )
        f.write(
            "# Generated by scripts/list_maps/list_maps_from_all_apis.py on "
            f"{datetime.now().date().isoformat()}\n\n"
        )

        # Write filter options
        f.write("MAP_FILTER_OPTIONS: list[tuple[str, str]] = [\n")
        for display, internal in constants["MAP_FILTER_OPTIONS"]:
            f.write(f"    ({_format_string(display)}, {_format_string(internal)}),\n")
        f.write("]\n\n")

        # Write normalization mappings (sorted for deterministic output)
        f.write("MAP_NORMALIZATION: dict[str, str] = {\n")
        for original, normalized in sorted(constants["MAP_NORMALIZATION"].items()):
            f.write(f"    {_format_string(original)}: {_format_string(normalized)},\n")
        f.write("}\n\n")

        # Write excluded maps
        f.write("EXCLUDED_MAPS: set[str] = {\n")
        for excluded in sorted(constants["EXCLUDED_MAPS"]):
            f.write(f"    {_format_string(excluded)},\n")
        f.write("}\n\n")

        # Write official maps
        f.write("OFFICIAL_MAPS: set[str] = {\n")
        for official in sorted(constants["OFFICIAL_MAPS"]):
            f.write(f"    {_format_string(official)},\n")
        f.write("}\n")


def main() -> None:
    """Main function."""
    parser = argparse.ArgumentParser(
        description="Fetch and analyze DayZ maps from multiple APIs"
    )
    parser.add_argument(
        "--apis",
        nargs="+",
        choices=["dzsa", "steam", "battlemetrics"],
        default=["dzsa"],
        help="APIs to fetch from",
    )
    parser.add_argument(
        "--output-dir", type=str, default=".", help="Output directory for reports"
    )
    parser.add_argument(
        "--constants-output",
        type=str,
        default=None,
        help="Path for the generated map_filter_constants.py "
        "(default: core/constants/map_filter_constants.py)",
    )
    parser.add_argument(
        "--format",
        choices=["json", "markdown", "both"],
        default="both",
        help="Output format for analysis",
    )

    args = parser.parse_args()

    logging.basicConfig(
        level=logging.INFO, format="%(asctime)s - %(levelname)s - %(message)s"
    )

    # Initialize dependencies
    cache_dir = Path("./temp_cache")
    cache_service = ServersCacheService(cache_dir)
    preferences = MockPreferencesController()

    # Server sources submit async work to the shared AsyncRuntime sidecar
    async_runtime.start()

    print("Starting comprehensive DayZ map analysis...")
    print(f"Fetching from APIs: {', '.join(args.apis)}")

    # Fetch maps from selected APIs
    all_maps_data = {}
    all_server_counts = {}

    if "dzsa" in args.apis:
        maps, count = fetch_maps_from_dzsa(cache_service, preferences)
        all_maps_data["dzsa"] = maps
        all_server_counts["dzsa"] = count

    if "steam" in args.apis:
        maps, count = fetch_maps_from_steam(cache_service, preferences)
        all_maps_data["steam"] = maps
        all_server_counts["steam"] = count

    if "battlemetrics" in args.apis:
        maps, count = fetch_maps_from_battlemetrics(cache_service, preferences)
        all_maps_data["battlemetrics"] = maps
        all_server_counts["battlemetrics"] = count

    # Analyze results
    print("\nAnalyzing map data...")
    analysis = analyze_maps(all_maps_data, all_server_counts)

    if not analysis["all_maps"]:
        print(
            "ERROR: no map data collected from any API; "
            "map_filter_constants.py left unchanged."
        )
        sys.exit(1)

    # Generate constants
    print("Generating map filter constants...")
    constants = generate_map_filter_constants(set(analysis["all_maps"]))

    # Save results
    output_dir = Path(args.output_dir)
    output_dir.mkdir(parents=True, exist_ok=True)

    if args.format in ["markdown", "both"]:
        report_file = output_dir / "map_analysis_report.md"
        save_analysis_report(analysis, report_file)
        print(f"Analysis report saved to: {report_file}")

    if args.format in ["json", "both"]:
        json_file = output_dir / "map_analysis.json"
        with open(json_file, "w", encoding="utf-8") as f:
            json.dump(analysis, f, indent=2, ensure_ascii=False)
        print(f"Analysis data saved to: {json_file}")

    # Save constants (default target: the file consumed by MapFilterService)
    if args.constants_output:
        constants_file = Path(args.constants_output)
    else:
        constants_file = (
            Path(__file__).resolve().parents[2]
            / "core"
            / "constants"
            / "map_filter_constants.py"
        )
    constants_file.parent.mkdir(parents=True, exist_ok=True)
    save_map_constants(constants, constants_file)
    print(f"Map filter constants saved to: {constants_file}")

    # Print summary
    print("\n=== SUMMARY ===")
    print(f"Total unique maps found: {analysis['total_unique_maps']}")
    print("API coverage:")
    for api, count in analysis["api_map_counts"].items():
        print(f"  - {api}: {count} maps")
    print(f"Common maps across all APIs: {len(analysis['common_maps'])}")
    print(f"Official maps: {len(analysis['map_categories']['official'])}")
    print(f"Popular maps: {len(analysis['map_categories']['popular'])}")
    print(f"Community maps: {len(analysis['map_categories']['community'])}")

    async_runtime.stop()


if __name__ == "__main__":
    main()
