"""Extended coverage for ModOperations beyond the lock-tripwire tests."""

from __future__ import annotations

import asyncio
from concurrent.futures import Future
from typing import Any, cast
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from PyQt6.QtWidgets import QApplication, QMessageBox

from core.services.mods.mod_lock_service import ModLockService
from core.types.mod_operation_result import ModOperationResult
from core.types.mod_progress import ModDownloadPhase, ModProgress
from gui.common.background_tasks import background_tasks
from gui.server_browser.server_mods_list_widget.main import ServerModsListWidget
from gui.server_browser.server_mods_list_widget.mod_operations import (
    ModOperations,
)


def _make_widget(qapp: QApplication) -> ServerModsListWidget:
    return ServerModsListWidget(
        MagicMock(), MagicMock(), MagicMock(), MagicMock(), MagicMock()
    )


def _attach_lock(widget: ServerModsListWidget) -> ModLockService:
    lock = ModLockService()
    widget._mod_lock_service = lock
    return lock


def _make_result(
    success: bool = True,
    succeeded_ids: frozenset[str] | None = None,
) -> ModOperationResult:
    return ModOperationResult(
        success_count=1 if success else 0,
        fail_count=0 if success else 1,
        succeeded_ids=succeeded_ids or frozenset(),
        error_code=0 if success else 1,
    )


def _run_coroutine_inline(coro_or_factory: Any) -> Future[Any]:
    """Execute a coroutine synchronously and return a completed Future.

    Deterministic stand-in for ``AsyncRuntime.submit_coroutine``: running
    the coroutine inline keeps the ``open_workshop_page`` mock call
    synchronous so assertions do not race the runtime thread.
    """
    coro = (
        coro_or_factory()
        if callable(coro_or_factory) and not asyncio.iscoroutine(coro_or_factory)
        else coro_or_factory
    )
    result = asyncio.run(coro)
    future: Future[Any] = Future()
    future.set_result(result)
    return future


# --------------------------------------------------------------------------- #
# _try_acquire_lock / _release_lock
# --------------------------------------------------------------------------- #


class TestLockHelpers:
    def test_lock_denied_logs_debug(self, qapp: QApplication) -> None:
        widget = _make_widget(qapp)
        lock = _attach_lock(widget)
        ops = ModOperations(widget)
        assert lock.acquire_operation_lock("install")
        assert not ops._try_acquire_lock("install")
        lock.release_operation_lock("install")

    def test_no_lock_service_fail_open(self, qapp: QApplication) -> None:
        widget = _make_widget(qapp)
        assert widget._mod_lock_service is None
        ops = ModOperations(widget)
        assert ops._try_acquire_lock("anything") is True
        ops._release_lock("anything")  # no-op

    def test_lock_acquired_successfully(self, qapp: QApplication) -> None:
        widget = _make_widget(qapp)
        lock = _attach_lock(widget)
        ops = ModOperations(widget)
        assert not lock.is_operation_in_progress("install")
        assert ops._try_acquire_lock("install") is True
        lock.release_operation_lock("install")


# --------------------------------------------------------------------------- #
# handle_install_update
# --------------------------------------------------------------------------- #


class TestHandleInstallUpdate:
    def test_with_on_install_update_callback(self, qapp: QApplication) -> None:
        widget = _make_widget(qapp)
        ops = ModOperations(widget)
        widget.on_install_update_mod = MagicMock()
        widget._refresh_mod_list_after_operation = MagicMock()  # type: ignore[method-assign]
        ops.setup_install_progress = MagicMock()  # type: ignore[method-assign]

        ops.handle_install_update("123456789")

        widget.on_install_update_mod.assert_called_once_with("123456789")
        ops.setup_install_progress.assert_not_called()

    def test_no_lock_denied_message(self, qapp: QApplication) -> None:
        widget = _make_widget(qapp)
        lock = _attach_lock(widget)
        ops = ModOperations(widget)
        widget.on_install_update_mod = None
        widget._show_message_box = MagicMock()  # type: ignore[method-assign]
        ops.setup_install_progress = MagicMock()  # type: ignore[method-assign]
        assert lock.acquire_operation_lock("install")

        ops.handle_install_update("123456789")

        widget._show_message_box.assert_called_once()
        ops.setup_install_progress.assert_not_called()
        lock.release_operation_lock("install")

    def test_no_callback_proceeds_to_setup(self, qapp: QApplication) -> None:
        widget = _make_widget(qapp)
        ops = ModOperations(widget)
        widget.on_install_update_mod = None
        ops.setup_install_progress = MagicMock()  # type: ignore[method-assign]
        widget._mod_lock_service = None  # fail-open

        ops.handle_install_update("123456789")

        ops.setup_install_progress.assert_called_once_with("123456789")


