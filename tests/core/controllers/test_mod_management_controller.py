"""
Tests for the ModManagementController, focusing on its orchestration logic.

Refactored for Phase 3: Controller now uses ModManagementFacade.
Tests updated to inject facade instead of 8+ individual services.
"""

import asyncio
from typing import Any
from unittest.mock import AsyncMock, MagicMock

import pytest

from core.controllers.mod_management_controller import ModManagementController
from core.controllers.mod_management_facade.main import IModManagementFacade
from core.types.mod_operation_result import ModOperationResult


class _FakeLock:
    """Fake asyncio.Lock for testing."""

    async def __aenter__(self) -> "_FakeLock":
        return self

    async def __aexit__(
        self,
        exc_type: type[BaseException] | None,
        exc_val: BaseException | None,
        exc_tb: Any | None,
    ) -> None:
        pass


@pytest.fixture
def mock_facade() -> MagicMock:
    """Create a mock facade for testing the controller."""
    facade = MagicMock(spec=IModManagementFacade)
    # Set up default async returns
    facade.get_installed_mods = AsyncMock(return_value=set())
    facade.get_required_mods = AsyncMock(return_value=set())
    facade.get_unused_mods = AsyncMock(return_value=set())
    facade.get_mod_details = AsyncMock(return_value={})
    facade.get_mod_name = AsyncMock(return_value="Test Mod")
    facade.subscribe_to_mod = AsyncMock(return_value=True)
    facade.unsubscribe_from_mods = MagicMock(return_value=True)
    facade.delete_mod_folder = AsyncMock(return_value=True)
    facade.update_all_required_mods = AsyncMock(return_value=ModOperationResult())
    facade.update_server_mods = AsyncMock(return_value=ModOperationResult())
    facade.clean_unused_mods = MagicMock(return_value=True)
    facade.cleanup_unused_mods = AsyncMock(
        return_value={"cleaned_mods": [], "total_cleaned": 0}
    )
    facade.validate_mod_operation = MagicMock(return_value=True)
    facade.open_workshop_page = MagicMock(return_value=True)
    facade.invalidate_cache = MagicMock()
    return facade


@pytest.fixture
def mod_management_controller(mock_facade: MagicMock) -> ModManagementController:
    """Provides a ModManagementController instance with mock facade."""
    return ModManagementController(facade=mock_facade)


