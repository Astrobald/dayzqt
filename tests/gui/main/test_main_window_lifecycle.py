"""Coverage tests for MainWindow lifecycle, events and shutdown paths.

Builds a real MainWindow via ``create_application_context`` with background
server refresh patched out, then exercises the status-bar wiring, log queue,
menu actions, mouse/key event forwards, system menu and shutdown sequence.
"""

import asyncio
from pathlib import Path
from typing import Any
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from PyQt6.QtCore import QCoreApplication, QEvent, QPointF, Qt, QThreadPool
from PyQt6.QtGui import QKeyEvent, QMouseEvent
from PyQt6.QtWidgets import QApplication, QMenu, QWidget

from gui.common.console_widget import ConsoleWidget
from gui.main.main_window import MainWindow, get_window_icon


def _make_main_window() -> MainWindow:
    """Build a MainWindow with server refresh patched out."""
    from gui.composition_root import create_application_context

    with (
        patch(
            "gui.server_browser.server_browser_tab.ServerBrowserTab"
            ".setup_auto_refresh",
            lambda *_: None,
        ),
        patch(
            "gui.server_browser.controller"
            ".server_browser_controller.ServerBrowserController"
            ".refresh_servers",
            lambda *a, **kw: None,
        ),
    ):
        window = MainWindow(ctx=create_application_context())
    # Real reachability flips would launch live connectivity diagnostics
    # (network + toasts) against the shared window; keep them mocked.
    window._connectivity_handler.run_diagnostics_and_notify = MagicMock()  # type: ignore[method-assign]
    return window


@pytest.fixture(scope="module")
def window(qapp: Any) -> MainWindow:
    """One shared MainWindow for the module.

    Building a MainWindow is expensive (~1s) and each instance leaves Qt
    objects and asyncio runtime threads behind; a module-scoped fixture
    keeps the process stable. Tests that mutate state set it explicitly.
    """
    return _make_main_window()


def _sbt(window: MainWindow) -> Any:
    """Return the server browser tab, asserting it exists."""
    assert window.tab_coordinator is not None
    sbt = window.tab_coordinator.get_server_browser_tab()
    assert sbt is not None
    return sbt


class TestWindowIcon:
    def test_theme_fallback(self) -> None:
        with patch("pathlib.Path.exists", return_value=False):
            icon = get_window_icon()
        assert not icon.isNull() or icon.cacheKey() is not None


class TestStatusBarWiring:
    def test_replay_services_availability(self, window: MainWindow) -> None:
        """_wire_status_bar replays _services_available to the tab."""
        window._services_available = True
        # Use a mock coordinator so re-wiring does not duplicate the real
        # signal connections on the shared window.
        mock_sbt = MagicMock()
        mock_tc = MagicMock()
        mock_tc.get_server_browser_tab.return_value = mock_sbt
        real_tc = window.tab_coordinator
        window.tab_coordinator = mock_tc
        try:
            window._wire_status_bar_to_server_browser()
        finally:
            window.tab_coordinator = real_tc
        mock_sbt.set_services_available.assert_called_once_with(True)

    def test_on_services_availability_changed(self, window: MainWindow) -> None:
        window._services_available = None
        with patch.object(
            window._connectivity_handler, "run_diagnostics_and_notify"
        ) as mock_diag:
            window._on_services_availability_changed(False)
        mock_diag.assert_called_once()
        assert window._services_available is False
        assert not window._offline_banner.isHidden()

        sbt = _sbt(window)
        with patch.object(sbt, "set_services_available") as mock_set:
            window._on_services_availability_changed(True)
        mock_set.assert_called_with(True)
        assert window._offline_banner.isHidden()

    def test_update_cache_freshness_with_source(self, window: MainWindow) -> None:
        sbt = _sbt(window)
        source = MagicMock()
        source.cache_key = "servers"
        sbt.controller.server_source = source
        cache_service = MagicMock()
        cache_service.get_cache_age.return_value = 42.0
        window.status_bar_manager.servers_cache_service = cache_service
        with (
            patch.object(window.status_bar_manager, "set_cache_key") as mock_key,
            patch.object(
                window.status_bar_manager, "update_cache_freshness"
            ) as mock_update,
        ):
            window._update_status_bar_cache_freshness()
        mock_key.assert_called_once_with("servers")
        mock_update.assert_called_once_with(42.0)

    def test_update_cache_freshness_no_service(self, window: MainWindow) -> None:
        sbt = _sbt(window)
        sbt.controller.server_source = None
        window.status_bar_manager.servers_cache_service = None
        with patch.object(
            window.status_bar_manager, "refresh_cache_freshness"
        ) as mock_refresh:
            window._update_status_bar_cache_freshness()
        mock_refresh.assert_called_once()

    def test_update_cache_freshness_error_clears(self, window: MainWindow) -> None:
        sbt = _sbt(window)
        source = MagicMock()
        source.cache_key = "servers"
        sbt.controller.server_source = source
        with (
            patch.object(
                window.status_bar_manager,
                "set_cache_key",
                side_effect=RuntimeError("boom"),
            ),
            patch.object(
                window.status_bar_manager, "clear_cache_freshness"
            ) as mock_clear,
        ):
            window._update_status_bar_cache_freshness()
        mock_clear.assert_called_once()