# --------------------------------------------------------------------------- #
# async_install_update
# --------------------------------------------------------------------------- #


class TestAsyncInstallUpdate:
    @pytest.mark.asyncio
    async def test_no_controller_releases_lock(self, qapp: QApplication) -> None:
        widget = _make_widget(qapp)
        lock = _attach_lock(widget)
        ops = ModOperations(widget)
        widget._mod_controller = None
        assert lock.acquire_operation_lock("install")

        await ops.async_install_update("123456789")

        assert not lock.is_operation_in_progress("install")

    @pytest.mark.asyncio
    async def test_controller_exception(self, qapp: QApplication) -> None:
        widget = _make_widget(qapp)
        ops = ModOperations(widget)
        controller = MagicMock()
        controller.update_server_mods = AsyncMock(side_effect=RuntimeError("boom"))
        widget._mod_controller = controller
        widget._on_worker_error = MagicMock()  # type: ignore[method-assign]
        widget._mod_lock_service = None  # fail-open

        await ops.async_install_update("123456789")

        widget._on_worker_error.assert_called_once()

    @pytest.mark.asyncio
    async def test_success_path(self, qapp: QApplication) -> None:
        widget = _make_widget(qapp)
        lock = _attach_lock(widget)
        ops = ModOperations(widget)
        controller = MagicMock()
        controller.update_server_mods = AsyncMock(
            return_value=_make_result(succeeded_ids=frozenset({"123456789"}))
        )
        widget._mod_controller = controller
        widget._async_on_controller_update_finished = AsyncMock()  # type: ignore[method-assign]
        assert lock.acquire_operation_lock("install")

        await ops.async_install_update("123456789")

        assert not lock.is_operation_in_progress("install")


# --------------------------------------------------------------------------- #
# setup_install_progress
# --------------------------------------------------------------------------- #


class TestSetupInstallProgress:
    def test_setup_install_progress(self, qapp: QApplication) -> None:
        widget = _make_widget(qapp)
        ops = ModOperations(widget)
        widget.installed_mods_tracker = MagicMock()
        widget.progress_manager = MagicMock()
        widget.progress_bar = MagicMock()
        widget._progress_handlers = MagicMock()

        ops.setup_install_progress("123456789")

        widget.installed_mods_tracker.reset.assert_called_once()
        widget.progress_manager.setup_download_progress.assert_called_once()
        widget.progress_bar.setVisible.assert_called_once_with(True)
        widget.progress_bar.raise_.assert_called_once()
        assert "123456789" in ops._pending_progress_timers


# --------------------------------------------------------------------------- #
# get_repair_candidates
# --------------------------------------------------------------------------- #


class TestGetRepairCandidates:
    def test_no_installed_mods(self, qapp: QApplication) -> None:
        widget = _make_widget(qapp)
        ops = ModOperations(widget)
        widget._current_mods = []
        assert ops.get_repair_candidates() == []

    def test_returns_recent_mods(self, qapp: QApplication) -> None:
        widget = _make_widget(qapp)
        ops = ModOperations(widget)
        import time as time_module

        now = int(time_module.time())
        widget._current_mods = [
            {
                "mod_id": "1",
                "mod_name": "Mod1",
                "is_installed": True,
                "time_updated": now - 3600,
            },
        ]
        widget._mod_timestamp = MagicMock(return_value=now - 3600)  # type: ignore[method-assign]
        widget.mod_info_manager = MagicMock()
        widget.mod_info_manager.RECENT_UPDATE_THRESHOLD = 86400

        result = ops.get_repair_candidates()

        assert len(result) == 1
        assert result[0]["mod_id"] == "1"

    def test_recent_threshold_not_available(self, qapp: QApplication) -> None:
        import time as time_module

        old_ts = int(time_module.time()) - (86400 * 100)
        widget = _make_widget(qapp)
        ops = ModOperations(widget)
        widget._current_mods = [
            {
                "mod_id": "1",
                "is_installed": True,
                "time_updated": old_ts,
            },
        ]
        widget._mod_timestamp = MagicMock(return_value=old_ts)  # type: ignore[method-assign]
        widget.mod_info_manager = MagicMock()
        del widget.mod_info_manager.RECENT_UPDATE_THRESHOLD

        result = ops.get_repair_candidates()

        assert result == []

    def test_no_recent_returns_empty(self, qapp: QApplication) -> None:
        import time

        widget = _make_widget(qapp)
        ops = ModOperations(widget)
        old_ts = int(time.time()) - (86400 * 100)
        widget._current_mods = [
            {"mod_id": "1", "is_installed": True, "time_updated": old_ts},
        ]
        widget._mod_timestamp = MagicMock(return_value=old_ts)  # type: ignore[method-assign]
        widget.mod_info_manager = MagicMock()
        widget.mod_info_manager.RECENT_UPDATE_THRESHOLD = 86400

        result = ops.get_repair_candidates()

        assert result == []