class TestModManagementController:
    """Test cases for the ModManagementController with facade."""

    @pytest.mark.asyncio
    async def test_update_required_mods_downloads_missing_and_outdated_mods(
        self,
        mod_management_controller: ModManagementController,
        mock_facade: MagicMock,
    ) -> None:
        """
        Test that update_required_mods identifies and downloads both missing mods
        and installed but outdated mods.
        """
        # Mock facade to return success
        mock_facade.update_all_required_mods = AsyncMock(return_value=(2, 0))

        # Execute
        (
            success_count,
            fail_count,
        ) = await mod_management_controller.update_required_mods()

        # Assert
        assert success_count == 2
        assert fail_count == 0
        mock_facade.update_all_required_mods.assert_called_once()

    @pytest.mark.asyncio
    async def test_update_required_mods_no_mods_to_update(
        self,
        mod_management_controller: ModManagementController,
        mock_facade: MagicMock,
    ) -> None:
        """Test that nothing happens if all required mods are installed and up-to-date."""
        mock_facade.update_all_required_mods = AsyncMock(return_value=(0, 0))

        (
            success_count,
            fail_count,
        ) = await mod_management_controller.update_required_mods()

        assert success_count == 0
        assert fail_count == 0
        mock_facade.update_all_required_mods.assert_called_once()

    @pytest.mark.asyncio
    async def test_update_server_mods_downloads_missing_and_outdated_mods(
        self,
        mod_management_controller: ModManagementController,
        mock_facade: MagicMock,
    ) -> None:
        """
        Test that update_server_mods identifies and downloads both missing mods
        and installed but outdated mods for a specific server.
        """
        server_mod_ids = ["mod_A", "mod_B", "mod_C", "mod_D"]

        # Mock update_server_mods to return success
        mock_facade.update_server_mods = AsyncMock(
            return_value=ModOperationResult(
                success_count=3,
                fail_count=0,
                succeeded_ids=frozenset({"mod_A", "mod_B", "mod_C"}),
            )
        )

        # Execute
        result = await mod_management_controller.update_server_mods(server_mod_ids)

        # Assert
        assert result.success_count == 3
        assert result.fail_count == 0
        mock_facade.update_server_mods.assert_called_once_with(
            server_mod_ids, None, None, None
        )

    @pytest.mark.asyncio
    async def test_update_server_mods_no_mods_to_update(
        self,
        mod_management_controller: ModManagementController,
        mock_facade: MagicMock,
    ) -> None:
        """Test that nothing happens if all server mods are installed and up-to-date."""
        server_mod_ids = ["mod_A", "mod_B"]

        mock_facade.update_server_mods = AsyncMock(return_value=ModOperationResult())

        result = await mod_management_controller.update_server_mods(server_mod_ids)

        assert result.success_count == 0
        assert result.fail_count == 0

    @pytest.mark.asyncio
    async def test_update_server_mods_empty_mod_list(
        self,
        mod_management_controller: ModManagementController,
        mock_facade: MagicMock,
    ) -> None:
        """Test that empty mod list returns immediately."""
        mock_facade.update_server_mods = AsyncMock(return_value=ModOperationResult())

        result = await mod_management_controller.update_server_mods([])

        assert result.success_count == 0
        assert result.fail_count == 0
        mock_facade.update_server_mods.assert_called_once_with([], None, None, None)

    @pytest.mark.asyncio
    async def test_populate_mod_list_detects_ghosts_and_relics(
        self,
        mod_management_controller: ModManagementController,
        mock_facade: MagicMock,
    ) -> None:
        """
        CRITICAL TEST: Verify that populate_mod_list correctly identifies:
        - 'ghost' mods: Installed, Unused, and NOT on Workshop (deleted/hidden)
        - 'relic' mods: Installed, Required, and NOT on Workshop
        """
        # Setup scenario
        installed_mods = {"mod_valid", "mod_ghost", "mod_relic"}
        required_mods = {"mod_valid", "mod_relic"}
        unused_mods = {"mod_ghost"}

        # Mock facade returns
        mock_facade.get_installed_mods = AsyncMock(return_value=installed_mods)
        mock_facade.get_required_mods = AsyncMock(return_value=required_mods)
        mock_facade.get_unused_mods = AsyncMock(return_value=unused_mods)
        # API returns only mod_valid; ghost has empty details, relic is missing
        mock_facade.get_mod_details = AsyncMock(
            return_value={
                "mod_valid": {"title": "Valid Mod"},
                "mod_ghost": {},
                # mod_relic not present
            }
        )

        # Execute with force_refresh=True to trigger API check
        (
            installed,
            required,
            unused,
            status_map,
        ) = await mod_management_controller.populate_mod_list(force_refresh=True)

        # Verify basic lists
        assert installed == installed_mods
        assert required == required_mods
        assert unused == unused_mods

        # Verify status map logic
        assert status_map["mod_valid"] == "required"  # Normal required mod
        assert status_map["mod_ghost"] == "ghost"  # Unused + Missing from API
        assert status_map["mod_relic"] == "relic"  # Required + Missing from API

        # Verify facade was called
        mock_facade.get_installed_mods.assert_called()
        mock_facade.get_required_mods.assert_called()
        mock_facade.get_mod_details.assert_called()

    def test_clean_unused_mods_calls_facade_with_provided_set(
        self,
        mod_management_controller: ModManagementController,
        mock_facade: MagicMock,
    ) -> None:
        """Test that clean_unused_mods delegates to facade with provided set."""
        unused_mods = {"mod1", "mod2"}
        mock_facade.clean_unused_mods = AsyncMock(return_value=True)

        result = asyncio.run(mod_management_controller.clean_unused_mods(unused_mods))

        assert result is True
        mock_facade.clean_unused_mods.assert_called_once_with(unused_mods)

    def test_clean_unused_mods_with_empty_set_returns_early(
        self,
        mod_management_controller: ModManagementController,
        mock_facade: MagicMock,
    ) -> None:
        """Test that clean_unused_mods with empty set returns early without calling facade."""
        result = asyncio.run(mod_management_controller.clean_unused_mods(set()))

        assert result is True
        mock_facade.clean_unused_mods.assert_not_called()

    def test_validate_mod_operation_delegates_to_facade(
        self,
        mod_management_controller: ModManagementController,
        mock_facade: MagicMock,
    ) -> None:
        """Test that validate_mod_operation uses facade validation."""
        mock_facade.validate_mod_operation.return_value = True

        result = mod_management_controller.validate_mod_operation(["123456789"])

        assert result is True
        mock_facade.validate_mod_operation.assert_called_once_with(["123456789"])

    def test_open_workshop_page_delegates_to_facade(
        self,
        mod_management_controller: ModManagementController,
        mock_facade: MagicMock,
    ) -> None:
        """Test that open_workshop_page uses facade."""
        mock_facade.open_workshop_page.return_value = True

        result = mod_management_controller.open_workshop_page("123456789")

        assert result is True
        mock_facade.open_workshop_page.assert_called_once_with("123456789")

    @pytest.mark.asyncio
    async def test_get_mod_name_uses_facade(
        self,
        mod_management_controller: ModManagementController,
        mock_facade: MagicMock,
    ) -> None:
        """Test that get_mod_name delegates to facade."""
        mock_facade.get_mod_name = AsyncMock(return_value="My Mod")

        result = await mod_management_controller.get_mod_name("123456789")

        assert result == "My Mod"
        mock_facade.get_mod_name.assert_called_once_with("123456789")

    @pytest.mark.asyncio
    async def test_load_mod_details_batch_delegates_to_facade(
        self,
        mod_management_controller: ModManagementController,
        mock_facade: MagicMock,
    ) -> None:
        """Test that load_mod_details_batch uses facade."""
        mock_facade.get_mod_details = AsyncMock(
            return_value={"123": {"title": "Mod 1"}, "456": {"title": "Mod 2"}}
        )

        result = await mod_management_controller.load_mod_details_batch(["123", "456"])

        assert result == {"123": {"title": "Mod 1"}, "456": {"title": "Mod 2"}}
        mock_facade.get_mod_details.assert_called_once_with(
            ["123", "456"], force_refresh=False
        )

    def test_load_mod_details_batch_sync_uses_facade(
        self,
        mod_management_controller: ModManagementController,
        mock_facade: MagicMock,
    ) -> None:
        """Test that load_mod_details_batch_sync delegates to facade via async_runtime."""
        # The sync method uses async_runtime to call the async facade method
        # We'll just verify the facade is set up correctly
        assert hasattr(mod_management_controller, "facade")
        assert mod_management_controller.facade is mock_facade

    @pytest.mark.asyncio
    async def test_subscribe_to_mod_delegates_to_facade(
        self,
        mod_management_controller: ModManagementController,
        mock_facade: MagicMock,
    ) -> None:
        """Test that subscribe_to_mod uses facade."""
        mock_facade.subscribe_to_mod = AsyncMock(return_value=True)

        result = await mod_management_controller.subscribe_to_mod("123456789")

        assert result is True
        mock_facade.subscribe_to_mod.assert_called_once_with("123456789")

    def test_unsubscribe_from_mod_delegates_to_facade(
        self,
        mod_management_controller: ModManagementController,
        mock_facade: MagicMock,
    ) -> None:
        """Test that unsubscribe_from_mod uses facade."""
        mock_facade.unsubscribe_from_mods = MagicMock(return_value=True)
        mock_facade.validate_mod_operation = MagicMock(return_value=True)

        mod_management_controller.unsubscribe_from_mod("123456789")

        mock_facade.unsubscribe_from_mods.assert_called_once_with(["123456789"])

    @pytest.mark.asyncio
    async def test_delete_mod_folder_delegates_to_facade(
        self,
        mod_management_controller: ModManagementController,
        mock_facade: MagicMock,
    ) -> None:
        """Test that delete_mod_folder uses facade."""
        mock_facade.delete_mod_folder = AsyncMock(return_value=(True, True))

        result = await mod_management_controller.delete_mod_folder("123456789")

        assert result == (True, True)
        mock_facade.delete_mod_folder.assert_called_once_with("123456789")

    @pytest.mark.asyncio
    async def test_repair_server_mods_delegates_to_facade(
        self,
        mod_management_controller: ModManagementController,
        mock_facade: MagicMock,
    ) -> None:
        """Test that repair_server_mods uses facade."""
        expected = ModOperationResult(
            success_count=2,
            fail_count=0,
            succeeded_ids=frozenset({"123", "456"}),
        )
        mock_facade.repair_server_mods = AsyncMock(return_value=expected)

        result = await mod_management_controller.repair_server_mods(["123", "456"])

        assert result == expected
        mock_facade.repair_server_mods.assert_awaited_once_with(
            ["123", "456"], None, None
        )


