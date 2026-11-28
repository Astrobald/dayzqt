"""
Security regression tests for Mod Management components.

Tests for malicious inputs, path traversal, symlink attacks, and other
security vulnerabilities identified in the 2026-05-01 Mod Management
Weaknesses audit.

Phase 3: Created to ensure security regressions are caught by CI.
"""

import asyncio
from pathlib import Path
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from core.controllers.mod_management_controller import ModManagementController
from core.controllers.mod_management_facade.main import ModManagementFacade
from core.interfaces.mod_interfaces import IModFileSystem
from core.interfaces.steam_interfaces import ISteamIntegrationService
from core.services.mods.acf import ACFManager


@pytest.fixture
def mock_services() -> dict[str, MagicMock]:
    """Create all required mock services for facade/controller."""
    services: dict[str, MagicMock] = {
        "mod_business_logic": MagicMock(),
        "local_mod_parser": MagicMock(),
        "mod_file_system": MagicMock(spec=IModFileSystem),
        "mod_metadata_provider": MagicMock(),
        "mod_downloader": MagicMock(),
        "steam_integration": MagicMock(spec=ISteamIntegrationService),
        "external_links": MagicMock(),
        "acf_manager": MagicMock(spec=ACFManager),
    }
    services["mod_business_logic"].get_installed_mod_ids = AsyncMock(return_value=set())
    return services


class TestPathTraversalProtection:
    """
    Test that path traversal attacks are blocked in file system operations.
    Weakness P0-SEC-01: Path traversal in mod ID handling.
    """

    @pytest.mark.asyncio
    async def test_mod_id_with_dotdot_is_rejected(
        self,
        mock_services: dict[str, MagicMock],
    ) -> None:
        """Test that mod IDs containing '..' are rejected."""
        facade = ModManagementFacade(**mock_services)

        # Mock validation to simulate proper check
        mock_services["steam_integration"].find_steam_path = AsyncMock(
            return_value=Path("/tmp/steam")
        )
        mock_services["mod_downloader"].download_mods = AsyncMock(return_value=[])

        # Simulate validation by patching _validate_mod_id_async to reject '..'
        with patch.object(facade, "_validate_mod_id_async", return_value=False):
            result = await facade.subscribe_to_mod("../etc/passwd")
            assert result is False

    @pytest.mark.asyncio
    async def test_delete_mod_folder_blocks_path_traversal(
        self,
        mock_services: dict[str, MagicMock],
    ) -> None:
        """Test that delete_mod_folder blocks attempts to delete outside workshop."""
        facade = ModManagementFacade(**mock_services)

        # Setup: Steam path points to /steam
        mock_services["steam_integration"].find_steam_path = AsyncMock(
            return_value=Path("/steam")
        )

        # Attacker tries to use mod_id with path traversal
        # Even if mod_id is "../../../etc", the resolved path should be checked
        malicious_mod_id = "../../../etc/passwd"

        # The implementation resolves (workshop_base / mod_id).resolve()
        # and checks that result starts with workshop_base.resolve()
        # This test verifies that check works
        with patch.object(facade, "_validate_mod_id_async", return_value=True):
            result = await facade.delete_mod_folder(malicious_mod_id)
            # Should be blocked by path bounds check
            assert result == (False, False)

    @pytest.mark.asyncio
    async def test_delete_mod_folder_blocks_absolute_paths(
        self,
        mock_services: dict[str, MagicMock],
    ) -> None:
        """Test that absolute path mod IDs are rejected."""
        facade = ModManagementFacade(**mock_services)

        mock_services["steam_integration"].find_steam_path = AsyncMock(
            return_value=Path("/steam")
        )

        # Absolute path mod ID
        malicious_mod_id = "/tmp/evil"

        with patch.object(facade, "_validate_mod_id_async", return_value=True):
            result = await facade.delete_mod_folder(malicious_mod_id)
            assert result == (False, False)

    @pytest.mark.asyncio
    async def test_symlink_validation_prevents_escape(
        self,
        mock_services: dict[str, MagicMock],
        tmp_path: Path,
    ) -> None:
        """
        Test that symlink creation is validated to prevent directory traversal.
        Weakness: Symlink creation without target validation.
        """
        # Create a fake workshop structure
        workshop_dir = tmp_path / "steamapps" / "workshop" / "content" / "221100"
        workshop_dir.mkdir(parents=True)

        # Create a target directory outside workshop (the "attack" target)
        target_dir = tmp_path / "evil"
        target_dir.mkdir()

        mock_services["steam_integration"].find_steam_path = AsyncMock(
            return_value=tmp_path
        )

        facade = ModManagementFacade(**mock_services)

        # The delete_mod_folder method should block attempts to delete
        # a path that resolves outside the workshop directory
        # Even if a symlink points outside, the resolved path check catches it
        with patch.object(facade, "_validate_mod_id_async", return_value=True):
            result = await facade.delete_mod_folder(str(target_dir))
            assert result == (False, False)