# --------------------------------------------------------------------------- #
# get_missing_mods
# --------------------------------------------------------------------------- #


class TestGetMissingMods:
    def test_returns_missing(self, qapp: QApplication) -> None:
        widget = _make_widget(qapp)
        ops = ModOperations(widget)
        widget._current_mods = [
            {"mod_id": "1", "is_installed": False},
            {"mod_id": "2", "is_installed": True},
        ]
        result = ops.get_missing_mods()
        assert len(result) == 1
        assert result[0]["mod_id"] == "1"

    def test_empty(self, qapp: QApplication) -> None:
        widget = _make_widget(qapp)
        ops = ModOperations(widget)
        widget._current_mods = []
        assert ops.get_missing_mods() == []


# --------------------------------------------------------------------------- #
# handle_repair_recent_mods
# --------------------------------------------------------------------------- #


class TestHandleRepairRecentMods:
    def test_exception_computing_candidates(self, qapp: QApplication) -> None:
        widget = _make_widget(qapp)
        ops = ModOperations(widget)
        widget._show_message_box = MagicMock()  # type: ignore[method-assign]
        ops.get_repair_candidates = MagicMock(side_effect=RuntimeError("boom"))  # type: ignore[method-assign]

        ops.handle_repair_recent_mods()

        widget._show_message_box.assert_called_once()

    def test_no_candidates_no_missing(self, qapp: QApplication) -> None:
        widget = _make_widget(qapp)
        ops = ModOperations(widget)
        widget._show_message_box = MagicMock()  # type: ignore[method-assign]
        ops.get_repair_candidates = MagicMock(return_value=[])  # type: ignore[method-assign]
        ops.get_missing_mods = MagicMock(return_value=[])  # type: ignore[method-assign]

        ops.handle_repair_recent_mods()

        widget._show_message_box.assert_called_once()

    def test_user_declines(self, qapp: QApplication) -> None:
        widget = _make_widget(qapp)
        ops = ModOperations(widget)
        widget._show_message_box = MagicMock()  # type: ignore[method-assign]
        ops.get_repair_candidates = MagicMock(  # type: ignore[method-assign]
            return_value=[{"mod_id": "1", "mod_name": "Mod1"}]
        )
        widget._mod_timestamp = MagicMock(return_value=1_700_000_000)  # type: ignore[method-assign]
        widget._create_message_box = MagicMock(  # type: ignore[method-assign]
            return_value=MagicMock(
                exec=MagicMock(return_value=QMessageBox.StandardButton.No)
            )
        )
        ops.setup_repair_progress = MagicMock()  # type: ignore[method-assign]

        ops.handle_repair_recent_mods()

        ops.setup_repair_progress.assert_not_called()

    def test_user_accepts_and_lock_denied(self, qapp: QApplication) -> None:
        widget = _make_widget(qapp)
        lock = _attach_lock(widget)
        ops = ModOperations(widget)
        widget._show_message_box = MagicMock()  # type: ignore[method-assign]
        ops.get_repair_candidates = MagicMock(  # type: ignore[method-assign]
            return_value=[{"mod_id": "1", "mod_name": "Mod1"}]
        )
        widget._mod_timestamp = MagicMock(return_value=1_700_000_000)  # type: ignore[method-assign]
        widget._create_message_box = MagicMock(  # type: ignore[method-assign]
            return_value=MagicMock(
                exec=MagicMock(return_value=QMessageBox.StandardButton.Yes)
            )
        )
        ops.setup_repair_progress = MagicMock()  # type: ignore[method-assign]
        assert lock.acquire_operation_lock("repair")

        ops.handle_repair_recent_mods()

        widget._show_message_box.assert_called_once()
        ops.setup_repair_progress.assert_not_called()
        lock.release_operation_lock("repair")

    def test_user_accepts_proceeds(self, qapp: QApplication) -> None:
        widget = _make_widget(qapp)
        ops = ModOperations(widget)
        widget._show_message_box = MagicMock()  # type: ignore[method-assign]
        widget._mod_timestamp = MagicMock(return_value=1_700_000_000)  # type: ignore[method-assign]
        ops.get_repair_candidates = MagicMock(  # type: ignore[method-assign]
            return_value=[
                {"mod_id": "1", "mod_name": "Mod1", "is_installed": True},
            ]
        )
        widget._create_message_box = MagicMock(  # type: ignore[method-assign]
            return_value=MagicMock(
                exec=MagicMock(return_value=QMessageBox.StandardButton.Yes)
            )
        )
        widget.setup_repair_progress = MagicMock()  # type: ignore[method-assign]
        widget._mod_lock_service = None  # fail-open
        widget._async_repair_mods = MagicMock()  # type: ignore[method-assign]

        ops.handle_repair_recent_mods()

        widget.setup_repair_progress.assert_called_once()
        widget._async_repair_mods.assert_called_once()

    def test_user_accepts_with_candidates_and_missing(self, qapp: QApplication) -> None:
        widget = _make_widget(qapp)
        ops = ModOperations(widget)
        widget._show_message_box = MagicMock()  # type: ignore[method-assign]
        widget._mod_timestamp = MagicMock(return_value=1_700_000_000)  # type: ignore[method-assign]
        ops.get_repair_candidates = MagicMock(  # type: ignore[method-assign]
            return_value=[
                {"mod_id": "1", "mod_name": "Mod1", "is_installed": True},
            ]
        )
        ops.get_missing_mods = MagicMock(  # type: ignore[method-assign]
            return_value=[{"mod_id": "2", "mod_name": "Mod2"}]
        )
        widget._create_message_box = MagicMock(  # type: ignore[method-assign]
            return_value=MagicMock(
                exec=MagicMock(return_value=QMessageBox.StandardButton.Yes)
            )
        )
        widget.setup_repair_progress = MagicMock()  # type: ignore[method-assign]
        widget._mod_lock_service = None  # fail-open
        widget._async_repair_mods = MagicMock()  # type: ignore[method-assign]

        ops.handle_repair_recent_mods()

        widget.setup_repair_progress.assert_called_once()
        widget._async_repair_mods.assert_called_once()


