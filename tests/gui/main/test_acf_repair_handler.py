"""Tests for the automatic ACF repair handler and state machine."""

from typing import Any
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from PyQt6.QtWidgets import QMessageBox

from core.types.required_mods_report import RequiredModsReport
from gui.main.main_window_operations.acf_repair_handler import AcfRepairHandler
from gui.main.main_window_operations.acf_repair_state import (
    AcfRepairState,
    _ExecuteResult,
    _PrepareResult,
)


def _make_handler(
    installed: set[str],
    report: RequiredModsReport,
    *,
    steam_running: bool | None = None,
    dayz_running: bool = False,
) -> AcfRepairHandler:
    acf_manager = MagicMock()
    acf_manager.get_installed_mod_ids = MagicMock(return_value=set(installed))
    acf_manager.get_mods_on_disk = MagicMock(return_value=set())
    acf_manager.steam_integration.get_steam_library_paths = AsyncMock(return_value=[])
    logic = MagicMock()
    logic.get_required_mods_report = AsyncMock(return_value=report)
    steam = None
    if steam_running is not None:
        steam = MagicMock()
        steam.is_steam_running = AsyncMock(return_value=steam_running)
    launcher = MagicMock()
    launcher.is_dayz_running = MagicMock(return_value=dayz_running)
    lock = MagicMock()
    lock.is_operation_in_progress = MagicMock(return_value=False)
    return AcfRepairHandler(
        mod_lock_service=lock,
        append_log=MagicMock(),
        gui_bridge_service=MagicMock(),
        async_runtime=MagicMock(),
        acf_manager=acf_manager,
        steam_integration_service=steam,
        mod_business_logic_service=logic,
        launcher_controller=launcher,
    )


def _make_state(handler: AcfRepairHandler, parent: Any = None) -> AcfRepairState:
    """Build an ``AcfRepairState`` from a handler's injected dependencies."""
    return AcfRepairState(
        parent=parent,
        acf_manager=handler._acf_manager,
        mod_business_logic_service=handler._mod_business_logic_service,
        steam_integration_service=handler._steam_integration_service,
        launcher_controller=handler._launcher_controller,
        async_runtime=handler._async_runtime,
        mod_lock_service=handler._mod_lock_service,
        append_log=handler._append_log,
        theme_manager=handler._theme_manager,
        preferences_controller=handler._preferences_controller,
    )


@pytest.mark.asyncio
async def test_prepare_excludes_required_dependencies() -> None:
    """A required dependency (222) must never be reported as a ghost."""
    handler = _make_handler(
        {"111", "222", "333"},
        RequiredModsReport(mod_ids={"111", "222"}, total_servers=1),
    )
    state = _make_state(handler)

    result = await state._prepare_factory()()

    assert result.to_remove == ["333"]
    assert result.no_favorites is False
    assert result.incomplete is False
    assert result.error is None


@pytest.mark.asyncio
async def test_prepare_without_favorites_aborts() -> None:
    handler = _make_handler({"111"}, RequiredModsReport(mod_ids=set(), total_servers=0))
    state = _make_state(handler)

    result = await state._prepare_factory()()

    assert result.no_favorites is True


@pytest.mark.asyncio
async def test_prepare_incomplete_aborts() -> None:
    handler = _make_handler(
        {"111"},
        RequiredModsReport(
            mod_ids={"111"}, unresolved_servers=["srv"], total_servers=1
        ),
    )
    state = _make_state(handler)

    result = await state._prepare_factory()()

    assert result.incomplete is True


def test_on_repair_acf_clicked_starts_state() -> None:
    handler = _make_handler(set(), RequiredModsReport(total_servers=1))
    with patch(
        "gui.main.main_window_operations.acf_repair_handler.AcfRepairState"
    ) as state_cls:
        handler.on_repair_acf_clicked(None)

    handler._mod_lock_service.acquire_operation_lock.assert_called_once_with(
        "repair_acf"
    )
    state_cls.assert_called_once()
    kwargs = state_cls.call_args.kwargs
    assert kwargs["parent"] is None
    assert kwargs["acf_manager"] is handler._acf_manager
    assert kwargs["on_finished"] is not None
    state_cls.return_value.start.assert_called_once()


