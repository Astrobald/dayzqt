"""
Unit tests for ForceUpdateService.

Covers force update execution, cache invalidation, error handling,
and integration with mod management controller.
"""

from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from core.interfaces.mod_management_interface import IModManagementController
from core.services.mods.force_update_service import ForceUpdateService
from core.services.mods.mod_lock_service import ModLockService


@pytest.fixture
def mock_mod_management_controller() -> IModManagementController:
    """Create a mock mod management controller."""
    controller = MagicMock(spec=IModManagementController)
    return controller


@pytest.fixture
def mock_mod_lock_service() -> ModLockService:
    """Create a mock mod lock service."""
    lock_service = MagicMock(spec=ModLockService)
    return lock_service


@pytest.fixture
def force_update_service(
    mock_mod_management_controller: IModManagementController,
    mock_mod_lock_service: ModLockService,
) -> ForceUpdateService:
    """Create a ForceUpdateService with mocked dependencies."""
    return ForceUpdateService(
        mod_management_controller=mock_mod_management_controller,
        mod_lock_service=mock_mod_lock_service,
    )


class TestExecuteForceUpdate:
    """Tests for ForceUpdateService.execute_force_update()."""

    @pytest.mark.asyncio
    async def test_no_installed_mods_returns_zero(
        self,
        force_update_service: ForceUpdateService,
        mock_mod_management_controller: MagicMock,
    ) -> None:
        """Returns (0, 0) when no installed mods found."""
        mock_mod_management_controller.get_installed_mods_fast = AsyncMock(
            return_value=set()
        )

        success_count, fail_count = await force_update_service.execute_force_update()

        assert success_count == 0
        assert fail_count == 0
        mock_mod_management_controller.get_installed_mods_fast.assert_awaited_once()

    @pytest.mark.asyncio
    async def test_successful_force_update(
        self,
        force_update_service: ForceUpdateService,
        mock_mod_management_controller: MagicMock,
    ) -> None:
        """Successfully force updates all installed mods."""
        mock_mod_management_controller.get_installed_mods_fast = AsyncMock(
            return_value={"111", "222", "333"}
        )
        mock_mod_management_controller.load_mod_details_batch = AsyncMock(
            return_value={}
        )

        success_count, fail_count = await force_update_service.execute_force_update()

        assert success_count == 3
        assert fail_count == 0
        mock_mod_management_controller.get_installed_mods_fast.assert_awaited_once()
        mock_mod_management_controller.load_mod_details_batch.assert_awaited_once()

        # Verify force_refresh=True was passed
        call_kwargs = mock_mod_management_controller.load_mod_details_batch.call_args[1]
        assert call_kwargs["force_refresh"] is True

    @pytest.mark.asyncio
    async def test_force_update_with_single_mod(
        self,
        force_update_service: ForceUpdateService,
        mock_mod_management_controller: MagicMock,
    ) -> None:
        """Force updates a single mod."""
        mock_mod_management_controller.get_installed_mods_fast = AsyncMock(
            return_value={"111"}
        )
        mock_mod_management_controller.load_mod_details_batch = AsyncMock(
            return_value={}
        )

        success_count, fail_count = await force_update_service.execute_force_update()

        assert success_count == 1
        assert fail_count == 0

    @pytest.mark.asyncio
    async def test_force_update_failure_returns_counts(
        self,
        force_update_service: ForceUpdateService,
        mock_mod_management_controller: MagicMock,
    ) -> None:
        """Returns failure count when load_mod_details_batch raises exception."""
        mock_mod_management_controller.get_installed_mods_fast = AsyncMock(
            return_value={"111", "222"}
        )
        mock_mod_management_controller.load_mod_details_batch = AsyncMock(
            side_effect=RuntimeError("API error")
        )

        success_count, fail_count = await force_update_service.execute_force_update()

        assert success_count == 0
        assert fail_count == 2

    @pytest.mark.asyncio
    async def test_partial_failure_sets_counts(
        self,
        force_update_service: ForceUpdateService,
        mock_mod_management_controller: MagicMock,
    ) -> None:
        """Partial failure sets success and fail counts appropriately."""
        mock_mod_management_controller.get_installed_mods_fast = AsyncMock(
            return_value={"111", "222", "333"}
        )
        mock_mod_management_controller.load_mod_details_batch = AsyncMock(
            side_effect=KeyError("Missing key")
        )

        success_count, fail_count = await force_update_service.execute_force_update()

        assert success_count == 0
        assert fail_count == 3

    @pytest.mark.asyncio
    async def test_handles_attribute_error(
        self,
        force_update_service: ForceUpdateService,
        mock_mod_management_controller: MagicMock,
    ) -> None:
        """Handles AttributeError gracefully."""
        mock_mod_management_controller.get_installed_mods_fast = AsyncMock(
            return_value={"111"}
        )
        mock_mod_management_controller.load_mod_details_batch = AsyncMock(
            side_effect=AttributeError("No attribute")
        )

        success_count, fail_count = await force_update_service.execute_force_update()

        assert success_count == 0
        assert fail_count == 1

    @pytest.mark.asyncio
    async def test_handles_oserror(
        self,
        force_update_service: ForceUpdateService,
        mock_mod_management_controller: MagicMock,
    ) -> None:
        """Handles OSError gracefully."""
        mock_mod_management_controller.get_installed_mods_fast = AsyncMock(
            return_value={"111"}
        )
        mock_mod_management_controller.load_mod_details_batch = AsyncMock(
            side_effect=OSError("Disk full")
        )

        success_count, fail_count = await force_update_service.execute_force_update()

        assert success_count == 0
        assert fail_count == 1

    @pytest.mark.asyncio
    async def test_outer_exception_returns_zero_zero(
        self,
        force_update_service: ForceUpdateService,
        mock_mod_management_controller: MagicMock,
    ) -> None:
        """Outer exception returns (0, 0)."""
        mock_mod_management_controller.get_installed_mods_fast = AsyncMock(
            side_effect=RuntimeError("Fatal error")
        )

        success_count, fail_count = await force_update_service.execute_force_update()

        assert success_count == 0
        assert fail_count == 0

    @pytest.mark.asyncio
    async def test_converts_mods_to_list(
        self,
        force_update_service: ForceUpdateService,
        mock_mod_management_controller: MagicMock,
    ) -> None:
        """Converts set of mods to list before processing."""
        mock_mod_management_controller.get_installed_mods_fast = AsyncMock(
            return_value={"111", "222", "333"}
        )
        mock_mod_management_controller.load_mod_details_batch = AsyncMock(
            return_value={}
        )

        await force_update_service.execute_force_update()

        # Verify load_mod_details_batch received a list
        call_args = mock_mod_management_controller.load_mod_details_batch.call_args[0]
        assert isinstance(call_args[0], list)
        assert set(call_args[0]) == {"111", "222", "333"}

    @pytest.mark.asyncio
    async def test_calls_invalidate_cache(
        self,
        force_update_service: ForceUpdateService,
        mock_mod_management_controller: MagicMock,
    ) -> None:
        """Calls _invalidate_cache before processing."""
        mock_mod_management_controller.get_installed_mods_fast = AsyncMock(
            return_value=set()
        )

        with patch.object(force_update_service, "_invalidate_cache") as mock_invalidate:
            await force_update_service.execute_force_update()

            mock_invalidate.assert_called_once()


