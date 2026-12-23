"""Unit tests for ModManagementFacade (delegation, validation, cache invalidation)."""

import asyncio
import time
from typing import Any
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from core.async_runtime import async_runtime
from core.controllers.mod_management_facade.main import ModManagementFacade
from core.controllers.mod_services_context import ModServicesContext
from core.interfaces.infrastructure_interfaces import (
    ICacheService,
    IPreferencesController,
)
from core.services.mods.workshop_api_client import WorkshopAPIClient
from core.types.mod_operation_result import ModOperationResult
from core.types.required_mods_report import RequiredModsReport


class FakePrefs(IPreferencesController):
    """In-memory IPreferencesController stub."""

    def __init__(self, data: dict[str, Any] | None = None) -> None:
        self._d: dict[str, Any] = data or {}

    @property
    def config_saved(self) -> Any:
        return None

    def get(self, key: str, default: Any = None) -> Any:
        return self._d.get(key, default)

    def set(self, key: str, value: Any) -> None:
        self._d[key] = value

    def save_config(self) -> bool:
        pass

        return True

    def get_config(self) -> dict[str, Any]:
        return self._d

    def is_first_run(self) -> bool:
        return False

    def mark_first_run_shown(self) -> None:
        pass


class FakeCache(ICacheService):
    """In-memory ICacheService stub."""

    def get(self, key: str) -> Any | None:
        return None

    def set(self, key: str, value: Any, ttl: int | None = None) -> None:
        pass

    def delete(self, key: str) -> None:
        pass

    def get_domain(
        self,
        domain: str,
        key: str,
        include_expired: bool = False,
        delete_expired: bool = True,
    ) -> Any | None:
        return None

    def set_domain(
        self,
        domain: str,
        key: str,
        value: Any,
        ttl: int | None = None,
        auto_save: bool = True,
    ) -> None:
        pass

    def get_cache_age(self, cache_key: str) -> int | None:
        """Stub matching the ICacheService interface."""
        return None


class FakeFuture:
    """Minimal Future stand-in for async_runtime.submit_coroutine."""

    def __init__(self, value: Any) -> None:
        self._v = value

    def result(self, timeout: float | None = None) -> Any:
        return self._v


def _facade() -> ModManagementFacade:
    f = ModManagementFacade()
    f._mod_file_system = MagicMock()
    f._workshop_api_client = WorkshopAPIClient(FakePrefs(), FakeCache(), None)
    f._preferences_controller = FakePrefs()
    f._steam_integration = MagicMock()
    f._external_links = MagicMock()
    f._servers_cache_service = MagicMock()
    f._mods_cache_service = MagicMock()
    f.workshop_display_service = MagicMock()
    f._mod_business_logic = MagicMock()
    f._mod_business_logic.get_installed_mod_ids = AsyncMock(return_value=set())
    f._mod_business_logic.get_required_mod_ids = AsyncMock(return_value=set())
    f._mod_business_logic.get_required_mods_report = AsyncMock(
        return_value=RequiredModsReport(mod_ids=set(), unresolved_servers=[])
    )
    return f


# Properties


def test_property_returns_injected() -> None:
    f = _facade()
    assert f.mod_file_system is f._mod_file_system


# _validate_mod_id_sync


def test_validate_id_ignores_disabled_preference() -> None:
    """Format validation is a security guard, never disabled by preference."""
    f = _facade()
    f._preferences_controller = FakePrefs({"validate_mod_format_enabled": False})
    assert f._validate_mod_id_sync("abc") is False
    assert f._validate_mod_id_sync("12345678") is True


def test_validate_id_valid() -> None:
    f = _facade()
    assert f._validate_mod_id_sync("12345678") is True


def test_validate_id_invalid() -> None:
    f = _facade()
    assert f._validate_mod_id_sync("abc") is False


def test_validate_id_no_client() -> None:
    f = _facade()
    f._workshop_api_client = None
    assert f._validate_mod_id_sync("12345678") is True
    assert f._validate_mod_id_sync("abc") is False


# unsubscribe_from_mods


def test_unsubscribe_valid() -> None:
    f = _facade()
    assert f.unsubscribe_from_mods(["12345678"]) is True
    f._mod_file_system.unsubscribe_from_mods.assert_called_once_with(["12345678"], None)
    f._mods_cache_service.delete_mod_data.assert_called_once_with("12345678")


def test_unsubscribe_invalid() -> None:
    f = _facade()
    assert f.unsubscribe_from_mods(["abc"]) is False
    f._mod_file_system.unsubscribe_from_mods.assert_not_called()


# clean_unused_mods


def test_clean_unused_valid() -> None:
    f = _facade()
    assert asyncio.run(f.clean_unused_mods({"12345678"})) is True
    f._mod_file_system.unsubscribe_from_mods.assert_called_once_with(["12345678"])
    f._mod_file_system.clean_acf_file.assert_called_once()


def test_clean_unused_invalid() -> None:
    f = _facade()
    assert asyncio.run(f.clean_unused_mods({"abc"})) is False


def test_clean_unused_none_empty() -> None:
    f = _facade()
    f._mod_business_logic.get_installed_mod_ids = AsyncMock(return_value=set())
    f._mod_business_logic.get_required_mod_ids = AsyncMock(return_value=set())
    assert asyncio.run(f.clean_unused_mods(None)) is True


# validate_mod_operation


