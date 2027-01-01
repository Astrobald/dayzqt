"""Tests for gui.main.main_window_operations.connectivity_handler."""

import asyncio
import inspect
import logging
from collections.abc import Coroutine
from typing import Any
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from core.services.infra.connectivity_diagnostics import (
    ConnectivityDiagnosis,
    ConnectivityIssueType,
    ConnectivityOrigin,
)
from gui.common.background_tasks import schedule_and_track as real_schedule
from gui.common.toast_notification import ToastLevel
from gui.main.main_window_operations import connectivity_handler as module
from gui.main.main_window_operations.connectivity_handler import ConnectivityHandler


def _make_handler() -> tuple[ConnectivityHandler, MagicMock]:
    diagnostics = MagicMock()
    diagnostics.check_steam_connectivity = AsyncMock()
    diagnostics.check_workshop_connectivity = AsyncMock()
    handler = ConnectivityHandler(diagnostics, parent=object())
    return handler, diagnostics


def _diagnosis(
    issue: ConnectivityIssueType,
    *,
    message: str = "diagnosis message",
    origin: ConnectivityOrigin = ConnectivityOrigin.STEAM,
    retry_action: str | None = "Retry",
    host: str | None = None,
    port: int | None = None,
) -> ConnectivityDiagnosis:
    return ConnectivityDiagnosis(
        issue_type=issue,
        message=message,
        technical_details="details",
        origin=origin,
        retry_action=retry_action,
        host=host,
        port=port,
    )