# --------------------------------------------------------------------------- #
# setup_repair_progress
# --------------------------------------------------------------------------- #


class TestSetupRepairProgress:
    def test_setup_repair_progress(self, qapp: QApplication) -> None:
        widget = _make_widget(qapp)
        ops = ModOperations(widget)
        widget.installed_mods_tracker = MagicMock()
        widget._progress_handlers = MagicMock()
        widget.progress_manager = MagicMock()
        widget.progress_bar = MagicMock()

        ops.setup_repair_progress(["1", "2"])

        widget.installed_mods_tracker.reset.assert_called_once()
        widget._progress_handlers.setup_mod_progress.assert_any_call("1")
        widget._progress_handlers.setup_mod_progress.assert_any_call("2")
        widget.progress_manager.setup_download_progress.assert_called_once()
        widget.progress_bar.setVisible.assert_called_once_with(True)


# --------------------------------------------------------------------------- #
# async_repair_mods
# --------------------------------------------------------------------------- #


class TestAsyncRepairMods:
    @pytest.mark.asyncio
    async def test_no_controller(self, qapp: QApplication) -> None:
        widget = _make_widget(qapp)
        lock = _attach_lock(widget)
        ops = ModOperations(widget)
        widget._mod_controller = None
        widget.progress_bar = MagicMock()
        assert lock.acquire_operation_lock("repair")

        await ops.async_repair_mods(["1"])

        widget.progress_bar.setVisible.assert_called_once_with(False)
        assert not lock.is_operation_in_progress("repair")

    @pytest.mark.asyncio
    async def test_controller_exception(self, qapp: QApplication) -> None:
        widget = _make_widget(qapp)
        ops = ModOperations(widget)
        controller = MagicMock()
        controller.repair_server_mods = AsyncMock(side_effect=OSError("boom"))
        widget._mod_controller = controller
        widget._on_worker_error = MagicMock()  # type: ignore[method-assign]
        widget._mod_lock_service = None

        await ops.async_repair_mods(["1"])

        widget._on_worker_error.assert_called_once()

    @pytest.mark.asyncio
    async def test_success(self, qapp: QApplication) -> None:
        widget = _make_widget(qapp)
        lock = _attach_lock(widget)
        ops = ModOperations(widget)
        controller = MagicMock()
        controller.repair_server_mods = AsyncMock(
            return_value=_make_result(succeeded_ids=frozenset({"1"}))
        )
        widget._mod_controller = controller
        widget._async_on_controller_update_finished = AsyncMock()  # type: ignore[method-assign]
        assert lock.acquire_operation_lock("repair")

        await ops.async_repair_mods(["1"])

        assert not lock.is_operation_in_progress("repair")


# --------------------------------------------------------------------------- #
# handle_delete_mod
# --------------------------------------------------------------------------- #