class TestInvalidateCache:
    """Tests for ForceUpdateService._invalidate_cache()."""

    @pytest.mark.asyncio
    async def test_calls_invalidate_cache_on_controller(
        self,
        force_update_service: ForceUpdateService,
        mock_mod_management_controller: MagicMock,
    ) -> None:
        """Calls controller.invalidate_cache() if available."""
        mock_mod_management_controller.invalidate_cache = MagicMock()

        await force_update_service._invalidate_cache()

        mock_mod_management_controller.invalidate_cache.assert_called_once()

    @pytest.mark.asyncio
    async def test_handles_missing_invalidate_cache_method(
        self,
        force_update_service: ForceUpdateService,
        mock_mod_management_controller: MagicMock,
    ) -> None:
        """Handles controller without invalidate_cache method."""
        # Remove the invalidate_cache attribute completely
        if hasattr(mock_mod_management_controller, "invalidate_cache"):
            delattr(mock_mod_management_controller, "invalidate_cache")

        # Should not raise
        await force_update_service._invalidate_cache()

    @pytest.mark.asyncio
    async def test_handles_attribute_error_gracefully(
        self,
        force_update_service: ForceUpdateService,
        mock_mod_management_controller: MagicMock,
    ) -> None:
        """Handles AttributeError gracefully."""
        mock_mod_management_controller.invalidate_cache = MagicMock(
            side_effect=AttributeError("No invalidate_cache")
        )

        # Should not raise
        await force_update_service._invalidate_cache()

    @pytest.mark.asyncio
    async def test_handles_runtime_error(
        self,
        force_update_service: ForceUpdateService,
        mock_mod_management_controller: MagicMock,
    ) -> None:
        """Handles RuntimeError gracefully."""
        mock_mod_management_controller.invalidate_cache = MagicMock(
            side_effect=RuntimeError("Cache error")
        )

        # Should not raise
        await force_update_service._invalidate_cache()


