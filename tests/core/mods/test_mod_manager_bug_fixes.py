"""
Tests for Mod Manager Bug Fixes - Cache and Dialog Reuse Issues.

This module tests the fixes for:
1. Bug #1: ModManagementDialog showing empty window on second click
2. Bug #2: ServerModsDialog marking mods as non-installed after ModManagementDialog
"""

from unittest.mock import AsyncMock, MagicMock

import pytest
from pytest_mock import MockerFixture

from core.controllers.mod_management_controller import ModManagementController
from core.controllers.mod_management_facade.main import ModManagementFacade
from core.interfaces.mod_interfaces import IModMetadataProvider
from core.interfaces.steam_interfaces import ISteamIntegrationService
from core.services.mods.mod_business_logic_service.main import IModBusinessLogicService
from core.services.mods.workshop_mod_display_service import WorkshopModDisplayService
from gui.common.mod_info_manager import ModInfoManager
from gui.theme.colors import current_palette


class TestModManagementDialogReuse:
    """Tests for Bug #1: ModManagementDialog empty window on second click."""

    @pytest.mark.asyncio
    async def test_populate_mod_list_intelligent_cache_detection(
        self,
        mocker: MockerFixture,
    ) -> None:
        """
        Test that populate_mod_list detects empty required mods cache
        and forces a refresh when installed mods exist.

        This tests the fix for the bug where the dialog would show empty
        because the required mods cache was empty but installed mods existed.
        """
        # Setup mocks for all facade dependencies
        mock_business_logic = MagicMock(spec=IModBusinessLogicService)
        mock_local_mod_parser = MagicMock()
        mock_mod_file_system = MagicMock()
        mock_metadata = MagicMock(spec=IModMetadataProvider)
        mock_downloader = MagicMock()
        mock_steam = MagicMock(spec=ISteamIntegrationService)
        mock_external_links = MagicMock()
        mock_acf = MagicMock()
        mock_workshop = MagicMock(spec=WorkshopModDisplayService)

        # Simulate the bug condition: installed mods exist but required cache is empty
        mock_business_logic.get_installed_mod_ids = AsyncMock(
            return_value={"mod_1", "mod_2", "mod_3"}
        )
        # First call returns empty (stale cache), subsequent calls return required mods
        mock_business_logic.get_required_mod_ids = AsyncMock(
            side_effect=[set(), {"mod_1", "mod_2"}, {"mod_1", "mod_2"}]
        )
        mock_business_logic.get_unused_mod_ids = AsyncMock(return_value={"mod_3"})

        # Create real facade with mocked services
        facade = ModManagementFacade(
            mod_business_logic=mock_business_logic,
            local_mod_parser=mock_local_mod_parser,
            mod_file_system=mock_mod_file_system,
            mod_metadata_provider=mock_metadata,
            mod_downloader=mock_downloader,
            steam_integration=mock_steam,
            external_links=mock_external_links,
            acf_manager=mock_acf,
            workshop_display_service=mock_workshop,
        )

        # Patch facade.invalidate_cache to track calls
        mock_invalidate = mocker.patch.object(facade, "invalidate_cache")

        # Create controller with facade
        controller = ModManagementController(facade=facade)

        # Mock the load_mod_details_batch to avoid API calls
        mocker.patch.object(
            controller,
            "load_mod_details_batch",
            return_value={
                "mod_1": {"title": "Mod 1"},
                "mod_2": {"title": "Mod 2"},
                "mod_3": {"title": "Mod 3"},
            },
        )

        # Execute - this should trigger intelligent cache detection
        installed, required, unused, _ = await controller.populate_mod_list(
            force_refresh=False
        )

        # Verify that cache invalidation was triggered
        assert mock_invalidate.call_count == 1

        # Verify that get_required_mod_ids was called 3 times:
        # 1. initial call (empty), 2. after invalidation, 3. from unused mods calculation
        assert mock_business_logic.get_required_mod_ids.call_count == 3

        # Verify the final result is correct
        assert installed == {"mod_1", "mod_2", "mod_3"}
        assert required == {"mod_1", "mod_2"}
        assert unused == {"mod_3"}

    @pytest.mark.asyncio
    async def test_populate_mod_list_no_refresh_when_cache_valid(
        self,
        mocker: MockerFixture,
    ) -> None:
        """
        Test that populate_mod_list does NOT force refresh when cache is valid.

        This ensures we don't unnecessarily invalidate cache when data is present.
        """
        mock_business_logic = MagicMock(spec=IModBusinessLogicService)
        mock_local_mod_parser = MagicMock()
        mock_mod_file_system = MagicMock()
        mock_metadata = MagicMock(spec=IModMetadataProvider)
        mock_downloader = MagicMock()
        mock_steam = MagicMock(spec=ISteamIntegrationService)
        mock_external_links = MagicMock()
        mock_acf = MagicMock()
        mock_workshop = MagicMock(spec=WorkshopModDisplayService)

        # Cache is valid: both installed and required mods exist
        mock_business_logic.get_installed_mod_ids = AsyncMock(
            return_value={"mod_1", "mod_2"}
        )
        mock_business_logic.get_required_mod_ids = AsyncMock(return_value={"mod_1"})
        mock_business_logic.get_unused_mod_ids = AsyncMock(return_value={"mod_2"})

        # Create facade
        facade = ModManagementFacade(
            mod_business_logic=mock_business_logic,
            local_mod_parser=mock_local_mod_parser,
            mod_file_system=mock_mod_file_system,
            mod_metadata_provider=mock_metadata,
            mod_downloader=mock_downloader,
            steam_integration=mock_steam,
            external_links=mock_external_links,
            acf_manager=mock_acf,
            workshop_display_service=mock_workshop,
        )

        # Patch facade.invalidate_cache to track calls
        mock_invalidate = mocker.patch.object(facade, "invalidate_cache")

        controller = ModManagementController(facade=facade)

        mocker.patch.object(
            controller,
            "load_mod_details_batch",
            return_value={"mod_1": {"title": "Mod 1"}, "mod_2": {"title": "Mod 2"}},
        )

        # Execute with valid cache
        _, _, _, _ = await controller.populate_mod_list(force_refresh=False)

        # Verify cache was NOT invalidated (no unnecessary refresh)
        mock_invalidate.assert_not_called()

        # Verify get_required_mod_ids was called twice (once for required, once for unused)
        assert mock_business_logic.get_required_mod_ids.call_count == 2

    @pytest.mark.asyncio
    async def test_populate_mod_list_force_refresh_explicit(
        self,
        mocker: MockerFixture,
    ) -> None:
        """
        Test that populate_mod_list always refreshes when force_refresh=True.
        """
        mock_business_logic = MagicMock(spec=IModBusinessLogicService)
        mock_local_mod_parser = MagicMock()
        mock_mod_file_system = MagicMock()
        mock_metadata = MagicMock(spec=IModMetadataProvider)
        mock_downloader = MagicMock()
        mock_steam = MagicMock(spec=ISteamIntegrationService)
        mock_external_links = MagicMock()
        mock_acf = MagicMock()
        mock_workshop = MagicMock(spec=WorkshopModDisplayService)

        mock_business_logic.get_installed_mod_ids = AsyncMock(return_value={"mod_1"})
        mock_business_logic.get_required_mod_ids = AsyncMock(return_value={"mod_1"})
        mock_business_logic.get_unused_mod_ids = AsyncMock(return_value=set())

        facade = ModManagementFacade(
            mod_business_logic=mock_business_logic,
            local_mod_parser=mock_local_mod_parser,
            mod_file_system=mock_mod_file_system,
            mod_metadata_provider=mock_metadata,
            mod_downloader=mock_downloader,
            steam_integration=mock_steam,
            external_links=mock_external_links,
            acf_manager=mock_acf,
            workshop_display_service=mock_workshop,
        )

        # Patch facade.invalidate_cache to track calls
        mock_invalidate = mocker.patch.object(facade, "invalidate_cache")

        controller = ModManagementController(facade=facade)

        mocker.patch.object(
            controller,
            "load_mod_details_batch",
            return_value={"mod_1": {"title": "Mod 1"}},
        )

        # Execute with explicit force refresh
        await controller.populate_mod_list(force_refresh=True)

        # Verify cache was invalidated
        assert mock_invalidate.call_count == 1

    @pytest.mark.asyncio
    async def test_mod_info_manager_uses_fresh_cache_after_invalidation(
        self,
        mocker: MockerFixture,
    ) -> None:
        """
        Test that ModInfoManager gets fresh data after cache invalidation.

        This verifies the end-to-end flow: cache invalidation -> fresh scan -> correct data.
        """
        mock_metadata = MagicMock(spec=IModMetadataProvider)
        mock_steam = MagicMock(spec=ISteamIntegrationService)
        mock_workshop = MagicMock(spec=WorkshopModDisplayService)

        # Simulate cache having stale data initially
        mock_workshop._installed_mods_cache = {"old_mod_1", "old_mod_2"}
        mock_workshop._installed_mods_cache_time = 1234567890

        # Mock the service's invalidate method to behave like the real
        # implementation (mutate the cache attributes, which a MagicMock
        # alone would not do).
        def _fake_invalidate() -> None:
            mock_workshop._installed_mods_cache = None
            mock_workshop._installed_mods_cache_time = 0

        mock_workshop.invalidate_installed_mods_cache = MagicMock(
            side_effect=_fake_invalidate
        )

        # After invalidation and rescan, return fresh data
        mock_workshop.get_installed_mods_workshop_logic = AsyncMock(
            return_value={"mod_1", "mod_2", "mod_3"}
        )

        # Create ModInfoManager
        mod_info = ModInfoManager(
            mod_metadata_provider=mock_metadata,
            workshop_display_service=mock_workshop,
            steam_integration_service=mock_steam,
            palette=current_palette(),
        )

        # Invalidate cache via ModInfoManager (should delegate to service)
        mod_info.invalidate_installed_mods_cache()

        # Verify that the service's invalidate was called
        mock_workshop.invalidate_installed_mods_cache.assert_called_once()
        # Verify that ModInfoManager delegated cache invalidation to the service
        assert mock_workshop._installed_mods_cache is None
        assert mock_workshop._installed_mods_cache_time == 0

        # Get installed mods (should trigger fresh scan)
        installed = await mod_info.get_installed_mods()

        # Verify that workshop service was called for fresh data
        mock_workshop.get_installed_mods_workshop_logic.assert_called_once()

        # Verify we got the correct (fresh) data
        assert installed == {"mod_1", "mod_2", "mod_3"}