def test_validate_op_disabled() -> None:
    f = _facade()
    f._preferences_controller = FakePrefs({"validate_mod_operations_enabled": False})
    assert f.validate_mod_operation(["12345678"]) is True


def test_validate_op_valid_running() -> None:
    f = _facade()
    f._preferences_controller = FakePrefs({"validate_mod_operations_enabled": True})
    with patch.object(async_runtime, "submit_coroutine", lambda c: FakeFuture(True)):
        assert f.validate_mod_operation(["12345678"]) is True


def test_validate_op_invalid_id() -> None:
    f = _facade()
    f._preferences_controller = FakePrefs({"validate_mod_operations_enabled": True})
    with patch.object(async_runtime, "submit_coroutine", lambda c: FakeFuture(True)):
        assert f.validate_mod_operation(["abc"]) is False


def test_validate_op_steam_down() -> None:
    f = _facade()
    f._steam_integration.is_steam_running = MagicMock(return_value=False)
    assert f.validate_mod_operation(["12345678"]) is False


# open_workshop_page


def test_open_page_steam_down() -> None:
    f = _facade()
    with patch.object(async_runtime, "submit_coroutine", lambda c: FakeFuture(False)):
        assert f.open_workshop_page("12345678") is False


def test_open_page_ok() -> None:
    f = _facade()
    with patch.object(async_runtime, "submit_coroutine", lambda c: FakeFuture(True)):
        assert f.open_workshop_page("12345678") is True
        f._external_links.open_url.assert_called_once()


def test_open_page_fallback() -> None:
    f = _facade()
    f._external_links.open_url.side_effect = [OSError("x"), None]
    with patch.object(async_runtime, "submit_coroutine", lambda c: FakeFuture(True)):
        assert f.open_workshop_page("12345678") is True
        assert f._external_links.open_url.call_count == 2


# cache invalidation


def test_invalidate_mod_caches_all() -> None:
    f = _facade()
    f.invalidate_cache()
    f._servers_cache_service.invalidate_cache.assert_called_once_with("server_cache")
    f._mods_cache_service.invalidate_cache.assert_called_once()
    f.workshop_display_service.invalidate_installed_mods_cache.assert_called_once()


def test_invalidate_mod_caches_none_skips() -> None:
    f = ModManagementFacade()  # all services None
    f.invalidate_cache()  # must not raise


def test_invalidate_mod_caches_targeted() -> None:
    """Targeted invalidation drops only the given mods' metadata."""
    f = _facade()
    f._cache_section.invalidate_mod_caches(mod_ids=["111", "222"])
    f._mods_cache_service.delete_mod_data.assert_any_call("111")
    f._mods_cache_service.delete_mod_data.assert_any_call("222")
    assert f._mods_cache_service.delete_mod_data.call_count == 2
    f._mods_cache_service.invalidate_cache.assert_not_called()
    f._servers_cache_service.invalidate_cache.assert_not_called()
    f.workshop_display_service.invalidate_installed_mods_cache.assert_called_once()


# Appended targeted coverage: getters, async orchestration, validation/open


def _facade_with_async() -> ModManagementFacade:
    f = _facade()
    f._mod_business_logic = MagicMock()
    f._mod_business_logic.get_installed_mod_ids = AsyncMock(return_value=set())
    f._mod_business_logic.get_required_mod_ids = AsyncMock(return_value=set())
    f._mod_business_logic.get_required_mods_report = AsyncMock(
        return_value=RequiredModsReport(mod_ids=set(), unresolved_servers=[])
    )
    f._local_mod_parser = MagicMock()
    f._mod_metadata_provider = MagicMock()
    f._mod_downloader = MagicMock()
    return f


def test_property_getters_return_injected() -> None:
    f = _facade_with_async()
    assert f.mod_business_logic is f._mod_business_logic
    assert f.local_mod_parser is f._local_mod_parser
    assert f.mod_file_system is f._mod_file_system
    assert f.mod_metadata_provider is f._mod_metadata_provider
    assert f.mod_downloader is f._mod_downloader
    assert f.steam_integration is f._steam_integration
    assert f.external_links is f._external_links
    assert f.acf_manager is f._acf_manager


@pytest.mark.asyncio
async def test_get_installed_mods() -> None:
    f = _facade_with_async()
    f._mod_business_logic.get_installed_mod_ids = AsyncMock(return_value={"1", "2"})
    assert await f.get_installed_mods() == {"1", "2"}


@pytest.mark.asyncio
async def test_get_required_mods() -> None:
    f = _facade_with_async()
    f._mod_business_logic.get_required_mod_ids = AsyncMock(return_value={"2"})
    assert await f.get_required_mods() == {"2"}


@pytest.mark.asyncio
async def test_get_unused_mods() -> None:
    f = _facade_with_async()
    f._mod_business_logic.get_installed_mod_ids = AsyncMock(return_value={"1", "2"})
    f._mod_business_logic.get_required_mod_ids = AsyncMock(return_value={"2"})
    assert await f.get_unused_mods() == {"1"}


@pytest.mark.asyncio
async def test_get_mod_details() -> None:
    f = _facade_with_async()
    f._mod_metadata_provider.get_workshop_mod_details = AsyncMock(
        return_value={"123": {"title": "Mod"}}
    )
    assert await f.get_mod_details(["123"]) == {"123": {"title": "Mod"}}


@pytest.mark.asyncio
async def test_get_mod_name_from_api() -> None:
    f = _facade_with_async()
    f._mod_metadata_provider.get_workshop_mod_details = AsyncMock(
        return_value={"12345678": {"title": "Workshop Mod"}}
    )
    assert await f.get_mod_name("12345678") == "Workshop Mod"