class TestServerSelectedSignal:
    def test_on_server_selected_updates_status_bar(self, window: MainWindow) -> None:
        sbt = _sbt(window)
        controller = sbt.controller
        with (
            patch.object(
                window.status_bar_manager, "update_server_address"
            ) as mock_addr,
            patch.object(controller, "get_total_servers_count", return_value=10),
            patch.object(controller, "get_filtered_servers_count", return_value=3),
            patch.object(
                window.status_bar_manager, "update_server_count"
            ) as mock_count,
            patch.object(window.status_bar_manager, "update_mod_update_count"),
        ):
            sbt.server_selected.emit({"ip": "1.2.3.4", "port": 2302, "name": "test"})
        mock_addr.assert_called_once_with("1.2.3.4", 2302)
        mock_count.assert_called_once_with(3, 10)

    def test_on_server_selected_mods_widget_error(self, window: MainWindow) -> None:
        """mods_panel widget raising -> clear_mod_update_count."""
        sbt = _sbt(window)
        bad_widget = MagicMock()
        bad_widget.get_mods_needing_update.side_effect = TypeError("x")
        mods_widget = MagicMock()
        mods_widget.widget = bad_widget
        sbt.mods_panel = mods_widget
        with (
            patch.object(window.status_bar_manager, "update_server_address"),
            patch.object(
                sbt.controller,
                "get_total_servers_count",
                return_value=0,
            ),
            patch.object(sbt.controller, "get_filtered_servers_count", return_value=0),
            patch.object(
                window.status_bar_manager, "update_mod_update_count"
            ) as mock_mods,
            patch.object(
                window.status_bar_manager, "clear_mod_update_count"
            ) as mock_clear,
        ):
            sbt.server_selected.emit({"ip": "", "port": ""})
        mock_clear.assert_called()
        mock_mods.assert_not_called()


def _find_console(window: MainWindow) -> ConsoleWidget:
    for i in range(window.tabs.count()):
        widget = window.tabs.widget(i)
        if isinstance(widget, ConsoleWidget):
            return widget
    console = ConsoleWidget(window)
    window.tabs.addTab(console, "Console")
    return console


class TestLogQueue:
    def test_append_log_buffers_without_console(self, window: MainWindow) -> None:
        window._log_queue.clear()
        # Remove console tab if present so no ConsoleWidget is found.
        for i in range(window.tabs.count() - 1, -1, -1):
            if isinstance(window.tabs.widget(i), ConsoleWidget):
                window.tabs.removeTab(i)
        window.append_log("hello")
        assert "hello" in window._log_queue

    def test_flush_log_queue_drains_to_console(self, window: MainWindow) -> None:
        console = _find_console(window)
        window._log_queue.append("queued-msg")
        window._flush_log_queue()
        assert window._log_queue == []
        doc = console.terminal.document()
        assert doc is not None
        assert "queued-msg" in doc.toPlainText()

    def test_flush_log_queue_no_console_keeps_queue(self, window: MainWindow) -> None:
        for i in range(window.tabs.count() - 1, -1, -1):
            if isinstance(window.tabs.widget(i), ConsoleWidget):
                window.tabs.removeTab(i)
        window._log_queue.append("still-queued")
        window._flush_log_queue()
        assert window._log_queue == ["still-queued"]


