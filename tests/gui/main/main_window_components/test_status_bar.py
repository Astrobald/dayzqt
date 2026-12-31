"""Tests for StatusBarManager long-operation (busy) indicator,
Steam status indicators, server address, and mod count."""

from __future__ import annotations

import asyncio
from collections.abc import Iterator
from typing import Any, cast
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from PyQt6.QtWidgets import QLabel, QStatusBar, QWidget

from gui.main.main_window_components.status_bar import (
    BUSY_FRAMES,
    StatusBarManager,
)
from gui.theme.colors import current_palette


def _is_shown(label: QWidget) -> bool:
    """Return True iff the label is explicitly shown to its parent."""
    parent = label.parentWidget()
    if parent is None:
        return label.isVisible()
    return label.isVisibleTo(parent)


@pytest.fixture
def steam_service() -> MagicMock:
    service = MagicMock()
    service.is_steam_connected = AsyncMock(return_value=True)
    service.is_steam_running = AsyncMock(return_value=True)
    return service


@pytest.fixture
def status_manager(
    qapp: object, request: pytest.FixtureRequest, steam_service: MagicMock
) -> Iterator[StatusBarManager]:
    """
    Create a StatusBarManager wired to a standalone QStatusBar.

    The status bar is kept alive on ``request.node.status_bar`` so its
    QLabel children are not garbage-collected before the test finishes
    using them. ``cleanup()`` stops the manager's timers at teardown: the
    manager is a parentless QObject, so it would otherwise keep firing
    into labels deleted with the status bar.
    """
    mgr = StatusBarManager(steam_service)
    status_bar = QStatusBar()
    mgr.setup_status_bar(status_bar)
    request.node.status_bar = status_bar
    yield mgr
    mgr.cleanup()


@pytest.mark.qt_test
def test_setup_status_bar_creates_busy_widgets_hidden(
    status_manager: StatusBarManager,
) -> None:
    assert status_manager._busy_label is not None
    assert status_manager._busy_message_label is not None
    assert _is_shown(cast(QWidget, status_manager._busy_label)) is False
    assert _is_shown(cast(QWidget, status_manager._busy_message_label)) is False


@pytest.mark.qt_test
def test_setup_status_bar_disables_size_grip(
    status_manager: StatusBarManager, request: pytest.FixtureRequest
) -> None:
    """setup_status_bar disables the size grip on the given bar."""
    status_bar = cast(QStatusBar, getattr(request.node, "status_bar", None))
    assert status_bar.isSizeGripEnabled() is False


@pytest.mark.qt_test
def test_begin_busy_shows_spinner_and_message(
    status_manager: StatusBarManager,
) -> None:
    status_manager.begin_busy("Updating mods...")
    assert status_manager._busy_label is not None
    assert status_manager._busy_message_label is not None
    # Check *intent* (visibility w.r.t. the status bar) since the main window
    # itself is not shown in this test.
    assert _is_shown(cast(QWidget, status_manager._busy_label)) is True
    assert _is_shown(cast(QWidget, status_manager._busy_message_label)) is True
    assert _label_text(status_manager._busy_message_label) == "Updating mods..."
    assert _label_text(status_manager._busy_label).removeprefix(" | ") in BUSY_FRAMES
    # And the spinner timer is now running.
    assert status_manager._busy_timer is not None
    assert status_manager._busy_timer.isActive() is True


@pytest.mark.qt_test
def test_end_busy_hides_widgets(status_manager: StatusBarManager) -> None:
    status_manager.begin_busy("Working...")
    status_manager.end_busy()
    assert status_manager._busy_label is not None
    assert status_manager._busy_message_label is not None
    assert _is_shown(cast(QWidget, status_manager._busy_label)) is False
    assert _is_shown(cast(QWidget, status_manager._busy_message_label)) is False
    assert _label_text(status_manager._busy_message_label) == ""
    # Timer is stopped
    assert status_manager._busy_timer is not None
    assert status_manager._busy_timer.isActive() is False


@pytest.mark.qt_test
def test_begin_busy_is_reentrant(status_manager: StatusBarManager) -> None:
    status_manager.begin_busy("Step 1")
    status_manager.begin_busy("Step 2")
    assert status_manager._busy_depth == 2
    status_manager.end_busy()
    # Still visible after first end_busy (depth=1)
    assert status_manager._busy_label is not None
    assert _is_shown(cast(QWidget, status_manager._busy_label)) is True
    status_manager.end_busy()
    # Hidden after second end_busy (depth=0)
    assert _is_shown(cast(QWidget, status_manager._busy_label)) is False
    assert status_manager._busy_depth == 0