def test_on_repair_acf_clicked_busy_does_not_start() -> None:
    handler = _make_handler(set(), RequiredModsReport(total_servers=1))
    handler._mod_lock_service.is_operation_in_progress = MagicMock(return_value=True)

    with patch(
        "gui.main.main_window_operations.acf_repair_handler.AcfRepairState"
    ) as state_cls:
        handler.on_repair_acf_clicked(None)

    state_cls.assert_not_called()


def _make_prepared_result(**kwargs: Any) -> _PrepareResult:
    defaults: dict[str, Any] = {
        "to_remove": ["111"],
        "installed_count": 3,
        "required_count": 2,
        "steam_running": False,
        "dayz_running": False,
        "no_favorites": False,
        "incomplete": False,
        "error": None,
    }
    defaults.update(kwargs)
    return _PrepareResult(**defaults)


@pytest.mark.asyncio
async def test_prepare_excludes_mods_present_on_disk() -> None:
    """A non-required mod whose folder exists must keep its ACF entry."""
    handler = _make_handler(
        {"111", "222", "333"},
        RequiredModsReport(mod_ids={"222"}, total_servers=1),
    )
    acf_manager = handler._acf_manager
    assert acf_manager is not None
    acf_manager.get_mods_on_disk = MagicMock(return_value={"333"})
    state = _make_state(handler)

    result = await state._prepare_factory()()

    assert result.to_remove == ["111"]


def test_on_prepared_confirms_and_begins_execute() -> None:
    """User clicks Yes: execution begins with the ghost mod list."""
    handler = _make_handler(
        {"111", "222", "333"},
        RequiredModsReport(mod_ids={"222", "333"}, total_servers=1),
    )
    state = _make_state(handler)
    state._begin_execute = MagicMock()  # type: ignore[method-assign]

    yes = int(QMessageBox.StandardButton.Yes)
    with (
        patch(
            "gui.main.main_window_operations.acf_repair_state.DialogFactory.question",
            return_value=yes,
        ),
        patch("gui.main.main_window_operations.acf_repair_state.DialogFactory.warning"),
    ):
        state._on_prepared(_make_prepared_result(to_remove=["111"]))

    state._begin_execute.assert_called_once_with(["111"])


def test_on_prepared_declines_and_aborts() -> None:
    """User clicks No: lock is released and no execution starts."""
    handler = _make_handler(
        {"111", "222", "333"},
        RequiredModsReport(mod_ids={"222", "333"}, total_servers=1),
    )
    state = _make_state(handler)
    state._release_lock = MagicMock()  # type: ignore[method-assign]

    no = int(QMessageBox.StandardButton.No)
    with (
        patch(
            "gui.main.main_window_operations.acf_repair_state.DialogFactory.question",
            return_value=no,
        ),
        patch("gui.main.main_window_operations.acf_repair_state.DialogFactory.warning"),
    ):
        state._on_prepared(_make_prepared_result(to_remove=["111"]))

    state._release_lock.assert_called_once()
    assert state._finished is True


def test_on_prepared_dayz_running_aborts() -> None:
    """DayZ is running: warning shown, lock released, no execution."""
    handler = _make_handler(
        {"111", "222", "333"},
        RequiredModsReport(mod_ids={"222", "333"}, total_servers=1),
    )
    state = _make_state(handler)
    state._release_lock = MagicMock()  # type: ignore[method-assign]

    with (
        patch(
            "gui.main.main_window_operations.acf_repair_state.DialogFactory.question",
        ) as question_mock,
        patch(
            "gui.main.main_window_operations.acf_repair_state.DialogFactory.warning"
        ) as warning_mock,
    ):
        state._on_prepared(_make_prepared_result(to_remove=["111"], dayz_running=True))

    question_mock.assert_not_called()
    warning_mock.assert_called_once()
    assert state._finished is True


