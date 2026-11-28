"""Unit tests for CleanupFetchState async fetch chain."""

from __future__ import annotations

from concurrent.futures import Future
from typing import Any, cast
from unittest.mock import MagicMock, patch

import pytest

from core.types.required_mods_report import RequiredModsReport
from gui.main.main_window_operations.cleanup_fetch_state import CleanupFetchState


def _done_future(result: Any = None) -> Future[Any]:
    """Return an already-resolved Future."""
    fut: Future[Any] = Future()
    fut.set_result(result)
    return fut


def _failed_future(exc: BaseException) -> Future[Any]:
    """Return an already-failed Future."""
    fut: Future[Any] = Future()
    fut.set_exception(exc)
    return fut


def _cancelled_future() -> Future[Any]:
    """Return a cancelled Future."""
    fut: Future[Any] = Future()
    fut.cancel()
    return fut


@pytest.fixture
def state(qapp: Any) -> CleanupFetchState:
    """Create a CleanupFetchState with mocked collaborators."""
    handler = MagicMock()
    handler._steam_integration_service = None
    return CleanupFetchState(
        handler=handler,
        parent=MagicMock(),
        retry_count=0,
        facade=MagicMock(),
        metadata_provider=MagicMock(),
        dialog=MagicMock(),
        async_runtime=MagicMock(),
    )


def _patch_submit(state: CleanupFetchState, **kwargs: Any) -> Any:
    """Patch the injected runtime's ``submit_coroutine``."""
    return patch.object(cast(Any, state._async_runtime), "submit_coroutine", **kwargs)


@pytest.mark.qt_test
class TestStartFetch:
    """start_fetch submission and error paths."""

    def test_start_fetch_success_chains(self, state: CleanupFetchState) -> None:
        installed_fut: Future[Any] = Future()
        report_fut: Future[Any] = Future()
        details_fut: Future[Any] = Future()
        futures = iter([installed_fut, report_fut, details_fut])

        with _patch_submit(state, side_effect=lambda coro: next(futures)):
            state.start_fetch()
            installed_fut.set_result({"1", "2"})
            report_fut.set_result(RequiredModsReport(mod_ids={"1"}, total_servers=1))
            details_fut.set_result({"2": {"title": "Mod 2"}})

        cast(Any, state._handler)._finalize_cleanup_fetch.assert_called_once()
        args = cast(Any, state._handler)._finalize_cleanup_fetch.call_args.args
        assert args[1] == {"1", "2"}
        assert args[3] == {"2": {"title": "Mod 2"}}

    def test_start_fetch_runtime_error_fails(self, state: CleanupFetchState) -> None:
        with _patch_submit(state, side_effect=RuntimeError("no runtime")):
            state.start_fetch()

        cast(Any, state._handler)._fail_cleanup_fetch.assert_called_once()
        assert "AsyncRuntime not available" in (
            cast(Any, state._handler)._fail_cleanup_fetch.call_args.args[1]
        )