class TestMenuActions:
    def test_on_theme_changed(self, window: MainWindow) -> None:
        with patch.object(window._settings_applier, "on_theme_changed") as mock_theme:
            window.on_theme_changed("dark")
        mock_theme.assert_called_once_with("dark")

    def test_on_about_clicked(self, window: MainWindow) -> None:
        dialog = MagicMock()
        with patch(
            "gui.main.about_dialog.AboutDialog", return_value=dialog
        ) as mock_cls:
            window.on_about_clicked()
        mock_cls.assert_called_once()
        dialog.exec.assert_called_once()

    def test_on_keyboard_shortcuts_clicked(self, window: MainWindow) -> None:
        with patch("gui.main.main_window.DialogFactory.information") as mock_info:
            window.on_keyboard_shortcuts_clicked()
        mock_info.assert_called_once()

    def test_on_exit_clicked(self, window: MainWindow) -> None:
        with patch.object(window, "close") as mock_close:
            window.on_exit_clicked()
        mock_close.assert_called_once()

    def test_on_save_diagnostic_report_cancelled(self, window: MainWindow) -> None:
        with patch(
            "gui.main.main_window.QFileDialog.getSaveFileName",
            return_value=("", ""),
        ):
            window.on_save_diagnostic_report()  # must not raise

    @staticmethod
    def _wait_diagnostic_worker() -> None:
        """Wait for the async diagnostic-report worker and its queued slot."""
        pool: QThreadPool | None = QThreadPool.globalInstance()
        if pool is not None:
            pool.waitForDone(5000)
        app: QCoreApplication | None = QApplication.instance()
        for _ in range(10):
            if app is not None:
                app.processEvents()

    def test_on_save_diagnostic_report_success(
        self, window: MainWindow, tmp_path: Path
    ) -> None:
        target = tmp_path / "diag.json"
        with (
            patch(
                "gui.main.main_window.QFileDialog.getSaveFileName",
                return_value=(str(target), "JSON"),
            ),
            patch(
                "gui.main.diagnostic_report.generate_diagnostic_report",
                return_value=True,
            ) as mock_gen,
            patch("gui.main.main_window.DialogFactory.information") as mock_info,
        ):
            window.on_save_diagnostic_report()
            self._wait_diagnostic_worker()
        mock_gen.assert_called_once()
        mock_info.assert_called_once()

    def test_on_save_diagnostic_report_failure(
        self, window: MainWindow, tmp_path: Path
    ) -> None:
        target = tmp_path / "diag.json"
        with (
            patch(
                "gui.main.main_window.QFileDialog.getSaveFileName",
                return_value=(str(target), "JSON"),
            ),
            patch(
                "gui.main.diagnostic_report.generate_diagnostic_report",
                return_value=False,
            ),
            patch("gui.main.main_window.DialogFactory.warning") as mock_warn,
        ):
            window.on_save_diagnostic_report()
            self._wait_diagnostic_worker()
        mock_warn.assert_called_once()

    def test_on_reconnect_recent_server_switches_to_browser_tab(
        self, window: MainWindow, qtbot: Any
    ) -> None:
        assert window.tab_coordinator is not None
        browser_tab = window.tab_coordinator.get_server_browser_tab()
        assert browser_tab is not None
        dummy = QWidget()
        qtbot.addWidget(dummy)
        dummy_index = window.tabs.addTab(dummy, "Other")
        try:
            window.tabs.setCurrentIndex(dummy_index)
            with patch.object(browser_tab, "reconnect_to_server") as mock_reconnect:
                window._on_reconnect_recent_server("server-1")

            mock_reconnect.assert_called_once_with("server-1")
            assert window.tabs.currentIndex() == window.tabs.indexOf(browser_tab)
        finally:
            window.tabs.removeTab(dummy_index)

    def test_on_reconnect_recent_server_no_tab_is_noop(
        self, window: MainWindow
    ) -> None:
        with patch.object(window, "tab_coordinator", None):
            window._on_reconnect_recent_server("server-1")  # must not raise