@pytest.mark.qt_test
def test_end_busy_extra_calls_are_safe(
    status_manager: StatusBarManager,
) -> None:
    # No begin_busy called — end_busy should be a no-op (clamped at 0)
    status_manager.end_busy()
    status_manager.end_busy()
    assert status_manager._busy_depth == 0


@pytest.mark.qt_test
def test_set_busy_message_updates_text(status_manager: StatusBarManager) -> None:
    status_manager.begin_busy("Initial")
    status_manager.set_busy_message("Updated")
    assert status_manager._busy_message_label is not None
    assert _label_text(status_manager._busy_message_label) == "Updated"


@pytest.mark.qt_test
def test_set_busy_message_noop_when_not_busy(
    status_manager: StatusBarManager,
) -> None:
    status_manager.set_busy_message("Ignored")
    assert status_manager._busy_message_label is not None
    assert _label_text(status_manager._busy_message_label) == ""


@pytest.mark.qt_test
def test_advance_busy_frame_rotates_frames(
    status_manager: StatusBarManager,
) -> None:
    status_manager.begin_busy("Rotating")
    first = status_manager._busy_frame_index
    status_manager._advance_busy_frame()
    second = status_manager._busy_frame_index
    assert second == (first + 1) % len(BUSY_FRAMES)


@pytest.mark.qt_test
def test_cleanup_stops_busy_timer(status_manager: StatusBarManager) -> None:
    status_manager.begin_busy("Will be cancelled")
    assert status_manager._busy_timer is not None
    assert status_manager._busy_timer.isActive() is True
    status_manager.cleanup()
    assert status_manager._busy_timer is None


@pytest.mark.qt_test
def test_update_mod_count_positive(status_manager: StatusBarManager) -> None:
    """A positive mod count displays 'Mods: N' with icon."""
    status_manager.update_mod_count(3)
    assert status_manager._mod_count_label is not None
    assert _label_text(status_manager._mod_count_label) == "\U0001f9e9 Mods: 3"


@pytest.mark.qt_test
def test_update_mod_count_zero(status_manager: StatusBarManager) -> None:
    """Zero mods displays 'Mods: 0' (vanilla server)."""
    status_manager.update_mod_count(0)
    assert status_manager._mod_count_label is not None
    assert _label_text(status_manager._mod_count_label) == "\U0001f9e9 Mods: 0"


@pytest.mark.qt_test
def test_update_mod_count_sets_tooltip(status_manager: StatusBarManager) -> None:
    """The mod count label tooltip updates with the count."""
    status_manager.update_mod_count(5)
    assert status_manager._mod_count_label is not None
    tooltip = status_manager._mod_count_label.toolTip()
    assert "5 mod(s)" in tooltip


@pytest.mark.qt_test
def test_clear_mod_count_resets_to_default(status_manager: StatusBarManager) -> None:
    """clear_mod_count resets the label to 'Mods: —' with default tooltip."""
    status_manager.update_mod_count(7)
    status_manager.clear_mod_count()
    assert status_manager._mod_count_label is not None
    assert _label_text(status_manager._mod_count_label) == "\U0001f9e9 Mods: \u2014"
    tooltip = status_manager._mod_count_label.toolTip()
    assert "selected server" in tooltip


@pytest.mark.qt_test
def test_colored_status_formats_html(status_manager: StatusBarManager) -> None:
    """_colored_status produces HTML with prefix unstyled and status colored."""
    result = status_manager._colored_status("Steam: ", "Running", "#22c55e")
    assert result == 'Steam: <span style="color:#22c55e">Running</span>'


@pytest.mark.qt_test
def test_colored_status_different_colors(status_manager: StatusBarManager) -> None:
    """_colored_status works with different prefixes, statuses, and colors."""
    result = status_manager._colored_status("DayZQt: ", "Offline", "#ef4444")
    assert result == 'DayZQt: <span style="color:#ef4444">Offline</span>'


@pytest.mark.qt_test
def test_update_server_address_shows_ip_port(
    status_manager: StatusBarManager,
) -> None:
    """update_server_address shows the IP:port string with icon."""
    status_manager.update_server_address("192.168.1.1", 2302)
    assert status_manager._server_address_label is not None
    assert (
        _label_text(status_manager._server_address_label)
        == "\U0001f310 Address: 192.168.1.1:2302"
    )