class TestHandleDeleteMod:
    def test_with_callback(self, qapp: QApplication) -> None:
        widget = _make_widget(qapp)
        ops = ModOperations(widget)
        widget.on_delete_mod = MagicMock()
        widget._refresh_mod_list_after_operation = MagicMock()  # type: ignore[method-assign]

        ops.handle_delete_mod("123456789")

        widget.on_delete_mod.assert_called_once_with("123456789")

    def test_user_declines(self, qapp: QApplication) -> None:
        widget = _make_widget(qapp)
        ops = ModOperations(widget)
        widget.on_delete_mod = None
        widget._mod_lock_service = None
        widget._create_message_box = MagicMock(  # type: ignore[method-assign]
            return_value=MagicMock(
                exec=MagicMock(return_value=QMessageBox.StandardButton.No)
            )
        )

        ops.handle_delete_mod("123456789")

    def test_lock_denied(self, qapp: QApplication) -> None:
        widget = _make_widget(qapp)
        lock = _attach_lock(widget)
        ops = ModOperations(widget)
        widget.on_delete_mod = None
        widget._show_message_box = MagicMock()  # type: ignore[method-assign]
        widget._create_message_box = MagicMock(  # type: ignore[method-assign]
            return_value=MagicMock(
                exec=MagicMock(return_value=QMessageBox.StandardButton.Yes)
            )
        )
        assert lock.acquire_operation_lock("delete")

        ops.handle_delete_mod("123456789")

        widget._show_message_box.assert_called_once()
        lock.release_operation_lock("delete")

    def test_user_accepts_proceeds(self, qapp: QApplication) -> None:
        widget = _make_widget(qapp)
        ops = ModOperations(widget)
        widget.on_delete_mod = None
        widget._mod_lock_service = None
        widget._create_message_box = MagicMock(  # type: ignore[method-assign]
            return_value=MagicMock(
                exec=MagicMock(return_value=QMessageBox.StandardButton.Yes)
            )
        )
        widget._async_delete_mod = MagicMock()  # type: ignore[method-assign]

        ops.handle_delete_mod("123456789")

        widget._async_delete_mod.assert_called_once_with("123456789")


# --------------------------------------------------------------------------- #
# async_delete_mod
# --------------------------------------------------------------------------- #


class TestAsyncDeleteMod:
    @pytest.mark.asyncio
    async def test_no_controller(self, qapp: QApplication) -> None:
        widget = _make_widget(qapp)
        lock = _attach_lock(widget)
        ops = ModOperations(widget)
        widget._mod_controller = None
        widget._show_message_box = MagicMock()  # type: ignore[method-assign]
        assert lock.acquire_operation_lock("delete")

        await ops.async_delete_mod("123456789")

        widget._show_message_box.assert_called_once()
        assert not lock.is_operation_in_progress("delete")

    @pytest.mark.asyncio
    async def test_delete_fails(self, qapp: QApplication) -> None:
        widget = _make_widget(qapp)
        ops = ModOperations(widget)
        controller = MagicMock()
        controller.delete_mod_folder = AsyncMock(return_value=(False, False))
        widget._mod_controller = controller
        widget._show_message_box = MagicMock()  # type: ignore[method-assign]
        widget._mod_lock_service = None

        await ops.async_delete_mod("123456789")

        widget._show_message_box.assert_called_once()

    @pytest.mark.asyncio
    async def test_delete_success_no_current_ids(self, qapp: QApplication) -> None:
        widget = _make_widget(qapp)
        lock = _attach_lock(widget)
        ops = ModOperations(widget)
        controller = MagicMock()
        controller.delete_mod_folder = AsyncMock(return_value=(True, True))
        widget._mod_controller = controller
        widget._current_mod_ids = []
        assert lock.acquire_operation_lock("delete")

        await ops.async_delete_mod("123456789")

        assert not lock.is_operation_in_progress("delete")

    @pytest.mark.asyncio
    async def test_delete_success_with_refresh(self, qapp: QApplication) -> None:
        widget = _make_widget(qapp)
        ops = ModOperations(widget)
        controller = MagicMock()
        controller.delete_mod_folder = AsyncMock(return_value=(True, True))
        widget._mod_controller = controller
        widget._current_mod_ids = ["123456789"]
        widget.request_invalidate = MagicMock()  # type: ignore[method-assign]
        widget.request_refresh = MagicMock()  # type: ignore[method-assign]
        widget._mod_lock_service = None

        await ops.async_delete_mod("123456789")

        widget.request_invalidate.assert_called_once()
        widget.request_refresh.assert_called_once()

    @pytest.mark.asyncio
    async def test_delete_exception(self, qapp: QApplication) -> None:
        widget = _make_widget(qapp)
        ops = ModOperations(widget)
        controller = MagicMock()
        controller.delete_mod_folder = AsyncMock(side_effect=ValueError("boom"))
        widget._mod_controller = controller
        widget._show_message_box = MagicMock()  # type: ignore[method-assign]
        widget._mod_lock_service = None

        await ops.async_delete_mod("123456789")

        widget._show_message_box.assert_called_once()


# --------------------------------------------------------------------------- #
# open_workshop_page
# --------------------------------------------------------------------------- #