@pytest.mark.asyncio
async def test_get_mod_name_fallback_to_local() -> None:
    f = _facade_with_async()
    f._mod_metadata_provider.get_workshop_mod_details = AsyncMock(return_value={})
    f._local_mod_parser.get_local_mod_name = AsyncMock(return_value="Local Mod")
    assert await f.get_mod_name("12345678") == "Local Mod"


@pytest.mark.asyncio
async def test_subscribe_mod_invalid_id() -> None:
    f = _facade_with_async()
    f._workshop_api_client = MagicMock()
    f._workshop_api_client.validate_mod_id_format.return_value = (False, "bad")
    assert await f.subscribe_to_mod("12345678") is False


@pytest.mark.asyncio
async def test_subscribe_mod_no_workshop_path() -> None:
    f = _facade_with_async()
    f._steam_integration.get_steam_library_paths = AsyncMock(return_value=["/l"])
    f._steam_integration.find_workshop_base_path = AsyncMock(return_value="")
    assert await f.subscribe_to_mod("12345678") is False


@pytest.mark.asyncio
async def test_subscribe_mod_success() -> None:
    f = _facade_with_async()
    f._steam_integration.get_steam_library_paths = AsyncMock(return_value=["/l"])
    f._steam_integration.find_workshop_base_path = AsyncMock(return_value="/wb")
    f._mod_downloader.download_mods = AsyncMock(return_value=["12345678"])
    result = await f.subscribe_to_mod("12345678")
    assert result is True
    f.invalidate_cache()


@pytest.mark.asyncio
async def test_subscribe_mod_installed_but_outdated_forces_redownload() -> None:
    """An installed outdated mod must reach the coordinator as outdated."""
    f = _facade_with_async()
    f._steam_integration.get_steam_library_paths = AsyncMock(return_value=["/l"])
    f._steam_integration.find_workshop_base_path = AsyncMock(return_value="/wb")
    f._mod_business_logic.get_installed_mod_ids = AsyncMock(return_value={"12345678"})
    f._mod_metadata_provider.get_workshop_mod_details = AsyncMock(
        return_value={"12345678": {"time_updated": 200}}
    )
    f.workshop_display_service = MagicMock()
    f.workshop_display_service.get_mods_needing_update = AsyncMock(
        return_value=["12345678"]
    )
    f._mod_downloader.download_mods = AsyncMock(return_value=["12345678"])

    result = await f.subscribe_to_mod("12345678")

    assert result is True
    call = f._mod_downloader.download_mods.await_args
    assert call is not None
    assert call.kwargs["outdated_mods"] == ["12345678"]


@pytest.mark.asyncio
async def test_subscribe_mod_oserror() -> None:
    f = _facade_with_async()
    f._steam_integration.get_steam_library_paths = AsyncMock(
        side_effect=OSError("boom")
    )
    assert await f.subscribe_to_mod("12345678") is False


def _patch_update_deps(
    f: ModManagementFacade, installed: set[str], required: set[str]
) -> None:
    f._mod_business_logic.get_required_mod_ids = AsyncMock(return_value=required)
    f._mod_business_logic.get_installed_mod_ids = AsyncMock(return_value=installed)
    f._mod_metadata_provider.get_workshop_mod_details = AsyncMock(return_value={})
    f._mod_business_logic.estimate_mod_download_size = AsyncMock(return_value=0)
    f._mod_business_logic.check_disk_space = AsyncMock(
        return_value={
            "has_sufficient_space": True,
            "free_space_gb": 100,
            "required_space_gb": 1,
        }
    )
    f._steam_integration.get_steam_library_paths = AsyncMock(return_value=["/l"])
    f._steam_integration.find_workshop_base_path = AsyncMock(return_value="/wb")
    f._mod_downloader.download_mods = AsyncMock(return_value=[])
    f.workshop_display_service = MagicMock()
    f.workshop_display_service.get_mods_needing_update = AsyncMock(return_value=[])
    f.workshop_display_service.update_local_timestamps = MagicMock()


@pytest.mark.asyncio
async def test_update_all_required_empty() -> None:
    f = _facade_with_async()
    _patch_update_deps(f, set(), set())
    f._mod_business_logic.get_required_mod_ids = AsyncMock(return_value=set())
    assert await f.update_all_required_mods() == (0, 0)


@pytest.mark.asyncio
async def test_update_all_required_no_download_needed() -> None:
    f = _facade_with_async()
    _patch_update_deps(f, {"1"}, {"1"})
    assert await f.update_all_required_mods() == (0, 0)


@pytest.mark.asyncio
async def test_update_all_required_disk_full() -> None:
    f = _facade_with_async()
    _patch_update_deps(f, set(), {"1"})
    f._mod_business_logic.check_disk_space = AsyncMock(
        return_value={
            "has_sufficient_space": False,
            "free_space_gb": 0.1,
            "required_space_gb": 5,
        }
    )
    assert await f.update_all_required_mods() == (-1, 0)


@pytest.mark.asyncio
async def test_update_all_required_no_workshop_path() -> None:
    f = _facade_with_async()
    _patch_update_deps(f, set(), {"1"})
    f._steam_integration.find_workshop_base_path = AsyncMock(return_value="")
    result = await f.update_all_required_mods()
    assert result == (-1, 0), "Should return (-1, 0) when workshop path not found"