@pytest.mark.qt_test
def test_update_server_address_empty_shows_default(
    status_manager: StatusBarManager,
) -> None:
    """update_server_address with empty IP shows default."""
    status_manager.update_server_address("", 0)
    assert status_manager._server_address_label is not None
    assert (
        _label_text(status_manager._server_address_label)
        == "\U0001f310 Address: \u2014"
    )


@pytest.mark.qt_test
def test_clear_server_address_resets_to_default(
    status_manager: StatusBarManager,
) -> None:
    """clear_server_address resets the label to default."""
    status_manager.update_server_address("10.0.0.1", 27015)
    status_manager.clear_server_address()
    assert status_manager._server_address_label is not None
    assert (
        _label_text(status_manager._server_address_label)
        == "\U0001f310 Address: \u2014"
    )


@pytest.mark.qt_test
def test_update_all_status_calls_update_steam_status(
    status_manager: StatusBarManager,
) -> None:
    """update_all_status delegates to update_steam_status."""
    with patch.object(status_manager, "update_steam_status") as mock_update:
        status_manager.update_all_status()
        mock_update.assert_called_once()


@pytest.mark.qt_test
def test_update_steam_status_skips_when_labels_none(
    steam_service: MagicMock,
) -> None:
    """update_steam_status early-returns when status labels are None."""
    mgr = StatusBarManager(steam_service)
    # Labels are None since setup_status_bar was never called
    mgr.update_steam_status()
    # No exception, flag remains False
    assert mgr._update_in_progress_flag.value is False


@pytest.mark.qt_test
def test_update_steam_status_skips_when_guard_already_set(
    status_manager: StatusBarManager,
) -> None:
    """update_steam_status early-returns if another update is in progress."""
    status_manager._update_in_progress_flag.value = True
    with patch("PyQt6.QtCore.QTimer.singleShot") as mock_single_shot:
        status_manager.update_steam_status()
        mock_single_shot.assert_not_called()


@pytest.mark.qt_test
def test_update_steam_status_skips_when_shutting_down(
    status_manager: StatusBarManager,
) -> None:
    """update_steam_status clears the guard and returns when shutting down."""
    status_manager._is_shutting_down = True
    status_manager._update_in_progress_flag.value = False
    with patch("PyQt6.QtCore.QTimer.singleShot") as mock_single_shot:
        status_manager.update_steam_status()
        mock_single_shot.assert_not_called()
    # Guard should be cleared
    assert status_manager._update_in_progress_flag.value is False


@pytest.mark.qt_test
def test_update_steam_status_schedules_async_update(
    status_manager: StatusBarManager,
) -> None:
    """update_steam_status schedules async update via QTimer.singleShot."""
    with patch("PyQt6.QtCore.QTimer.singleShot") as mock_single_shot:
        status_manager.update_steam_status()
        mock_single_shot.assert_called_once()
        delay, callback = mock_single_shot.call_args.args
        assert delay == 0
        # single_shot wraps the callback to skip dead QObject receivers
        assert callback.__wrapped__ == status_manager._async_update_steam_status_safe
    assert status_manager._update_in_progress_flag.value is True


@pytest.mark.qt_test
def test_async_update_steam_status_updates_running_status(
    status_manager: StatusBarManager,
) -> None:
    """_async_update_steam_status shows Running when Steam is running."""
    status_manager.steam_integration_service.is_steam_running = MagicMock(  # type: ignore
        return_value=True
    )

    async def mock_is_running() -> bool:
        status_manager.steam_integration_service.is_steam_running.return_value = True  # type: ignore[attr-defined]
        # We need to await the mock, so make it an async function
        return True

    status_manager.steam_integration_service.is_steam_running = mock_is_running  # type: ignore

    asyncio.run(status_manager._async_update_steam_status())

    assert status_manager.steam_status_text_label is not None
    assert "Running" in status_manager.steam_status_text_label.text()
    assert current_palette().TEXT_COLOR_GREEN in (
        status_manager.steam_status_text_label.text()
    )
    assert status_manager.steam_status_icon_label is not None
    assert status_manager.steam_status_icon_label.text() == (
        f'<span style="color:{current_palette().TEXT_COLOR_GREEN}">' "\u2713</span>"
    )