class TestEdgeCases:
    """Tests for edge cases."""

    @pytest.mark.asyncio
    async def test_empty_set_of_mods(
        self,
        force_update_service: ForceUpdateService,
        mock_mod_management_controller: MagicMock,
    ) -> None:
        """Handles empty set of installed mods."""
        mock_mod_management_controller.get_installed_mods_fast = AsyncMock(
            return_value=set()
        )

        success_count, fail_count = await force_update_service.execute_force_update()

        assert success_count == 0
        assert fail_count == 0
        mock_mod_management_controller.load_mod_details_batch.assert_not_awaited()

    @pytest.mark.asyncio
    async def test_large_number_of_mods(
        self,
        force_update_service: ForceUpdateService,
        mock_mod_management_controller: MagicMock,
    ) -> None:
        """Handles large number of mods."""
        mods = {str(i) for i in range(1000)}
        mock_mod_management_controller.get_installed_mods_fast = AsyncMock(
            return_value=mods
        )
        mock_mod_management_controller.load_mod_details_batch = AsyncMock(
            return_value={}
        )

        success_count, fail_count = await force_update_service.execute_force_update()

        assert success_count == 1000
        assert fail_count == 0

    @pytest.mark.asyncio
    async def test_load_mod_details_batch_returns_partial_success(
        self,
        force_update_service: ForceUpdateService,
        mock_mod_management_controller: MagicMock,
    ) -> None:
        """Load details partial success still counts all as success."""
        mock_mod_management_controller.get_installed_mods_fast = AsyncMock(
            return_value={"111", "222"}
        )
        # Return partial results (simulating some succeeded, some failed)
        mock_mod_management_controller.load_mod_details_batch = AsyncMock(
            return_value={"111": {}, "222": {}}
        )

        success_count, fail_count = await force_update_service.execute_force_update()

        # Since no exception, all counted as success
        assert success_count == 2
        assert fail_count == 0

    @pytest.mark.asyncio
    async def test_verifies_force_refresh_parameter(
        self,
        force_update_service: ForceUpdateService,
        mock_mod_management_controller: MagicMock,
    ) -> None:
        """Verifies force_refresh=True is always passed."""
        mock_mod_management_controller.get_installed_mods_fast = AsyncMock(
            return_value={"111"}
        )
        mock_mod_management_controller.load_mod_details_batch = AsyncMock(
            return_value={}
        )

        await force_update_service.execute_force_update()

        # Check that force_refresh was True
        _, kwargs = mock_mod_management_controller.load_mod_details_batch.call_args
        assert kwargs.get("force_refresh") is True


class TestModLockServiceIntegration:
    """Tests for mod lock service integration."""

    @pytest.mark.asyncio
    async def test_mod_lock_service_initialization(
        self,
        mock_mod_management_controller: IModManagementController,
        mock_mod_lock_service: ModLockService,
    ) -> None:
        """Service initializes with mod lock service."""
        service = ForceUpdateService(
            mod_management_controller=mock_mod_management_controller,
            mod_lock_service=mock_mod_lock_service,
        )

        assert service._mod_lock_service is mock_mod_lock_service
        assert service._mod_management_controller is mock_mod_management_controller

    @pytest.mark.asyncio
    async def test_mod_lock_service_stored_correctly(
        self, force_update_service: ForceUpdateService
    ) -> None:
        """Mod lock service is stored and accessible."""
        assert hasattr(force_update_service, "_mod_lock_service")
        assert force_update_service._mod_lock_service is not None