class TestOpenWorkshopPage:
    def test_no_controller(self, qapp: QApplication) -> None:
        widget = _make_widget(qapp)
        ops = ModOperations(widget)
        widget._mod_controller = None

        ops.open_workshop_page("123456789")

    def test_success(self, qapp: QApplication) -> None:
        widget = _make_widget(qapp)
        ops = ModOperations(widget)
        controller = MagicMock()
        controller.open_workshop_page = MagicMock(return_value=True)
        widget._mod_controller = controller
        widget._async_runtime = MagicMock()
        widget._async_runtime.submit_coroutine.side_effect = _run_coroutine_inline

        ops.open_workshop_page("123456789")

        controller.open_workshop_page.assert_called_once_with("123456789")

    def test_failure(self, qapp: QApplication) -> None:
        widget = _make_widget(qapp)
        ops = ModOperations(widget)
        controller = MagicMock()
        controller.open_workshop_page = MagicMock(return_value=False)
        widget._mod_controller = controller
        widget._async_runtime = MagicMock()
        widget._async_runtime.submit_coroutine.side_effect = _run_coroutine_inline

        ops.open_workshop_page("123456789")

        controller.open_workshop_page.assert_called_once_with("123456789")


# --------------------------------------------------------------------------- #
# install_all_missing / update_all_outdated (shared _async_batch_operation)
# --------------------------------------------------------------------------- #


class TestInstallAllMissing:
    def test_no_missing(self, qapp: QApplication) -> None:
        widget = _make_widget(qapp)
        ops = ModOperations(widget)
        widget.get_mods_needing_install = MagicMock(return_value=[])  # type: ignore[method-assign]

        ops.install_all_missing()

    def test_lock_denied(self, qapp: QApplication) -> None:
        widget = _make_widget(qapp)
        lock = _attach_lock(widget)
        ops = ModOperations(widget)
        widget.get_mods_needing_install = MagicMock(  # type: ignore[method-assign]
            return_value=[{"mod_id": "1", "is_installed": False}]
        )
        widget._show_message_box = MagicMock()  # type: ignore[method-assign]
        assert lock.acquire_operation_lock("install")

        ops.install_all_missing()

        widget._show_message_box.assert_called_once()
        lock.release_operation_lock("install")

    def test_proceeds(self, qapp: QApplication) -> None:
        widget = _make_widget(qapp)
        ops = ModOperations(widget)
        widget.get_mods_needing_install = MagicMock(  # type: ignore[method-assign]
            return_value=[{"mod_id": "1", "is_installed": False}]
        )
        widget.installed_mods_tracker = MagicMock()
        widget._progress_handlers = MagicMock()
        widget.progress_manager = MagicMock()
        widget.progress_bar = MagicMock()
        widget._mod_lock_service = None
        ops._async_batch_operation = MagicMock()  # type: ignore[method-assign]

        ops.install_all_missing()

        ops._async_batch_operation.assert_called_once()


# --------------------------------------------------------------------------- #
# _async_batch_operation (shared by install_all_missing / update_all_outdated)
# --------------------------------------------------------------------------- #


class TestAsyncBatchOperation:
    @pytest.mark.asyncio
    async def test_no_controller(self, qapp: QApplication) -> None:
        widget = _make_widget(qapp)
        lock = _attach_lock(widget)
        ops = ModOperations(widget)
        widget._mod_controller = None
        assert lock.acquire_operation_lock("install")

        await ops._async_batch_operation(["1"], "install all")

        assert not lock.is_operation_in_progress("install")

    @pytest.mark.asyncio
    async def test_exception(self, qapp: QApplication) -> None:
        widget = _make_widget(qapp)
        ops = ModOperations(widget)
        controller = MagicMock()
        controller.update_server_mods = AsyncMock(side_effect=TimeoutError("boom"))
        widget._mod_controller = controller
        widget._on_worker_error = MagicMock()  # type: ignore[method-assign]
        widget._mod_lock_service = None

        await ops._async_batch_operation(["1"], "install all")

        widget._on_worker_error.assert_called_once()

    @pytest.mark.asyncio
    async def test_success(self, qapp: QApplication) -> None:
        widget = _make_widget(qapp)
        lock = _attach_lock(widget)
        ops = ModOperations(widget)
        controller = MagicMock()
        controller.update_server_mods = AsyncMock(
            return_value=_make_result(succeeded_ids=frozenset({"1"}))
        )
        widget._mod_controller = controller
        widget._async_on_controller_update_finished = AsyncMock()  # type: ignore[method-assign]
        assert lock.acquire_operation_lock("install")

        await ops._async_batch_operation(["1"], "install all")

        assert not lock.is_operation_in_progress("install")


# --------------------------------------------------------------------------- #
# update_all_outdated
# --------------------------------------------------------------------------- #