@pytest.mark.qt_test
def test_async_update_steam_status_updates_not_running_status(
    status_manager: StatusBarManager,
) -> None:
    """_async_update_steam_status shows Not Running when Steam is not running."""

    async def mock_is_running() -> bool:
        return False

    status_manager.steam_integration_service.is_steam_running = mock_is_running  # type: ignore

    asyncio.run(status_manager._async_update_steam_status())

    assert status_manager.steam_status_text_label is not None
    assert "Not Running" in status_manager.steam_status_text_label.text()
    assert current_palette().TEXT_COLOR_RED in (
        status_manager.steam_status_text_label.text()
    )
    assert status_manager.steam_status_icon_label is not None
    assert status_manager.steam_status_icon_label.text() == (
        f'<span style="color:{current_palette().TEXT_COLOR_RED}">' "\u274c</span>"
    )


@pytest.mark.qt_test
def test_async_update_steam_status_skips_when_labels_none(
    steam_service: MagicMock,
) -> None:
    """_async_update_steam_status returns early when labels are None."""
    mgr = StatusBarManager(steam_service)
    # No setup_status_bar → labels are None
    asyncio.run(mgr._async_update_steam_status())
    assert mgr._update_in_progress_flag.value is False


@pytest.mark.qt_test
def test_async_update_steam_status_handles_exception(
    status_manager: StatusBarManager,
) -> None:
    """_async_update_steam_status catches exceptions and clears guard."""

    async def mock_is_running() -> bool:
        raise RuntimeError("Connection error")

    status_manager.steam_integration_service.is_steam_running = mock_is_running  # type: ignore
    status_manager._update_in_progress_flag.value = True

    asyncio.run(status_manager._async_update_steam_status())

    # Guard cleared in finally block
    assert status_manager._update_in_progress_flag.value is False


@pytest.mark.qt_test
def test_async_update_steam_status_safe_skips_when_shutting_down(
    status_manager: StatusBarManager,
) -> None:
    """_async_update_steam_status_safe returns early when shutting down."""
    status_manager._is_shutting_down = True
    status_manager._update_in_progress_flag.value = True

    status_manager._async_update_steam_status_safe()

    assert status_manager._update_in_progress_flag.value is False


@pytest.mark.qt_test
def test_async_update_steam_status_safe_creates_task(
    status_manager: StatusBarManager,
) -> None:
    """_async_update_steam_status_safe creates a task via safe_create_task."""
    mock_task = MagicMock()
    mock_task.done.return_value = False
    status_manager._update_in_progress_flag.value = True

    def fake_create(coro: Any) -> MagicMock:
        coro.close()
        return mock_task

    with patch(
        "gui.main.main_window_components.status_bar.safe_create_task",
        side_effect=fake_create,
    ) as mock_create:
        status_manager._async_update_steam_status_safe()
        mock_create.assert_called_once()

    # The guard stays set until the coroutine itself finishes.
    assert status_manager._update_in_progress_flag.value is True
    assert mock_task in status_manager._pending_tasks

    asyncio.run(status_manager._async_update_steam_status())
    assert status_manager._update_in_progress_flag.value is False


@pytest.mark.qt_test
def test_update_steam_status_skips_while_update_task_pending(
    status_manager: StatusBarManager,
) -> None:
    """A second update_steam_status does not schedule while a task runs."""
    mock_task = MagicMock()
    mock_task.done.return_value = False
    status_manager._update_in_progress_flag.value = True

    def fake_create(coro: Any) -> MagicMock:
        coro.close()
        return mock_task

    with patch(
        "gui.main.main_window_components.status_bar.safe_create_task",
        side_effect=fake_create,
    ):
        status_manager._async_update_steam_status_safe()

    with patch("PyQt6.QtCore.QTimer.singleShot") as mock_single_shot:
        status_manager.update_steam_status()
        mock_single_shot.assert_not_called()


@pytest.mark.qt_test
def test_async_update_steam_status_safe_noop_when_task_is_none(
    status_manager: StatusBarManager,
) -> None:
    """_async_update_steam_status_safe handles None task from safe_create_task."""
    with patch(
        "gui.main.main_window_components.status_bar.safe_create_task",
        return_value=None,
    ):
        status_manager._async_update_steam_status_safe()

    assert status_manager._update_in_progress_flag.value is False
    assert len(status_manager._pending_tasks) == 0