def test_on_prepared_steam_running_shutdown_yes() -> None:
    """Steam is running, user accepts shutdown: shutdown step submitted."""
    handler = _make_handler(
        {"111", "222", "333"},
        RequiredModsReport(mod_ids={"222", "333"}, total_servers=1),
        steam_running=True,
    )
    state = _make_state(handler)
    state._submit = MagicMock()  # type: ignore[method-assign]

    yes = int(QMessageBox.StandardButton.Yes)
    with (
        patch(
            "gui.main.main_window_operations.acf_repair_state.DialogFactory.question",
            side_effect=[yes, yes],
        ),
        patch("gui.main.main_window_operations.acf_repair_state.DialogFactory.warning"),
    ):
        state._on_prepared(_make_prepared_result(to_remove=["111"], steam_running=True))

    state._submit.assert_called_once()
    args, _ = state._submit.call_args
    assert args[1] == state._on_shutdown_done
    assert state._to_remove == ["111"]


def test_on_steam_shutdown_uses_prepared_remove_list() -> None:
    """After a Steam shutdown, execution uses the ghost list from prepare."""
    handler = _make_handler(
        {"111", "222", "333"},
        RequiredModsReport(mod_ids={"222", "333"}, total_servers=1),
        steam_running=True,
    )
    state = _make_state(handler)
    state._begin_execute = MagicMock()  # type: ignore[method-assign]
    state._to_remove = []

    yes = int(QMessageBox.StandardButton.Yes)
    with (
        patch(
            "gui.main.main_window_operations.acf_repair_state.DialogFactory.question",
            side_effect=[yes, yes],
        ),
        patch("gui.main.main_window_operations.acf_repair_state.DialogFactory.warning"),
    ):
        state._on_prepared(_make_prepared_result(to_remove=["111"], steam_running=True))
        state._on_steam_shutdown(True)

    state._begin_execute.assert_called_once_with(["111"])


def test_on_prepared_steam_running_shutdown_no() -> None:
    """Steam is running, user declines shutdown: lock released, no execution."""
    handler = _make_handler(
        {"111", "222", "333"},
        RequiredModsReport(mod_ids={"222", "333"}, total_servers=1),
        steam_running=True,
    )
    state = _make_state(handler)
    state._release_lock = MagicMock()  # type: ignore[method-assign]

    yes = int(QMessageBox.StandardButton.Yes)
    no = int(QMessageBox.StandardButton.No)
    with (
        patch(
            "gui.main.main_window_operations.acf_repair_state.DialogFactory.question",
            side_effect=[yes, no],
        ),
        patch("gui.main.main_window_operations.acf_repair_state.DialogFactory.warning"),
    ):
        state._on_prepared(_make_prepared_result(to_remove=["111"], steam_running=True))

    state._release_lock.assert_called_once()
    assert state._finished is True


def test_on_steam_shutdown_stopped_begins_execute() -> None:
    """Steam closed successfully: execution begins with stored ghost list."""
    handler = _make_handler(
        {"111", "222", "333"},
        RequiredModsReport(mod_ids={"222", "333"}, total_servers=1),
    )
    state = _make_state(handler)
    state._begin_execute = MagicMock()  # type: ignore[method-assign]
    state._to_remove = ["111"]

    state._on_steam_shutdown(True)

    state._begin_execute.assert_called_once_with(["111"])