class TestUpdateAllOutdated:
    def test_no_outdated(self, qapp: QApplication) -> None:
        widget = _make_widget(qapp)
        ops = ModOperations(widget)
        widget.get_mods_needing_update = MagicMock(return_value=[])  # type: ignore[method-assign]

        ops.update_all_outdated()

    def test_lock_denied(self, qapp: QApplication) -> None:
        widget = _make_widget(qapp)
        lock = _attach_lock(widget)
        ops = ModOperations(widget)
        widget.get_mods_needing_update = MagicMock(  # type: ignore[method-assign]
            return_value=[{"mod_id": "1", "is_installed": True}]
        )
        widget._show_message_box = MagicMock()  # type: ignore[method-assign]
        assert lock.acquire_operation_lock("install")

        ops.update_all_outdated()

        widget._show_message_box.assert_called_once()
        lock.release_operation_lock("install")

    def test_proceeds(self, qapp: QApplication) -> None:
        widget = _make_widget(qapp)
        ops = ModOperations(widget)
        widget.get_mods_needing_update = MagicMock(  # type: ignore[method-assign]
            return_value=[{"mod_id": "1", "is_installed": True}]
        )
        widget.installed_mods_tracker = MagicMock()
        widget._progress_handlers = MagicMock()
        widget.progress_manager = MagicMock()
        widget.progress_bar = MagicMock()
        widget._mod_lock_service = None
        ops._async_batch_operation = MagicMock()  # type: ignore[method-assign]

        ops.update_all_outdated()

        ops._async_batch_operation.assert_called_once()


class TestCancelPendingProgressTimers:
    def test_cancels_and_clears(self, qapp: QApplication) -> None:
        widget = _make_widget(qapp)
        ops = ModOperations(widget)
        timer1, timer2 = MagicMock(), MagicMock()
        ops._pending_progress_timers = {"m1": timer1, "m2": timer2}
        ops.cancel_pending_progress_timers()
        timer1.stop.assert_called_once()
        timer2.stop.assert_called_once()
        assert ops._pending_progress_timers == {}


class TestHandleTaskException:
    def _ops(self, qapp: QApplication) -> tuple[ModOperations, Any]:
        widget = _make_widget(qapp)
        return ModOperations(widget), widget

    def test_invalid_state_returns(self, qapp: QApplication) -> None:
        ops, _ = self._ops(qapp)
        task = MagicMock()
        task.cancelled.return_value = False
        task.exception.side_effect = asyncio.InvalidStateError()
        ops._handle_task_exception(task, MagicMock(), "install")

    def test_no_exception_returns(self, qapp: QApplication) -> None:
        ops, _ = self._ops(qapp)
        task = MagicMock()
        task.cancelled.return_value = False
        task.exception.return_value = None
        ops._handle_task_exception(task, MagicMock(), "install")

    def test_deleted_widget_runtime_error_releases_lock(
        self, qapp: QApplication
    ) -> None:
        ops, widget = self._ops(qapp)
        lock = _attach_lock(widget)
        lock.acquire_operation_lock("install")
        task = MagicMock()
        task.cancelled.return_value = False
        task.exception.return_value = RuntimeError(
            "wrapped C/C++ object of type QPushButton has been deleted"
        )
        ops._handle_task_exception(task, widget, "install")
        # Lock was released: a new acquire must succeed.
        assert lock.acquire_operation_lock("install")

    def test_generic_exception_reports_and_releases(self, qapp: QApplication) -> None:
        ops, widget = self._ops(qapp)
        widget._on_worker_error = MagicMock()
        task = MagicMock()
        task.cancelled.return_value = False
        task.exception.return_value = ValueError("boom")
        ops._handle_task_exception(task, widget, "delete")
        widget._on_worker_error.assert_called_once_with("boom")


class TestProgressCallback:
    def test_callback_updates_progress(self, qapp: QApplication) -> None:
        widget = _make_widget(qapp)
        widget._progress_handlers = MagicMock()
        ops = ModOperations(widget)
        cb = ops._create_mod_progress_callback(["m1"])
        cb(ModProgress("m1", ModDownloadPhase.DOWNLOADING, 50, 100, 200))
        widget._progress_handlers.setup_mod_progress.assert_called_with("m1")
        widget._progress_handlers.update_mod_progress.assert_called_once()

    def test_callback_untracked_mod_ignored(self, qapp: QApplication) -> None:
        widget = _make_widget(qapp)
        widget._progress_handlers = MagicMock()
        ops = ModOperations(widget)
        cb = ops._create_mod_progress_callback(["m1"])
        cb(ModProgress("other", ModDownloadPhase.DOWNLOADING, 50, 100, 200))
        widget._progress_handlers.update_mod_progress.assert_not_called()

    def test_callback_completion_marks_installed(self, qapp: QApplication) -> None:
        widget = _make_widget(qapp)
        widget._progress_handlers = MagicMock()
        ops = ModOperations(widget)
        cb = ops._create_mod_progress_callback(["m1"])
        cb(ModProgress("m1", ModDownloadPhase.COMPLETED, 100, 100, 100))
        widget._progress_handlers.mark_mod_installed.assert_called_once_with("m1")

    def test_callback_runtime_error_deleted_widget(self, qapp: QApplication) -> None:
        widget = _make_widget(qapp)
        widget._progress_handlers = MagicMock()
        widget._progress_handlers.setup_mod_progress.side_effect = RuntimeError(
            "wrapped C/C++ object has been deleted"
        )
        ops = ModOperations(widget)
        cb = ops._create_mod_progress_callback(["m1"])
        cb(
            ModProgress("m1", ModDownloadPhase.DOWNLOADING, 50, 100, 200)
        )  # must not raise


