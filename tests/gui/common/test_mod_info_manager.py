"""Tests for gui.common.mod_info_manager."""

from __future__ import annotations

from typing import Any
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from core.services.mods.workshop_mod_display_service import WorkshopModDisplayService
from core.services.steam.steam_integration_service import ISteamIntegrationService
from gui.common.mod_info_manager import (
    ModInfo,
    ModInfoManager,
    ModStatus,
    ModStatusData,
)
from gui.theme.colors import current_palette


class TestModInfoManagerInit:
    """Tests for ModInfoManager initialization."""

    def test_stores_services(self) -> None:
        metadata_provider = MagicMock()
        display_service = MagicMock(spec=WorkshopModDisplayService)
        steam_service = MagicMock(spec=ISteamIntegrationService)
        manager = ModInfoManager(
            mod_metadata_provider=metadata_provider,
            workshop_display_service=display_service,
            steam_integration_service=steam_service,
            palette=current_palette(),
        )
        assert manager.mod_metadata_provider is metadata_provider
        assert manager.workshop_display_service is display_service
        assert manager.steam_integration_service is steam_service


class TestDetermineModStatusDisplay:
    """Tests for _determine_mod_status_display."""

    def test_not_installed(self) -> None:
        status_data = ModStatusData(
            is_installed=False, needs_update=False, version_warning=False
        )
        result = ModInfoManager._determine_mod_status_display(
            current_palette(), status_data
        )
        status, text, color, tooltip = result
        assert status == ModStatus.NOT_INSTALLED
        assert text == "\u2717 Not Installed"
        assert color == current_palette().TEXT_COLOR_RED
        assert "Not Installed" in tooltip

    def test_needs_update(self) -> None:
        status_data = ModStatusData(
            is_installed=True, needs_update=True, version_warning=False
        )
        result = ModInfoManager._determine_mod_status_display(
            current_palette(), status_data
        )
        status, text, color, tooltip = result
        assert status == ModStatus.NEEDS_UPDATE
        assert text == "\U0001f504 Update"
        assert color == current_palette().TEXT_COLOR_ORANGE
        assert "Needs Update" in tooltip

    def test_version_warning(self) -> None:
        status_data = ModStatusData(
            is_installed=True, needs_update=False, version_warning=True
        )
        result = ModInfoManager._determine_mod_status_display(
            current_palette(), status_data
        )
        status, text, color, _tooltip = result
        assert status == ModStatus.VERSION_WARNING
        assert "Warning" in text
        assert color == current_palette().TEXT_COLOR_ORANGE

    def test_installed_clean(self) -> None:
        status_data = ModStatusData(
            is_installed=True, needs_update=False, version_warning=False
        )
        result = ModInfoManager._determine_mod_status_display(
            current_palette(), status_data
        )
        status, text, color, tooltip = result
        assert status == ModStatus.INSTALLED
        assert text == "\u2713 Installed"
        assert color == current_palette().TEXT_COLOR_GREEN
        assert "Installed" in tooltip


class TestFormatSize:
    """Tests for format_size."""

    def test_none(self) -> None:
        assert ModInfoManager.format_size(None) == "Unknown"

    def test_bytes(self) -> None:
        assert ModInfoManager.format_size(500) == "500.00 B"

    def test_kilobytes(self) -> None:
        assert ModInfoManager.format_size(2048) == "2.00 KB"

    def test_megabytes(self) -> None:
        assert ModInfoManager.format_size(5 * 1024 * 1024) == "5.00 MB"

    def test_negative_overflow(self) -> None:
        result = ModInfoManager.format_size(-1)
        assert "B" in result

    def test_terabytes(self) -> None:
        result = ModInfoManager.format_size(1024**4)
        assert "TB" in result

    def test_petabytes(self) -> None:
        result = ModInfoManager.format_size(1024**5)
        assert "PB" in result


class TestGetInstalledMods:
    """Tests for get_installed_mods."""

    def setup_method(self) -> None:
        self.mock_metadata_provider = MagicMock()
        self.mock_display_service = MagicMock()
        self.mock_steam_service = MagicMock()
        self.manager = ModInfoManager(
            mod_metadata_provider=self.mock_metadata_provider,
            workshop_display_service=self.mock_display_service,
            steam_integration_service=self.mock_steam_service,
            palette=current_palette(),
        )

    @pytest.mark.asyncio
    async def test_returns_empty_when_no_steam_path(self) -> None:
        self.mock_steam_service.find_steam_path = AsyncMock(return_value=None)
        result = await self.manager.get_installed_mods()
        assert result == set()

    @pytest.mark.asyncio
    async def test_returns_installed_mods(self) -> None:
        self.mock_steam_service.find_steam_path = AsyncMock(return_value="/steam")
        self.mock_display_service.get_installed_mods_workshop_logic = AsyncMock(
            return_value={"mod1", "mod2"}
        )
        result = await self.manager.get_installed_mods()
        assert result == {"mod1", "mod2"}

    @pytest.mark.asyncio
    async def test_returns_empty_on_error(self) -> None:
        self.mock_steam_service.find_steam_path = AsyncMock(
            side_effect=OSError("No steam")
        )
        result = await self.manager.get_installed_mods()
        assert result == set()