@pytest.mark.qt_test
def test_async_update_steam_status_safe_handles_runtime_error(
    status_manager: StatusBarManager,
) -> None:
    """_async_update_steam_status_safe logs and clears guard on RuntimeError."""
    with patch(
        "gui.main.main_window_components.status_bar.safe_create_task",
        side_effect=RuntimeError("cannot enter into task"),
    ):
        status_manager._async_update_steam_status_safe()

    assert status_manager._update_in_progress_flag.value is False


@pytest.mark.qt_test
def test_update_cached_steam_connection_status_online(
    status_manager: StatusBarManager,
) -> None:
    """_update_cached_steam_connection_status shows Online when connected."""
    status_manager._steam_connected = True
    status_manager._update_cached_steam_connection_status()

    assert status_manager.steam_connection_status_text_label is not None
    assert "Online" in status_manager.steam_connection_status_text_label.text()
    assert current_palette().TEXT_COLOR_GREEN in (
        status_manager.steam_connection_status_text_label.text()
    )
    assert status_manager.steam_connection_status_icon_label is not None
    assert status_manager.steam_connection_status_icon_label.text() == (
        f'<span style="color:{current_palette().TEXT_COLOR_GREEN}">' "\u2713</span>"
    )


@pytest.mark.qt_test
def test_update_cached_steam_connection_status_offline(
    status_manager: StatusBarManager,
) -> None:
    """_update_cached_steam_connection_status shows Offline when disconnected."""
    status_manager._steam_connected = False
    status_manager._update_cached_steam_connection_status()

    assert status_manager.steam_connection_status_text_label is not None
    assert "Offline" in status_manager.steam_connection_status_text_label.text()
    assert current_palette().TEXT_COLOR_RED in (
        status_manager.steam_connection_status_text_label.text()
    )
    assert status_manager.steam_connection_status_icon_label is not None
    assert status_manager.steam_connection_status_icon_label.text() == (
        f'<span style="color:{current_palette().TEXT_COLOR_RED}">' "\u274c</span>"
    )


@pytest.mark.qt_test
def test_update_cached_steam_connection_status_skips_when_labels_none(
    steam_service: MagicMock,
) -> None:
    """_update_cached_steam_connection_status returns when labels are None."""
    mgr = StatusBarManager(steam_service)
    mgr._update_cached_steam_connection_status()
    # No exception raised - just returns
    assert mgr._steam_connected is None


@pytest.mark.qt_test
def test_perform_initial_status_checks_updates_cached_status(
    status_manager: StatusBarManager,
) -> None:
    """_perform_initial_status_checks fetches and caches Steam connection status."""

    async def mock_is_connected() -> bool:
        return True

    status_manager.steam_integration_service.is_steam_connected = mock_is_connected  # type: ignore

    asyncio.run(status_manager._perform_initial_status_checks())

    assert status_manager._steam_connected is True


@pytest.mark.qt_test
def test_perform_initial_status_checks_disconnected(
    status_manager: StatusBarManager,
) -> None:
    """_perform_initial_status_checks caches False when Steam is not connected."""

    async def mock_is_connected() -> bool:
        return False

    status_manager.steam_integration_service.is_steam_connected = mock_is_connected  # type: ignore

    asyncio.run(status_manager._perform_initial_status_checks())

    assert status_manager._steam_connected is False


@pytest.mark.qt_test
def test_async_update_steam_status_updates_cached_status_on_flip(
    status_manager: StatusBarManager,
) -> None:
    """The periodic Steam status refresh updates ``_steam_connected`` and
    the Online/Offline label when connectivity changes after startup."""
    status_manager._steam_connected = False
    status_manager.steam_integration_service.is_steam_connected.return_value = True  # type: ignore[attr-defined]

    asyncio.run(status_manager._async_update_steam_status())

    assert status_manager._steam_connected is True
    assert status_manager.steam_connection_status_text_label is not None
    assert "Online" in status_manager.steam_connection_status_text_label.text()


@pytest.mark.qt_test
def test_schedule_status_checks_skips_when_shutting_down(
    status_manager: StatusBarManager,
) -> None:
    """_schedule_status_checks returns without scheduling when shutting down."""
    status_manager._is_shutting_down = True

    with patch(
        "gui.main.main_window_components.status_bar.schedule_and_track"
    ) as mock_schedule:
        status_manager._schedule_status_checks()
        mock_schedule.assert_not_called()