@pytest.mark.qt_test
class TestSteamCheck:
    """_start_steam_check and _on_steam_state_done branches."""

    def test_no_steam_service_skips(self, state: CleanupFetchState) -> None:
        cast(Any, state._handler)._steam_integration_service = None
        with _patch_submit(state) as submit:
            state._start_steam_check()
        submit.assert_not_called()

    def test_steam_check_submit_error(self, state: CleanupFetchState) -> None:
        cast(Any, state._handler)._steam_integration_service = MagicMock()
        with _patch_submit(state, side_effect=RuntimeError("down")):
            state._start_steam_check()  # must not raise

    def test_steam_check_success_registers_callback(
        self, state: CleanupFetchState
    ) -> None:
        cast(Any, state._handler)._steam_integration_service = MagicMock()
        fut: Future[Any] = Future()
        with _patch_submit(state, return_value=fut) as submit:
            state._start_steam_check()
            submit.assert_called_once()
            fut.set_result(True)
        assert state._steam_running is True

    def test_steam_state_done_records_running(self, state: CleanupFetchState) -> None:
        state._on_steam_state_done(_done_future(True))
        assert state._steam_running is True

    def test_steam_state_done_records_not_running(
        self, state: CleanupFetchState
    ) -> None:
        state._on_steam_state_done(_done_future(False))
        assert state._steam_running is False

    def test_steam_state_done_cancelled_future(self, state: CleanupFetchState) -> None:
        state._on_steam_state_done(_cancelled_future())
        assert state._steam_running is False

    def test_steam_state_done_exception_future(self, state: CleanupFetchState) -> None:
        state._on_steam_state_done(_failed_future(RuntimeError("x")))
        assert state._steam_running is False

    def test_steam_state_done_result_raises(self, state: CleanupFetchState) -> None:
        fut: Future[Any] = Future()
        fut.set_result(None)

        class ExplodingFuture:
            def cancelled(self) -> bool:
                return False

            def exception(self) -> None:
                return None

            def result(self) -> Any:
                raise ValueError("bad")

        state._on_steam_state_done(ExplodingFuture())  # type: ignore[arg-type]
        assert state._steam_running is False

    def test_steam_state_done_when_cancelled(self, state: CleanupFetchState) -> None:
        state.cancel()
        state._on_steam_state_done(_done_future(True))
        assert state._steam_running is False


@pytest.mark.qt_test
class TestInstalledDone:
    """_on_installed_done branches."""

    def test_cancelled_state_returns(self, state: CleanupFetchState) -> None:
        state.cancel()
        state._on_installed_done(_done_future({"1"}))
        cast(Any, state._handler)._fail_cleanup_fetch.assert_not_called()

    def test_cancelled_future_fails(self, state: CleanupFetchState) -> None:
        state._on_installed_done(_cancelled_future())
        cast(Any, state._handler)._fail_cleanup_fetch.assert_called_once_with(
            state, "Mod scan cancelled"
        )

    def test_exception_future_fails(self, state: CleanupFetchState) -> None:
        state._on_installed_done(_failed_future(RuntimeError("scan broke")))
        cast(Any, state._handler)._fail_cleanup_fetch.assert_called_once_with(
            state, "scan broke"
        )

    def test_result_raises_fails(self, state: CleanupFetchState) -> None:
        class ExplodingFuture:
            def cancelled(self) -> bool:
                return False

            def exception(self) -> None:
                return None

            def result(self) -> Any:
                raise OSError("io")

        state._on_installed_done(ExplodingFuture())  # type: ignore[arg-type]
        cast(Any, state._handler)._fail_cleanup_fetch.assert_called_once_with(
            state, "io"
        )

    def test_success_submits_report(self, state: CleanupFetchState) -> None:
        report_fut: Future[Any] = Future()
        with _patch_submit(state, return_value=report_fut) as submit:
            state._on_installed_done(_done_future({"1", "2"}))
            submit.assert_called_once()
            report_fut.set_result(RequiredModsReport(mod_ids={"1"}, total_servers=1))
        # Report done -> fetch_details -> unused {"2"} -> details future needed.

    def test_report_submit_runtime_error(self, state: CleanupFetchState) -> None:
        with _patch_submit(state, side_effect=RuntimeError("no runtime")):
            state._on_installed_done(_done_future({"1"}))
        cast(Any, state._handler)._fail_cleanup_fetch.assert_called_once()
        assert "AsyncRuntime not available" in (
            cast(Any, state._handler)._fail_cleanup_fetch.call_args.args[1]
        )