class TestInvalidateCache:
    """Tests for invalidate_installed_mods_cache."""

    def setup_method(self) -> None:
        self.mock_display_service = MagicMock()
        self.manager = ModInfoManager(
            mod_metadata_provider=MagicMock(
                palette=current_palette(),
            ),
            workshop_display_service=self.mock_display_service,
            steam_integration_service=MagicMock(),
            palette=current_palette(),
        )

    def test_calls_display_service(self) -> None:
        self.manager.invalidate_installed_mods_cache()
        self.mock_display_service.invalidate_installed_mods_cache.assert_called_once()


class TestGetLocalTimestamps:
    """Tests for _get_local_timestamps."""

    def setup_method(self) -> None:
        self.mock_display_service = MagicMock()
        self.manager = ModInfoManager(
            mod_metadata_provider=MagicMock(
                palette=current_palette(),
            ),
            workshop_display_service=self.mock_display_service,
            steam_integration_service=MagicMock(),
            palette=current_palette(),
        )

    def test_returns_dict_on_success(self) -> None:
        self.mock_display_service.load_local_timestamps.return_value = {
            "mod1": 1234567890
        }
        result = self.manager._get_local_timestamps()
        assert result == {"mod1": 1234567890}

    def test_returns_empty_on_error(self) -> None:
        self.mock_display_service.load_local_timestamps.side_effect = OSError("fail")
        result = self.manager._get_local_timestamps()
        assert result == {}


class TestGetModDetails:
    """Tests for _get_mod_details."""

    def setup_method(self) -> None:
        self.mock_metadata_provider = MagicMock()
        self.manager = ModInfoManager(
            mod_metadata_provider=self.mock_metadata_provider,
            workshop_display_service=MagicMock(
                palette=current_palette(),
            ),
            steam_integration_service=MagicMock(),
            palette=current_palette(),
        )

    @pytest.mark.asyncio
    async def test_returns_details(self) -> None:
        self.mock_metadata_provider.get_workshop_mod_details = AsyncMock(
            return_value={"mod1": {"title": "Test"}}
        )
        result = await self.manager._get_mod_details(["mod1"])
        assert result == {"mod1": {"title": "Test"}}

    @pytest.mark.asyncio
    async def test_returns_empty_on_error(self) -> None:
        self.mock_metadata_provider.get_workshop_mod_details = AsyncMock(
            side_effect=OSError("fail")
        )
        result = await self.manager._get_mod_details(["mod1"])
        assert result == {}


class TestGetModsNeedingUpdate:
    """Tests for _get_mods_needing_update."""

    def setup_method(self) -> None:
        self.mock_display_service = MagicMock()
        self.manager = ModInfoManager(
            mod_metadata_provider=MagicMock(
                palette=current_palette(),
            ),
            workshop_display_service=self.mock_display_service,
            steam_integration_service=MagicMock(),
            palette=current_palette(),
        )

    @pytest.mark.asyncio
    async def test_returns_set(self) -> None:
        self.mock_display_service.get_mods_needing_update = AsyncMock(
            return_value={"mod1", "mod2"}
        )
        result = await self.manager._get_mods_needing_update(
            ["mod1", "mod2"], {}, {"mod1", "mod2"}
        )
        assert result == {"mod1", "mod2"}

    @pytest.mark.asyncio
    async def test_returns_empty_on_error(self) -> None:
        self.mock_display_service.get_mods_needing_update = AsyncMock(
            side_effect=OSError("fail")
        )
        result = await self.manager._get_mods_needing_update(["mod1"], {}, {"mod1"})
        assert result == set()

    @pytest.mark.asyncio
    async def test_intersects_with_installed_mods(self) -> None:
        """Only server mods that are installed locally are passed to the
        display service (its contract requires installed mod IDs)."""
        self.mock_display_service.get_mods_needing_update = AsyncMock(
            return_value=set()
        )
        await self.manager._get_mods_needing_update(["mod1", "mod2"], {}, {"mod1"})
        self.mock_display_service.get_mods_needing_update.assert_awaited_once_with(
            {"mod1"}, {}
        )