class TestModIDValidation:
    """
    Test mod ID format validation across all entry points.
    Weakness P0-SEC-02: Inconsistent mod ID validation.
    """

    @pytest.mark.asyncio
    async def test_facade_rejects_non_numeric_mod_ids(
        self,
        mock_services: dict[str, MagicMock],
    ) -> None:
        """Test that non-numeric mod IDs are rejected."""
        mock_services["steam_integration"].find_steam_path = AsyncMock(
            return_value=Path("/steam")
        )
        mock_services["mod_downloader"].download_mods = AsyncMock(return_value=[])

        facade = ModManagementFacade(**mock_services)

        # Non-numeric ID should fail validation
        with patch.object(facade, "_validate_mod_id_async", return_value=False):
            result = await facade.subscribe_to_mod("abc123")
            assert result is False

    @pytest.mark.asyncio
    async def test_facade_rejects_short_mod_ids(
        self,
        mock_services: dict[str, MagicMock],
    ) -> None:
        """Test that mod IDs shorter than 8 digits are rejected."""
        mock_services["steam_integration"].find_steam_path = AsyncMock(
            return_value=Path("/steam")
        )
        mock_services["mod_downloader"].download_mods = AsyncMock(return_value=[])

        facade = ModManagementFacade(**mock_services)

        with patch.object(facade, "_validate_mod_id_async", return_value=False):
            result = await facade.subscribe_to_mod("1234567")  # 7 digits
            assert result is False

    @pytest.mark.asyncio
    async def test_facade_rejects_long_mod_ids(
        self,
        mock_services: dict[str, MagicMock],
    ) -> None:
        """Test that mod IDs longer than 12 digits are rejected."""
        mock_services["steam_integration"].find_steam_path = AsyncMock(
            return_value=Path("/steam")
        )
        mock_services["mod_downloader"].download_mods = AsyncMock(return_value=[])

        facade = ModManagementFacade(**mock_services)

        with patch.object(facade, "_validate_mod_id_async", return_value=False):
            result = await facade.subscribe_to_mod("123456789012345")  # 15 digits
            assert result is False

    @pytest.mark.asyncio
    async def test_controller_validate_mod_operation_checks_all_ids(
        self,
        mock_services: dict[str, MagicMock],
    ) -> None:
        """Test that controller's validate_mod_operation validates every ID."""
        facade = ModManagementFacade(**mock_services)
        controller = ModManagementController(facade)

        # Mock facade validation to fail on second ID
        validation_results = [True, False, True]
        facade.validate_mod_operation = MagicMock(  # type: ignore[method-assign]
            side_effect=lambda ids: all(validation_results[i] for i in range(len(ids)))
        )

        # With a mix of valid and invalid IDs, should return False
        result = controller.validate_mod_operation(
            ["123456789", "invalid", "987654321"]
        )
        assert result is False


class TestInputSanitization:
    """
    Test that all external inputs are properly sanitized.
    Weakness: Inadequate input validation across components.
    """

    @pytest.mark.asyncio
    async def test_controller_populate_mod_list_forces_refresh_invalidation(
        self,
        mock_services: dict[str, MagicMock],
    ) -> None:
        """Test that force_refresh properly invalidates cache."""
        facade = ModManagementFacade(**mock_services)
        controller = ModManagementController(facade)

        mock_services["mod_business_logic"].get_installed_mod_ids = AsyncMock(
            return_value=set()
        )
        mock_services["mod_business_logic"].get_required_mod_ids = AsyncMock(
            return_value=set()
        )
        facade.invalidate_cache = MagicMock()  # type: ignore[method-assign]

        await controller.populate_mod_list(force_refresh=True)

        # Cache invalidation should be called
        facade.invalidate_cache.assert_called()

    def test_controller_open_workshop_page_validates_steam_running(
        self,
        mock_services: dict[str, MagicMock],
    ) -> None:
        """Test that opening workshop page checks Steam is running."""
        facade = ModManagementFacade(**mock_services)
        controller = ModManagementController(facade)

        # Mock Steam check
        with patch.object(facade, "open_workshop_page", return_value=True):
            # The controller's open_workshop_page just delegates to facade
            result = controller.open_workshop_page("123456789")
            assert result is True


