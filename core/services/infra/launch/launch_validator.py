"""Game Launch Validator - Validate prerequisites and prepare mods.

This module handles:
- Server address resolution
- Prerequisite validation (Steam, DayZ paths)
- Mod validation and preparation
"""

import asyncio
from collections.abc import Callable
from pathlib import Path
from typing import Any

from core.config.app_config import AppConfig
from core.i18n import _
from core.services.infra.launch.launch_components import is_mod_content_valid
from core.utils.messages import ErrorMessages
from core.utils.safe_logging import get_safe_logger
from core.utils.server_details import details_of

logger = get_safe_logger(__name__)


class LaunchValidator:
    """Validate launch prerequisites and prepare mods."""

    def __init__(
        self,
        server_source: Any,
        steam_service: Any,
        mod_manager: Any,
        mod_metadata_provider: Any,
        workshop_mod_downloader: Any,
        app_id: str,
    ):
        """Initialize the LaunchValidator.

        Args:
            server_source: Service for fetching server data.
            steam_service: Service for Steam operations.
            mod_manager: Service for managing local mods.
            mod_metadata_provider: Provider for mod metadata.
            workshop_mod_downloader: Downloader for workshop mods.
            app_id: Steam App ID whose workshop content is inspected.

        """
        self.server_source = server_source
        self.steam_service = steam_service
        self.mod_manager = mod_manager
        self.mod_metadata_provider = mod_metadata_provider
        self.workshop_mod_downloader = workshop_mod_downloader
        self._app_id = app_id

    def ensure_server_address(self, server_data: dict[str, Any]) -> None:
        """Ensure server_ip and server_port are present in server_data."""
        logger.debug("Ensuring server address is available.")
        server_ip = server_data.get("ip") or server_data.get("server_ip")
        server_port = server_data.get("port") or server_data.get("server_port")

        if server_ip and server_port:
            server_data["server_ip"] = server_ip
            server_data["server_port"] = server_port
            logger.debug(f"Using provided server address: {server_ip}:{server_port}")
            return

        server_id = server_data.get("id") or server_data.get("server_id")
        if not server_id:
            raise KeyError("Server data must contain 'ip' and 'port', or an 'id'.")

        logger.info(f"Fetching details for server ID: {server_id}")
        server_details = self.server_source.get_server_by_id(server_id)
        if not server_details:
            raise RuntimeError(f"Could not retrieve details for server ID: {server_id}")

        server_ip = server_details.get("ip")
        server_port = server_details.get("port")

        if not server_ip or not server_port:
            server_name = server_details.get("name", server_id)
            raise RuntimeError(f"Server IP or Port not found for server: {server_name}")

        server_data["server_ip"] = server_ip
        server_data["server_port"] = server_port
        logger.info(f"Found server address: {server_ip}:{server_port}")

    async def validate_prerequisites(
        self,
        server_data: dict[str, Any],
        status_callback: Callable[[str], None] | None = None,
    ) -> None:
        """Validate server data and prerequisites with detailed logging."""
        logger.info("Checking prerequisites...")
        if status_callback:
            status_callback(_("Checking prerequisites..."))

        if not server_data.get("server_ip") or not server_data.get("server_port"):
            raise ValueError("Server IP and port required")

        steam_library_paths = await self.steam_service.get_steam_library_paths()
        if not steam_library_paths:
            raise RuntimeError("Could not determine Steam library paths.")
        server_data["steam_library_paths"] = steam_library_paths

        if status_callback:
            status_callback(
                _("Steam libraries found: {}").format(len(steam_library_paths))
            )

        workshop_base_path = await self.steam_service.find_workshop_base_path(
            steam_library_paths
        )
        if not workshop_base_path:
            raise RuntimeError(ErrorMessages.STEAM_WORKSHOP_NOT_FOUND)
        server_data["workshop_base_path"] = workshop_base_path

        dayz_game_path = await self.steam_service.find_dayz_game_path(
            steam_library_paths
        )
        if not dayz_game_path:
            raise RuntimeError(ErrorMessages.DAYZ_NOT_FOUND)
        server_data["dayz_game_path"] = dayz_game_path

        prereq_validation = await self.steam_service.validate_dayz_prerequisites(
            dayz_game_path
        )
        if not prereq_validation["valid"]:
            errors = prereq_validation.get("errors", [])
            error_msg = "; ".join(errors)
            raise RuntimeError(
                ErrorMessages.DAYZ_PREREQUISITES_FAILED.format(error=error_msg)
            )

        if status_callback:
            status_callback(_("DayZ game path: {}").format(dayz_game_path))
            status_callback(_("Prerequisites verified"))

        logger.info("Prerequisites check completed successfully")

    @staticmethod
    def get_server_mod_list(server_data: dict[str, Any]) -> list[str]:
        """Extract and validate mod list from server data using multiple sources."""
        from core.services.mods.workshop_api_client import WorkshopAPIClient

        mod_ids: list[str] = []

        raw_mod_ids = details_of(server_data).get("modIds")
        # Only a real list is authoritative: modIds=None (e.g. BattleMetrics
        # passing through an unpopulated field) means "unknown", not "vanilla",
        # so the mods/final_mod_ids fallbacks below must still be tried.
        if isinstance(raw_mod_ids, list):
            mod_ids = [str(mod_id) for mod_id in raw_mod_ids if mod_id is not None]
            logger.info(f"Using details.modIds (server query): {len(mod_ids)} mods")

        elif server_data.get("mods"):
            raw_mods = server_data["mods"]
            if raw_mods and isinstance(raw_mods[0], dict):
                mod_ids = [
                    str(m.get("id", "") or m.get("steamId", ""))
                    for m in raw_mods
                    if m is not None
                ]
            else:
                mod_ids = [str(m) for m in raw_mods if m is not None]
            logger.info(f"Using direct mods array: {len(mod_ids)} mods")

        elif "final_mod_ids" in server_data:
            raw_mod_ids = server_data["final_mod_ids"]
            mod_ids = (
                [str(mod_id) for mod_id in raw_mod_ids if mod_id is not None]
                if raw_mod_ids
                else []
            )
            logger.warning(
                f"Using pre-validated mod list (may be stale): {len(mod_ids)} mods"
            )

        if not mod_ids:
            logger.warning(
                "No mod list found in server data, treating as vanilla server"
            )
            return []

        valid_mod_ids: list[str] = []
        for mod_id in mod_ids:
            is_valid, error_msg = WorkshopAPIClient.validate_mod_id_format(mod_id)
            if is_valid:
                valid_mod_ids.append(mod_id)
            else:
                logger.warning(
                    "Filtering invalid mod ID from server data: %s - %s",
                    mod_id,
                    error_msg,
                )

        if mod_ids and not valid_mod_ids:
            # Every declared ID was filtered out: launching as vanilla
            # would silently drop the server's required mods.
            raise ValueError(f"Server returned only invalid mod IDs: {mod_ids[:5]}")

        return valid_mod_ids

    async def find_missing_and_outdated_mods(
        self,
        mod_ids: list[str],
        workshop_base_path: Path,
        force_validation: bool = False,
        status_callback: Callable[[str], None] | None = None,
    ) -> dict[str, list[str]]:
        """Find mods that are missing or need updates by comparing versions.

        Returns dict with 'missing_mods' and 'outdated_mods' lists.
        """
        # The per-mod filesystem scan is synchronous I/O; run it off the
        # event loop so large mod lists do not stall other coroutines.
        missing_mods = await asyncio.to_thread(
            self._scan_missing_mods, mod_ids, workshop_base_path
        )

        installed_mods = [m for m in mod_ids if m not in missing_mods]
        outdated_mods: list[str] = []
        if installed_mods:
            outdated_mods = await self._check_outdated_mods(
                installed_mods, force_validation, status_callback
            )

        logger.info(
            f"Validation complete: {len(missing_mods)} missing, "
            f"{len(outdated_mods)} outdated"
        )
        return {"missing_mods": missing_mods, "outdated_mods": outdated_mods}

    def _scan_missing_mods(
        self, mod_ids: list[str], workshop_base_path: Path
    ) -> list[str]:
        """Synchronously scan mod directories for missing/invalid content.

        Runs in a worker thread via ``asyncio.to_thread``.
        """
        missing: list[str] = []
        base = (workshop_base_path / "content" / self._app_id).resolve()
        for mod_id in mod_ids:
            mod_path = (base / mod_id).resolve()
            if not mod_path.is_relative_to(base):
                logger.error(
                    "Security Alert: Blocked path traversal attempt for mod %s",
                    mod_id,
                )
                missing.append(mod_id)
                continue
            if not mod_path.exists():
                missing.append(mod_id)
                logger.debug(f"Mod {mod_id}: directory not found")
                continue

            if not is_mod_content_valid(mod_path):
                missing.append(mod_id)
                logger.debug(f"Mod {mod_id}: invalid or empty content")

        return missing

    @staticmethod
    def _load_local_timestamps(versions_file: Path) -> dict[str, int]:
        """Load local mod timestamps from the workshop versions cache file."""
        timestamps: dict[str, int] = {}

        if not versions_file.exists():
            return timestamps

        try:
            with open(versions_file, encoding="utf-8") as f:
                for line in f:
                    line = line.strip()
                    if not line:
                        continue
                    parts = line.split(",")
                    if len(parts) >= 2:
                        try:
                            timestamps[parts[0]] = int(parts[1])
                        except (ValueError, IndexError):
                            continue
        except OSError as e:
            logger.warning(f"Error reading versions file {versions_file}: {e}")

        return timestamps

    async def _check_outdated_mods(
        self,
        mod_ids: list[str],
        force_refresh: bool = False,
        status_callback: Callable[[str], None] | None = None,
    ) -> list[str]:
        """Compare local mod timestamps against remote workshop timestamps.

        When freshness cannot be verified (no provider, fetch failure)
        the installed mods are treated as current and a non-blocking
        status warning is emitted instead of failing quietly.
        """
        if not mod_ids:
            return []

        mod_metadata_provider = self.mod_metadata_provider
        if not mod_metadata_provider and hasattr(
            self.mod_manager, "get_mod_metadata_provider"
        ):
            mod_metadata_provider = self.mod_manager.get_mod_metadata_provider()

        if not mod_metadata_provider:
            logger.warning("No mod metadata provider; skipping outdated check")
            if status_callback:
                status_callback(
                    _("Could not verify mod versions; launching with installed mods")
                )
            return []

        try:
            mod_details = await mod_metadata_provider.get_workshop_mod_details(
                mod_ids, force_refresh=force_refresh
            )
        except (OSError, RuntimeError, ConnectionError, TimeoutError) as e:
            logger.warning(f"Failed to fetch mod details for outdated check: {e}")
            if status_callback:
                status_callback(
                    _("Could not verify mod versions; launching with installed mods")
                )
            return []

        versions_file = AppConfig.get_workshop_versions_path()
        local_timestamps = self._load_local_timestamps(versions_file)

        needs_update: list[str] = []
        for mod_id in mod_ids:
            detail = mod_details.get(mod_id)
            if not isinstance(detail, dict):
                continue
            try:
                remote_timestamp = int(detail.get("time_updated", 0))
            except (TypeError, ValueError):
                remote_timestamp = 0
            try:
                local_timestamp = int(local_timestamps.get(mod_id, 0))
            except (TypeError, ValueError):
                local_timestamp = 0
            if remote_timestamp > local_timestamp:
                needs_update.append(mod_id)

        return needs_update

    async def check_mod_conflicts(self, mod_ids: list[str]) -> dict[str, Any]:
        """Check for mod conflicts before installation.

        Checks for duplicate mod IDs and tag-based conflicts (e.g. overhaul
        vs vanilla, pve vs pvp). Tag-based conflicts are reported as
        warnings but do not block the launch.

        Args:
            mod_ids: List of mod IDs to check.

        Returns:
            Dictionary with 'success', 'message' and 'warnings' keys.
        """
        if not mod_ids:
            return {"success": True, "message": "", "warnings": []}

        seen: dict[str, int] = {}
        for mod_id in mod_ids:
            seen[mod_id] = seen.get(mod_id, 0) + 1

        duplicates = {mod_id: count for mod_id, count in seen.items() if count > 1}
        if duplicates:
            conflict_list = ", ".join(
                f"{mod_id} ({count}x)" for mod_id, count in duplicates.items()
            )
            message = _(
                "Duplicate mods detected: {}. Please remove duplicates before launching."
            ).format(conflict_list)
            logger.warning(message)
            return {"success": False, "message": message, "warnings": []}

        # Tag-based conflict detection (heuristic, non-blocking)
        warnings: list[str] = []
        metadata_provider = self.mod_metadata_provider
        if metadata_provider is not None:
            try:
                mod_metadata = (
                    await metadata_provider.get_workshop_mod_details(
                        mod_ids, force_refresh=False
                    )
                    if hasattr(metadata_provider, "get_workshop_mod_details")
                    else {}
                )
                if mod_metadata:
                    from core.services.mods.mod_business_logic_service.validation_section import (
                        ValidationSection,
                    )

                    conflicts = ValidationSection.detect_mod_conflicts(
                        set(mod_ids), mod_metadata
                    )
                    if conflicts:
                        for mod_id, conflicting_mods in conflicts.items():
                            warning_msg = _(
                                "Potential conflict: mod {} conflicts with {}"
                            ).format(mod_id, ", ".join(conflicting_mods))
                            logger.warning(warning_msg)
                            warnings.append(warning_msg)
            except (OSError, RuntimeError, ValueError, TypeError, KeyError) as e:
                logger.debug(f"Could not check tag-based mod conflicts: {e}")
                warnings.append(_("Could not check mod conflicts; launching anyway"))

        return {"success": True, "message": "", "warnings": warnings}

    def order_mods_for_install(self, mod_ids: list[str]) -> list[str]:
        """Preserve the server-declared mod order, removing duplicates.

        The server's mod list order is the load order for ``-mod=``;
        sorting would silently change override priority between mods.

        Args:
            mod_ids: List of mod IDs to order.

        Returns:
            Unique mod IDs in server-declared order.
        """
        if not mod_ids:
            return []

        seen: set[str] = set()
        unique_ordered: list[str] = []
        for mod_id in mod_ids:
            if mod_id not in seen:
                seen.add(mod_id)
                unique_ordered.append(mod_id)

        return unique_ordered