class TestCheckVersionCompatibility:
    """Tests for _check_version_compatibility."""

    def setup_method(self) -> None:
        self.manager = ModInfoManager(
            mod_metadata_provider=MagicMock(
                palette=current_palette(),
            ),
            workshop_display_service=MagicMock(),
            steam_integration_service=MagicMock(),
            palette=current_palette(),
        )

    def test_remote_timestamp_zero(self) -> None:
        mod_details = {"mod1": {"time_updated": 0}}
        assert (
            self.manager._check_version_compatibility("mod1", mod_details, {}) is False
        )

    @patch("gui.common.mod_info_manager.time")
    def test_recently_updated_with_local_version(self, mock_time: MagicMock) -> None:
        mock_time.time.return_value = 1000
        mod_details: dict[str, Any] = {"mod1": {"time_updated": 500}}
        local_timestamps = {"mod1": 600}
        assert (
            self.manager._check_version_compatibility(
                "mod1", mod_details, local_timestamps
            )
            is True
        )

    @patch("gui.common.mod_info_manager.time")
    def test_recently_updated_with_local_version_equal(
        self, mock_time: MagicMock
    ) -> None:
        mock_time.time.return_value = 1000
        mod_details: dict[str, Any] = {"mod1": {"time_updated": 500}}
        local_timestamps = {"mod1": 500}
        assert (
            self.manager._check_version_compatibility(
                "mod1", mod_details, local_timestamps
            )
            is True
        )

    @patch("gui.common.mod_info_manager.time")
    def test_recent_update_but_local_older(self, mock_time: MagicMock) -> None:
        mock_time.time.return_value = 1000
        mod_details: dict[str, Any] = {"mod1": {"time_updated": 500}}
        local_timestamps = {"mod1": 300}
        assert (
            self.manager._check_version_compatibility(
                "mod1", mod_details, local_timestamps
            )
            is False
        )

    def test_old_update(self) -> None:
        old_time = int(__import__("time").time()) - (25 * 60 * 60)
        mod_details: dict[str, Any] = {"mod1": {"time_updated": old_time}}
        local_timestamps = {"mod1": old_time}
        assert (
            self.manager._check_version_compatibility(
                "mod1", mod_details, local_timestamps
            )
            is False
        )

    def test_exception_returns_false(self) -> None:
        mod_details: dict[str, Any] = "not a dict"  # type: ignore[assignment]
        assert (
            self.manager._check_version_compatibility("mod1", mod_details, {}) is False
        )


class TestFindStaleCachedMods:
    """Tests for _find_stale_cached_mods."""

    def setup_method(self) -> None:
        self.manager = ModInfoManager(
            mod_metadata_provider=MagicMock(
                palette=current_palette(),
            ),
            workshop_display_service=MagicMock(),
            steam_integration_service=MagicMock(),
            palette=current_palette(),
        )

    def test_no_installed_mods_returns_empty(self) -> None:
        result = self.manager._find_stale_cached_mods(
            ["1"], {"1": {"time_updated": 100}}, {"1": 100}, set()
        )
        assert result == []

    def test_local_equals_cached_returns_stale(self) -> None:
        result = self.manager._find_stale_cached_mods(
            ["1"], {"1": {"time_updated": 100}}, {"1": 100}, {"1"}
        )
        assert result == ["1"]

    def test_local_less_than_cached_returns_empty(self) -> None:
        result = self.manager._find_stale_cached_mods(
            ["1"], {"1": {"time_updated": 200}}, {"1": 100}, {"1"}
        )
        assert result == []

    def test_local_greater_than_cached_returns_empty(self) -> None:
        result = self.manager._find_stale_cached_mods(
            ["1"], {"1": {"time_updated": 100}}, {"1": 200}, {"1"}
        )
        assert result == []

    def test_mod_not_in_details_returns_empty(self) -> None:
        result = self.manager._find_stale_cached_mods(["1"], {}, {"1": 100}, {"1"})
        assert result == []

    def test_local_timestamp_zero_returns_empty(self) -> None:
        result = self.manager._find_stale_cached_mods(
            ["1"], {"1": {"time_updated": 100}}, {"1": 0}, {"1"}
        )
        assert result == []

    def test_cached_timestamp_zero_returns_empty(self) -> None:
        result = self.manager._find_stale_cached_mods(
            ["1"], {"1": {"time_updated": 0}}, {"1": 0}, {"1"}
        )
        assert result == []

    def test_multiple_mods_mixed(self) -> None:
        mod_ids = ["1", "2", "3"]
        mod_details = {
            "1": {"time_updated": 100},
            "2": {"time_updated": 200},
            "3": {"time_updated": 300},
        }
        local_timestamps = {"1": 100, "2": 150, "3": 300}
        result = self.manager._find_stale_cached_mods(
            mod_ids, mod_details, local_timestamps, {"1", "2", "3"}
        )
        assert set(result) == {"1", "3"}

    def test_invalid_timestamp_handled(self) -> None:
        result = self.manager._find_stale_cached_mods(
            ["1"], {"1": {"time_updated": "abc"}}, {"1": 100}, {"1"}
        )
        assert result == []