@pytest.mark.asyncio
async def test_update_all_required_success() -> None:
    f = _facade_with_async()
    _patch_update_deps(f, set(), {"1"})
    f._mod_business_logic.check_disk_space = AsyncMock(
        return_value={
            "has_sufficient_space": True,
            "free_space_gb": 100,
            "required_space_gb": 1,
        }
    )
    f._mod_downloader.download_mods = AsyncMock(return_value=["1"])
    result = await f.update_all_required_mods()
    assert result == (1, 0)
    # Timestamps are recorded by the downloader itself, not the facade.
    f.workshop_display_service.update_local_timestamps.assert_not_called()


@pytest.mark.asyncio
async def test_update_all_required_oserror() -> None:
    f = _facade_with_async()
    _patch_update_deps(f, set(), {"1"})
    f._mod_business_logic.get_required_mod_ids = AsyncMock(side_effect=OSError("x"))
    assert await f.update_all_required_mods() == (-1, 0)


@pytest.mark.asyncio
async def test_update_server_mods_empty() -> None:
    f = _facade_with_async()
    assert await f.update_server_mods([]) == ModOperationResult()


@pytest.mark.asyncio
async def test_update_server_mods_success() -> None:
    f = _facade_with_async()
    _patch_update_deps(f, set(), {"1"})
    f._mod_business_logic.check_disk_space = AsyncMock(
        return_value={
            "has_sufficient_space": True,
            "free_space_gb": 100,
            "required_space_gb": 1,
        }
    )
    f._mod_downloader.download_mods = AsyncMock(return_value=["1"])
    assert await f.update_server_mods(["1"]) == ModOperationResult(
        success_count=1, fail_count=0, succeeded_ids=frozenset({"1"})
    )


@pytest.mark.asyncio
async def test_update_server_mods_mixed_skips_current_mods() -> None:
    """Mods already installed and up-to-date are not attempted and must not
    be counted as failures: only attempted-but-failed downloads count."""
    f = _facade_with_async()
    _patch_update_deps(f, {"1"}, {"1"})
    f._mod_downloader.download_mods = AsyncMock(return_value=["2"])
    assert await f.update_server_mods(["1", "2"]) == ModOperationResult(
        success_count=1, fail_count=0, succeeded_ids=frozenset({"2"})
    )


@pytest.mark.asyncio
async def test_update_server_mods_oserror() -> None:
    f = _facade_with_async()
    _patch_update_deps(f, set(), {"1"})
    f._mod_metadata_provider.get_workshop_mod_details = AsyncMock(
        side_effect=OSError("x")
    )
    with pytest.raises(OSError, match="x"):
        await f.update_server_mods(["1"])


@pytest.mark.asyncio
async def test_repair_server_mods_empty() -> None:
    f = _facade_with_async()
    assert await f.repair_server_mods([]) == ModOperationResult()


@pytest.mark.asyncio
async def test_repair_server_mods_success() -> None:
    f = _facade_with_async()
    f._mod_business_logic.estimate_mod_download_size = AsyncMock(return_value=0)
    f._mod_business_logic.check_disk_space = AsyncMock(
        return_value={"has_sufficient_space": True}
    )
    with (
        patch.object(f, "delete_mod_folder", new=AsyncMock(return_value=(True, True))),
        patch.object(
            f,
            "_update_server_mods_internal",
            new=AsyncMock(
                return_value=ModOperationResult(
                    success_count=1, fail_count=0, succeeded_ids=frozenset({"12345678"})
                )
            ),
        ),
    ):
        assert await f.repair_server_mods(["12345678"]) == ModOperationResult(
            success_count=1, fail_count=0, succeeded_ids=frozenset({"12345678"})
        )


def test_clean_unused_no_mods_to_clean() -> None:
    f = _facade_with_async()
    f._mod_business_logic.get_installed_mod_ids = AsyncMock(return_value=set())
    f._mod_business_logic.get_required_mod_ids = AsyncMock(return_value=set())
    assert asyncio.run(f.clean_unused_mods(None)) is True
    f._mod_file_system.unsubscribe_from_mods.assert_not_called()


def test_clean_unused_async_runtime_unavailable() -> None:
    f = _facade_with_async()
    f._mod_business_logic.get_installed_mod_ids = AsyncMock(return_value=set())
    f._mod_business_logic.get_required_mod_ids = AsyncMock(return_value=set())
    assert asyncio.run(f.clean_unused_mods(None)) is True


def test_clean_unused_given_set() -> None:
    f = _facade_with_async()
    assert asyncio.run(f.clean_unused_mods({"12345678"})) is True
    f._mod_file_system.unsubscribe_from_mods.assert_called_once_with(["12345678"])
    f._mod_file_system.clean_acf_file.assert_called_once()


def test_clean_unused_invalid_id() -> None:
    f = _facade_with_async()
    assert asyncio.run(f.clean_unused_mods({"abc"})) is False
    f._mod_file_system.unsubscribe_from_mods.assert_not_called()


def test_clean_unused_oserror() -> None:
    f = _facade_with_async()
    f._mod_file_system.unsubscribe_from_mods = MagicMock(side_effect=OSError("x"))
    assert asyncio.run(f.clean_unused_mods({"12345678"})) is False


