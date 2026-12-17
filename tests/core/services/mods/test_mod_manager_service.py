from pathlib import Path
from unittest.mock import MagicMock

import pytest

from core.interfaces.infrastructure_interfaces import (
    IPreferencesController,
    IServerManagerService,
)
from core.interfaces.mod_interfaces import IModMetadataProvider
from core.interfaces.steam_interfaces import ISteamIntegrationService
from core.services.mods.mod_business_logic_service.main import ModBusinessLogicService
from core.services.mods.workshop_mod_display_service import WorkshopModDisplayService
from tests.mock_factories import make_service_mock


@pytest.fixture
def mock_mod_metadata_provider() -> MagicMock:
    """Provides a mocked IModMetadataProvider."""
    # Default behavior: return the same mods given, no new dependencies
    # Default behavior for workshop details: return empty dict
    mock = make_service_mock(
        IModMetadataProvider,
        get_mod_dependencies=set(),
        get_workshop_mod_details={},
    )
    # Ensure async methods return coroutines
    mock.get_workshop_mod_details.__await__ = lambda self: self.return_value.__await__()
    return mock


@pytest.fixture
def mock_steam_integration() -> MagicMock:
    """Provides a mocked ISteamIntegrationService."""
    return make_service_mock(
        ISteamIntegrationService, find_steam_path=Path("/fake/steam")
    )


@pytest.fixture
def mock_server_manager() -> MagicMock:
    """Provides a mocked IServerManagerService."""
    # No favorites by default
    return make_service_mock(IServerManagerService, get_favorite_servers=[])


@pytest.fixture
def mock_preferences_controller() -> MagicMock:
    """Provides a mocked IPreferencesController."""
    return make_service_mock(IPreferencesController, get="workshop")  # Default strategy


@pytest.fixture
def mock_workshop_display_service() -> MagicMock:
    """Provides a mocked WorkshopModDisplayService."""
    mock = MagicMock(spec=WorkshopModDisplayService)
    mock.get_installed_mods_workshop_logic.return_value = set()
    return mock


@pytest.fixture
def mod_business_logic_service(
    mock_mod_metadata_provider: MagicMock,
    mock_steam_integration: MagicMock,
    mock_server_manager: MagicMock,
    mock_preferences_controller: MagicMock,
    mock_workshop_display_service: MagicMock,
) -> ModBusinessLogicService:
    """Provides a ModBusinessLogicService instance with mocked dependencies."""
    return ModBusinessLogicService(
        mod_metadata_provider=mock_mod_metadata_provider,
        steam_integration=mock_steam_integration,
        server_manager=mock_server_manager,
        preferences_controller=mock_preferences_controller,
        workshop_display_service=mock_workshop_display_service,
    )


class TestModBusinessLogicService:
    """Test cases for the ModBusinessLogicService."""

    @pytest.mark.asyncio
    async def test_get_installed_mods(
        self,
        mod_business_logic_service: ModBusinessLogicService,
        mock_workshop_display_service: MagicMock,
    ) -> None:
        """Test that get_installed_mod_ids correctly calls the display service."""
        mock_workshop_display_service.get_installed_mods_workshop_logic.return_value = {
            "123",
            "456",
        }
        installed_mods = await mod_business_logic_service.get_installed_mod_ids()
        assert installed_mods == {"123", "456"}
        mock_workshop_display_service.get_installed_mods_workshop_logic.assert_called_once()

    @pytest.mark.asyncio
    async def test_get_required_mods_no_favorites(
        self,
        mod_business_logic_service: ModBusinessLogicService,
        mock_server_manager: MagicMock,
    ) -> None:
        """Test that get_required_mod_ids returns an empty set when there are no favorite servers."""
        mock_server_manager.get_favorite_servers.return_value = []
        required_mods = await mod_business_logic_service.get_required_mod_ids()
        assert required_mods == set()

    @pytest.mark.asyncio
    async def test_get_required_mods_with_dependencies(
        self,
        mod_business_logic_service: ModBusinessLogicService,
        mock_server_manager: MagicMock,
        mock_mod_metadata_provider: MagicMock,
    ) -> None:
        """Test that get_required_mod_ids correctly resolves dependencies."""
        # Server requires mod '123'
        mock_server_manager.get_favorite_servers.return_value = [
            {"details": {"modIds": ["123"]}}
        ]
        # Mod '123' has a dependency on mod '456'
        # Override the fixture's default behavior
        mock_mod_metadata_provider.get_mod_dependencies.return_value = {"123", "456"}
        # Mock workshop details for dependency validation
        mock_mod_metadata_provider.get_workshop_mod_details.return_value = {
            "123": {"title": "Base Mod", "file_size": 100},
            "456": {"title": "Dep Mod", "file_size": 1000},
        }

        required_mods = await mod_business_logic_service.get_required_mod_ids()

        assert required_mods == {"123", "456"}
        mock_mod_metadata_provider.get_mod_dependencies.assert_called_once_with(["123"])

    @pytest.mark.asyncio
    async def test_get_required_mods_uses_cache(
        self,
        mod_business_logic_service: ModBusinessLogicService,
        mock_server_manager: MagicMock,
        mock_mod_metadata_provider: MagicMock,
    ) -> None:
        """Test that get_required_mod_ids uses its internal cache on subsequent calls."""
        mock_server_manager.get_favorite_servers.return_value = [
            {"details": {"modIds": ["123"]}}
        ]
        mock_mod_metadata_provider.get_mod_dependencies.return_value = {"123"}
        mock_mod_metadata_provider.get_workshop_mod_details.return_value = {
            "123": {"title": "Mod123", "file_size": 100}
        }

        # First call - should call the provider
        required1 = await mod_business_logic_service.get_required_mod_ids()
        assert required1 == {"123"}
        mock_mod_metadata_provider.get_mod_dependencies.assert_called_once()

        # Second call - should use cache and not call the provider again
        required2 = await mod_business_logic_service.get_required_mod_ids()
        assert required2 == {"123"}
        mock_mod_metadata_provider.get_mod_dependencies.assert_called_once()  # Still 1 call

    @pytest.mark.asyncio
    async def test_invalidate_required_mods_cache(
        self,
        mod_business_logic_service: ModBusinessLogicService,
        mock_server_manager: MagicMock,
        mock_mod_metadata_provider: MagicMock,
    ) -> None:
        """Test that invalidating the cache forces a re-fetch."""
        mock_server_manager.get_favorite_servers.return_value = [
            {"details": {"modIds": ["123"]}}
        ]
        mock_mod_metadata_provider.get_mod_dependencies.return_value = {"123"}

        # First call
        await mod_business_logic_service.get_required_mod_ids()
        mock_mod_metadata_provider.get_mod_dependencies.assert_called_once()

        # Invalidate cache
        mod_business_logic_service.invalidate_required_mods_cache()

        # Second call after invalidation
        await mod_business_logic_service.get_required_mod_ids()
        assert mock_mod_metadata_provider.get_mod_dependencies.call_count == 2

    @pytest.mark.asyncio
    async def test_get_unused_mods(
        self, mod_business_logic_service: ModBusinessLogicService
    ) -> None:
        """Test the logic for finding unused mods."""
        installed = {"1", "2", "3", "4"}
        required = {"1", "3"}
        unused = await mod_business_logic_service.get_unused_mod_ids(
            installed, required
        )
        assert unused == {"2", "4"}

        # Test with no unused mods
        installed2 = {"1", "2"}
        required2 = {"1", "2"}
        unused2 = await mod_business_logic_service.get_unused_mod_ids(
            installed2, required2
        )
        assert unused2 == set()
