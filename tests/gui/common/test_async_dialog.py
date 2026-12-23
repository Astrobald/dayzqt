"""Tests for gui.common.async_dialog."""

from __future__ import annotations

import time
from typing import Any
from unittest.mock import MagicMock, patch

from PyQt6.QtWidgets import QApplication, QWidget

from gui.common.async_dialog import AsyncOperationDialog, SteamRunnerDialog
from gui.common.dialog_factory import DialogFactory


class TestAsyncOperationDialogInit:
    """Tests for AsyncOperationDialog.__init__."""

    def test_default_init(self, qapp: QApplication) -> None:
        dialog = AsyncOperationDialog(title="Working", label_text="Processing...")
        assert dialog.windowTitle() == "Working"
        assert dialog.timeout == 30
        assert dialog.check_interval == 500
        assert dialog._result is None
        dialog.deleteLater()

    def test_custom_parameters(self, qapp: QApplication) -> None:
        dialog = AsyncOperationDialog(
            title="Custom",
            label_text="Working...",
            cancel_button_text="Abort",
            timeout=60,
            check_interval=1000,
        )
        assert dialog.timeout == 60
        assert dialog.check_interval == 1000
        dialog.deleteLater()

    def test_timer_connected_to_check_condition(self, qapp: QApplication) -> None:
        dialog = AsyncOperationDialog(title="Test", label_text="Working")
        assert dialog._timer is not None
        dialog.deleteLater()

    def test_window_modality(self, qapp: QApplication) -> None:
        from PyQt6.QtCore import Qt

        dialog = AsyncOperationDialog(title="Test", label_text="Working")
        assert dialog.windowModality() == Qt.WindowModality.WindowModal
        dialog.deleteLater()


class TestCheckSuccessCondition:
    """Tests for check_success_condition."""

    def test_default_returns_false(self, qapp: QApplication) -> None:
        dialog = AsyncOperationDialog(title="Test", label_text="Working")
        assert dialog.check_success_condition() is False
        dialog.deleteLater()


class TestCheckCondition:
    """Tests for _check_condition."""

    def test_checks_timeout(self, qapp: QApplication) -> None:
        dialog = AsyncOperationDialog(title="Test", label_text="Working", timeout=1)
        dialog._start_time = time.time() - 2
        dialog._check_condition()
        assert dialog._result is False
        dialog.deleteLater()

    def test_success_condition_met(self, qapp: QApplication) -> None:
        dialog = AsyncOperationDialog(title="Test", label_text="Working")
        dialog._start_time = time.time()
        with patch.object(dialog, "check_success_condition", return_value=True):
            dialog._check_condition()
        assert dialog._result is True
        dialog.deleteLater()


class TestOnTimeout:
    """Tests for _on_timeout (base implementation is a no-op)."""

    def test_base_on_timeout_noop(self, qapp: QApplication) -> None:
        dialog = AsyncOperationDialog(title="Test", label_text="Working")
        dialog._on_timeout()
        dialog.deleteLater()


class TestSteamRunnerDialog:
    """Tests for SteamRunnerDialog."""

    def test_init_stores_steam_service(self, qapp: QApplication) -> None:
        steam_service = MagicMock()
        dialog = SteamRunnerDialog(steam_service=steam_service)
        assert dialog.steam_service is steam_service
        assert dialog.windowTitle() == "Waiting for Steam"
        dialog.deleteLater()

    def test_check_success_condition_calls_steam_service(
        self, qapp: QApplication
    ) -> None:
        steam_service = MagicMock()
        steam_service.is_steam_running.return_value = True
        dialog = SteamRunnerDialog(steam_service=steam_service)
        assert dialog.check_success_condition() is True
        steam_service.is_steam_running.assert_called_once()
        dialog.deleteLater()

    def test_check_success_condition_false(self, qapp: QApplication) -> None:
        steam_service = MagicMock()
        steam_service.is_steam_running.return_value = False
        dialog = SteamRunnerDialog(steam_service=steam_service)
        assert dialog.check_success_condition() is False
        dialog.deleteLater()

    def test_check_success_condition_casts_to_bool(self, qapp: QApplication) -> None:
        steam_service = MagicMock()
        steam_service.is_steam_running.return_value = "truthy"
        dialog = SteamRunnerDialog(steam_service=steam_service)
        assert dialog.check_success_condition() is True
        dialog.deleteLater()

    def test_on_timeout_shows_warning(self, qapp: QApplication) -> None:
        steam_service = MagicMock()
        parent_widget = QWidget()
        dialog = SteamRunnerDialog(steam_service=steam_service, parent=parent_widget)
        with patch.object(DialogFactory, "warning") as mock_warning:
            dialog._on_timeout()
            mock_warning.assert_called_once()
        parent_widget.deleteLater()
        dialog.deleteLater()

    def test_on_timeout_no_parent_widget(self, qapp: QApplication) -> None:
        steam_service = MagicMock()
        dialog = SteamRunnerDialog(steam_service=steam_service)
        dialog._on_timeout()
        dialog.deleteLater()