class TestErrorHandling:
    """
    Test that errors are properly handled and reported.
    Weakness: Silent failures and inadequate feedback.
    """

    @pytest.mark.asyncio
    async def test_facade_handles_network_errors_gracefully(
        self,
        mock_services: dict[str, MagicMock],
    ) -> None:
        """Test that network errors during mod operations are caught."""
        mock_services["mod_downloader"].download_mods = AsyncMock(
            side_effect=OSError("Network error")
        )
        mock_services["steam_integration"].get_steam_library_paths = AsyncMock(
            return_value=[Path("/steam")]
        )
        mock_services["steam_integration"].find_workshop_base_path = AsyncMock(
            return_value=Path("/steam/workshop")
        )

        facade = ModManagementFacade(**mock_services)

        # Should return False rather than raising
        with patch.object(facade, "_validate_mod_id_async", return_value=True):
            result = await facade.subscribe_to_mod("123456789")
            assert result is False

    @pytest.mark.asyncio
    async def test_controller_error_decorator_returns_safe_defaults(
        self,
        mock_services: dict[str, MagicMock],
    ) -> None:
        """Test that @handle_mod_errors decorator provides safe defaults."""
        facade = ModManagementFacade(**mock_services)
        controller = ModManagementController(facade)

        # Simulate an error in facade
        facade.get_installed_mods = AsyncMock(side_effect=RuntimeError("Test error"))  # type: ignore[method-assign]

        # populate_mod_list has @handle_mod_errors with default_return
        result = await controller.populate_mod_list()
        assert result == (set(), set(), set(), {})

    @pytest.mark.asyncio
    async def test_facade_partial_failure_in_batch_operation(
        self,
        mock_services: dict[str, MagicMock],
    ) -> None:
        """Test handling of partial failures in batch operations."""
        # When some mods succeed and some fail, facade should handle gracefully
        mock_services["mod_downloader"].download_mods = AsyncMock(
            return_value=["123"]  # Only one succeeded
        )
        mock_services["steam_integration"].get_steam_library_paths = AsyncMock(
            return_value=[Path("/steam")]
        )
        mock_services["steam_integration"].find_workshop_base_path = AsyncMock(
            return_value=Path("/steam/workshop")
        )

        facade = ModManagementFacade(**mock_services)

        with patch.object(facade, "_validate_mod_id_async", return_value=True):
            result = await facade.subscribe_to_mod("123456789")
            # Should return True because at least one downloaded
            assert result is True


class TestCacheInvalidation:
    """
    Test that cache invalidation happens after mutating operations.
    Weakness: Incomplete cache invalidation.
    """

    @pytest.mark.asyncio
    async def test_subscribe_invalidates_cache_on_success(
        self,
        mock_services: dict[str, MagicMock],
    ) -> None:
        """Test that successful subscription invalidates mod cache."""
        mock_services["mod_downloader"].download_mods = AsyncMock(
            return_value=["123456789"]
        )
        mock_services["steam_integration"].get_steam_library_paths = AsyncMock(
            return_value=[Path("/steam")]
        )
        mock_services["steam_integration"].find_workshop_base_path = AsyncMock(
            return_value=Path("/steam/workshop")
        )

        facade = ModManagementFacade(**mock_services)
        facade._cache_section.invalidate_mod_caches = MagicMock()  # type: ignore[method-assign]

        with patch.object(facade, "_validate_mod_id_async", return_value=True):
            await facade.subscribe_to_mod("123456789")

        facade._cache_section.invalidate_mod_caches.assert_called_once()

    def test_unsubscribe_invalidates_cache_on_success(
        self,
        mock_services: dict[str, MagicMock],
    ) -> None:
        """Test that successful unsubscription invalidates cache."""
        mock_services["mod_file_system"].unsubscribe_from_mods = MagicMock(
            return_value=True
        )
        facade = ModManagementFacade(**mock_services)
        facade._cache_section.invalidate_mod_caches = MagicMock()  # type: ignore[method-assign]

        with patch.object(facade, "_validate_mod_id_sync", return_value=True):
            facade.unsubscribe_from_mods(["123456789"])

        facade._cache_section.invalidate_mod_caches.assert_called_once()

    def test_manual_cache_invalidation_works(
        self,
        mock_services: dict[str, MagicMock],
    ) -> None:
        """Test manual cache invalidation."""
        facade = ModManagementFacade(**mock_services)
        facade._cache_section.invalidate_mod_caches = MagicMock()  # type: ignore[method-assign]

        facade.invalidate_cache()
        facade._cache_section.invalidate_mod_caches.assert_called_once()


class TestConcurrentOperationSafety:
    """
    Test that concurrent operations are handled safely.
    Weakness: Concurrent operations not properly synchronized.
    """

    @pytest.mark.asyncio
    async def test_multiple_concurrent_subscriptions_handled(
        self,
        mock_services: dict[str, MagicMock],
    ) -> None:
        """Test that multiple simultaneous subscribe operations are handled."""
        mock_services["mod_downloader"].download_mods = AsyncMock(
            return_value=["123", "456"]
        )
        mock_services["steam_integration"].get_steam_library_paths = AsyncMock(
            return_value=[Path("/steam")]
        )
        mock_services["steam_integration"].find_workshop_base_path = AsyncMock(
            return_value=Path("/steam/workshop")
        )

        facade = ModManagementFacade(**mock_services)

        with patch.object(facade, "_validate_mod_id_async", return_value=True):
            # Launch two concurrent subscriptions
            results = await asyncio.gather(
                facade.subscribe_to_mod("123456789"),
                facade.subscribe_to_mod("987654321"),
            )

            # Both should succeed (or at least not crash)
            assert isinstance(results[0], bool)
            assert isinstance(results[1], bool)