@pytest.mark.asyncio
async def test_execute_factory_counts_unsubscribe_outcomes() -> None:
    """The execute step reports unsubscribed/failed/skipped counts."""
    handler = _make_handler(
        {"111", "222", "333"},
        RequiredModsReport(mod_ids=set(), total_servers=1),
    )
    client = MagicMock()
    client.unsubscribe_mods = AsyncMock(
        return_value={
            "unsubscribed": ["111"],
            "failed": {"222": "HTTP 500"},
            "skipped": ["333"],
        }
    )
    state = AcfRepairState(
        parent=None,
        acf_manager=handler._acf_manager,
        mod_business_logic_service=handler._mod_business_logic_service,
        steam_integration_service=None,
        launcher_controller=None,
        async_runtime=handler._async_runtime,
        mod_lock_service=handler._mod_lock_service,
        append_log=handler._append_log,
        theme_manager=None,
        preferences_controller=None,
        get_workshop_client=lambda: client,
    )

    result = await state._execute_factory(["111", "222", "333"])()

    assert isinstance(result, _ExecuteResult)
    assert result.unsubscribed == 1
    assert result.unsubscribe_failed == 1
    assert result.unsubscribe_skipped == 1
    acf_manager = handler._acf_manager
    assert acf_manager is not None
    acf_manager.repair_acf_file.assert_called_once_with(["111", "222", "333"])


def test_finish_warns_when_unsubscribe_incomplete() -> None:
    """A partial Steam unsubscribe triggers a warning after success."""
    handler = _make_handler({"111"}, RequiredModsReport(mod_ids=set(), total_servers=1))
    state = _make_state(handler)
    report = MagicMock(ok=True, removed_mod_ids=["111"], error=None)

    with (
        patch(
            "gui.main.main_window_operations.acf_repair_state.DialogFactory.information"
        ),
        patch(
            "gui.main.main_window_operations.acf_repair_state.DialogFactory.warning"
        ) as warning_mock,
    ):
        state._finish(
            _ExecuteResult(report=report, unsubscribe_failed=1, unsubscribe_skipped=1)
        )

    warning_mock.assert_called_once()
    assert state._finished is True


def test_finish_no_warning_when_unsubscribe_complete() -> None:
    """A fully unsubscribed repair shows no extra warning."""
    handler = _make_handler({"111"}, RequiredModsReport(mod_ids=set(), total_servers=1))
    state = _make_state(handler)
    report = MagicMock(ok=True, removed_mod_ids=["111"], error=None)

    with (
        patch(
            "gui.main.main_window_operations.acf_repair_state.DialogFactory.information"
        ),
        patch(
            "gui.main.main_window_operations.acf_repair_state.DialogFactory.warning"
        ) as warning_mock,
    ):
        state._finish(_ExecuteResult(report=report, unsubscribed=1))

    warning_mock.assert_not_called()


def test_finish_invalidates_installed_mods_cache() -> None:
    """A successful repair busts the installed-mods caches."""
    handler = _make_handler({"111"}, RequiredModsReport(mod_ids=set(), total_servers=1))
    state = _make_state(handler)
    logic = handler._mod_business_logic_service
    assert logic is not None
    report = MagicMock(ok=True, removed_mod_ids=["111"], error=None)

    with (
        patch(
            "gui.main.main_window_operations.acf_repair_state.DialogFactory.information"
        ),
        patch("gui.main.main_window_operations.acf_repair_state.DialogFactory.warning"),
    ):
        state._finish(_ExecuteResult(report=report))

    logic.invalidate_required_mods_cache.assert_called_once()


def test_finish_skips_invalidation_when_nothing_removed() -> None:
    """A repair that removed nothing leaves caches untouched."""
    handler = _make_handler({"111"}, RequiredModsReport(mod_ids=set(), total_servers=1))
    state = _make_state(handler)
    logic = handler._mod_business_logic_service
    assert logic is not None
    report = MagicMock(ok=True, removed_mod_ids=[], error=None)

    with (
        patch(
            "gui.main.main_window_operations.acf_repair_state.DialogFactory.information"
        ),
        patch("gui.main.main_window_operations.acf_repair_state.DialogFactory.warning"),
    ):
        state._finish(_ExecuteResult(report=report))

    logic.invalidate_required_mods_cache.assert_not_called()