class TestRunAndWait:
    """Tests for AsyncOperationDialog.run_and_wait."""

    def test_success_condition_completes(self, qapp: QApplication) -> None:
        dialog = AsyncOperationDialog(
            title="T", label_text="L", timeout=30, check_interval=10
        )
        with patch.object(dialog, "check_success_condition", return_value=True):
            assert dialog.run_and_wait() is True
        dialog.deleteLater()

    def test_timeout_returns_false(self, qapp: QApplication) -> None:
        dialog = AsyncOperationDialog(
            title="T", label_text="L", timeout=0, check_interval=10
        )
        assert dialog.run_and_wait() is False
        dialog.deleteLater()

    def test_canceled_returns_false(self, qapp: QApplication) -> None:
        dialog = AsyncOperationDialog(
            title="T", label_text="L", timeout=30, check_interval=10
        )
        with patch.object(dialog, "wasCanceled", return_value=True):
            assert dialog.run_and_wait() is False
        dialog.deleteLater()

    def test_steam_runner_dialog_run_and_wait(self, qapp: QApplication) -> None:
        steam_service = MagicMock()
        steam_service.is_steam_running.return_value = True
        dialog = SteamRunnerDialog(steam_service=steam_service)
        assert dialog.run_and_wait() is True
        dialog.deleteLater()


class TestSteamRunnerDialogAsyncProbe:
    """The async Steam probe must be non-blocking across timer ticks."""

    def test_async_probe_polls_without_blocking(self, qapp: QApplication) -> None:
        probe_coro = self._make_probe_coro()
        steam_service = MagicMock()
        steam_service.is_steam_running.return_value = probe_coro

        future = MagicMock()
        future.done.side_effect = [False, True]
        future.cancelled.return_value = False
        future.result.return_value = True
        fake_runtime = MagicMock()
        fake_runtime.submit_coroutine.return_value = future

        with patch("gui.common.async_dialog.AsyncRuntime", return_value=fake_runtime):
            dialog = SteamRunnerDialog(steam_service=steam_service)
            # First tick submits the coroutine and returns immediately.
            assert dialog.check_success_condition() is False
            # Second tick sees the pending future, still no blocking wait.
            assert dialog.check_success_condition() is False
            # Third tick collects the completed result.
            assert dialog.check_success_condition() is True
            future.result.assert_called_once_with()
        dialog.deleteLater()
        probe_coro.close()

    @staticmethod
    def _make_probe_coro() -> Any:
        async def _probe() -> bool:
            return True

        return _probe()

    def test_async_probe_timeout_cancels_future(self, qapp: QApplication) -> None:
        probe_coro = self._make_probe_coro()
        steam_service = MagicMock()
        steam_service.is_steam_running.return_value = probe_coro

        pending_future = MagicMock()
        pending_future.done.return_value = False
        fake_runtime = MagicMock()
        fake_runtime.submit_coroutine.return_value = pending_future

        with (
            patch("gui.common.async_dialog.AsyncRuntime", return_value=fake_runtime),
            patch("gui.common.async_dialog.time") as mock_time,
        ):
            mock_time.time.side_effect = [1000.0, 1011.0]
            dialog = SteamRunnerDialog(steam_service=steam_service)
            dialog.check_success_condition()  # submits
            assert dialog.check_success_condition() is False
            pending_future.cancel.assert_called_once_with()
        dialog.deleteLater()
        probe_coro.close()


class TestSteamRunnerDialogProbeCleanup:
    """Regression: a probe coroutine is closed if submission fails."""

    def test_probe_coroutine_closed_when_submit_fails(self, qapp: QApplication) -> None:
        import asyncio

        coros: list[Any] = []

        async def fake_probe() -> bool:
            await asyncio.Event().wait()
            return True

        class BrokenSteamService:
            def is_steam_running(self) -> Any:
                coros.append(fake_probe())
                return coros[-1]

        dialog = SteamRunnerDialog(steam_service=BrokenSteamService())
        with patch(
            "gui.common.async_dialog.AsyncRuntime",
            side_effect=RuntimeError("runtime unavailable"),
        ):
            assert dialog.check_success_condition() is False

        assert len(coros) == 1
        assert coros[0].cr_frame is None
        dialog.deleteLater()