class TestEventForwards:
    @pytest.mark.parametrize(
        "method",
        [
            "mousePressEvent",
            "mouseMoveEvent",
            "mouseReleaseEvent",
            "leaveEvent",
            "keyPressEvent",
        ],
    )
    def test_none_event_is_safe(self, window: MainWindow, method: str) -> None:
        getattr(window, method)(None)  # must not raise

    def test_event_filter_none_event(self, window: MainWindow) -> None:
        assert window.eventFilter(window.tabs, None) is False

    def test_child_event_none(self, window: MainWindow) -> None:
        window.childEvent(None)  # must not raise

    def test_mouse_press_forwarded_to_resize_handler(self, window: MainWindow) -> None:
        event = QMouseEvent(
            QEvent.Type.MouseButtonPress,
            QPointF(0.0, 0.0),
            Qt.MouseButton.LeftButton,
            Qt.MouseButton.LeftButton,
            Qt.KeyboardModifier.NoModifier,
        )
        with patch.object(
            window._resize_handler, "handle_mouse_press", return_value=True
        ) as mock_press:
            window.mousePressEvent(event)
        mock_press.assert_called_once_with(event)

    def test_key_press_alt_space_shows_system_menu(self, window: MainWindow) -> None:
        window._use_custom_title_bar = True
        event = QKeyEvent(
            QEvent.Type.KeyPress,
            Qt.Key.Key_Space,
            Qt.KeyboardModifier.AltModifier,
        )
        with patch.object(window, "_show_system_menu") as mock_menu:
            window.keyPressEvent(event)
        mock_menu.assert_called_once()
        assert event.isAccepted()


class TestSystemMenu:
    def test_show_system_menu_not_maximized(self, window: MainWindow) -> None:
        with (
            patch.object(window, "isMaximized", return_value=False),
            patch.object(QMenu, "exec", return_value=None) as mock_exec,
        ):
            window._show_system_menu()
        mock_exec.assert_called_once()

    def test_show_system_menu_maximized(self, window: MainWindow) -> None:
        with (
            patch.object(window, "isMaximized", return_value=True),
            patch.object(QMenu, "exec", return_value=None),
        ):
            window._show_system_menu()

    def test_start_system_move_with_handle(self, window: MainWindow) -> None:
        handle = MagicMock()
        with patch.object(window, "windowHandle", return_value=handle):
            window._start_system_move()
        handle.startSystemMove.assert_called_once()

    def test_start_system_move_handle_error(self, window: MainWindow) -> None:
        handle = MagicMock()
        handle.startSystemMove.side_effect = RuntimeError("no")
        with patch.object(window, "windowHandle", return_value=handle):
            window._start_system_move()  # suppressed

    def test_start_system_move_no_handle(self, window: MainWindow) -> None:
        with patch.object(window, "windowHandle", return_value=None):
            window._start_system_move()  # no-op

    def test_start_system_resize_with_handle(self, window: MainWindow) -> None:
        handle = MagicMock()
        with patch.object(window, "windowHandle", return_value=handle):
            window._start_system_resize()
        handle.startSystemResize.assert_called_once()

    def test_start_system_resize_handle_error(self, window: MainWindow) -> None:
        handle = MagicMock()
        handle.startSystemResize.side_effect = AttributeError("no")
        with patch.object(window, "windowHandle", return_value=handle):
            window._start_system_resize()  # suppressed


class TestChangeEvent:
    def test_window_state_change_updates_title_bar(self, window: MainWindow) -> None:
        controller = MagicMock()
        window._title_bar_controller = controller
        with patch.object(
            window._resize_handler, "on_window_state_changed"
        ) as mock_state:
            window.changeEvent(QEvent(QEvent.Type.WindowStateChange))
        mock_state.assert_called_once()
        controller.update_maximize_state.assert_called_once()

    def test_change_event_other_type(self, window: MainWindow) -> None:
        window.changeEvent(QEvent(QEvent.Type.Resize))  # must not raise

    def test_change_event_none(self, window: MainWindow) -> None:
        window.changeEvent(None)  # must not raise


