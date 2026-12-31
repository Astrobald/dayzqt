"""Centralized Mod Information Manager.

This module provides a unified interface for handling mod information across
different dialogs and components in DayZQt. It consolidates
common functionality for:

- Mod status checking (installed, needs update, version compatibility)
- Mod metadata retrieval and caching
- Version compatibility warnings
- Installation status verification
- Workshop ID handling

This eliminates code duplication across:
- ModManagementDialog
- SelectedServerWidget
- LaunchProgressDialog
"""

from __future__ import annotations

import contextlib
import time
from collections import OrderedDict
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any

from core.config.app_config import AppConfig
from core.i18n import _
from core.interfaces.mod_interfaces import IModMetadataProvider
from core.interfaces.steam_interfaces import ISteamIntegrationService
from core.types.mod_status import ModStatus
from core.utils.mod_state import find_stale_cached_mods
from core.utils.safe_logging import get_safe_logger
from gui.theme.colors import ThemePalette

if TYPE_CHECKING:
    from core.interfaces.mod_interfaces import IWorkshopModDisplayService

# Create a module-level logger
logger = get_safe_logger(__name__)


#: ``ModStatus`` is defined in and re-exported from
#: :mod:`core.types.mod_status`.
__all__ = [
    "ModInfo",
    "ModInfoManager",
    "ModStatus",
    "ModStatusData",
]


@dataclass
class ModInfo:
    """Comprehensive mod information structure."""

    id: str
    name: str
    status: ModStatus
    is_installed: bool
    needs_update: bool
    version_warning: bool
    status_text: str
    status_color: str
    status_tooltip: str
    description: str | None = None
    preview_url: str | None = None
    total_size: int | None = None
    current_size: int | None = None
    progress: int = 0


@dataclass
class ModStatusData:
    """Raw mod status data for internal processing."""

    is_installed: bool
    needs_update: bool
    version_warning: bool