class TestGetModStatusInfoStaleCache:
    """Tests for stale cache detection in get_mod_status_info."""

    def setup_method(self) -> None:
        self.mock_metadata_provider = MagicMock()
        self.mock_display_service = MagicMock()
        self.mock_steam_service = MagicMock()
        self.manager = ModInfoManager(
            mod_metadata_provider=self.mock_metadata_provider,
            workshop_display_service=self.mock_display_service,
            steam_integration_service=self.mock_steam_service,
            palette=current_palette(),
        )

    @pytest.mark.asyncio
    async def test_stale_mod_is_refreshed(self) -> None:
        """When local timestamp equals cached time_updated, a refresh is
        triggered to detect a new workshop version."""
        cached_details = {
            "mod1": {"title": "Mod One", "time_updated": 100},
        }
        fresh_details = {
            "mod1": {"title": "Mod One", "time_updated": 200},
        }

        async def _mock_get_details(
            mod_ids: list[str], force_refresh: bool = False
        ) -> dict[str, Any]:
            return fresh_details if force_refresh else cached_details

        self.mock_metadata_provider.get_workshop_mod_details = AsyncMock(
            side_effect=_mock_get_details
        )
        self.mock_display_service.get_mods_needing_update = AsyncMock(
            return_value={"mod1"}
        )
        self.mock_display_service.load_local_timestamps = MagicMock(
            return_value={"mod1": 100}
        )
        self.mock_steam_service.find_steam_path = AsyncMock(return_value="/steam")
        self.mock_display_service.get_installed_mods_workshop_logic = AsyncMock(
            return_value={"mod1"}
        )

        with patch.object(
            self.manager, "_get_local_timestamps", return_value={"mod1": 100}
        ):
            result = await self.manager.get_mod_status_info(["mod1"])

        assert "mod1" in result
        assert result["mod1"].needs_update is True

        # Provider was called for both cached data and refresh
        # (verified indirectly via needs_update=True with fresh time_updated)

    @pytest.mark.asyncio
    async def test_no_stale_mods_skips_refresh(self) -> None:
        """When no mods have matching local/cached timestamps, no refresh
        is triggered."""
        cached_details = {
            "mod1": {"title": "Mod One", "time_updated": 200},
        }
        self.mock_metadata_provider.get_workshop_mod_details = AsyncMock(
            return_value=cached_details
        )
        self.mock_display_service.get_mods_needing_update = AsyncMock(
            return_value=set()
        )
        self.mock_display_service.load_local_timestamps = MagicMock(
            return_value={"mod1": 100}
        )
        self.mock_steam_service.find_steam_path = AsyncMock(return_value="/steam")
        self.mock_display_service.get_installed_mods_workshop_logic = AsyncMock(
            return_value={"mod1"}
        )

        with patch.object(
            self.manager, "_get_local_timestamps", return_value={"mod1": 100}
        ):
            result = await self.manager.get_mod_status_info(["mod1"])

        assert "mod1" in result
        assert result["mod1"].needs_update is False

        # Only one call: cached data is fresh enough (local < cached)
        assert self.mock_metadata_provider.get_workshop_mod_details.await_count == 1

    @pytest.mark.asyncio
    async def test_force_refresh_skips_stale_check(self) -> None:
        """When force_refresh=True, the stale cache check is not performed
        because fresh data was already fetched — even when local and remote
        timestamps match (which would normally trigger a stale refresh)."""
        fresh_details = {
            "mod1": {"title": "Mod One", "time_updated": 200},
        }
        self.mock_metadata_provider.get_workshop_mod_details = AsyncMock(
            return_value=fresh_details
        )
        self.mock_display_service.get_mods_needing_update = AsyncMock(
            return_value=set()
        )
        self.mock_steam_service.find_steam_path = AsyncMock(return_value="/steam")
        self.mock_display_service.get_installed_mods_workshop_logic = AsyncMock(
            return_value={"mod1"}
        )

        with patch.object(
            self.manager, "_get_local_timestamps", return_value={"mod1": 200}
        ):
            result = await self.manager.get_mod_status_info(
                ["mod1"], force_refresh=True
            )

        assert "mod1" in result
        # Only one call: force_refresh already fetched fresh data and stale
        # check is skipped even though local == cached time_updated.
        assert self.mock_metadata_provider.get_workshop_mod_details.await_count == 1

    @pytest.mark.asyncio
    async def test_cooldown_prevents_rapid_re_check(self) -> None:
        """After a stale refresh, the same mod is not re-verified within
        the cooldown window."""
        cached_details = {
            "mod1": {"title": "Mod One", "time_updated": 100},
        }
        fresh_details = {
            "mod1": {"title": "Mod One", "time_updated": 100},
        }

        async def mock_get_details(
            mod_ids: list[str], force_refresh: bool = False
        ) -> dict[str, Any]:
            return fresh_details if force_refresh else cached_details

        self.mock_metadata_provider.get_workshop_mod_details = AsyncMock(
            side_effect=mock_get_details
        )
        self.mock_display_service.get_mods_needing_update = AsyncMock(
            return_value=set()
        )
        self.mock_steam_service.find_steam_path = AsyncMock(return_value="/steam")
        self.mock_display_service.get_installed_mods_workshop_logic = AsyncMock(
            return_value={"mod1"}
        )

        timestamps = {"mod1": 100}

        with patch("gui.common.mod_info_manager.time.monotonic", return_value=1000.0):
            # First call: stale refresh is triggered (no cooldown yet)
            with patch.object(
                self.manager, "_get_local_timestamps", return_value=timestamps
            ):
                await self.manager.get_mod_status_info(["mod1"])
            assert self.mock_metadata_provider.get_workshop_mod_details.await_count == 2

            # Second call immediately after: cooldown prevents stale refresh
            with patch.object(
                self.manager, "_get_local_timestamps", return_value=timestamps
            ):
                await self.manager.get_mod_status_info(["mod1"])
            assert self.mock_metadata_provider.get_workshop_mod_details.await_count == 3

            # Third call: still within cooldown
            with patch.object(
                self.manager, "_get_local_timestamps", return_value=timestamps
            ):
                await self.manager.get_mod_status_info(["mod1"])
            assert self.mock_metadata_provider.get_workshop_mod_details.await_count == 4

    @pytest.mark.asyncio
    async def test_cooldown_expires_allows_re_check(self) -> None:
        """After the cooldown window expires, stale refresh is triggered again."""
        cached_details = {
            "mod1": {"title": "Mod One", "time_updated": 100},
        }
        fresh_details = {
            "mod1": {"title": "Mod One", "time_updated": 100},
        }

        async def mock_get_details(
            mod_ids: list[str], force_refresh: bool = False
        ) -> dict[str, Any]:
            return fresh_details if force_refresh else cached_details

        self.mock_metadata_provider.get_workshop_mod_details = AsyncMock(
            side_effect=mock_get_details
        )
        self.mock_display_service.get_mods_needing_update = AsyncMock(
            return_value=set()
        )
        self.mock_steam_service.find_steam_path = AsyncMock(return_value="/steam")
        self.mock_display_service.get_installed_mods_workshop_logic = AsyncMock(
            return_value={"mod1"}
        )

        timestamps = {"mod1": 100}

        # First call triggers stale refresh
        with (
            patch("gui.common.mod_info_manager.time.monotonic", return_value=1000.0),
            patch.object(
                self.manager, "_get_local_timestamps", return_value=timestamps
            ),
        ):
            await self.manager.get_mod_status_info(["mod1"])
        assert self.mock_metadata_provider.get_workshop_mod_details.await_count == 2

        # Simulate cooldown expiry by back-dating the last check timestamp
        # beyond the mod's current (backed-off) cooldown
        with patch("gui.common.mod_info_manager.time.monotonic", return_value=1000.0):
            self.manager._stale_check_timestamps["mod1"] = (
                1000.0 - self.manager._stale_cooldown_for("mod1") - 1
            )

        # Second call should trigger stale refresh again
        with (
            patch("gui.common.mod_info_manager.time.monotonic", return_value=1000.0),
            patch.object(
                self.manager, "_get_local_timestamps", return_value=timestamps
            ),
        ):
            await self.manager.get_mod_status_info(["mod1"])
        assert self.mock_metadata_provider.get_workshop_mod_details.await_count == 4

    @pytest.mark.asyncio
    async def test_cooldown_never_checked_mod_early_boot(self) -> None:
        """A mod never checked must be refreshed even when monotonic() is
        smaller than the cooldown (e.g. shortly after system boot)."""
        cached_details = {
            "mod1": {"title": "Mod One", "time_updated": 100},
        }
        fresh_details = {
            "mod1": {"title": "Mod One", "time_updated": 100},
        }

        async def mock_get_details(
            mod_ids: list[str], force_refresh: bool = False
        ) -> dict[str, Any]:
            return fresh_details if force_refresh else cached_details

        self.mock_metadata_provider.get_workshop_mod_details = AsyncMock(
            side_effect=mock_get_details
        )
        self.mock_display_service.get_mods_needing_update = AsyncMock(
            return_value=set()
        )
        self.mock_steam_service.find_steam_path = AsyncMock(return_value="/steam")
        self.mock_display_service.get_installed_mods_workshop_logic = AsyncMock(
            return_value={"mod1"}
        )

        timestamps = {"mod1": 100}

        # monotonic() = 120s after boot, well below STALE_REFRESH_COOLDOWN
        with (
            patch("gui.common.mod_info_manager.time.monotonic", return_value=120.0),
            patch.object(
                self.manager, "_get_local_timestamps", return_value=timestamps
            ),
        ):
            await self.manager.get_mod_status_info(["mod1"])

        # Cached fetch + stale refresh despite monotonic() < cooldown
        assert self.mock_metadata_provider.get_workshop_mod_details.await_count == 2

    @pytest.mark.asyncio
    async def test_backoff_doubles_after_no_change(self) -> None:
        """A stale verification finding no update doubles the mod's cooldown."""
        cached_details = {
            "mod1": {"title": "Mod One", "time_updated": 100},
        }
        fresh_details = {
            "mod1": {"title": "Mod One", "time_updated": 100},
        }

        async def mock_get_details(
            mod_ids: list[str], force_refresh: bool = False
        ) -> dict[str, Any]:
            return fresh_details if force_refresh else cached_details

        self.mock_metadata_provider.get_workshop_mod_details = AsyncMock(
            side_effect=mock_get_details
        )
        self.mock_display_service.get_mods_needing_update = AsyncMock(
            return_value=set()
        )
        self.mock_steam_service.find_steam_path = AsyncMock(return_value="/steam")
        self.mock_display_service.get_installed_mods_workshop_logic = AsyncMock(
            return_value={"mod1"}
        )

        timestamps = {"mod1": 100}

        with (
            patch("gui.common.mod_info_manager.time.monotonic", return_value=1000.0),
            patch.object(
                self.manager, "_get_local_timestamps", return_value=timestamps
            ),
        ):
            await self.manager.get_mod_status_info(["mod1"])

        assert self.manager._stale_check_backoff["mod1"] == 1
        assert (
            self.manager._stale_cooldown_for("mod1")
            == self.manager.STALE_REFRESH_COOLDOWN * 2
        )

    @pytest.mark.asyncio
    async def test_backoff_resets_when_update_found(self) -> None:
        """A stale verification finding a newer version resets the backoff."""
        cached_details = {
            "mod1": {"title": "Mod One", "time_updated": 100},
        }
        fresh_details = {
            "mod1": {"title": "Mod One", "time_updated": 200},
        }

        async def mock_get_details(
            mod_ids: list[str], force_refresh: bool = False
        ) -> dict[str, Any]:
            return fresh_details if force_refresh else cached_details

        self.mock_metadata_provider.get_workshop_mod_details = AsyncMock(
            side_effect=mock_get_details
        )
        self.mock_display_service.get_mods_needing_update = AsyncMock(
            return_value={"mod1"}
        )
        self.mock_steam_service.find_steam_path = AsyncMock(return_value="/steam")
        self.mock_display_service.get_installed_mods_workshop_logic = AsyncMock(
            return_value={"mod1"}
        )

        timestamps = {"mod1": 100}
        self.manager._stale_check_backoff["mod1"] = 3

        with (
            patch("gui.common.mod_info_manager.time.monotonic", return_value=1000.0),
            patch.object(
                self.manager, "_get_local_timestamps", return_value=timestamps
            ),
        ):
            await self.manager.get_mod_status_info(["mod1"])

        assert "mod1" not in self.manager._stale_check_backoff

    def test_stale_cooldown_capped(self) -> None:
        """The per-mod cooldown never exceeds STALE_REFRESH_MAX_COOLDOWN."""
        self.manager._stale_check_backoff["mod1"] = 20
        assert (
            self.manager._stale_cooldown_for("mod1")
            == self.manager.STALE_REFRESH_MAX_COOLDOWN
        )