@pytest.mark.qt_test
class TestReportDone:
    """_on_report_done branches."""

    def test_cancelled_state_returns(self, state: CleanupFetchState) -> None:
        state.cancel()
        state._on_report_done(_done_future(RequiredModsReport()), {"1"})
        cast(Any, state._handler)._fail_cleanup_fetch.assert_not_called()

    def test_cancelled_future_fails(self, state: CleanupFetchState) -> None:
        state._on_report_done(_cancelled_future(), {"1"})
        cast(Any, state._handler)._fail_cleanup_fetch.assert_called_once_with(
            state, "Mod scan cancelled"
        )

    def test_exception_future_fails(self, state: CleanupFetchState) -> None:
        state._on_report_done(_failed_future(KeyError("k")), {"1"})
        cast(Any, state._handler)._fail_cleanup_fetch.assert_called_once_with(
            state, "'k'"
        )

    def test_result_raises_fails(self, state: CleanupFetchState) -> None:
        class ExplodingFuture:
            def cancelled(self) -> bool:
                return False

            def exception(self) -> None:
                return None

            def result(self) -> Any:
                raise TypeError("t")

        state._on_report_done(ExplodingFuture(), {"1"})  # type: ignore[arg-type]
        cast(Any, state._handler)._fail_cleanup_fetch.assert_called_once_with(
            state, "t"
        )

    def test_success_calls_fetch_details(self, state: CleanupFetchState) -> None:
        report = RequiredModsReport(mod_ids={"1"}, total_servers=1)
        state._metadata_provider = None
        with patch.object(state, "_fetch_details") as fetch:
            state._on_report_done(_done_future(report), {"1", "2"})
        fetch.assert_called_once_with({"1", "2"}, report)


@pytest.mark.qt_test
class TestFetchDetails:
    """_fetch_details branches."""

    def test_cancelled_state_returns(self, state: CleanupFetchState) -> None:
        state.cancel()
        state._fetch_details({"1"}, RequiredModsReport())

    def test_report_without_mod_ids_fails(self, state: CleanupFetchState) -> None:
        state._fetch_details({"1"}, object())
        cast(Any, state._handler)._fail_cleanup_fetch.assert_called_once()

    def test_no_unused_emits_ready_empty_details(
        self, state: CleanupFetchState
    ) -> None:
        report = RequiredModsReport(mod_ids={"1", "2"}, total_servers=1)
        with patch.object(state, "_emit_ready") as emit:
            state._fetch_details({"1", "2"}, report)
        emit.assert_called_once_with({"1", "2"}, report, {})

    def test_no_metadata_provider_emits_ready(self, state: CleanupFetchState) -> None:
        state._metadata_provider = None
        report = RequiredModsReport(mod_ids={"1"}, total_servers=1)
        with patch.object(state, "_emit_ready") as emit:
            state._fetch_details({"1", "2"}, report)
        emit.assert_called_once_with({"1", "2"}, report, {})

    def test_details_submit_runtime_error(self, state: CleanupFetchState) -> None:
        report = RequiredModsReport(mod_ids={"1"}, total_servers=1)
        with _patch_submit(state, side_effect=RuntimeError("no runtime")):
            state._fetch_details({"1", "2"}, report)
        cast(Any, state._handler)._fail_cleanup_fetch.assert_called_once()


@pytest.mark.qt_test
class TestDetailsDone:
    """_on_details_done branches."""

    def _report(self) -> RequiredModsReport:
        return RequiredModsReport(mod_ids={"1"}, total_servers=1)

    def test_cancelled_state_returns(self, state: CleanupFetchState) -> None:
        state.cancel()
        state._on_details_done(_done_future({}), {"1", "2"}, self._report())

    def test_cancelled_future_fails(self, state: CleanupFetchState) -> None:
        state._on_details_done(_cancelled_future(), {"1"}, self._report())
        cast(Any, state._handler)._fail_cleanup_fetch.assert_called_once_with(
            state, "Mod scan cancelled"
        )

    def test_exception_future_fails(self, state: CleanupFetchState) -> None:
        state._on_details_done(_failed_future(ValueError("v")), {"1"}, self._report())
        cast(Any, state._handler)._fail_cleanup_fetch.assert_called_once_with(
            state, "v"
        )

    def test_result_raises_fails(self, state: CleanupFetchState) -> None:
        class ExplodingFuture:
            def cancelled(self) -> bool:
                return False

            def exception(self) -> None:
                return None

            def result(self) -> Any:
                raise KeyError("k")

        state._on_details_done(
            ExplodingFuture(), {"1"}, self._report()  # type: ignore[arg-type]
        )
        cast(Any, state._handler)._fail_cleanup_fetch.assert_called_once()

    def test_non_dict_details_becomes_empty(self, state: CleanupFetchState) -> None:
        with patch.object(state, "_emit_ready") as emit:
            state._on_details_done(
                _done_future(["not", "a", "dict"]), {"1", "2"}, self._report()
            )
        emit.assert_called_once_with({"1", "2"}, self._report(), {})

    def test_success_emits_ready(self, state: CleanupFetchState) -> None:
        details = {"2": {"title": "Mod 2"}}
        with patch.object(state, "_emit_ready") as emit:
            state._on_details_done(_done_future(details), {"1", "2"}, self._report())
        emit.assert_called_once_with({"1", "2"}, self._report(), details)