class ModInfoManager:
    """Centralized manager for mod information and status checking.

    This class provides a unified interface for retrieving mod information,
    checking installation status, and determining version compatibility
    across all dialogs and components.
    """

    # Constants for version compatibility checking
    RECENT_UPDATE_THRESHOLD = 24 * 60 * 60  # 24 hours in seconds

    # Stale cache refresh cooldown: a mod whose local timestamp matches the
    # cached remote ``time_updated`` is only re-verified from the Workshop
    # once within this window.  This avoids a feedback loop where the initial
    # refresh updates the cache with the same ``time_updated`` (no real update)
    # and every subsequent server selection triggers another full refresh.
    STALE_REFRESH_COOLDOWN = 600  # 10 minutes in seconds

    # Upper bound of the per-mod stale-check cooldown.  Each verification
    # that finds no Workshop update doubles the mod's cooldown (exponential
    # backoff) up to this cap, so stable mods are polled rarely while mods
    # that actually changed are re-checked quickly again.
    STALE_REFRESH_MAX_COOLDOWN = 24 * 60 * 60  # 24 hours in seconds

    def __init__(
        self,
        mod_metadata_provider: IModMetadataProvider,
        workshop_display_service: IWorkshopModDisplayService,
        steam_integration_service: ISteamIntegrationService,
        palette: ThemePalette,
    ):
        """Initialize the ModInfoManager."""
        self.mod_metadata_provider = mod_metadata_provider
        self.workshop_display_service = workshop_display_service
        self.steam_integration_service = steam_integration_service
        self._palette = palette
        self._stale_check_timestamps: OrderedDict[str, float] = OrderedDict()
        self._stale_check_backoff: dict[str, int] = {}
        self._stale_check_maxsize: int = 1000

    async def get_mod_status_info(
        self,
        mod_ids: list[str],
        force_refresh: bool = False,
        mod_details: dict[str, Any] | None = None,
    ) -> dict[str, ModStatusData]:
        """Get comprehensive status information for a list of mods.

        Args:
            mod_ids: List of mod IDs to check
            force_refresh: If True, bypass cache to get fresh data.
            mod_details: Optional pre-fetched mod details to reuse instead
                of calling the metadata provider again.

        Returns:
            Dictionary mapping mod_id to ModStatusData

        """
        # NOTE: no unconditional invalidation here. Cache coherence is already
        # guaranteed by explicit invalidations after every state-changing
        # operation (install, delete, repair -> invalidate_mod_caches /
        # invalidate_installed_mods_cache). Invalidating on every call made
        # every refresh pay a full workshop disk rescan, bypassing both the
        # display-service cache and the Steam-integration scan cache.
        local_timestamps = self._get_local_timestamps()
        if mod_details is None:
            mod_details = await self._get_mod_details(
                mod_ids, force_refresh=force_refresh
            )
        installed_mods = await self._get_installed_mods()

        # Detect potentially stale cache entries: when the local timestamp
        # matches the cached remote ``time_updated``, the mod was up-to-date
        # at cache time but may have been updated on the Workshop since.
        # Force a targeted refresh for only those mods so a new workshop
        # version is detected without disabling caching entirely.
        #
        # The cooldown prevents a feedback loop: after a refresh the cache
        # holds the same ``time_updated`` (no real update happened), so
        # every subsequent server selection would trigger another refresh.
        # We limit stale verification to once every per-mod cooldown
        # (exponential backoff, see ``_stale_cooldown_for``).  When
        # force_refresh was already requested the data is known-fresh, so
        # the stale check is skipped entirely.
        if not force_refresh:
            stale_mods = find_stale_cached_mods(
                mod_ids, mod_details, local_timestamps, installed_mods
            )
            current_time = time.monotonic()
            # Evict expired entries (TTL)
            expired = [
                m
                for m, t in list(self._stale_check_timestamps.items())
                if current_time - t >= self.STALE_REFRESH_MAX_COOLDOWN * 2
            ]
            for m in expired:
                self._stale_check_timestamps.pop(m, None)
                self._stale_check_backoff.pop(m, None)
            # Mods fetched fresh from the API during this call are already
            # verified: record them as checked so the stale filter below
            # does not trigger a redundant force-refresh for them.
            fresh_ids = getattr(mod_details, "fresh_ids", None) or set()
            for mod_id in stale_mods:
                if mod_id in fresh_ids:
                    self._stale_check_timestamps[mod_id] = current_time
                    self._stale_check_timestamps.move_to_end(mod_id)
                    self._note_stale_check_result(mod_id, mod_details, local_timestamps)
            while len(self._stale_check_timestamps) > self._stale_check_maxsize:
                evicted, _value = self._stale_check_timestamps.popitem(last=False)
                self._stale_check_backoff.pop(evicted, None)
            stale_mods = [
                m
                for m in stale_mods
                if m not in self._stale_check_timestamps
                or current_time - self._stale_check_timestamps[m]
                >= self._stale_cooldown_for(m)
            ]
            if stale_mods:
                logger.debug(
                    "Refreshing %d potentially stale cached mod(s): %s",
                    len(stale_mods),
                    stale_mods,
                )
                fresh_details = await self._get_mod_details(
                    stale_mods, force_refresh=True
                )
                mod_details.update(fresh_details)
                for mod_id in stale_mods:
                    self._stale_check_timestamps[mod_id] = current_time
                    self._stale_check_timestamps.move_to_end(mod_id)
                    self._note_stale_check_result(
                        mod_id, fresh_details, local_timestamps
                    )
                while len(self._stale_check_timestamps) > self._stale_check_maxsize:
                    evicted, _value = self._stale_check_timestamps.popitem(last=False)
                    self._stale_check_backoff.pop(evicted, None)

        mods_needing_update = await self._get_mods_needing_update(
            mod_ids, mod_details, installed_mods
        )

        mod_status_info = {}
        for mod_id in mod_ids:
            is_installed = mod_id in installed_mods
            needs_update = mod_id in mods_needing_update
            version_warning = self._check_version_compatibility(
                mod_id, mod_details, local_timestamps
            )

            mod_status_info[mod_id] = ModStatusData(
                is_installed=is_installed,
                needs_update=needs_update,
                version_warning=version_warning,
            )
            logger.debug(
                "Mod %s status resolved: installed=%s, needs_update=%s, "
                "version_warning=%s",
                mod_id,
                is_installed,
                needs_update,
                version_warning,
            )

        return mod_status_info

    async def create_mod_info(
        self,
        mod_id: str,
        mod_details: dict[str, Any] | None = None,
        status_data: ModStatusData | None = None,
    ) -> ModInfo:
        """Create a comprehensive ModInfo object for a single mod.

        Args:
            mod_id: Workshop ID of the mod
            mod_details: Optional mod details from Steam API
            status_data: Optional pre-computed status data

        Returns:
            Complete ModInfo object

        """
        # Get mod details if not provided
        resolved_details: dict[str, Any] = (
            mod_details if mod_details is not None else {}
        )
        if not resolved_details:
            resolved_details = (
                await self.mod_metadata_provider.get_workshop_mod_details(
                    [mod_id], force_refresh=False
                )
            ).get(mod_id, {})

        # Get status data if not provided
        if status_data is None:
            status_data = (await self.get_mod_status_info([mod_id])).get(
                mod_id,
                ModStatusData(
                    is_installed=False, needs_update=False, version_warning=False
                ),
            )

        # Determine mod status and display information
        mod_name = resolved_details.get("title", _("Mod {}").format(mod_id))
        mod_description = resolved_details.get("description")
        mod_preview_url = resolved_details.get("preview_url")
        status, status_text, status_color, status_tooltip = (
            self._determine_mod_status_display(self._palette, status_data)
        )

        return ModInfo(
            id=mod_id,
            name=mod_name,
            status=status,
            is_installed=status_data.is_installed,
            needs_update=status_data.needs_update,
            version_warning=status_data.version_warning,
            status_text=status_text,
            status_color=status_color,
            status_tooltip=status_tooltip,
            description=mod_description,
            preview_url=mod_preview_url,
        )

    async def create_mod_list_info(
        self,
        mod_ids: list[str],
        force_refresh: bool = False,
        mod_details: dict[str, Any] | None = None,
    ) -> list[ModInfo]:
        """Create ModInfo objects for a list of mods.

        Args:
            mod_ids: List of mod IDs to process
            force_refresh: Whether to force refresh mod details
            mod_details: Optional pre-fetched mod details dict. If provided,
                ``get_workshop_mod_details`` is NOT called again, avoiding a
                duplicate API roundtrip.

        Returns:
            List of ModInfo objects

        """
        if mod_details is None:
            mod_details = await self.mod_metadata_provider.get_workshop_mod_details(
                mod_ids, force_refresh=force_refresh
            )
        status_info = await self.get_mod_status_info(
            mod_ids, force_refresh=force_refresh, mod_details=mod_details
        )

        mod_info_list = []
        for mod_id in mod_ids:
            details = mod_details.get(mod_id, {})
            status_data = status_info.get(mod_id)
            if status_data:
                mod_info = await self.create_mod_info(mod_id, details, status_data)
            else:
                mod_info = await self.create_mod_info(mod_id, details)
            mod_info_list.append(mod_info)

        return mod_info_list

    async def create_server_mods_data(
        self, mod_ids: list[str], force_refresh: bool = False
    ) -> list[dict[str, Any]]:
        """Create mod data formatted for server mods dialogs.

        Args:
            mod_ids: List of mod IDs required by server
            force_refresh: Whether to force refresh mod details

        Returns:
            List of mod data dictionaries for dialog display

        """
        # Single batch fetch: reused by both ModInfo creation and the
        # supplementary file_size / time_updated lookup below. Previously
        # ``get_workshop_mod_details`` was called twice in a row with the
        # same arguments, causing a duplicate ``force_refresh=True`` cascade
        # that invalidated the metadata cache unnecessarily.
        mod_details_dict = await self.mod_metadata_provider.get_workshop_mod_details(
            mod_ids, force_refresh=force_refresh
        )
        mod_info_list = await self.create_mod_list_info(
            mod_ids, force_refresh=False, mod_details=mod_details_dict
        )

        def _detail_field(mod_id: str, field: str, default: Any = 0) -> Any:
            details = mod_details_dict.get(mod_id)
            if not isinstance(details, dict):
                return default
            return details.get(field, default)

        return [
            {
                "mod_id": mod_info.id,
                "mod_name": mod_info.name,
                "status_text": mod_info.status_text,
                "status_color": mod_info.status_color,
                "status_tooltip": mod_info.status_tooltip,
                "status": mod_info.status.value,
                "is_installed": mod_info.is_installed,
                "needs_update": mod_info.needs_update,
                "description": mod_info.description,
                "preview_url": mod_info.preview_url,
                "file_size": _detail_field(mod_info.id, "file_size"),
                "time_updated": _detail_field(mod_info.id, "time_updated"),
            }
            for mod_info in mod_info_list
        ]

    async def get_installed_mods(self) -> set[str]:
        """Get set of installed mod IDs from workshop service.

        Returns:
            Set of installed workshop mod IDs

        """
        try:
            steam_path = await self.steam_integration_service.find_steam_path()
            if not steam_path:
                logger.warning("Could not find Steam path to list mods.")
                return set()
            return (
                await self.workshop_display_service.get_installed_mods_workshop_logic()
            )
        except (AttributeError, RuntimeError, OSError, KeyError, ValueError) as e:
            logger.warning(f"Failed to get installed mods: {e}")
            return set()

    def invalidate_installed_mods_cache(self) -> None:
        """Invalidate the installed mods cache in the workshop service."""
        # Delegate to the service's own thread-safe invalidation (AP #7).
        self.workshop_display_service.invalidate_installed_mods_cache()
        # Also clear the metadata provider's validation cache to force
        # fresh data fetch on next refresh.
        clear_fn = getattr(self.mod_metadata_provider, "clear_validation_cache", None)
        if clear_fn is not None:
            with contextlib.suppress(AttributeError, RuntimeError):
                clear_fn()

    def _stale_cooldown_for(self, mod_id: str) -> float:
        """Return the current stale-check cooldown for a mod.

        The cooldown doubles after each verification that finds no Workshop
        update, up to ``STALE_REFRESH_MAX_COOLDOWN``. A mod whose remote
        version changed resets to ``STALE_REFRESH_COOLDOWN``.

        Args:
            mod_id: Mod ID to compute the cooldown for.

        Returns:
            Cooldown in seconds.

        """
        backoff = self._stale_check_backoff.get(mod_id, 0)
        return float(
            min(
                self.STALE_REFRESH_COOLDOWN * (2**backoff),
                self.STALE_REFRESH_MAX_COOLDOWN,
            )
        )

    def _note_stale_check_result(
        self,
        mod_id: str,
        fresh_details: dict[str, Any],
        local_timestamps: dict[str, int],
    ) -> None:
        """Record whether a stale verification found a newer Workshop version.

        When the fresh remote ``time_updated`` is newer than the local
        timestamp, a real update was detected and the backoff resets. Otherwise
        the mod is confirmed unchanged and its cooldown doubles.

        Args:
            mod_id: Mod that was just re-verified.
            fresh_details: Details returned by the forced refresh.
            local_timestamps: Local timestamp cache (workshop_versions.txt).

        """
        try:
            fresh_detail = fresh_details.get(mod_id)
            fresh_ts = (
                int(fresh_detail.get("time_updated") or 0)
                if isinstance(fresh_detail, dict)
                else 0
            )
            local_ts = int(local_timestamps.get(mod_id, 0) or 0)
        except (TypeError, ValueError):
            fresh_ts, local_ts = 0, 0
        if fresh_ts > local_ts:
            self._stale_check_backoff.pop(mod_id, None)
        else:
            self._stale_check_backoff[mod_id] = (
                self._stale_check_backoff.get(mod_id, 0) + 1
            )

    def _get_local_timestamps(self) -> dict[str, int]:
        """Get local mod timestamps from cache file."""
        try:
            versions_file = AppConfig.get_workshop_versions_path()
            return self.workshop_display_service.load_local_timestamps(versions_file)
        except (AttributeError, RuntimeError, OSError, KeyError, ValueError) as e:
            logger.debug(f"Failed to load local timestamps: {e}")
            return {}

    async def _get_mod_details(
        self, mod_ids: list[str], force_refresh: bool = False
    ) -> dict[str, Any]:
        """Get mod details from metadata provider."""
        try:
            return await self.mod_metadata_provider.get_workshop_mod_details(
                mod_ids, force_refresh=force_refresh
            )
        except (AttributeError, RuntimeError, OSError, KeyError, ValueError) as e:
            logger.debug(f"Failed to get mod details: {e}")
            return {}

    async def _get_installed_mods(self) -> set[str]:
        """Get installed mods (internal method)."""
        return await self.get_installed_mods()

    async def _get_mods_needing_update(
        self,
        mod_ids: list[str],
        mod_details: dict[str, Any],
        installed_mods: set[str],
    ) -> set[str]:
        """Get set of mods that need updating."""
        try:
            result = await self.workshop_display_service.get_mods_needing_update(
                set(mod_ids) & installed_mods, mod_details
            )
            # Convert to set to ensure consistent return type
            return set(result) if result else set()
        except (AttributeError, RuntimeError, OSError, KeyError, ValueError) as e:
            logger.debug(f"Failed to get mods needing update: {e}")
            return set()

    def _find_stale_cached_mods(
        self,
        mod_ids: list[str],
        mod_details: dict[str, Any],
        local_timestamps: dict[str, int],
        installed_mods: set[str],
    ) -> list[str]:
        """Delegate to the pure core implementation."""
        return find_stale_cached_mods(
            mod_ids, mod_details, local_timestamps, installed_mods
        )

    def _check_version_compatibility(
        self, mod_id: str, mod_details: dict[str, Any], local_timestamps: dict[str, int]
    ) -> bool:
        """Check if the local mod version might be incompatible with server expectations.

        This heuristic detects recently updated mods that may cause compatibility issues.
        If a mod has been updated on Steam Workshop within the last 24 hours,
        and the user has this recent version, it may not be compatible with servers
        running older versions.

        Args:
            mod_id: The mod ID to check
            mod_details: Mod details from Steam API
            local_timestamps: Local timestamp cache

        Returns:
            True if version compatibility warning should be shown

        """
        try:
            # Get the remote timestamp from Steam API
            server_detail = mod_details.get(mod_id, {})
            remote_timestamp = server_detail.get("time_updated", 0)

            # Get the local timestamp
            local_timestamp = local_timestamps.get(mod_id, 0)

            if not remote_timestamp:
                # Can't determine without remote timestamp
                return False

            current_time = int(time.time())

            # Check if the mod was updated very recently on Steam Workshop (last 24 hours)
            # This indicates a potentially unstable or incompatible version
            recent_update_threshold = self.RECENT_UPDATE_THRESHOLD

            if (
                current_time - remote_timestamp <= recent_update_threshold
                and local_timestamp >= remote_timestamp
            ):
                logger.info(
                    f"Version compatibility warning for mod {mod_id}: "
                    f"mod was recently updated on Steam ({remote_timestamp}) "
                    f"and user has recent version ({local_timestamp})"
                )
                return True

            return False

        except (AttributeError, KeyError, ValueError, RuntimeError) as e:
            logger.debug(f"Error checking version compatibility for mod {mod_id}: {e}")
            return False

    @staticmethod
    def _determine_mod_status_display(
        palette: ThemePalette,
        status_data: ModStatusData,
    ) -> tuple[ModStatus, str, str, str]:
        """Determine mod status display information based on status data.

        Args:
            palette: Theme to take the semantic colours from.
            status_data: Mod status data

        Returns:
            Tuple of (status_enum, status_text, status_color, status_tooltip)

        """
        if not status_data.is_installed:
            return (
                ModStatus.NOT_INSTALLED,
                _("\u2717 Not Installed"),
                palette.TEXT_COLOR_RED,
                _("Status: Not Installed\nThis mod is not installed locally"),
            )
        elif status_data.needs_update:
            return (
                ModStatus.NEEDS_UPDATE,
                _("\U0001f504 Update"),
                palette.TEXT_COLOR_ORANGE,
                _("Status: Needs Update\nYour local version is outdated"),
            )
        elif status_data.version_warning:
            return (
                ModStatus.VERSION_WARNING,
                _("\u26a0\ufe0f Warning"),
                palette.TEXT_COLOR_ORANGE,
                _(
                    "Status: Installed (Version Warning)\n"
                    "This mod was recently updated on Steam Workshop.\n"
                    "Your version may not be compatible with this server.\n"
                    "The server might still be running an older version."
                ),
            )
        else:
            return (
                ModStatus.INSTALLED,
                _("\u2713 Installed"),
                palette.TEXT_COLOR_GREEN,
                _("Status: Installed\nYour local version is up to date"),
            )

    @staticmethod
    def format_size(size: int | None) -> str:
        """Format file size for display."""
        if size is None:
            return _("Unknown")

        # Handle negative file sizes (overflowed 32-bit signed integer)
        size_int = int(size)
        if size_int < 0:
            size_int = size_int + (2**32)

        size_float: float = float(size_int)
        for unit in ["B", "KB", "MB", "GB", "TB"]:
            if size_float < 1024.0:
                return f"{size_float:.2f} {unit}"
            size_float /= 1024.0
        return f"{size_float:.2f} PB"