class TestShowDiagnosticToast:
    """Toast rendering, message pass-through and retry wiring."""

    def test_message_is_not_retranslated(self) -> None:
        handler, _ = _make_handler()
        diagnosis = _diagnosis(
            ConnectivityIssueType.STEAM_OFFLINE,
            message="Steam services unreachable — timeout",
        )
        with patch.object(module, "show_toast") as mock_toast:
            handler.show_diagnostic_toast(diagnosis)
        mock_toast.assert_called_once()
        assert mock_toast.call_args.args[0] == diagnosis.message

    def test_level_mapping_and_action(self) -> None:
        handler, _ = _make_handler()
        diagnosis = _diagnosis(
            ConnectivityIssueType.WORKSHOP_RATE_LIMIT,
            origin=ConnectivityOrigin.WORKSHOP,
            retry_action="Wait and retry",
        )
        with patch.object(module, "show_toast") as mock_toast:
            handler.show_diagnostic_toast(diagnosis)
        kwargs = mock_toast.call_args.kwargs
        assert mock_toast.call_args.args[1] is ToastLevel.ERROR
        assert kwargs["action_text"] == "Wait and retry"
        assert callable(kwargs["action_callback"])
        assert kwargs["parent"] is handler._parent

    def test_no_retry_action_leaves_button_absent(self) -> None:
        handler, _ = _make_handler()
        diagnosis = _diagnosis(ConnectivityIssueType.DNS_FAILURE, retry_action=None)
        with patch.object(module, "show_toast") as mock_toast:
            handler.show_diagnostic_toast(diagnosis)
        kwargs = mock_toast.call_args.kwargs
        assert kwargs["action_text"] is None
        assert kwargs["action_callback"] is None

    @pytest.mark.asyncio
    async def test_retry_shows_success_when_connection_restored(self) -> None:
        handler, diagnostics = _make_handler()
        diagnostics.check_workshop_connectivity.return_value = _diagnosis(
            ConnectivityIssueType.OK,
            message="Workshop accessible",
            origin=ConnectivityOrigin.WORKSHOP,
        )
        diagnosis = _diagnosis(
            ConnectivityIssueType.WORKSHOP_UNAVAILABLE,
            origin=ConnectivityOrigin.WORKSHOP,
        )
        with patch.object(module, "show_toast") as mock_toast:
            handler.show_diagnostic_toast(diagnosis)
            retry = mock_toast.call_args.kwargs["action_callback"]
            retry()
            await asyncio.sleep(0)
            await asyncio.sleep(0)
        assert any(
            call.args and call.args[0] == "Connection restored"
            for call in mock_toast.call_args_list
        )
        diagnostics.check_workshop_connectivity.assert_awaited_once()

    @pytest.mark.asyncio
    async def test_retry_shows_new_diagnosis_on_failure(self) -> None:
        handler, diagnostics = _make_handler()
        still_down = _diagnosis(
            ConnectivityIssueType.WORKSHOP_UNAVAILABLE,
            message="Still down",
            origin=ConnectivityOrigin.WORKSHOP,
        )
        diagnostics.check_workshop_connectivity.return_value = still_down
        diagnosis = _diagnosis(
            ConnectivityIssueType.WORKSHOP_UNAVAILABLE,
            origin=ConnectivityOrigin.WORKSHOP,
        )
        with patch.object(module, "show_toast") as mock_toast:
            handler.show_diagnostic_toast(diagnosis)
            retry = mock_toast.call_args.kwargs["action_callback"]
            retry()
            await asyncio.sleep(0)
            await asyncio.sleep(0)
        assert any(
            call.args and call.args[0] == "Still down"
            for call in mock_toast.call_args_list
        )

    @pytest.mark.asyncio
    async def test_retry_routes_by_origin_not_host(self) -> None:
        """Steam/Workshop DNS diagnoses (host set, port None) route by origin."""
        cases = [
            (
                _diagnosis(
                    ConnectivityIssueType.DNS_FAILURE,
                    origin=ConnectivityOrigin.STEAM,
                    host="store.steampowered.com",
                ),
                "check_steam_connectivity",
            ),
            (
                _diagnosis(
                    ConnectivityIssueType.DNS_FAILURE,
                    origin=ConnectivityOrigin.WORKSHOP,
                    host="api.steampowered.com",
                ),
                "check_workshop_connectivity",
            ),
            (
                _diagnosis(
                    ConnectivityIssueType.FIREWALL_BLOCK,
                    origin=ConnectivityOrigin.STEAM,
                    host="store.steampowered.com",
                ),
                "check_steam_connectivity",
            ),
        ]
        for diagnosis, expected_method in cases:
            handler, diagnostics = _make_handler()
            for method in (
                diagnostics.check_steam_connectivity,
                diagnostics.check_workshop_connectivity,
            ):
                method.return_value = _diagnosis(
                    ConnectivityIssueType.OK, origin=diagnosis.origin
                )
            with patch.object(module, "show_toast") as mock_toast:
                handler.show_diagnostic_toast(diagnosis)
                retry = mock_toast.call_args.kwargs["action_callback"]
                retry()
                await asyncio.sleep(0)
                await asyncio.sleep(0)
            for name in (
                "check_steam_connectivity",
                "check_workshop_connectivity",
            ):
                method = getattr(diagnostics, name)
                if name == expected_method:
                    method.assert_awaited_once()
                else:
                    method.assert_not_awaited()