class TestCloseEvent:
    def test_second_close_accepted(self, window: MainWindow) -> None:
        window._shutdown_started = True
        window._shutdown_completed = True
        event = MagicMock()
        window.closeEvent(event)
        event.accept.assert_called_once()

    def test_second_close_ignored_while_shutdown_pending(
        self, window: MainWindow
    ) -> None:
        window._shutdown_started = True
        window._shutdown_completed = False
        event = MagicMock()
        window.closeEvent(event)
        event.ignore.assert_called_once()
        event.accept.assert_not_called()

    def test_close_saves_geometry_and_shuts_down_sync(self, window: MainWindow) -> None:
        window._shutdown_started = False
        event = MagicMock()
        with (
            patch.object(window._geometry_manager, "save", side_effect=OSError("x")),
            patch.object(window, "_shutdown_sync") as mock_sync,
            patch.object(window, "_start_async_shutdown", return_value=False),
        ):
            window.closeEvent(event)
        mock_sync.assert_called_once()
        event.accept.assert_called_once()

    def test_close_title_bar_cleanup_error(self, window: MainWindow) -> None:
        window._shutdown_started = False
        controller = MagicMock()
        controller.cleanup.side_effect = RuntimeError("x")
        window._title_bar_controller = controller
        event = MagicMock()
        with (
            patch.object(window._geometry_manager, "save"),
            patch.object(window, "_shutdown_sync"),
            patch.object(window, "_start_async_shutdown", return_value=False),
        ):
            window.closeEvent(event)
        event.accept.assert_called_once()

    def test_close_async_shutdown_scheduled(self, window: MainWindow) -> None:
        window._shutdown_started = False
        event = MagicMock()
        with patch.object(window, "_start_async_shutdown", return_value=True):
            window.closeEvent(event)
        event.ignore.assert_called_once()
        assert window._shutdown_started is True


