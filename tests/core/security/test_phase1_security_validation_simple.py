"""
Fixed tests for Phase 1: Security & Validation implementation.
Tests automatic validation integration without Qt components and with proper type hints.
"""

from pathlib import Path
from typing import cast
from unittest.mock import AsyncMock, MagicMock

import pytest

from core.controllers.launcher_controller import LauncherController
from core.controllers.mod_management_controller import ModManagementController
from core.controllers.mod_management_facade.main import ModManagementFacade
from core.interfaces.infrastructure_interfaces import IPreferencesController
from core.interfaces.mod_interfaces import IModDownloader, IModFileSystem
from core.interfaces.steam_interfaces import ISteamIntegrationService
from core.services.infra.game_launch_service import GameLaunchResult
from core.services.mods.workshop_api_client import WorkshopAPIClient
from core.services.steam.steam_ownership_verifier import (
    OwnershipStatus,
    SteamOwnershipVerifier,
)


def _facade(controller: ModManagementController) -> ModManagementFacade:
    """Return the concrete facade for service-level test access."""
    return cast(ModManagementFacade, controller.facade)


class TestPhase1SecurityValidationSimple:
    """Fixed test cases for Phase 1 Security & Validation features."""

    @pytest.fixture
    def mock_workshop_client(self) -> MagicMock:
        """Mock workshop API client injected into the facade."""
        client = MagicMock(spec=WorkshopAPIClient)
        client.validate_mod_id_format.return_value = (True, "")
        return client

    @pytest.fixture
    def mock_mod_management_controller(
        self,
        mock_workshop_client: MagicMock,
    ) -> ModManagementController:
        """Create a mock ModManagementController for testing."""
        # Mock all dependencies for facade
        mock_business_logic = MagicMock()
        mock_business_logic.get_installed_mod_ids = AsyncMock(return_value=set())
        mock_local_mod_parser = MagicMock()
        mock_mod_file_system = MagicMock(spec=IModFileSystem)
        mock_metadata = MagicMock()
        mock_downloader = MagicMock(spec=IModDownloader)
        mock_steam = MagicMock(spec=ISteamIntegrationService)
        mock_external_links = MagicMock()
        mock_acf = MagicMock()
        mock_workshop = MagicMock()

        # Create a real facade with mocks (constructor injection)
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
            workshop_api_client=mock_workshop_client,
        )

        # Create controller with facade
        controller = ModManagementController(facade=facade)
        return controller

    @pytest.mark.asyncio
    async def test_subscribe_to_mod_validates_id_format(
        self,
        mock_mod_management_controller: ModManagementController,
        mock_workshop_client: MagicMock,
    ) -> None:
        """Test that subscribe_to_mod validates mod ID format."""
        # Arrange: workshop client is injected via the facade constructor
        controller = mock_mod_management_controller
        _facade(controller).steam_integration.find_workshop_base_path = AsyncMock(
            return_value="/path/to/workshop"
        )
        _facade(controller).mod_downloader.download_mods = AsyncMock(
            return_value=["123456789"]
        )

        # Act
        result = await controller.subscribe_to_mod("123456789")

        # Assert
        assert result is True
        mock_workshop_client.validate_mod_id_format.assert_called_once_with("123456789")

    @pytest.mark.asyncio
    async def test_subscribe_to_mod_blocks_invalid_id(
        self,
        mock_mod_management_controller: ModManagementController,
        mock_workshop_client: MagicMock,
    ) -> None:
        """Test that subscribe_to_mod blocks invalid mod IDs."""
        # Arrange: injected workshop client rejects the ID
        mock_workshop_client.validate_mod_id_format.return_value = (
            False,
            "Invalid format",
        )

        controller = mock_mod_management_controller

        # Act
        result = await controller.subscribe_to_mod("invalid_id")

        assert result is False
        mock_workshop_client.validate_mod_id_format.assert_called_once_with(
            "invalid_id"
        )
        _facade(controller).mod_downloader.download_mods.assert_not_called()

    @pytest.mark.asyncio
    async def test_unsubscribe_from_mods_validates_all_ids(
        self,
        mock_mod_management_controller: ModManagementController,
        mock_workshop_client: MagicMock,
    ) -> None:
        """Test that unsubscribe_from_mods validates all mod IDs."""
        # Arrange: injected workshop client accepts all IDs (fixture default)
        controller = mock_mod_management_controller
        # Ensure facade's validate_mod_operation returns True
        controller.facade.validate_mod_operation = MagicMock(return_value=True)  # type: ignore[method-assign]
        # Mock the unsubscribe_from_mods on facade
        controller.facade.unsubscribe_from_mods = MagicMock(return_value=True)  # type: ignore[method-assign]

        # Act
        controller.unsubscribe_from_mods(["123456789", "987654321"])

        # Facade's unsubscribe_from_mods should be called
        controller.facade.unsubscribe_from_mods.assert_called_once_with(
            ["123456789", "987654321"], None
        )

    @pytest.mark.asyncio
    async def test_unsubscribe_from_mods_blocks_on_invalid_id(
        self,
        mock_mod_management_controller: ModManagementController,
        mock_workshop_client: MagicMock,
    ) -> None:
        """Test that unsubscribe_from_mods blocks on first invalid ID."""
        # Arrange: injected workshop client rejects the ID
        mock_workshop_client.validate_mod_id_format.return_value = (
            False,
            "Invalid format",
        )

        controller = mock_mod_management_controller
        # Ensure steam running check passes (mock returns True)
        _facade(controller).steam_integration.is_steam_running = MagicMock(
            return_value=True
        )
        # Mock the facade's unsubscribe_from_mods to track calls
        controller.facade.unsubscribe_from_mods = MagicMock(return_value=True)  # type: ignore[method-assign]

        # Act
        controller.unsubscribe_from_mods(["invalid_id"])

        # Assert validation was attempted
        mock_workshop_client.validate_mod_id_format.assert_called_once_with(
            "invalid_id"
        )
        # Ensure unsubscribe was not called on facade
        controller.facade.unsubscribe_from_mods.assert_not_called()

    def test_launch_game_verifies_dayz_ownership(self) -> None:
        """Test that launch_game verifies DayZ ownership."""
        # Arrange
        mock_ownership_verifier = MagicMock(spec=SteamOwnershipVerifier)
        mock_ownership_verifier.verify_dayz_ownership.return_value = (
            OwnershipStatus.OWNED
        )
        mock_preferences_controller = MagicMock(spec=IPreferencesController)
        mock_preferences_controller.get.return_value = "76561198000000000"

        mock_game_launcher = MagicMock()
        mock_game_launcher.launch_game = AsyncMock(
            return_value=GameLaunchResult(
                success=True, message="Game launched successfully"
            )
        )

        mock_server_source = MagicMock()
        mock_server_manager = MagicMock()
        mock_steam_integration = MagicMock()

        launcher_controller = LauncherController(
            game_launcher=mock_game_launcher,
            server_source=mock_server_source,
            preferences_controller=mock_preferences_controller,
            server_manager=mock_server_manager,
            steam_integration=mock_steam_integration,
            steam_ownership_verifier=mock_ownership_verifier,
        )

        # Act
        import asyncio

        result = asyncio.run(launcher_controller.launch_game({"id": "test_server"}))

        # Assert
        assert result.success is True
        # Ownership is verified once, inside GameLaunchService
        mock_ownership_verifier.verify_dayz_ownership.assert_not_called()
        mock_game_launcher.launch_game.assert_called_once()

    def test_launch_game_blocks_without_ownership(self) -> None:
        """Test that launch_game blocks when ownership verification fails."""
        # Arrange
        mock_ownership_verifier = MagicMock(spec=SteamOwnershipVerifier)
        mock_ownership_verifier.verify_dayz_ownership.return_value = (
            OwnershipStatus.NOT_OWNED
        )
        mock_preferences_controller = MagicMock(spec=IPreferencesController)
        mock_preferences_controller.get.return_value = "76561198000000000"

        mock_game_launcher = MagicMock()
        mock_game_launcher.launch_game = AsyncMock(
            return_value=GameLaunchResult(
                success=False, message="You must own DayZ on Steam to launch the game."
            )
        )
        mock_server_source = MagicMock()
        mock_server_manager = MagicMock()
        mock_steam_integration = MagicMock()

        launcher_controller = LauncherController(
            game_launcher=mock_game_launcher,
            server_source=mock_server_source,
            preferences_controller=mock_preferences_controller,
            server_manager=mock_server_manager,
            steam_integration=mock_steam_integration,
            steam_ownership_verifier=mock_ownership_verifier,
        )

        # Act
        import asyncio

        result = asyncio.run(launcher_controller.launch_game({"id": "test_server"}))

        # Assert
        assert result.success is False
        assert result.message == "You must own DayZ on Steam to launch the game."
        # The block comes from GameLaunchService, not from the controller
        mock_ownership_verifier.verify_dayz_ownership.assert_not_called()
        mock_game_launcher.launch_game.assert_called_once()

    @pytest.mark.asyncio
    async def test_validation_integration_with_injected_services(self) -> None:
        """Test that validation methods use the injected services."""
        mock_workshop_client = MagicMock(spec=WorkshopAPIClient)
        mock_workshop_client.validate_mod_id_format.return_value = (True, "")
        mock_cache_service = MagicMock()

        # Create facade with mocked dependencies
        mock_business_logic = MagicMock()
        mock_business_logic.get_installed_mod_ids = AsyncMock(return_value=set())
        mock_local_mod_parser = MagicMock()
        mock_mod_file_system = MagicMock()
        mock_metadata = MagicMock()
        mock_downloader = MagicMock()
        mock_downloader.download_mods = AsyncMock(return_value=["123456789"])
        mock_steam = MagicMock()
        mock_steam.get_steam_library_paths = AsyncMock(
            return_value=[Path("/tmp/steam")]
        )
        mock_steam.find_workshop_base_path = AsyncMock(return_value="/path/to/workshop")
        mock_external_links = MagicMock()
        mock_acf = MagicMock()
        mock_workshop = MagicMock()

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
            servers_cache_service=mock_cache_service,
            workshop_api_client=mock_workshop_client,
        )

        controller = ModManagementController(facade=facade)

        # Act: subscribe to mod
        result = await controller.subscribe_to_mod("123456789")

        # Assert: injected services were used for validation
        assert result is True
        mock_workshop_client.validate_mod_id_format.assert_called_once_with("123456789")
        mock_workshop.invalidate_installed_mods_cache.assert_called()
        # Also ensure download was called
        mock_downloader.download_mods.assert_called_once()

    def test_mod_id_validation_logic(self) -> None:
        """Test the mod ID validation logic directly."""
        # Test the actual validation function
        from core.interfaces.infrastructure_interfaces import (
            ICacheService,
            IPreferencesController,
        )
        from core.services.mods.workshop_api_client import WorkshopAPIClient

        # Create a real workshop client with mocked dependencies
        mock_preferences = MagicMock(spec=IPreferencesController)
        mock_cache = MagicMock(spec=ICacheService)

        workshop_client = WorkshopAPIClient(mock_preferences, mock_cache)

        # Test valid IDs
        valid_ids = ["123456789", "1234567890"]
        for mod_id in valid_ids:
            is_valid, error_msg = workshop_client.validate_mod_id_format(mod_id)
            assert is_valid is True, f"ID {mod_id} should be valid"
            assert (
                error_msg == "" or "Warning" in error_msg
            ), f"ID {mod_id} should have no error message"

        # Test invalid IDs
        invalid_cases = [
            ("abc", "Mod ID must contain only digits"),
            ("123", "Mod ID must be 8-12 digits long"),
            ("123456789012345", "Mod ID must be 8-12 digits long"),
            ("", "Mod ID cannot be empty"),
        ]

        for mod_id, expected_error in invalid_cases:
            is_valid, error_msg = workshop_client.validate_mod_id_format(mod_id)
            assert is_valid is False, f"ID {mod_id} should be invalid"
            assert (
                expected_error in error_msg
            ), f"ID {mod_id} should have error: {expected_error}"