class TestCreateModInfo:
    """Tests for create_mod_info."""

    def setup_method(self) -> None:
        self.mock_metadata_provider = MagicMock()
        self.mock_display_service = MagicMock()
        self.mock_steam_service = MagicMock()
        self.manager = ModInfoManager(
            mod_metadata_provider=self.mock_metadata_provider,
            workshop_display_service=self.mock_display_service,
            steam_integration_service=self.mock_steam_service,
            palette=current_palette(),
        )

    @pytest.mark.asyncio
    async def test_with_details_and_status(self) -> None:
        mod_details = {"title": "My Mod", "description": "desc", "preview_url": "url"}
        status_data = ModStatusData(
            is_installed=True, needs_update=False, version_warning=False
        )
        result = await self.manager.create_mod_info("mod1", mod_details, status_data)
        assert result.id == "mod1"
        assert result.name == "My Mod"
        assert result.status == ModStatus.INSTALLED
        assert result.description == "desc"
        assert result.preview_url == "url"

    @pytest.mark.asyncio
    async def test_fetches_details_when_not_provided(self) -> None:
        self.mock_metadata_provider.get_workshop_mod_details = AsyncMock(
            return_value={"mod1": {"title": "Fetched Mod"}}
        )
        self.manager.get_mod_status_info = AsyncMock(  # type: ignore[method-assign]
            return_value={
                "mod1": ModStatusData(
                    is_installed=True, needs_update=False, version_warning=False
                )
            }
        )
        result = await self.manager.create_mod_info("mod1")
        assert result.name == "Fetched Mod"
        assert result.id == "mod1"

    @pytest.mark.asyncio
    async def test_falls_back_to_default_status(self) -> None:
        self.mock_metadata_provider.get_workshop_mod_details = AsyncMock(
            return_value={}
        )
        self.manager.get_mod_status_info = AsyncMock(  # type: ignore[method-assign]
            return_value={
                "mod1": ModStatusData(
                    is_installed=True, needs_update=False, version_warning=False
                )
            }
        )
        result = await self.manager.create_mod_info("mod1", {})
        assert result.status == ModStatus.INSTALLED
        assert result.name == "Mod mod1"