class TestRunDiagnostics:
    """Scheduling and deduplication of the diagnostic flow."""

    @pytest.mark.asyncio
    async def test_shows_toasts_for_distinct_issues(self) -> None:
        handler, diagnostics = _make_handler()
        diagnostics.check_steam_connectivity.return_value = _diagnosis(
            ConnectivityIssueType.STEAM_OFFLINE
        )
        diagnostics.check_workshop_connectivity.return_value = _diagnosis(
            ConnectivityIssueType.WORKSHOP_RATE_LIMIT
        )
        with patch.object(module, "show_toast") as mock_toast:
            handler.run_diagnostics_and_notify()
            await asyncio.sleep(0.01)
            await asyncio.sleep(0.01)
        assert mock_toast.call_count == 2
        assert handler._diagnostics_running is False

    @pytest.mark.asyncio
    async def test_skips_duplicate_issue_type(self) -> None:
        handler, diagnostics = _make_handler()
        diagnostics.check_steam_connectivity.return_value = _diagnosis(
            ConnectivityIssueType.WORKSHOP_UNAVAILABLE
        )
        diagnostics.check_workshop_connectivity.return_value = _diagnosis(
            ConnectivityIssueType.WORKSHOP_UNAVAILABLE
        )
        with patch.object(module, "show_toast") as mock_toast:
            handler.run_diagnostics_and_notify()
            await asyncio.sleep(0.01)
            await asyncio.sleep(0.01)
        assert mock_toast.call_count == 1

    @pytest.mark.asyncio
    async def test_skips_reachable_services(self) -> None:
        handler, diagnostics = _make_handler()
        diagnostics.check_steam_connectivity.return_value = _diagnosis(
            ConnectivityIssueType.OK
        )
        diagnostics.check_workshop_connectivity.return_value = _diagnosis(
            ConnectivityIssueType.OK
        )
        with patch.object(module, "show_toast") as mock_toast:
            handler.run_diagnostics_and_notify()
            await asyncio.sleep(0.01)
            await asyncio.sleep(0.01)
        mock_toast.assert_not_called()

    @pytest.mark.asyncio
    async def test_in_flight_guard_skips_duplicate_schedule(self) -> None:
        handler, diagnostics = _make_handler()
        diagnostics.check_steam_connectivity.return_value = _diagnosis(
            ConnectivityIssueType.OK
        )
        diagnostics.check_workshop_connectivity.return_value = _diagnosis(
            ConnectivityIssueType.OK
        )
        calls: list[str] = []

        def _spy(coro: Coroutine[Any, Any, Any], *, name: str) -> asyncio.Task[Any]:
            calls.append(name)
            return real_schedule(coro, name=name)

        with patch.object(module, "schedule_and_track", side_effect=_spy):
            handler.run_diagnostics_and_notify()
            handler.run_diagnostics_and_notify()
            await asyncio.sleep(0.01)
            await asyncio.sleep(0.01)
        assert calls == ["connectivity_diagnostics"]
        assert handler._diagnostics_running is False

    @pytest.mark.asyncio
    async def test_unexpected_check_failure_is_logged_and_resets(
        self, caplog: pytest.LogCaptureFixture
    ) -> None:
        handler, diagnostics = _make_handler()
        diagnostics.check_steam_connectivity.side_effect = RuntimeError("boom")
        with (
            caplog.at_level(logging.ERROR),
            patch.object(module, "show_toast") as mock_toast,
        ):
            handler.run_diagnostics_and_notify()
            await asyncio.sleep(0.01)
            await asyncio.sleep(0.01)
        assert handler._diagnostics_running is False
        mock_toast.assert_not_called()
        assert "Connectivity diagnostics failed" in caplog.text

    @pytest.mark.asyncio
    async def test_retry_failure_is_logged_not_raised(
        self, caplog: pytest.LogCaptureFixture
    ) -> None:
        handler, diagnostics = _make_handler()
        diagnostics.check_workshop_connectivity.side_effect = RuntimeError("boom")
        diagnosis = _diagnosis(
            ConnectivityIssueType.WORKSHOP_UNAVAILABLE,
            origin=ConnectivityOrigin.WORKSHOP,
        )
        with (
            caplog.at_level(logging.ERROR),
            patch.object(module, "show_toast") as mock_toast,
        ):
            handler.show_diagnostic_toast(diagnosis)
            retry = mock_toast.call_args.kwargs["action_callback"]
            retry()
            await asyncio.sleep(0.01)
            await asyncio.sleep(0.01)
            await asyncio.sleep(0.01)
        assert "Background connectivity task failed" in caplog.text

    def test_no_running_loop_resets_state(self) -> None:
        handler, _ = _make_handler()
        with patch.object(
            module, "schedule_and_track", side_effect=RuntimeError("no loop")
        ):
            handler.run_diagnostics_and_notify()
        assert handler._diagnostics_running is False

    def test_schedule_closes_coroutine_without_loop(self) -> None:
        handler, _ = _make_handler()

        async def _never_runs() -> None:
            return None

        coro = _never_runs()
        with patch.object(
            module, "schedule_and_track", side_effect=RuntimeError("no loop")
        ):
            handler._schedule(coro, name="test")
        assert inspect.getcoroutinestate(coro) == inspect.CORO_CLOSED