@pytest.mark.qt_test
def test_schedule_status_checks_schedules_when_not_shutting_down(
    status_manager: StatusBarManager,
) -> None:
    """_schedule_status_checks calls schedule_and_track for initial checks."""
    status_manager._is_shutting_down = False

    with patch(
        "gui.main.main_window_components.status_bar.schedule_and_track"
    ) as mock_schedule:
        status_manager._schedule_status_checks()
        mock_schedule.assert_called_once()


@pytest.mark.qt_test
def test_schedule_status_checks_retries_on_runtime_error(
    status_manager: StatusBarManager,
) -> None:
    """_schedule_status_checks retries via QTimer when schedule_and_track fails."""
    status_manager._is_shutting_down = False

    with patch(
        "gui.main.main_window_components.status_bar.schedule_and_track",
        side_effect=RuntimeError("No running event loop"),
    ):
        status_manager._schedule_status_checks()
        assert status_manager._status_retry_timer.isActive()


@pytest.mark.qt_test
def test_set_busy_message_updates_when_busy(
    status_manager: StatusBarManager,
) -> None:
    status_manager.begin_busy("Initial")
    status_manager.set_busy_message("Working on it")
    assert status_manager._busy_message_label is not None
    assert _label_text(status_manager._busy_message_label) == "Working on it"


@pytest.mark.qt_test
def test_set_busy_message_noop_when_shutting_down(
    status_manager: StatusBarManager,
) -> None:
    status_manager.begin_busy("Initial")
    status_manager._is_shutting_down = True
    status_manager.set_busy_message("Should not appear")
    assert status_manager._busy_message_label is not None
    assert _label_text(status_manager._busy_message_label) == "Initial"


@pytest.mark.qt_test
def test_advance_busy_frame_with_no_label() -> None:
    """_advance_busy_frame is a no-op when _busy_label is None."""
    mgr = StatusBarManager(MagicMock())
    mgr._advance_busy_frame()
    # No crash, no state change
    assert mgr._busy_label is None


@pytest.mark.qt_test
def test_begin_busy_when_busy_label_is_none(
    steam_service: MagicMock,
) -> None:
    """begin_busy is a no-op when _busy_label is None (status bar not set up)."""
    mgr = StatusBarManager(steam_service)
    mgr.begin_busy("Working...")
    assert mgr._busy_depth == 0


@pytest.mark.qt_test
def test_cleanup_without_busy_timer() -> None:
    """cleanup handles a None _busy_timer gracefully."""
    mgr = StatusBarManager(MagicMock())
    mgr._busy_timer = None
    mgr.cleanup()
    assert mgr._is_shutting_down is True
    assert mgr._busy_timer is None


@pytest.mark.qt_test
def test_cleanup_cancels_pending_tasks(status_manager: StatusBarManager) -> None:
    """cleanup cancels pending tasks and clears the list."""
    mock_task = MagicMock()
    mock_task.done.return_value = False
    status_manager._pending_tasks.append(mock_task)

    status_manager.cleanup()
    mock_task.cancel.assert_called_once()
    assert len(status_manager._pending_tasks) == 0


@pytest.mark.qt_test
def test_set_colored_icon_sets_html(status_manager: StatusBarManager) -> None:
    """_set_colored_icon sets the label text to a colored HTML span."""
    label = MagicMock(spec=QLabel)
    StatusBarManager._set_colored_icon(label, "#ff0000", "\u2713")
    label.setText.assert_called_once_with('<span style="color:#ff0000">\u2713</span>')


@pytest.mark.qt_test
def test_availability_changed_emitted_on_flip(
    status_manager: StatusBarManager,
) -> None:
    """availability_changed fires only when reachability actually flips."""
    emitted: list[bool] = []
    status_manager.availability_changed.connect(emitted.append)

    # First check: None -> True emits once
    asyncio.run(status_manager._async_update_steam_status())
    assert emitted == [True]
    assert status_manager.services_available is True

    # Same value: no re-emission
    asyncio.run(status_manager._async_update_steam_status())
    assert emitted == [True]

    # Flip to unreachable
    status_manager.steam_integration_service.is_steam_connected = AsyncMock(  # type: ignore
        return_value=False
    )
    asyncio.run(status_manager._async_update_steam_status())
    assert emitted == [True, False]
    assert status_manager.services_available is False