@pytest.mark.asyncio
async def test_concurrent_update_server_mods_serialized() -> None:
    """Test that concurrent update_server_mods calls are serialized by the lock."""
    f = _facade_with_async()
    _patch_update_deps(f, set(), {"1", "2"})

    # Make download take ~0.1s
    async def slow_download(*args: Any, **kwargs: Any) -> list[str]:
        await asyncio.sleep(0.1)
        return ["1"]

    f._mod_downloader.download_mods = AsyncMock(side_effect=slow_download)

    start_time = time.time()
    # Launch two concurrent updates
    t1 = asyncio.create_task(f.update_server_mods(["1"]))
    t2 = asyncio.create_task(f.update_server_mods(["2"]))
    await asyncio.gather(t1, t2)
    elapsed = time.time() - start_time

    # If serialized, total time should be ~0.2s (0.1s + 0.1s)
    # If parallel, it would be ~0.1s
    assert elapsed >= 0.18, f"Operations should be serialized, but took {elapsed:.2f}s"


@pytest.mark.asyncio
async def test_cleanup_unused_delegates() -> None:
    f = _facade_with_async()
    f._mod_business_logic.cleanup_unused_mods = AsyncMock(
        return_value={"deleted": ["1"]}
    )
    result = await f.cleanup_unused_mods()
    assert result == {"deleted": ["1"]}


@pytest.mark.asyncio
async def test_validate_mod_id_async_disabled() -> None:
    f = _facade_with_async()
    f._preferences_controller = FakePrefs({"validate_mod_format_enabled": False})
    assert await f._validate_mod_id_async("12345678") is True


@pytest.mark.asyncio
async def test_validate_mod_id_async_no_client() -> None:
    f = _facade_with_async()
    f._workshop_api_client = None
    assert await f._validate_mod_id_async("12345678") is True
    assert await f._validate_mod_id_async("abc") is False


@pytest.mark.asyncio
async def test_validate_mod_id_async_sync_result() -> None:
    f = _facade_with_async()
    f._workshop_api_client = MagicMock()
    f._workshop_api_client.validate_mod_id_format.return_value = (True, "")
    assert await f._validate_mod_id_async("12345678") is True


@pytest.mark.asyncio
async def test_validate_mod_id_async_exception_fallback() -> None:
    f = _facade_with_async()
    f._workshop_api_client = MagicMock()
    f._workshop_api_client.validate_mod_id_format = MagicMock(
        side_effect=RuntimeError("x")
    )
    assert await f._validate_mod_id_async("12345678") is True
    assert await f._validate_mod_id_async("abc") is False


def test_validate_op_workshop_client_missing() -> None:
    f = _facade()
    f._workshop_api_client = None
    f._preferences_controller = FakePrefs({"validate_mod_operations_enabled": True})
    with patch.object(async_runtime, "submit_coroutine", lambda c: FakeFuture(True)):
        assert f.validate_mod_operation(["12345678"]) is True


def test_validate_op_validation_exception_falls_back_to_local_rule() -> None:
    """A workshop-client failure degrades to the local 8-12 digit rule."""
    f = _facade()
    f._workshop_api_client = MagicMock()
    f._workshop_api_client.validate_mod_id_format = MagicMock(
        side_effect=RuntimeError("x")
    )
    assert f.validate_mod_operation(["12345678"]) is True
    assert f.validate_mod_operation(["abc"]) is False


def test_validate_op_no_workshop_client_uses_local_rule() -> None:
    f = _facade()
    f._workshop_api_client = None
    assert f.validate_mod_operation(["12345678"]) is True
    assert f.validate_mod_operation(["abc"]) is False


def test_validate_op_steam_check_raises() -> None:
    f = _facade()
    f._steam_integration.is_steam_running = MagicMock(side_effect=RuntimeError("boom"))
    assert f.validate_mod_operation(["12345678"]) is False


def test_open_page_steam_check_raises() -> None:
    f = _facade()
    fut = MagicMock()
    fut.result.side_effect = RuntimeError
    with patch.object(async_runtime, "submit_coroutine", return_value=fut):
        assert f.open_workshop_page("12345678") is False


def test_open_page_outer_except() -> None:
    f = _facade()
    with patch.object(async_runtime, "submit_coroutine", lambda c: FakeFuture(True)):
        f._external_links.open_url.side_effect = [OSError("x"), OSError("y")]
        assert f.open_workshop_page("12345678") is False


@pytest.mark.asyncio
async def test_ensure_workshop_display_service_raises_when_missing() -> None:
    f = _facade_with_async()
    f.workshop_display_service = None
    with pytest.raises(RuntimeError):
        await f._ensure_workshop_display_service()


def test_invalidate_mod_caches_handles_error() -> None:
    f = _facade()
    f._servers_cache_service.invalidate_cache = MagicMock(side_effect=RuntimeError("x"))
    f.invalidate_cache()  # must not raise


# __init__ services_context wiring (318-331)


def test_init_from_services_context() -> None:
    ctx = ModServicesContext(
        mod_business_logic="mbl",
        local_mod_parser="lp",
        mod_file_system="mfs",
        mod_metadata_provider="mdp",
    )
    f = ModManagementFacade(services_context=ctx)
    assert f.mod_business_logic == "mbl"
    assert f.local_mod_parser == "lp"
    assert f.mod_file_system == "mfs"
    assert f.mod_metadata_provider == "mdp"
    assert f.mod_downloader is None


# delete_mod_folder (527-599)


def _delete_facade(tmp_path: Any) -> ModManagementFacade:
    f = _facade_with_async()
    f._steam_integration.get_steam_library_paths = AsyncMock(return_value=[tmp_path])
    f._acf_manager = MagicMock()
    f._acf_manager.remove_mods_from_acf_only.return_value = True
    return f