@pytest.mark.qt_test
class TestEmitAndSlots:
    """_emit_ready payload + _on_fetch_ready/_on_fetch_failed slots."""

    def test_emit_ready_payload(self, state: CleanupFetchState) -> None:
        report = RequiredModsReport(mod_ids={"1"}, total_servers=1)
        received: list[dict[str, Any]] = []
        state.signals.fetch_ready.connect(received.append)
        state._steam_running = True
        state._emit_ready({"1"}, report, {"d": 1})
        assert received[0]["steam_running"] is True
        assert received[0]["installed"] == {"1"}

    def test_on_fetch_ready_cancelled(self, state: CleanupFetchState) -> None:
        state.cancel()
        state._on_fetch_ready({"installed": {"1"}, "report": object()})
        cast(Any, state._handler)._finalize_cleanup_fetch.assert_not_called()

    def test_on_fetch_ready_invalid_report(self, state: CleanupFetchState) -> None:
        state._on_fetch_ready({"installed": {"1"}, "report": None})
        cast(Any, state._handler)._fail_cleanup_fetch.assert_called_once_with(
            state, "Invalid fetch result"
        )

    def test_on_fetch_ready_invalid_installed(self, state: CleanupFetchState) -> None:
        state._on_fetch_ready(
            {"installed": "not-a-set", "report": RequiredModsReport()}
        )
        cast(Any, state._handler)._fail_cleanup_fetch.assert_called_once_with(
            state, "Invalid fetch result"
        )

    def test_on_fetch_ready_non_dict_details(self, state: CleanupFetchState) -> None:
        report = RequiredModsReport(mod_ids={"1"}, total_servers=1)
        state._on_fetch_ready(
            {"installed": {"1"}, "report": report, "details": "bad", "steam_running": 1}
        )
        cast(Any, state._handler)._finalize_cleanup_fetch.assert_called_once_with(
            state, {"1"}, report, {}, True
        )

    def test_on_fetch_ready_valid(self, state: CleanupFetchState) -> None:
        report = RequiredModsReport(mod_ids={"1"}, total_servers=1)
        details: dict[str, Any] = {"2": {}}
        state._on_fetch_ready(
            {
                "installed": {"1", "2"},
                "report": report,
                "details": details,
                "steam_running": False,
            }
        )
        cast(Any, state._handler)._finalize_cleanup_fetch.assert_called_once_with(
            state, {"1", "2"}, report, details, False
        )

    def test_on_fetch_failed_cancelled(self, state: CleanupFetchState) -> None:
        state.cancel()
        state._on_fetch_failed("err")
        cast(Any, state._handler)._fail_cleanup_fetch.assert_not_called()

    def test_on_fetch_failed_calls_handler(self, state: CleanupFetchState) -> None:
        state._on_fetch_failed("boom")
        cast(Any, state._handler)._fail_cleanup_fetch.assert_called_once_with(
            state, "boom"
        )

    def test_fail_emits_signal(self, state: CleanupFetchState) -> None:
        received: list[str] = []
        state.signals.fetch_failed.connect(received.append)
        state._fail("oops")
        assert received == ["oops"]