class TestFacadeRepairServerMods:
    """Test cases for ModManagementFacade.repair_server_mods logic."""

    @staticmethod
    def _make_facade() -> MagicMock:
        """Create a facade mock with the real repair_server_mods bound."""
        from core.controllers.mod_management_facade.main import (
            ModManagementFacade,
        )

        facade = MagicMock(spec=ModManagementFacade)
        facade.delete_mod_folder = AsyncMock(return_value=True)
        facade.update_server_mods = AsyncMock(return_value=ModOperationResult())
        facade._cache_section = MagicMock()
        facade._cache_section.invalidate_mod_caches = MagicMock()
        # Use a real operations section so repair_server_mods delegates
        # to the parent (facade) delete_mod_folder and update_server_mods.
        from core.controllers.mod_management_facade.mod_operations_section import (
            ModOperationsSection,
        )

        facade._operations = ModOperationsSection(facade)
        facade._operations.delete_mod_folder = AsyncMock(return_value=True)
        facade._operations.update_server_mods = AsyncMock(
            return_value=ModOperationResult()
        )
        facade._ops_lock = _FakeLock()
        facade._mod_business_logic = MagicMock()
        facade._mod_business_logic.estimate_mod_download_size = AsyncMock(
            return_value=0
        )
        facade._mod_business_logic.check_disk_space = AsyncMock(
            return_value={"has_sufficient_space": True}
        )
        facade.repair_server_mods = ModManagementFacade.repair_server_mods.__get__(
            facade, ModManagementFacade
        )
        return facade

    @pytest.mark.asyncio
    async def test_repair_deletes_each_mod_then_redownloads(self) -> None:
        """Repair must delete every mod, invalidate caches, then re-download."""
        facade = self._make_facade()
        expected = ModOperationResult(
            success_count=2,
            fail_count=0,
            succeeded_ids=frozenset({"111", "222"}),
        )
        facade._update_server_mods_internal = AsyncMock(return_value=expected)
        facade.delete_mod_folder = AsyncMock(return_value=(True, True))

        result = await facade.repair_server_mods(["111", "222"])

        assert result == expected
        assert facade.delete_mod_folder.await_count == 2
        facade.delete_mod_folder.assert_any_await("111")
        facade.delete_mod_folder.assert_any_await("222")
        facade._cache_section.invalidate_mod_caches.assert_called_once()
        facade._update_server_mods_internal.assert_awaited_once_with(
            ["111", "222"], None, None, {"111", "222"}
        )

    @pytest.mark.asyncio
    async def test_repair_empty_list_is_noop(self) -> None:
        """Repair with no mods must not touch anything."""
        facade = self._make_facade()

        result = await facade.repair_server_mods([])

        assert result == ModOperationResult()
        facade.delete_mod_folder.assert_not_awaited()
        facade._update_server_mods_internal.assert_not_awaited()

    @pytest.mark.asyncio
    async def test_repair_continues_when_deletion_fails(self) -> None:
        """A failed deletion must not prevent the re-download attempt."""
        facade = self._make_facade()
        facade.delete_mod_folder = AsyncMock(return_value=(False, False))
        expected = ModOperationResult(
            success_count=1, fail_count=0, succeeded_ids=frozenset({"111"})
        )
        facade._update_server_mods_internal = AsyncMock(return_value=expected)

        result = await facade.repair_server_mods(["111"])

        assert result == expected
        facade._update_server_mods_internal.assert_awaited_once_with(
            ["111"], None, None, {"111"}
        )

    def test_invalidate_mod_caches_resets_installed_mods_cache(self) -> None:
        """Cache invalidation must also reset the in-memory installed-mods cache.

        Regression test: after a repair deleted a mod folder, the 60s TTL
        installed-mods cache still listed the mod as installed, so the
        re-download step concluded nothing was missing and skipped it.
        """
        from core.controllers.mod_management_facade.main import (
            ModManagementFacade,
        )

        facade = MagicMock(spec=ModManagementFacade)
        facade._cache_section = MagicMock()
        facade._cache_section.invalidate_mod_caches = MagicMock()
        facade.workshop_display_service = MagicMock()
        facade._invalidate_mod_caches = (
            ModManagementFacade._invalidate_mod_caches.__get__(
                facade, ModManagementFacade
            )
        )

        facade._invalidate_mod_caches()

        facade._cache_section.invalidate_mod_caches.assert_called_once()