def _make_mod_dir(tmp_path: Any, mod_id: str) -> Any:
    mod_dir = tmp_path / "steamapps" / "workshop" / "content" / "221100" / mod_id
    mod_dir.mkdir(parents=True)
    (mod_dir / "mod.cpp").write_text("dummy")
    return mod_dir


@pytest.mark.asyncio
async def test_delete_mod_folder_no_library_paths() -> None:
    f = _facade_with_async()
    f._steam_integration.get_steam_library_paths = AsyncMock(return_value=[])
    assert await f.delete_mod_folder("12345678") == (False, False)


@pytest.mark.asyncio
async def test_delete_mod_folder_not_found(tmp_path: Any) -> None:
    f = _delete_facade(tmp_path)
    f._acf_manager = None
    assert await f.delete_mod_folder("12345678") == (False, False)


@pytest.mark.asyncio
async def test_delete_mod_folder_success(tmp_path: Any) -> None:
    mod_dir = _make_mod_dir(tmp_path, "12345678")
    f = _delete_facade(tmp_path)
    assert await f.delete_mod_folder("12345678") == (True, True)
    assert not mod_dir.exists()
    f._acf_manager.remove_mods_from_acf_only.assert_called_once_with(["12345678"])


@pytest.mark.asyncio
async def test_delete_mod_folder_multiple_libraries(tmp_path: Any) -> None:
    """All library copies of the mod must be deleted, not just the first."""
    lib1 = tmp_path / "lib1"
    lib2 = tmp_path / "lib2"
    dir1 = _make_mod_dir(lib1, "12345678")
    dir2 = _make_mod_dir(lib2, "12345678")
    f = _facade_with_async()
    f._steam_integration.get_steam_library_paths = AsyncMock(return_value=[lib1, lib2])
    f._acf_manager = MagicMock()
    f._acf_manager.remove_mods_from_acf_only.return_value = True
    assert await f.delete_mod_folder("12345678") == (True, True)
    assert not dir1.exists()
    assert not dir2.exists()


@pytest.mark.asyncio
async def test_delete_mod_folder_retry_failure(tmp_path: Any) -> None:
    _make_mod_dir(tmp_path, "12345678")
    f = _facade_with_async()
    f._steam_integration.get_steam_library_paths = AsyncMock(return_value=[tmp_path])
    f._acf_manager = None
    with patch("shutil.rmtree", side_effect=OSError("locked")), patch("time.sleep"):
        assert await f.delete_mod_folder("12345678") == (False, False)


# unsubscribe_from_mods error branch (523-525)


def test_unsubscribe_oserror() -> None:
    f = _facade()
    f._mod_file_system.unsubscribe_from_mods = MagicMock(side_effect=OSError("x"))
    assert f.unsubscribe_from_mods(["12345678"]) is False


# update_server_mods branches (714-715, 723-727, 736-737)


@pytest.mark.asyncio
async def test_update_server_mods_all_uptodate() -> None:
    f = _facade_with_async()
    _patch_update_deps(f, {"1"}, {"1"})
    assert await f.update_server_mods(["1"]) == ModOperationResult()


@pytest.mark.asyncio
async def test_update_server_mods_disk_full() -> None:
    f = _facade_with_async()
    _patch_update_deps(f, set(), {"1"})
    f._mod_business_logic.check_disk_space = AsyncMock(
        return_value={
            "has_sufficient_space": False,
            "free_space_gb": 0.0,
            "required_space_gb": 9,
        }
    )
    assert await f.update_server_mods(["1"]) == ModOperationResult(error_code=-1)


@pytest.mark.asyncio
@pytest.mark.asyncio
async def test_update_server_mods_no_workshop_path() -> None:
    f = _facade_with_async()
    _patch_update_deps(f, set(), {"1"})
    f._steam_integration.find_workshop_base_path = AsyncMock(return_value="")
    with pytest.raises(RuntimeError, match="Workshop path not found"):
        await f.update_server_mods(["1"])


# repair_server_mods delete-failed branch (772-778)


@pytest.mark.asyncio
async def test_repair_server_mods_disk_full_skips_delete() -> None:
    """Insufficient disk space must abort the repair before any deletion."""
    f = _facade_with_async()
    f._mod_business_logic.estimate_mod_download_size = AsyncMock(return_value=10)
    f._mod_business_logic.check_disk_space = AsyncMock(
        return_value={
            "has_sufficient_space": False,
            "free_space_gb": 0.1,
            "required_space_gb": 9,
        }
    )
    with patch.object(
        f, "delete_mod_folder", new=AsyncMock(return_value=(True, True))
    ) as delete_mock:
        assert await f.repair_server_mods(["12345678"]) == ModOperationResult(
            error_code=-1
        )
    delete_mock.assert_not_called()


@pytest.mark.asyncio
async def test_repair_server_mods_delete_failed() -> None:
    f = _facade_with_async()
    f._mod_business_logic.estimate_mod_download_size = AsyncMock(return_value=0)
    f._mod_business_logic.check_disk_space = AsyncMock(
        return_value={"has_sufficient_space": True}
    )
    with (
        patch.object(
            f, "delete_mod_folder", new=AsyncMock(return_value=(False, False))
        ),
        patch.object(
            f,
            "_update_server_mods_internal",
            new=AsyncMock(
                return_value=ModOperationResult(
                    success_count=1, fail_count=0, succeeded_ids=frozenset({"12345678"})
                )
            ),
        ),
    ):
        assert await f.repair_server_mods(["12345678"]) == ModOperationResult(
            success_count=1, fail_count=0, succeeded_ids=frozenset({"12345678"})
        )