class TestAsyncShutdown:
    @pytest.mark.asyncio
    async def test_start_async_shutdown_no_loop(self, window: MainWindow) -> None:
        # Inside a running loop this returns True; test the False path
        # by patching get_running_loop to raise.
        with patch(
            "gui.main.main_window.asyncio.get_running_loop",
            side_effect=RuntimeError("no loop"),
        ):
            assert window._start_async_shutdown() is False

    @pytest.mark.asyncio
    async def test_start_async_shutdown_create_task_failure_falls_back(
        self, window: MainWindow
    ) -> None:
        """create_task refusal closes the coroutine and reports False.

        A loop closing between the running-loop check and scheduling must
        degrade to the synchronous shutdown path, not propagate out of
        closeEvent or leak the never-started coroutine.
        """
        import asyncio
        import inspect

        async def _probe() -> None:
            return None

        probe = _probe()
        with (
            # new= forces a plain MagicMock: patch.object would otherwise
            # install an AsyncMock for this async method, and the handler
            # would receive the mock's own coroutine instead of the probe.
            patch.object(
                window, "_shutdown_then_close", new=MagicMock(return_value=probe)
            ),
            patch.object(
                asyncio.BaseEventLoop,
                "create_task",
                side_effect=RuntimeError("loop closed"),
            ),
        ):
            assert window._start_async_shutdown() is False
        assert inspect.getcoroutinestate(probe) == inspect.CORO_CLOSED

    @pytest.mark.asyncio
    async def test_shutdown_then_close_success(self, window: MainWindow) -> None:
        service = MagicMock()
        service.shutdown_application_async = AsyncMock()
        with (
            patch.object(window, "_build_shutdown_service", return_value=service),
            patch.object(window, "close") as mock_close,
        ):
            await window._shutdown_then_close()
        service.shutdown_application_async.assert_awaited_once()
        mock_close.assert_called_once()

    @pytest.mark.asyncio
    async def test_shutdown_then_close_error_still_closes(
        self, window: MainWindow
    ) -> None:
        service = MagicMock()
        service.shutdown_application_async = AsyncMock(side_effect=ValueError("boom"))
        with (
            patch.object(window, "_build_shutdown_service", return_value=service),
            patch.object(window, "close") as mock_close,
        ):
            await window._shutdown_then_close()
        mock_close.assert_called_once()

    @pytest.mark.asyncio
    async def test_on_shutdown_task_done_cancelled(self, window: MainWindow) -> None:
        async def _coro() -> None:
            await asyncio.sleep(10)

        task = asyncio.get_running_loop().create_task(_coro())
        task.cancel()
        await asyncio.sleep(0)
        await asyncio.sleep(0)
        MainWindow._on_shutdown_task_done(task)  # must not raise

    @pytest.mark.asyncio
    async def test_on_shutdown_task_done_with_exception(
        self, window: MainWindow
    ) -> None:
        async def _coro() -> None:
            raise RuntimeError("task boom")

        task = asyncio.get_running_loop().create_task(_coro())
        await asyncio.sleep(0)
        await asyncio.sleep(0)
        MainWindow._on_shutdown_task_done(task)  # must not raise
        if not task.cancelled():
            exc = task.exception()
            assert exc is not None

    def test_build_shutdown_service_resolves_from_context(
        self, window: MainWindow
    ) -> None:
        service = window._build_shutdown_service()
        assert service is window._ctx.get("shutdown_service")

    def test_shutdown_sync_success(self, window: MainWindow) -> None:
        service = MagicMock()
        service.shutdown_application = MagicMock()
        with patch.object(window, "_build_shutdown_service", return_value=service):
            window._shutdown_sync()  # must not raise
        service.shutdown_application.assert_called_once()

    def test_shutdown_sync_error_logged(self, window: MainWindow) -> None:
        service = MagicMock()
        service.shutdown_application.side_effect = OSError("disk")
        with patch.object(window, "_build_shutdown_service", return_value=service):
            window._shutdown_sync()  # must not raise


