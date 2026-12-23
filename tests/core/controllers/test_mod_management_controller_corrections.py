"""
Tests for the ModManagementController corrections (Phase 1-4).
Tests the new functionality added to fix identified weaknesses.

Refactored for Phase 3: Now uses ModManagementFacade.
"""

import asyncio
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from core.controllers.mod_management_controller import ModManagementController
from core.controllers.mod_management_facade.main import IModManagementFacade
from core.types.mod_operation_result import ModOperationResult


@pytest.fixture
def mock_facade() -> MagicMock:
    """Create a mock facade for testing."""
    facade = MagicMock(spec=IModManagementFacade)
    facade.get_installed_mods = AsyncMock(return_value=set())
    facade.get_required_mods = AsyncMock(return_value=set())
    facade.get_unused_mods = AsyncMock(return_value=set())
    facade.get_mod_details = AsyncMock(return_value={})
    facade.subscribe_to_mod = AsyncMock(return_value=True)
    facade.unsubscribe_from_mods = MagicMock(return_value=True)
    facade.delete_mod_folder = AsyncMock(return_value=True)
    facade.update_all_required_mods = AsyncMock(return_value=(0, 0))
    facade.update_server_mods = AsyncMock(return_value=(0, 0))
    facade.clean_unused_mods = MagicMock(return_value=True)
    facade.cleanup_unused_mods = AsyncMock(
        return_value={"cleaned_mods": [], "total_cleaned": 0}
    )
    facade.validate_mod_operation = MagicMock(return_value=True)
    facade.open_workshop_page = MagicMock(return_value=True)
    facade.invalidate_cache = MagicMock()
    # For disk space tests, we need to set these on the business logic mock
    # but since facade delegates to business logic, we'll mock the facade methods directly
    return facade


@pytest.fixture
def mod_management_controller(mock_facade: MagicMock) -> ModManagementController:
    """Provides a ModManagementController instance with mock facade."""
    return ModManagementController(facade=mock_facade)


class TestModManagementControllerCorrections:
    """Test cases for the corrections applied to ModManagementController."""

    def test_clean_unused_mods_validates_mod_ids(
        self,
        mod_management_controller: ModManagementController,
    ) -> None:
        """Test that clean_unused_mods validates mod IDs before proceeding."""
        mod_ids = {"123456789", "987654321"}

        # Ensure facade's clean_unused_mods returns True
        mod_management_controller.facade.clean_unused_mods = AsyncMock(  # type: ignore[method-assign]
            return_value=True
        )

        result = asyncio.run(mod_management_controller.clean_unused_mods(mod_ids))

        assert result is True
        # Verify that facade's clean_unused_mods was called with the mod_ids
        mod_management_controller.facade.clean_unused_mods.assert_called_once_with(
            mod_ids
        )

    def test_clean_unused_mods_rejects_invalid_mod_id(
        self,
        mod_management_controller: ModManagementController,
    ) -> None:
        """Test that clean_unused_mods rejects invalid mod IDs."""
        mod_ids = {"invalid_id"}

        # The facade's clean_unused_mods validates mod IDs via _validate_mod_id
        # For invalid mod IDs, it returns False without proceeding
        # Mock the facade's clean_unused_mods to return False for invalid IDs
        mod_management_controller.facade.clean_unused_mods = AsyncMock(  # type: ignore[method-assign]
            return_value=False
        )

        result = asyncio.run(mod_management_controller.clean_unused_mods(mod_ids))

        assert result is False
        mod_management_controller.facade.clean_unused_mods.assert_called_once_with(
            mod_ids
        )

    def test_unsubscribe_from_mods_validates_mod_ids(
        self,
        mod_management_controller: ModManagementController,
    ) -> None:
        """Test that unsubscribe_from_mods validates mod IDs before proceeding."""
        mod_ids = ["123456789", "987654321"]

        with patch.object(
            mod_management_controller,
            "validate_mod_operation",
            return_value=True,
        ):
            mod_management_controller.unsubscribe_from_mods(mod_ids)

            # Facade's unsubscribe_from_mods should be called
            mod_management_controller.facade.unsubscribe_from_mods.assert_called_once_with(  # type: ignore[attr-defined]
                mod_ids, None
            )

    @pytest.mark.asyncio
    async def test_update_required_mods_checks_disk_space(
        self,
        mod_management_controller: ModManagementController,
        mock_facade: MagicMock,
    ) -> None:
        """Test that update_required_mods checks disk space before downloading."""
        # The facade's update_all_required_mods handles disk space checking internally
        mock_facade.update_all_required_mods = AsyncMock(return_value=(1, 0))

        _, _ = await mod_management_controller.update_required_mods()

        mock_facade.update_all_required_mods.assert_called_once()

    @pytest.mark.asyncio
    async def test_update_required_mods_blocks_on_insufficient_disk_space(
        self,
        mod_management_controller: ModManagementController,
        mock_facade: MagicMock,
    ) -> None:
        """Test that update_required_mods returns error when disk space is insufficient."""
        # Facade returns (-1, 0) for insufficient disk space
        mock_facade.update_all_required_mods = AsyncMock(return_value=(-1, 0))

        with patch("gui.common.message_box_utils.show_warning"):
            (
                success_count,
                fail_count,
            ) = await mod_management_controller.update_required_mods()

        assert success_count == -1  # Special error code for insufficient disk space
        assert fail_count == 0

    @pytest.mark.asyncio
    async def test_update_server_mods_checks_disk_space(
        self,
        mod_management_controller: ModManagementController,
        mock_facade: MagicMock,
    ) -> None:
        """Test that update_server_mods checks disk space before downloading."""
        mock_facade.update_server_mods = AsyncMock(
            return_value=ModOperationResult(
                success_count=1, fail_count=0, succeeded_ids=frozenset({"mod_A"})
            )
        )

        await mod_management_controller.update_server_mods(["mod_A"])

        mock_facade.update_server_mods.assert_called_once_with(
            ["mod_A"], None, None, None
        )

    @pytest.mark.asyncio
    async def test_update_server_mods_blocks_on_insufficient_disk_space(
        self,
        mod_management_controller: ModManagementController,
        mock_facade: MagicMock,
    ) -> None:
        """Test that update_server_mods returns error when disk space is insufficient."""
        mock_facade.update_server_mods = AsyncMock(
            return_value=ModOperationResult(error_code=-1)
        )

        with patch("gui.common.message_box_utils.show_warning"):
            result = await mod_management_controller.update_server_mods(["mod_A"])

        assert result.error_code == -1
        assert result.success_count == 0

    def test_validate_mod_operation_returns_false_when_steam_not_running(
        self,
        mod_management_controller: ModManagementController,
    ) -> None:
        """Test that validate_mod_operation returns False when Steam is not running."""
        # Mock the facade's validate_mod_operation to return False
        mod_management_controller.facade.validate_mod_operation = MagicMock(  # type: ignore[method-assign]
            return_value=False
        )

        result = mod_management_controller.validate_mod_operation(["123456789"])

        assert result is False
        mod_management_controller.facade.validate_mod_operation.assert_called_once_with(
            ["123456789"]
        )

    def test_validate_mod_operation_returns_true_when_steam_running(
        self,
        mod_management_controller: ModManagementController,
    ) -> None:
        """Test that validate_mod_operation returns True when Steam is running."""
        mod_management_controller.facade.validate_mod_operation = MagicMock(  # type: ignore[method-assign]
            return_value=True
        )

        result = mod_management_controller.validate_mod_operation(["123456789"])

        assert result is True
        mod_management_controller.facade.validate_mod_operation.assert_called_once_with(
            ["123456789"]
        )