# _validate_mod_id_sync preference / client fallbacks (860-882)


def test_validate_id_sync_prefs_exception() -> None:
    f = _facade()
    f._preferences_controller = MagicMock()
    f._preferences_controller.get = MagicMock(side_effect=RuntimeError("x"))
    f._workshop_api_client = MagicMock()
    f._workshop_api_client.validate_mod_id_format.return_value = (True, "")
    assert f._validate_mod_id_sync("12345678") is True


def test_validate_id_sync_workshop_exception() -> None:
    f = _facade()
    f._preferences_controller = FakePrefs()
    f._workshop_api_client = MagicMock()
    f._workshop_api_client.validate_mod_id_format = MagicMock(
        side_effect=RuntimeError("x")
    )
    assert f._validate_mod_id_sync("12345678") is True


# _validate_mod_id_async preference-exception branch (902-903)


@pytest.mark.asyncio
async def test_validate_mod_id_async_prefs_exception() -> None:
    f = _facade_with_async()
    f._preferences_controller = MagicMock()
    f._preferences_controller.get = MagicMock(side_effect=KeyError("x"))
    f._workshop_api_client = None
    assert await f._validate_mod_id_async("12345678") is True


# validate_mod_operation preference-exception branch (935-936)


def test_validate_op_prefs_exception() -> None:
    f = _facade()
    f._preferences_controller = MagicMock()
    f._preferences_controller.get = MagicMock(side_effect=KeyError("x"))
    with patch.object(async_runtime, "submit_coroutine", lambda c: FakeFuture(True)):
        assert f.validate_mod_operation(["12345678"]) is True


# delete_mod_folder validation-failure + outer except (533-534, 595-599)


@pytest.mark.asyncio
async def test_delete_mod_folder_invalid_id() -> None:
    f = _facade_with_async()
    f._steam_integration.get_steam_library_paths = AsyncMock(return_value=["/x"])
    f._workshop_api_client = MagicMock()
    f._workshop_api_client.validate_mod_id_format.return_value = (False, "bad")
    f._steam_integration.get_steam_library_paths = AsyncMock(return_value=["/x"])
    assert await f.delete_mod_folder("12345678") == (False, False)


@pytest.mark.asyncio
async def test_delete_mod_folder_oserror_handler(tmp_path: Any) -> None:
    f = _facade_with_async()
    f._steam_integration.get_steam_library_paths = AsyncMock(
        side_effect=OSError("no libraries")
    )
    assert await f.delete_mod_folder("12345678") == (False, False)


# _validate_mod_id_sync awaitable success path (872: future.result)


# delete_mod_folder path-traversal security block (558-561)


@pytest.mark.asyncio
async def test_delete_mod_folder_path_traversal_blocked(tmp_path: Any) -> None:
    f = _facade_with_async()
    f._preferences_controller = FakePrefs({"validate_mod_format_enabled": False})
    f._steam_integration.get_steam_library_paths = AsyncMock(return_value=[tmp_path])
    f._acf_manager = None
    assert await f.delete_mod_folder("..") == (False, False)


# ValidationSection: fallbacks alignes sur la regle locale (2.4)


def test_validate_op_no_client_uses_local_rule() -> None:
    """A missing workshop client must not silently skip the format guard."""
    f = _facade()
    f._workshop_api_client = None
    assert f.validate_mod_operation(["12345678"]) is True
    assert f.validate_mod_operation(["abc"]) is False


def test_validate_op_client_failure_falls_back_to_local_rule() -> None:
    """A workshop client error degrades to the local 8-12 digit rule."""
    f = _facade()
    f._workshop_api_client = MagicMock()
    f._workshop_api_client.validate_mod_id_format = MagicMock(
        side_effect=RuntimeError("boom")
    )
    assert f.validate_mod_operation(["12345678"]) is True
    assert f.validate_mod_operation(["1234567"]) is False


def test_validate_op_steam_down_blocks() -> None:
    """Steam not running is a blocking condition, not a warning."""
    f = _facade()
    f._steam_integration.is_steam_running = MagicMock(return_value=False)
    assert f.validate_mod_operation(["12345678"]) is False


def test_validate_op_steam_check_error_blocks() -> None:
    """An indeterminate Steam state is treated as not running (fail-closed)."""
    f = _facade()
    f._steam_integration.is_steam_running = MagicMock(side_effect=OSError("psutil"))
    assert f.validate_mod_operation(["12345678"]) is False


def test_validate_id_sync_ignores_preference() -> None:
    """Format validation is a security guard, not a preference."""
    f = _facade()
    f._preferences_controller = FakePrefs({"validate_mod_format_enabled": False})
    assert f._validate_mod_id_sync("abc") is False
    assert f._validate_mod_id_sync("12345678") is True


def test_validate_id_sync_no_client_local_rule() -> None:
    """Without a client, the local rule still applies."""
    f = _facade()
    f._workshop_api_client = None
    assert f._validate_mod_id_sync("12345678") is True
    assert f._validate_mod_id_sync("abc") is False