@pytest.mark.qt_test
def test_initial_status_checks_emit_availability(
    status_manager: StatusBarManager,
) -> None:
    """_perform_initial_status_checks also drives availability_changed."""
    emitted: list[bool] = []
    status_manager.availability_changed.connect(emitted.append)

    asyncio.run(status_manager._perform_initial_status_checks())
    assert emitted == [True]
    assert status_manager.services_available is True


def _label_text(label: QLabel | None) -> str:
    """Return label text, asserting the label exists."""
    assert label is not None
    return label.text()


class TestStatusBarIndicators:
    """Cover server/mod/worker/download/cache count indicators."""

    def test_update_in_progress_guard(self, status_manager: StatusBarManager) -> None:
        assert status_manager._update_in_progress is False
        status_manager._update_in_progress = True
        assert status_manager._update_in_progress is True
        status_manager._update_in_progress = False

    def test_server_count_positive_and_zero(
        self, status_manager: StatusBarManager
    ) -> None:
        status_manager.update_server_count(10, 50)
        assert "10/50" in _label_text(status_manager._server_count_label)
        status_manager.update_server_count(0, 0)
        assert "0" in _label_text(status_manager._server_count_label)
        status_manager.clear_server_count()
        assert "—" in _label_text(status_manager._server_count_label)

    def test_server_count_without_label(self) -> None:
        mgr = StatusBarManager(MagicMock())
        mgr._server_count_label = None
        mgr.update_server_count(1, 2)  # must not raise
        mgr.clear_server_count()

    def test_mod_update_count(self, status_manager: StatusBarManager) -> None:
        status_manager.update_mod_update_count(3)
        assert "3" in _label_text(status_manager._mod_update_count_label)
        status_manager.update_mod_update_count(0)
        status_manager.clear_mod_update_count()
        assert "—" in _label_text(status_manager._mod_update_count_label)
        status_manager._mod_update_count_label = None
        status_manager.update_mod_update_count(1)  # must not raise

    def test_server_address_variants(self, status_manager: StatusBarManager) -> None:
        status_manager.update_server_address("1.2.3.4", 2302)
        assert "1.2.3.4:2302" in _label_text(status_manager._server_address_label)
        status_manager.update_server_address("", 0)
        assert "—" in _label_text(status_manager._server_address_label)
        status_manager.update_server_address("1.2.3.4", 2302)
        status_manager.clear_server_address()
        assert "—" in _label_text(status_manager._server_address_label)

    def test_worker_count(self, status_manager: StatusBarManager) -> None:
        status_manager.update_worker_count(4)
        for label in (
            status_manager._worker_count_label,
            status_manager._workers_label,
            status_manager._worker_label,
        ):
            assert label is not None
            assert "4" in label.text()
        status_manager.update_worker_count(0)
        assert "0" in _label_text(status_manager._worker_count_label)

    def test_refresh_worker_count_uses_signal_manager(
        self, status_manager: StatusBarManager
    ) -> None:
        status_manager.thread_monitor = None
        with patch("gui.main.main_window_components.status_bar.SignalManager") as sm:
            sm.return_value.active_worker_count.return_value = 7
            status_manager._refresh_worker_count()
            assert "7" in _label_text(status_manager._worker_count_label)
            # Second call with same count does not rewrite the label.
            with patch.object(
                status_manager._worker_count_label, "setText"
            ) as set_text:
                status_manager._refresh_worker_count()
            set_text.assert_not_called()

    def test_refresh_worker_count_thread_monitor_priority(
        self, status_manager: StatusBarManager
    ) -> None:
        monitor = MagicMock()
        status_manager.thread_monitor = monitor
        status_manager._refresh_worker_count()
        monitor.update.assert_called_once()

    def test_refresh_worker_count_signal_manager_failure(
        self, status_manager: StatusBarManager
    ) -> None:
        status_manager.thread_monitor = None
        with patch(
            "gui.main.main_window_components.status_bar.SignalManager",
            side_effect=RuntimeError("no sm"),
        ):
            status_manager._refresh_worker_count()  # must not raise

    def test_download_progress_lifecycle_removed(self) -> None:
        """The unused global download progress API was removed: per-mod
        progress UIs cover every download path."""
        assert not hasattr(StatusBarManager, "begin_download")
        assert not hasattr(StatusBarManager, "update_download_progress")
        assert not hasattr(StatusBarManager, "end_download")

    def test_cache_freshness_variants(self, status_manager: StatusBarManager) -> None:
        status_manager.update_cache_freshness(42)
        assert "42s" in _label_text(status_manager._cache_freshness_label)
        status_manager.update_cache_freshness(None)
        assert "—" in _label_text(status_manager._cache_freshness_label)
        status_manager.update_cache_freshness(cast(Any, "bad"))
        status_manager.clear_cache_freshness()

    def test_cache_key_and_refresh(self, status_manager: StatusBarManager) -> None:
        status_manager.servers_cache_service = MagicMock()
        status_manager.servers_cache_service.get_cache_age.return_value = 15
        status_manager.set_cache_key("k1")
        status_manager.refresh_cache_freshness()
        assert "15s" in _label_text(status_manager._cache_freshness_label)
        # Service raising -> age None -> dash.
        status_manager.servers_cache_service.get_cache_age.side_effect = RuntimeError(
            "x"
        )
        status_manager.refresh_cache_freshness()
        # No service / no key -> early return.
        status_manager.servers_cache_service = None
        status_manager.refresh_cache_freshness()
        status_manager.servers_cache_service = MagicMock()
        status_manager._cache_key = None
        status_manager.refresh_cache_freshness()

    def test_cleanup_stops_cache_timer(
        self, status_manager: StatusBarManager, qapp: object
    ) -> None:
        from PyQt6.QtCore import QTimer

        status_manager._cache_refresh_timer = QTimer()
        status_manager.cleanup()
        assert status_manager._cache_refresh_timer is None

    def test_cache_refresh_timer_is_started(
        self, status_manager: StatusBarManager
    ) -> None:
        """setup_status_bar starts the periodic cache-freshness timer."""
        timer = status_manager._cache_refresh_timer
        assert timer is not None
        assert timer.isActive()
        assert timer.interval() == 30_000

    def test_cache_refresh_timer_updates_freshness(
        self, status_manager: StatusBarManager
    ) -> None:
        """Timer timeout refreshes the age from the cache service."""
        status_manager.servers_cache_service = MagicMock()
        status_manager.servers_cache_service.get_cache_age.return_value = 7
        status_manager.set_cache_key("k1")
        timer = status_manager._cache_refresh_timer
        assert timer is not None
        timer.timeout.emit()
        status_manager.servers_cache_service.get_cache_age.assert_called_with("k1")
        assert "7s" in _label_text(status_manager._cache_freshness_label)

    def test_none_label_guards(self) -> None:
        mgr = StatusBarManager(MagicMock())
        mgr._server_address_label = None
        mgr._mod_count_label = None
        mgr._mod_update_count_label = None
        mgr.update_server_address("1.2.3.4", 2302)
        mgr.clear_server_address()
        mgr.update_mod_count(5)
        mgr.clear_mod_count()
        mgr.clear_mod_update_count()

    def test_refresh_worker_count_monitor_failure_falls_back(
        self, status_manager: StatusBarManager
    ) -> None:
        monitor = MagicMock()
        monitor.update.side_effect = RuntimeError("monitor dead")
        status_manager.thread_monitor = monitor
        with patch("gui.main.main_window_components.status_bar.SignalManager") as sm:
            sm.return_value.active_worker_count.return_value = 3
            status_manager._refresh_worker_count()
        assert "3" in _label_text(status_manager._worker_count_label)

    def test_setup_status_bar_connects_thread_monitor(
        self, steam_service: MagicMock
    ) -> None:
        mgr = StatusBarManager(steam_service)
        mgr.thread_monitor = MagicMock()
        mgr.setup_status_bar(QStatusBar())
        try:
            mgr.thread_monitor.worker_count_changed.connect.assert_called_once_with(
                mgr.update_worker_count
            )
            mgr.thread_monitor.update.assert_called()
        finally:
            mgr.cleanup()

    def test_async_update_safe_qasync_conflict_debug(
        self, status_manager: StatusBarManager
    ) -> None:
        with patch(
            "gui.main.main_window_components.status_bar.safe_create_task",
            side_effect=RuntimeError("cannot enter into task"),
        ):
            status_manager._async_update_steam_status_safe()
        assert status_manager._update_in_progress is False

    def test_async_update_safe_generic_runtime_error_warns(
        self, status_manager: StatusBarManager
    ) -> None:
        with patch(
            "gui.main.main_window_components.status_bar.safe_create_task",
            side_effect=RuntimeError("loop closed"),
        ):
            status_manager._async_update_steam_status_safe()
        assert status_manager._update_in_progress is False