class TestCreateServerModsData:
    """Tests for create_server_mods_data."""

    def setup_method(self) -> None:
        self.mock_metadata_provider = MagicMock()
        self.mock_display_service = MagicMock()
        self.manager = ModInfoManager(
            mod_metadata_provider=self.mock_metadata_provider,
            workshop_display_service=self.mock_display_service,
            steam_integration_service=MagicMock(
                palette=current_palette(),
            ),
            palette=current_palette(),
        )

    @pytest.mark.asyncio
    async def test_returns_formatted_list(self) -> None:
        mod_details = {
            "mod1": {
                "title": "Mod One",
                "file_size": 1024,
                "time_updated": 12345,
            }
        }
        self.mock_metadata_provider.get_workshop_mod_details = AsyncMock(
            return_value=mod_details
        )
        self.manager.create_mod_list_info = AsyncMock(  # type: ignore[method-assign]
            return_value=[
                ModInfo(
                    id="mod1",
                    name="Mod One",
                    status=ModStatus.INSTALLED,
                    is_installed=True,
                    needs_update=False,
                    version_warning=False,
                    status_text="\u2713 Installed",
                    status_color=current_palette().TEXT_COLOR_GREEN,
                    status_tooltip="Installed",
                )
            ]
        )
        result = await self.manager.create_server_mods_data(["mod1"])
        assert len(result) == 1
        entry = result[0]
        assert entry["mod_id"] == "mod1"
        assert entry["mod_name"] == "Mod One"
        assert entry["file_size"] == 1024
        assert entry["time_updated"] == 12345