@pytest.mark.asyncio
async def test_validate_id_async_ignores_preference() -> None:
    """The async validator is also unconditional."""
    f = _facade_with_async()
    f._preferences_controller = FakePrefs({"validate_mod_format_enabled": False})
    assert await f._validate_mod_id_async("abc") is False
    assert await f._validate_mod_id_async("12345678") is True


# delete_mod_folder: pas de blocage de l'event loop (bug "ACF edit skipped")


def _facade_with_acf(acf_manager: Any, library_paths: list[Any]) -> Any:
    f = _facade()
    f._workshop_api_client = MagicMock()
    f._workshop_api_client.validate_mod_id_format.return_value = (True, "")
    f._steam_integration.get_steam_library_paths = AsyncMock(return_value=library_paths)
    f._preferences_controller = FakePrefs({})
    f._acf_manager = acf_manager
    return f


def test_delete_mod_folder_acf_edit_not_blocked_by_event_loop(tmp_path: Any) -> None:
    """The ACF edit runs in a thread, so it cannot deadlock the coroutine.

    remove_mods_from_acf_only waits on the AsyncRuntime; calling it inline from
    this coroutine would block the loop that must serve it, and time out.
    """
    mod_folder = tmp_path / "steamapps" / "workshop" / "content" / "221100" / "12345678"
    mod_folder.mkdir(parents=True)

    acf_manager = MagicMock()
    acf_manager.remove_mods_from_acf_only = MagicMock(return_value=True)
    f = _facade_with_acf(acf_manager, [tmp_path])

    result = asyncio.run(f.delete_mod_folder("12345678"))

    assert result == (True, True)
    assert not mod_folder.exists()
    acf_manager.remove_mods_from_acf_only.assert_called_once_with(["12345678"])


def test_delete_mod_folder_missing_folder_still_removes_acf(tmp_path: Any) -> None:
    """A missing folder still removes the ACF entry so disk and ACF converge."""
    acf_manager = MagicMock()
    acf_manager.remove_mods_from_acf_only = MagicMock(return_value=True)
    f = _facade_with_acf(acf_manager, [tmp_path])

    result = asyncio.run(f.delete_mod_folder("12345678"))

    assert result == (True, False)
    acf_manager.remove_mods_from_acf_only.assert_called_once_with(["12345678"])


@pytest.mark.asyncio
async def test_update_server_mods_keeps_the_requested_order() -> None:
    """The sequential download must follow the order of the requested mods."""
    f = _facade_with_async()
    _patch_update_deps(f, set(), set())
    requested = ["3820178699", "1646187754", "2831742849"]
    f._mod_downloader.download_mods = AsyncMock(return_value=requested)

    await f.update_server_mods(requested)

    call = f._mod_downloader.download_mods.await_args
    assert call is not None
    assert call.kwargs["mod_ids"] == requested


@pytest.mark.asyncio
async def test_update_server_mods_order_keeps_outdated_mods_in_place() -> None:
    """An outdated installed mod keeps its position in the download order."""
    f = _facade_with_async()
    _patch_update_deps(f, {"1646187754"}, set())
    f.workshop_display_service.get_mods_needing_update = AsyncMock(
        return_value=["1646187754"]
    )
    requested = ["3820178699", "1646187754", "2831742849"]
    f._mod_downloader.download_mods = AsyncMock(return_value=requested)

    await f.update_server_mods(requested)

    call = f._mod_downloader.download_mods.await_args
    assert call is not None
    assert call.kwargs["mod_ids"] == requested
    # Outdated mods must be forced through re-download, otherwise the
    # coordinator treats them as already present and never updates them.
    assert call.kwargs["outdated_mods"] == ["1646187754"]


@pytest.mark.asyncio
async def test_update_all_required_mods_uses_a_deterministic_order() -> None:
    """The required mods are downloaded in a deterministic order."""
    f = _facade_with_async()
    _patch_update_deps(f, set(), {"3", "1", "2"})
    f._mod_downloader.download_mods = AsyncMock(return_value=[])

    await f.update_all_required_mods()

    call = f._mod_downloader.download_mods.await_args
    assert call is not None
    assert call.kwargs["mod_ids"] == ["1", "2", "3"]


def test_clean_unused_installed_fetch_error() -> None:
    """RuntimeError fetching installed mods falls back to empty sets."""
    f = _facade_with_async()
    object.__setattr__(
        f, "get_installed_mods", AsyncMock(side_effect=RuntimeError("api down"))
    )
    object.__setattr__(f, "get_required_mods", AsyncMock(return_value={"1"}))
    assert asyncio.run(f.clean_unused_mods(None)) is True
    f._mod_file_system.unsubscribe_from_mods.assert_not_called()


def test_clean_unused_no_workshop_client_skips_steam() -> None:
    """Missing workshop client skips Steam-side unsubscription."""
    f = _facade_with_async()
    f._workshop_api_client = None
    assert asyncio.run(f.clean_unused_mods({"12345678"})) is True
    f._mod_file_system.unsubscribe_from_mods.assert_called_once_with(["12345678"])


def test_clean_unused_unsubscribe_error_still_succeeds() -> None:
    """Steam unsubscription failure is logged; cleanup continues."""
    f = _facade_with_async()
    client = MagicMock()
    client.unsubscribe_mods = AsyncMock(side_effect=OSError("network"))
    client.validate_mod_id_format = MagicMock(return_value=(True, ""))
    f._workshop_api_client = client
    assert asyncio.run(f.clean_unused_mods({"12345678"})) is True
    f._mod_file_system.unsubscribe_from_mods.assert_called_once_with(["12345678"])