class TestRemainingBranches:
    """Cover the last defensive/edge branches."""

    def test_append_log_direct_to_console(self, window: MainWindow) -> None:
        """_append_log writes straight to the console when present."""
        console = _find_console(window)
        window._log_queue.clear()
        window.append_log("direct-msg")
        assert window._log_queue == []
        doc = console.terminal.document()
        assert doc is not None
        assert "direct-msg" in doc.toPlainText()

    def test_wire_status_bar_without_tab(self, window: MainWindow) -> None:
        """_wire_status_bar_to_server_browser returns early."""
        assert window.tab_coordinator is not None
        with patch.object(
            window.tab_coordinator,
            "get_server_browser_tab",
            return_value=None,
        ):
            window._wire_status_bar_to_server_browser()  # must not raise

    def test_on_server_selected_no_mods_panel(self, window: MainWindow) -> None:
        """mods_panel absent -> clear_mod_update_count branch."""
        sbt = _sbt(window)
        sbt.mods_panel = None
        with (
            patch.object(window.status_bar_manager, "update_server_address"),
            patch.object(sbt.controller, "get_total_servers_count", return_value=0),
            patch.object(sbt.controller, "get_filtered_servers_count", return_value=0),
            patch.object(
                window.status_bar_manager, "clear_mod_update_count"
            ) as mock_clear,
        ):
            sbt.server_selected.emit({"ip": "1.1.1.1", "port": 1})
        mock_clear.assert_called()

    def test_on_server_selected_widget_none(self, window: MainWindow) -> None:
        """mods_panel.widget None -> clear_mod_update_count branch."""
        sbt = _sbt(window)
        mods_widget = MagicMock()
        mods_widget.widget = None
        sbt.mods_panel = mods_widget
        with (
            patch.object(window.status_bar_manager, "update_server_address"),
            patch.object(sbt.controller, "get_total_servers_count", return_value=0),
            patch.object(sbt.controller, "get_filtered_servers_count", return_value=0),
            patch.object(
                window.status_bar_manager, "clear_mod_update_count"
            ) as mock_clear,
        ):
            sbt.server_selected.emit({"ip": "1.1.1.1", "port": 1})
        mock_clear.assert_called()

    def test_refresh_mod_update_count_no_mods_clears(self, window: MainWindow) -> None:
        """Empty mod list (no server) -> clear_mod_update_count, not 0."""
        sbt = _sbt(window)
        empty_widget = MagicMock()
        empty_widget.has_current_mods = False
        mods_panel = MagicMock()
        mods_panel.widget = empty_widget
        with (
            patch.object(sbt, "mods_panel", mods_panel),
            patch.object(
                window.status_bar_manager, "clear_mod_update_count"
            ) as mock_clear,
            patch.object(
                window.status_bar_manager, "update_mod_update_count"
            ) as mock_update,
        ):
            window._refresh_mod_update_count(sbt)
        mock_clear.assert_called_once()
        mock_update.assert_not_called()

    def test_recent_fallback_label_formats_steam_id(self) -> None:
        label = MainWindow._recent_fallback_label("steam_1.2.3.4_2302")
        assert label == "1.2.3.4:2302"

    def test_recent_fallback_label_keeps_ip_port_and_unknown_ids(self) -> None:
        assert MainWindow._recent_fallback_label("1.2.3.4:2302") == "1.2.3.4:2302"
        assert MainWindow._recent_fallback_label("bm_12345") == "bm_12345"
        assert MainWindow._recent_fallback_label("steam_1.2.3.4_2302_extra") == (
            "steam_1.2.3.4_2302_extra"
        )

    def test_mouse_press_falls_through_to_super(self, window: MainWindow) -> None:
        event = QMouseEvent(
            QEvent.Type.MouseButtonPress,
            QPointF(0.0, 0.0),
            Qt.MouseButton.LeftButton,
            Qt.MouseButton.LeftButton,
            Qt.KeyboardModifier.NoModifier,
        )
        with patch.object(
            window._resize_handler, "handle_mouse_press", return_value=False
        ):
            window.mousePressEvent(event)  # reaches super(), must not raise

    def test_mouse_move_falls_through_to_super(self, window: MainWindow) -> None:
        event = QMouseEvent(
            QEvent.Type.MouseMove,
            QPointF(0.0, 0.0),
            Qt.MouseButton.NoButton,
            Qt.MouseButton.NoButton,
            Qt.KeyboardModifier.NoModifier,
        )
        with patch.object(
            window._resize_handler, "handle_mouse_move", return_value=False
        ):
            window.mouseMoveEvent(event)  # reaches super(), must not raise

    def test_key_press_regular_key_no_menu(self, window: MainWindow) -> None:
        window._use_custom_title_bar = True
        event = QKeyEvent(
            QEvent.Type.KeyPress,
            Qt.Key.Key_A,
            Qt.KeyboardModifier.NoModifier,
            "a",
        )
        with patch.object(window, "_show_system_menu") as mock_menu:
            window.keyPressEvent(event)
        mock_menu.assert_not_called()

    def test_context_rejecting_mod_lock_still_builds(self, qtbot: Any) -> None:
        """A ctx that refuses 'mod_lock_service' must not break init."""
        from gui.composition_root import create_application_context

        class _RejectingCtx:
            """Proxy delegating reads but refusing item assignment."""

            def __init__(self, inner: Any) -> None:
                self._inner = inner

            def __getattr__(self, name: str) -> Any:
                return getattr(self._inner, name)

            def __setitem__(self, key: Any, value: Any) -> None:
                raise RuntimeError("read-only")

        ctx = _RejectingCtx(create_application_context())
        with (
            patch(
                "gui.server_browser.server_browser_tab.ServerBrowserTab"
                ".setup_auto_refresh",
                lambda *_: None,
            ),
            patch(
                "gui.server_browser.controller"
                ".server_browser_controller.ServerBrowserController"
                ".refresh_servers",
                lambda *a, **kw: None,
            ),
        ):
            w = MainWindow(ctx=ctx)
        qtbot.addWidget(w)