class TestInstallAndUpdateAll:
    def test_no_mods_emits_status(self, qapp: QApplication) -> None:
        widget = _make_widget(qapp)
        cast(Any, widget).get_mods_needing_install = MagicMock(return_value=[])
        cast(Any, widget).get_mods_needing_update = MagicMock(return_value=[])
        emitted: list[Any] = []
        widget.mods_status_changed.connect(lambda: emitted.append(True))
        ops = ModOperations(widget)
        with patch.object(ops, "_batch_mod_operation") as batch:
            ops.install_and_update_all()
        batch.assert_not_called()
        assert emitted

    def test_combined_mods_batches(self, qapp: QApplication) -> None:
        widget = _make_widget(qapp)
        cast(Any, widget).get_mods_needing_install = MagicMock(return_value=["i1"])
        cast(Any, widget).get_mods_needing_update = MagicMock(return_value=["u1", "i1"])
        ops = ModOperations(widget)
        with patch.object(ops, "_batch_mod_operation") as batch:
            ops.install_and_update_all()
        batch.assert_called_once()
        args = batch.call_args.args
        assert args[0] == ["i1", "u1"]
        assert args[1] == "Installing & Updating"


class TestSetupInstallProgressTimerError:
    def test_timer_connect_failure_deletes_timer(self, qapp: QApplication) -> None:
        widget = _make_widget(qapp)
        widget.progress_manager = MagicMock()
        widget.progress_bar = MagicMock()
        ops = ModOperations(widget)
        fake_timer = MagicMock()
        fake_timer.timeout.connect.side_effect = RuntimeError("dead")
        with patch(
            "gui.server_browser.server_mods_list_widget.mod_operations.QTimer",
            return_value=fake_timer,
        ):
            ops.setup_install_progress("m1")
        fake_timer.deleteLater.assert_called_once()


class TestSupervisedTask:
    def test_adds_done_callback(self, qapp: QApplication) -> None:
        widget = _make_widget(qapp)
        ops = ModOperations(widget)
        task = MagicMock()

        async def dummy() -> None:
            return None

        coro = dummy()
        try:
            with patch(
                "gui.server_browser.server_mods_list_widget.mod_operations."
                "safe_create_task",
                return_value=task,
            ):
                ops._supervised_task(coro, "install")
        finally:
            coro.close()
        task.add_done_callback.assert_called()
        callback_targets = [c.args[0] for c in task.add_done_callback.call_args_list]
        assert background_tasks.discard in callback_targets


class TestProgressCallbackReraise:
    def test_non_deletion_runtime_error_reraises(self, qapp: QApplication) -> None:
        widget = _make_widget(qapp)
        widget._progress_handlers = MagicMock()
        widget._progress_handlers.update_mod_progress.side_effect = RuntimeError(
            "other runtime issue"
        )
        ops = ModOperations(widget)
        cb = ops._create_mod_progress_callback(["m1"])
        with pytest.raises(RuntimeError, match="other runtime issue"):
            cb(ModProgress("m1", ModDownloadPhase.DOWNLOADING, 50, 100, 200))


class TestAsyncDeleteModFolderFailed:
    @pytest.mark.asyncio
    async def test_folder_failed_refreshes_mods(self, qapp: QApplication) -> None:
        widget = _make_widget(qapp)
        mod_controller = MagicMock()
        mod_controller.delete_mod_folder = AsyncMock(return_value=(True, False))
        invalidate_mock = MagicMock()
        refresh_mock = MagicMock()
        cast(Any, widget)._mod_controller = mod_controller
        cast(Any, widget)._current_mod_ids = ["m1"]
        cast(Any, widget).request_invalidate = invalidate_mock
        cast(Any, widget).request_refresh = refresh_mock
        cast(Any, widget)._show_message_box = MagicMock()
        ops = ModOperations(widget)
        await ops.async_delete_mod("m1")
        invalidate_mock.assert_called_once_with(reason="delete_mod_failed")
        refresh_mock.assert_called_once()