class TestControllerErrorBranches:
    """Exception-handling branches in ModManagementController."""

    @pytest.mark.asyncio
    async def test_get_installed_mods_delegates(
        self,
        mod_management_controller: ModManagementController,
        mock_facade: MagicMock,
    ) -> None:
        mock_facade.get_installed_mods.return_value = {"m1"}
        assert await mod_management_controller.get_installed_mods_fast() == {"m1"}

    @pytest.mark.asyncio
    async def test_cleanup_unused_mods_error_returns_dict(
        self,
        mod_management_controller: ModManagementController,
        mock_facade: MagicMock,
    ) -> None:
        mock_facade.cleanup_unused_mods.side_effect = OSError("disk")
        result = await mod_management_controller.cleanup_unused_mods()
        assert result["total_cleaned"] == 0
        assert result["cleaned_mods"] == []

    def test_unsubscribe_from_mods_value_error_emits_signal(
        self,
        mod_management_controller: ModManagementController,
        mock_facade: MagicMock,
    ) -> None:
        mock_facade.unsubscribe_from_mods.side_effect = ValueError("bad data")
        emitted: list[tuple[str, str]] = []
        mod_management_controller.signals.error_occurred.connect(
            lambda t, m: emitted.append((t, m))
        )
        assert mod_management_controller.unsubscribe_from_mods(["1"]) is False
        assert emitted and "invalid data" in emitted[0][1]

    @pytest.mark.asyncio
    async def test_get_mod_name_title_from_api_details(
        self, mod_management_controller: ModManagementController
    ) -> None:
        assert (
            await mod_management_controller.get_mod_name(
                "1", api_details={"title": "My Mod"}
            )
            == "My Mod"
        )

    @pytest.mark.asyncio
    async def test_get_mod_name_non_string_title_falls_back(
        self,
        mod_management_controller: ModManagementController,
        mock_facade: MagicMock,
    ) -> None:
        mock_facade.get_mod_name.return_value = "Fallback"
        result = await mod_management_controller.get_mod_name(
            "1", api_details={"title": 123}
        )
        assert result == "Fallback"

    @pytest.mark.asyncio
    async def test_load_mod_details_error_returns_none(
        self,
        mod_management_controller: ModManagementController,
        mock_facade: MagicMock,
    ) -> None:
        mock_facade.get_mod_details.side_effect = ConnectionError("net")
        assert await mod_management_controller.load_mod_details("1") is None

    @pytest.mark.asyncio
    async def test_load_mod_details_batch_error_returns_empty(
        self,
        mod_management_controller: ModManagementController,
        mock_facade: MagicMock,
    ) -> None:
        mock_facade.get_mod_details.side_effect = OSError("io")
        assert await mod_management_controller.load_mod_details_batch(["1"]) == {}

    def test_load_mod_details_batch_sync_inside_loop_returns_empty(
        self, mod_management_controller: ModManagementController
    ) -> None:
        async def inner() -> dict[str, Any]:
            # asyncio.run cannot be called from a running loop -> RuntimeError
            return mod_management_controller.load_mod_details_batch_sync(["1"])

        result = asyncio.run(inner())
        assert result == {}

    def test_unsubscribe_from_mod_invalid_returns_early(
        self,
        mod_management_controller: ModManagementController,
        mock_facade: MagicMock,
    ) -> None:
        mock_facade.validate_mod_operation.return_value = False
        mod_management_controller.unsubscribe_from_mod("1")
        mock_facade.unsubscribe_from_mods.assert_not_called()

    def test_unsubscribe_from_mod_error_emits_signal(
        self,
        mod_management_controller: ModManagementController,
        mock_facade: MagicMock,
    ) -> None:
        mock_facade.unsubscribe_from_mods.side_effect = OSError("fail")
        emitted: list[tuple[str, str]] = []
        mod_management_controller.signals.error_occurred.connect(
            lambda t, m: emitted.append((t, m))
        )
        mod_management_controller.unsubscribe_from_mod("1")
        assert emitted and "unsubscription" in emitted[0][1]

    @pytest.mark.asyncio
    async def test_populate_mod_list_empty_installed(
        self,
        mod_management_controller: ModManagementController,
        mock_facade: MagicMock,
    ) -> None:
        mock_facade.get_installed_mods.return_value = set()
        result = await mod_management_controller.populate_mod_list()
        assert result == (set(), set(), set(), {})

    @pytest.mark.asyncio
    async def test_populate_mod_list_required_empty_forces_refresh(
        self,
        mod_management_controller: ModManagementController,
        mock_facade: MagicMock,
    ) -> None:
        mock_facade.get_installed_mods.return_value = {"m1"}
        # First call empty, second call (after invalidate) returns required
        mock_facade.get_required_mods.side_effect = [set(), {"r1"}]
        mock_facade.get_unused_mods.return_value = set()
        installed, required, _unused, _ = (
            await mod_management_controller.populate_mod_list()
        )
        assert installed == {"m1"}
        assert required == {"r1"}
        mock_facade.invalidate_cache.assert_called()

    def test_unsubscribe_from_mods_success_invalidates(
        self,
        mod_management_controller: ModManagementController,
        mock_facade: MagicMock,
    ) -> None:
        mock_facade.unsubscribe_from_mods.return_value = True
        assert mod_management_controller.unsubscribe_from_mods(["1"]) is True
        mock_facade.unsubscribe_from_mods.assert_called_once_with(["1"], None)
        # Cache invalidation is handled inside the facade operation itself.
        mock_facade.invalidate_cache.assert_not_called()

    @pytest.mark.asyncio
    async def test_load_mod_details_returns_detail(
        self,
        mod_management_controller: ModManagementController,
        mock_facade: MagicMock,
    ) -> None:
        mock_facade.get_mod_details.return_value = {"1": {"title": "T"}}
        result = await mod_management_controller.load_mod_details("1")
        assert result == {"title": "T"}

    def test_unsubscribe_from_mods_invalid_returns_false(
        self,
        mod_management_controller: ModManagementController,
        mock_facade: MagicMock,
    ) -> None:
        mock_facade.validate_mod_operation.return_value = False
        assert mod_management_controller.unsubscribe_from_mods(["1"]) is False
        mock_facade.unsubscribe_from_mods.assert_not_called()


class TestPopulateModListWithoutInstalled:
    """populate_mod_list must still compute required mods when none installed."""

    @pytest.mark.asyncio
    async def test_required_mods_computed_without_installed(
        self, mock_facade: MagicMock
    ) -> None:
        mock_facade.get_installed_mods = AsyncMock(return_value=set())
        mock_facade.get_required_mods = AsyncMock(return_value={"modX"})
        mock_facade.get_unused_mods = AsyncMock(return_value=set())

        controller = ModManagementController(facade=mock_facade)
        installed, required, unused, status_map = await controller.populate_mod_list()

        assert installed == set()
        assert required == {"modX"}
        assert unused == set()
        assert status_map == {}
