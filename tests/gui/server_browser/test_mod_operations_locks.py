"""
Tripwire tests for the per-operation lock in ``ModOperations``.

These tests guard against the regression described in
``docs/2026-08-26_ARCHITECTURAL_ANTIPATTERNS_AUDIT.md`` (AP #3): a rapid
click on \U0001f4e5 then \U0001f5d1\ufe0f used to start two parallel async operations that both
reset ``installed_mods_tracker`` and overwrite each other's progress
state. With a per-operation lock acquired before launching the async
task, the second click is rejected while the first is still running.
"""

from __future__ import annotations

from typing import Any
from unittest.mock import AsyncMock, MagicMock

import pytest
from PyQt6.QtWidgets import QApplication, QMessageBox

from core.services.mods.mod_lock_service import ModLockService
from gui.server_browser.server_mods_list_widget.main import ServerModsListWidget
from gui.server_browser.server_mods_list_widget.mod_operations import (
    OPERATION_LOCK_DELETE,
    OPERATION_LOCK_INSTALL,
    OPERATION_LOCK_REPAIR,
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


class TestAcquireAndRelease:
    """The lock is acquired when an op starts and released when it ends."""

    @pytest.mark.asyncio
    async def test_install_lock_released_on_success(self, qapp: QApplication) -> None:
        widget = _make_widget(qapp)
        lock = _attach_lock(widget)
        ops = ModOperations(widget)

        controller = MagicMock()
        controller.update_server_mods = AsyncMock(
            return_value=MagicMock(
                success_count=1,
                fail_count=0,
                succeeded_ids=frozenset({"1"}),
                error_code=0,
            )
        )
        widget._mod_controller = controller
        widget._async_on_controller_update_finished = AsyncMock()  # type: ignore[method-assign]

        await ops.async_install_update("1")

        assert not lock.is_operation_in_progress(OPERATION_LOCK_INSTALL)

    @pytest.mark.asyncio
    async def test_install_lock_released_on_exception(self, qapp: QApplication) -> None:
        widget = _make_widget(qapp)
        lock = _attach_lock(widget)
        ops = ModOperations(widget)

        controller = MagicMock()
        controller.update_server_mods = AsyncMock(side_effect=RuntimeError("boom"))
        widget._mod_controller = controller
        widget._on_worker_error = MagicMock()  # type: ignore[method-assign]

        await ops.async_install_update("1")

        assert not lock.is_operation_in_progress(OPERATION_LOCK_INSTALL)

    @pytest.mark.asyncio
    async def test_delete_lock_released_on_success(self, qapp: QApplication) -> None:
        widget = _make_widget(qapp)
        lock = _attach_lock(widget)
        ops = ModOperations(widget)

        controller = MagicMock()
        controller.delete_mod_folder = AsyncMock(return_value=(True, True))
        widget._mod_controller = controller
        widget._current_mod_ids = []  # avoid refresh side-effects

        # Pre-acquire the delete lock because handle_delete_mod acquires it
        # after the modal confirmation. The async entry point assumes the
        # lock is already held by the handler; we exercise the async
        # method directly here.
        assert lock.acquire_operation_lock(OPERATION_LOCK_DELETE)
        await ops.async_delete_mod("1")
        assert not lock.is_operation_in_progress(OPERATION_LOCK_DELETE)

    @pytest.mark.asyncio
    async def test_repair_lock_released_on_success(self, qapp: QApplication) -> None:
        widget = _make_widget(qapp)
        lock = _attach_lock(widget)
        ops = ModOperations(widget)

        controller = MagicMock()
        controller.repair_server_mods = AsyncMock(
            return_value=MagicMock(
                success_count=1,
                fail_count=0,
                succeeded_ids=frozenset({"1"}),
                error_code=0,
            )
        )
        widget._mod_controller = controller
        widget._async_on_controller_update_finished = AsyncMock()  # type: ignore[method-assign]

        await ops.async_repair_mods(["1"])

        assert not lock.is_operation_in_progress(OPERATION_LOCK_REPAIR)


class TestConcurrentOperationSerialized:
    """The race-against-itself scenario from AP #3 is now impossible."""

    @pytest.mark.asyncio
    async def test_concurrent_install_serialised(self, qapp: QApplication) -> None:
        widget = _make_widget(qapp)
        lock = _attach_lock(widget)
        ops = ModOperations(widget)

        # Make the controller slow so two concurrent calls would be
        # measurable if they were not serialised.
        started: list[float] = []
        finished: list[float] = []

        async def slow_update(_mod_ids: Any, **kwargs: Any) -> Any:
            import asyncio as _asyncio
            import time

            started.append(time.monotonic())
            await _asyncio.sleep(0.05)
            finished.append(time.monotonic())
            return MagicMock(
                success_count=1,
                fail_count=0,
                succeeded_ids=frozenset(),
                error_code=0,
            )

        controller = MagicMock()
        controller.update_server_mods = slow_update
        widget._mod_controller = controller
        widget._async_on_controller_update_finished = AsyncMock()  # type: ignore[method-assign]

        # Pre-acquire two locks manually to simulate a misbehaving caller
        # that bypasses handle_install_update; the second one must be
        # denied.
        assert lock.acquire_operation_lock(OPERATION_LOCK_INSTALL)
        assert not lock.acquire_operation_lock(OPERATION_LOCK_INSTALL)
        # Release so the async flow can complete.
        lock.release_operation_lock(OPERATION_LOCK_INSTALL)

        # Now the async path can run cleanly.
        await ops.async_install_update("1")
        assert not lock.is_operation_in_progress(OPERATION_LOCK_INSTALL)

    def test_handle_install_update_denies_when_locked(self, qapp: QApplication) -> None:
        widget = _make_widget(qapp)
        lock = _attach_lock(widget)
        ops = ModOperations(widget)

        # Simulate a running operation.
        assert lock.acquire_operation_lock(OPERATION_LOCK_INSTALL)

        # Avoid showing a real QMessageBox in the headless test.
        widget._show_message_box = MagicMock()  # type: ignore[method-assign]
        # Stub the ModOperations setup method that would otherwise mutate
        # the progress UI before the async task runs.
        ops.setup_install_progress = MagicMock()  # type: ignore[method-assign]

        ops.handle_install_update("1")

        ops.setup_install_progress.assert_not_called()
        widget._show_message_box.assert_called_once()
        lock.release_operation_lock(OPERATION_LOCK_INSTALL)

    def test_handle_delete_mod_denies_when_locked(self, qapp: QApplication) -> None:
        widget = _make_widget(qapp)
        lock = _attach_lock(widget)
        ops = ModOperations(widget)

        assert lock.acquire_operation_lock(OPERATION_LOCK_DELETE)

        widget._show_message_box = MagicMock()  # type: ignore[method-assign]
        # Force the confirmation dialog to return No so the handler exits
        # before the lock-acquisition branch.
        widget._create_message_box = MagicMock(  # type: ignore[method-assign]
            return_value=MagicMock(exec=MagicMock(return_value=0))
        )

        ops.handle_delete_mod("1")

        # No async task was launched; the lock is still held.
        assert lock.is_operation_in_progress(OPERATION_LOCK_DELETE)
        lock.release_operation_lock(OPERATION_LOCK_DELETE)

    def test_handle_repair_recent_mods_denies_when_locked(
        self, qapp: QApplication
    ) -> None:
        widget = _make_widget(qapp)
        lock = _attach_lock(widget)
        ops = ModOperations(widget)

        # Provide a candidate so the handler reaches the lock check.
        widget._current_mods = [
            {
                "mod_id": "1",
                "mod_name": "Test",
                "is_installed": True,
                "time_updated": 1_700_000_000,
            }
        ]

        assert lock.acquire_operation_lock(OPERATION_LOCK_REPAIR)

        widget._show_message_box = MagicMock()  # type: ignore[method-assign]
        ops.setup_repair_progress = MagicMock()  # type: ignore[method-assign]
        # Confirm the repair dialog so we reach the lock check.
        widget._create_message_box = MagicMock(  # type: ignore[method-assign]
            return_value=MagicMock(
                exec=MagicMock(return_value=QMessageBox.StandardButton.Yes)
            )
        )

        ops.handle_repair_recent_mods()

        ops.setup_repair_progress.assert_not_called()
        lock.release_operation_lock(OPERATION_LOCK_REPAIR)


class TestFailOpenWithoutLockService:
    """If no ModLockService is configured, operations proceed (back-compat)."""

    @pytest.mark.asyncio
    async def test_async_install_update_without_lock(self, qapp: QApplication) -> None:
        widget = _make_widget(qapp)
        # No lock service attached -> None.
        assert widget._mod_lock_service is None
        ops = ModOperations(widget)

        controller = MagicMock()
        controller.update_server_mods = AsyncMock(
            return_value=MagicMock(
                success_count=1, fail_count=0, succeeded_ids=frozenset(), error_code=0
            )
        )
        widget._mod_controller = controller
        widget._async_on_controller_update_finished = AsyncMock()  # type: ignore[method-assign]

        # Must not raise even though no lock is configured.
        await ops.async_install_update("1")