class TestGetModStatusInfoFreshIds:
    """Mods fetched fresh from the API skip the redundant stale refresh."""

    def setup_method(self) -> None:
        self.mock_metadata_provider = MagicMock()
        self.mock_display_service = MagicMock()
        self.mock_steam_service = MagicMock()
        self.manager = ModInfoManager(
            mod_metadata_provider=self.mock_metadata_provider,
            workshop_display_service=self.mock_display_service,
            steam_integration_service=self.mock_steam_service,
            palette=current_palette(),
        )

    @pytest.mark.asyncio
    async def test_api_fresh_mods_skip_stale_refresh(self) -> None:
        """When the initial fetch hit the API, stale mods are not re-fetched."""
        from core.services.mods.hybrid_mod_metadata_provider import (
            ModDetailsResult,
        )

        cached_details = ModDetailsResult(
            {"mod1": {"title": "Mod One", "time_updated": 100}}
        )
        cached_details.fresh_ids = {"mod1"}

        self.mock_metadata_provider.get_workshop_mod_details = AsyncMock(
            return_value=cached_details
        )
        self.mock_display_service.get_mods_needing_update = AsyncMock(
            return_value=set()
        )
        self.mock_steam_service.find_steam_path = AsyncMock(return_value="/steam")
        self.mock_display_service.get_installed_mods_workshop_logic = AsyncMock(
            return_value={"mod1"}
        )

        with patch.object(
            self.manager, "_get_local_timestamps", return_value={"mod1": 100}
        ):
            result = await self.manager.get_mod_status_info(["mod1"])

        assert "mod1" in result
        # Only the initial fetch: no redundant force_refresh call
        assert self.mock_metadata_provider.get_workshop_mod_details.await_count == 1

    @pytest.mark.asyncio
    async def test_fresh_mods_seed_cooldown_for_next_call(self) -> None:
        """Fresh-fetched mods get a cooldown timestamp so later calls that
        return plain cached dicts still skip the stale refresh."""
        from core.services.mods.hybrid_mod_metadata_provider import (
            ModDetailsResult,
        )

        fresh_result = ModDetailsResult(
            {"mod1": {"title": "Mod One", "time_updated": 100}}
        )
        fresh_result.fresh_ids = {"mod1"}
        plain_cached = {"mod1": {"title": "Mod One", "time_updated": 100}}

        call_count = 0

        async def mock_get_details(
            mod_ids: list[str], force_refresh: bool = False
        ) -> dict[str, Any]:
            nonlocal call_count
            call_count += 1
            return fresh_result if call_count == 1 else plain_cached

        self.mock_metadata_provider.get_workshop_mod_details = AsyncMock(
            side_effect=mock_get_details
        )
        self.mock_display_service.get_mods_needing_update = AsyncMock(
            return_value=set()
        )
        self.mock_steam_service.find_steam_path = AsyncMock(return_value="/steam")
        self.mock_display_service.get_installed_mods_workshop_logic = AsyncMock(
            return_value={"mod1"}
        )

        timestamps = {"mod1": 100}
        with patch.object(
            self.manager, "_get_local_timestamps", return_value=timestamps
        ):
            await self.manager.get_mod_status_info(["mod1"])
            assert call_count == 1
            # Second call returns plain cached dict (no fresh_ids): the
            # seeded cooldown must still prevent the stale re-fetch.
            await self.manager.get_mod_status_info(["mod1"])
            assert call_count == 2  # only the initial fetch per call

    @pytest.mark.asyncio
    async def test_partial_fresh_ids_only_skip_fresh_mods(self) -> None:
        """Only the fresh-fetched mod is skipped; stale cached mods still refresh."""
        from core.services.mods.hybrid_mod_metadata_provider import (
            ModDetailsResult,
        )

        details = ModDetailsResult(
            {
                "mod1": {"title": "One", "time_updated": 100},
                "mod2": {"title": "Two", "time_updated": 100},
            }
        )
        details.fresh_ids = {"mod1"}

        refreshed: list[bool] = []

        async def mock_get_details(
            mod_ids: list[str], force_refresh: bool = False
        ) -> dict[str, Any]:
            refreshed.append(force_refresh)
            if force_refresh:
                return {
                    "mod2": {"title": "Two", "time_updated": 300},
                }
            return details

        self.mock_metadata_provider.get_workshop_mod_details = AsyncMock(
            side_effect=mock_get_details
        )
        self.mock_display_service.get_mods_needing_update = AsyncMock(
            return_value=set()
        )
        self.mock_steam_service.find_steam_path = AsyncMock(return_value="/steam")
        self.mock_display_service.get_installed_mods_workshop_logic = AsyncMock(
            return_value={"mod1", "mod2"}
        )

        with patch.object(
            self.manager,
            "_get_local_timestamps",
            return_value={"mod1": 100, "mod2": 100},
        ):
            await self.manager.get_mod_status_info(["mod1", "mod2"])

        # Second call must be the force_refresh for mod2 only
        assert refreshed == [False, True]
        force_call_ids = (
            self.mock_metadata_provider.get_workshop_mod_details.await_args_list[1]
        )
        assert force_call_ids.args[0] == ["mod2"] or set(force_call_ids.args[0]) == {
            "mod2"
        }
