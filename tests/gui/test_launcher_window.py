from __future__ import annotations

import asyncio
import contextlib
import shutil
import tempfile
from collections.abc import Generator
from pathlib import Path
from typing import Any, cast
from unittest.mock import AsyncMock, MagicMock, create_autospec, patch

import pytest
from PyQt6.QtCore import QObject, Qt, pyqtSignal
from PyQt6.QtWidgets import QMainWindow
from pytest_mock import MockerFixture

from core.controllers.launcher_controller import ILauncherController
from core.interfaces.infrastructure_interfaces import IPreferencesController
from core.interfaces.mod_management_interface import IModManagementController
from core.interfaces.steam_interfaces import ISteamIntegrationService
from gui.common import IThemeManager
from gui.main import MainWindow
from gui.server_browser import ServerBrowserTab


@pytest.fixture
def mock_container(mocker: MockerFixture) -> MagicMock:
    """
    Mocks the dependency injection container to provide MagicMocks for all resolved services.
    This is a more robust approach than mocking each service individually.
    """
    # Create a master mock for the container
    container = MagicMock()

    # Store individual mocks in a dictionary to configure them later in tests
    mocks = {
        "preferences_controller": create_autospec(
            IPreferencesController, instance=True
        ),
        "theme_manager": create_autospec(IThemeManager, instance=True),
        "launcher_controller": create_autospec(ILauncherController, instance=True),
        "steam_integration_service": create_autospec(
            ISteamIntegrationService, instance=True
        ),
        "mod_management_controller": create_autospec(
            IModManagementController, instance=True
        ),
        "server_source": MagicMock(),
        "server_manager_service": MagicMock(),
        "a2s_query_service": MagicMock(),
        "mod_metadata_provider": MagicMock(),
        "log_display_service": MagicMock(),
    }

    # Create a proper ServersCacheService mock to prevent real cache creation
    temp_cache_dir = Path(tempfile.mkdtemp(prefix="dayzqt_launcher_test_"))
    mock_servers_cache = MagicMock()
    # Store temp_dir as a public attribute to avoid protected access warning
    mock_servers_cache.temp_dir = temp_cache_dir
    mocks["servers_cache_service"] = mock_servers_cache

    # Add other service mocks
    mocks.update(
        {
            "cache_integration_service": MagicMock(),  # Add cache integration service mock
            "servers_cache_service": MagicMock(),  # Add servers cache service mock
            "mods_cache_service": MagicMock(),  # Add mods cache service mock
            "country_cache_service": MagicMock(),  # Add country cache service mock
        }
    )

    # Default behavior: resolve will return the corresponding mock from the dictionary
    # or a new MagicMock for any other requested service.
    def resolve_side_effect(name: str) -> MagicMock:
        if name not in mocks:
            # Create a generic mock for any other service to prevent None errors
            mocks[name] = MagicMock()
        return cast(MagicMock, mocks[name])

    container.resolve.side_effect = resolve_side_effect
    container.get.side_effect = resolve_side_effect

    # Preferences Controller
    class MockPrefsSignals(QObject):
        config_saved = pyqtSignal()

    mock_prefs = mocks["preferences_controller"]
    mock_prefs.signals = MockPrefsSignals()
    mock_prefs.config_saved = mock_prefs.signals.config_saved
    # Make get() return the default value passed as second argument
    mock_prefs.get.side_effect = lambda key, default=None: default

    # Theme Manager - Mock all stylesheet methods to return empty strings
    theme_mock = mocks["theme_manager"]
    # Configure all the stylesheet methods that exist in the interface
    stylesheet_methods = [
        "get_actions_widget_stylesheet",
        "get_button_stylesheet",
        "get_dialog_button_box_stylesheet",
        "get_tooltip_stylesheet",
    ]
    for method_name in stylesheet_methods:
        if hasattr(theme_mock, method_name):
            getattr(theme_mock, method_name).return_value = ""

    # Ensure theme_manager has preferences_controller attribute
    theme_mock.preferences_controller = mock_prefs

    # Add register_theme_change_callback method to mock
    theme_mock.register_theme_change_callback = MagicMock()

    # Patch the create_application_context to return our mock container
    mocker.patch(
        "gui.composition_root.create_application_context",
        return_value=container,
    )

    # Attach the mocks dict to the container mock so tests can access it
    container.mocks = mocks
    return container


@pytest.fixture
def launcher_window(
    qtbot: Any, mock_container: MagicMock, mocker: MockerFixture
) -> MainWindow:
    """Provides a MainWindow instance for testing, using the mock container."""

    # Set test mode environment variable to force temporary cache directory
    mocker.patch.dict("os.environ", {"PYTEST_CURRENT_TEST": "1"})

    # Patch safe_create_task to avoid RuntimeError in tests
    def mock_create_task(coro: Any) -> Any:
        """Mock safe_create_task to execute coroutine synchronously in tests."""
        import asyncio

        try:
            loop = asyncio.get_running_loop()
            return loop.create_task(coro)
        except RuntimeError:
            # No running loop, execute synchronously
            asyncio.run(coro)
            return None

    mocker.patch(
        "core.utils.async_helpers.safe_create_task", side_effect=mock_create_task
    )

    # Mock server data loading to prevent API calls
    # Updated path to reflect new structure (ServerManager instead of ServerDataLoader)
    mocker.patch(
        "gui.server_browser.model.server_manager.ServerManager.load_servers_from_cache",
        return_value=[],
    )

    # Get temp_cache_dir from mock_container
    temp_cache_dir = mock_container.mocks.get(
        "servers_cache_service", MagicMock()
    ).temp_dir

    # Mock the ServersCacheService constructor to prevent real cache creation
    mocker.patch(
        "core.services.cache.servers_cache_service.ServersCacheService",
        return_value=mock_container.mocks["servers_cache_service"],
    )

    # Mock the cache directory to use a temporary directory
    mocker.patch(
        "core.config.app_config.AppConfig.get_user_cache_dir",
        return_value=Path(tempfile.mkdtemp(prefix="dayzqt_launcher_test_")),
    )

    # Mock the application context creation to use our mock container
    mocker.patch(
        "gui.composition_root.create_application_context",
        return_value=mock_container,
    )

    # Instantiate MainWindow with mocked dependencies from container
    window = MainWindow(ctx=mock_container)
    qtbot.addWidget(window)
    window.show()

    # Store temp_dir for cleanup
    window._temp_cache_dir = temp_cache_dir  # type: ignore[attr-defined]

    return window


@pytest.fixture(autouse=True)
def cleanup_temp_cache() -> Generator[None, None, None]:
    """Automatically cleanup temporary cache directories after each test."""
    yield
    # Cleanup any temp directories created during tests
    temp_root = Path(tempfile.gettempdir())
    for temp_dir in temp_root.glob("dayzqt_launcher_test_*"):
        if temp_dir.is_dir():
            with contextlib.suppress(OSError, PermissionError):
                shutil.rmtree(temp_dir)


def test_config_loaded_to_ui(launcher_window: MainWindow, qtbot: Any) -> None:
    """Test that UI elements are initialized correctly, reflecting a clean config."""
    # Get the actual container from the launcher window to access mocks
    actual_container = launcher_window._ctx
    mock_prefs = actual_container.mocks[
        "preferences_controller"
    ]  # pyright: ignore[reportAttributeAccessIssue]

    # Wait for asynchronous tab initialization to complete
    qtbot.waitUntil(
        lambda: (
            hasattr(launcher_window, "tab_coordinator")
            and launcher_window.tab_coordinator is not None
        ),
        timeout=5000,  # Wait up to 5 seconds for tab initialization
    )

    # Check that preferences are accessed during UI initialization
    # The server browser tab loads various settings during setup
    assert (
        launcher_window.tab_coordinator is not None
    ), "Tab coordinator should be initialized"
    server_browser_tab = launcher_window.tab_coordinator.get_server_browser_tab()
    assert server_browser_tab is not None, "Server browser tab should be initialized"

    # Search fields should be empty by default
    assert server_browser_tab.server_search_widget.server_ip_edit.text() == ""

    # Verify that server cache settings were loaded (this happens during tab initialization)
    mock_prefs.get.assert_any_call("server_cache_enabled", True)


def test_launch_button_disabled_when_no_server_selected(
    launcher_window: MainWindow, qtbot: Any
) -> None:
    """Test that the action button is disabled when no server is selected."""
    # Wait for the asynchronous tab initialization to complete
    qtbot.waitUntil(
        lambda: (
            hasattr(launcher_window, "tab_coordinator")
            and launcher_window.tab_coordinator is not None
        ),
        timeout=5000,  # Wait up to 5 seconds for tab initialization
    )

    # Now get the server browser tab
    server_browser_tab = cast(ServerBrowserTab, launcher_window.tabs.widget(0))
    assert isinstance(
        server_browser_tab, ServerBrowserTab
    ), f"Expected ServerBrowserTab, got {type(server_browser_tab)}"

    action_button = server_browser_tab.mods_panel.action_button

    # Initially, no server is selected, so the action button should be disabled
    assert not action_button.isEnabled()

    # Simulate click on the action button (should do nothing)
    qtbot.mouseClick(action_button, Qt.MouseButton.LeftButton)

    # No warning dialog should appear because the button is disabled
    # and click is ignored by Qt logic
    # But we can verify the disabled state which is the correct behavior now


class TestOnSettingsClicked:
    """Tests for MainWindow.on_settings_clicked delegation."""

    def test_delegates_to_settings_applier(
        self, launcher_window: MainWindow, qtbot: Any
    ) -> None:
        with patch.object(
            launcher_window._settings_applier, "on_settings_clicked"
        ) as mock_on:
            launcher_window.on_settings_clicked()
            mock_on.assert_called_once_with(
                launcher_window, launcher_window.tab_coordinator
            )


class TestOnVerifyFilesClicked:
    """Tests for MainWindow.on_verify_files_clicked delegation."""

    def test_delegates_to_verification_handler(
        self, launcher_window: MainWindow, qtbot: Any
    ) -> None:
        with patch.object(
            launcher_window._verification_handler,
            "on_verify_files_clicked",
        ) as mock_on:
            launcher_window.on_verify_files_clicked()
            mock_on.assert_called_once_with(launcher_window)


class TestOnStopDayzClicked:
    """Tests for MainWindow.on_stop_dayz_clicked delegation."""

    def test_delegates_to_process_handler(
        self, launcher_window: MainWindow, qtbot: Any
    ) -> None:
        with patch.object(
            launcher_window._process_handler, "on_stop_dayz_clicked"
        ) as mock_on:
            launcher_window.on_stop_dayz_clicked()
            mock_on.assert_called_once_with(launcher_window)


class TestOnForceUpdateModsClicked:
    """Tests for MainWindow.on_force_update_mods_clicked delegation."""

    def test_delegates_to_mod_operations_handler(
        self, launcher_window: MainWindow, qtbot: Any
    ) -> None:
        with patch.object(
            launcher_window._mod_operations_handler,
            "on_force_update_mods_clicked",
        ) as mock_on:
            launcher_window.on_force_update_mods_clicked()
            mock_on.assert_called_once_with(launcher_window)


class TestOnRemoveAcfEntryClicked:
    """Tests for MainWindow.on_remove_acf_entry_clicked delegation."""

    def test_delegates_to_acf_handler(
        self, launcher_window: MainWindow, qtbot: Any
    ) -> None:
        with patch.object(
            launcher_window._acf_handler, "on_remove_acf_entry_clicked"
        ) as mock_on:
            launcher_window.on_remove_acf_entry_clicked()
            mock_on.assert_called_once_with(launcher_window)


class TestOnCleanUnavailableModsClicked:
    """Tests for MainWindow.on_clean_unused_mods_clicked delegation."""

    def test_delegates_to_mod_operations_handler(
        self, launcher_window: MainWindow, qtbot: Any
    ) -> None:
        with patch.object(
            launcher_window._mod_operations_handler,
            "on_clean_unused_mods_clicked",
        ) as mock_on:
            launcher_window.on_clean_unused_mods_clicked()
            mock_on.assert_called_once_with(launcher_window)


class TestOnThemeChanged:
    """Tests for MainWindow.on_theme_changed delegation."""

    def test_delegates_to_settings_applier(
        self, launcher_window: MainWindow, qtbot: Any
    ) -> None:
        with patch.object(
            launcher_window._settings_applier, "on_theme_changed"
        ) as mock_on:
            launcher_window.on_theme_changed("Dark")
            mock_on.assert_called_once_with("Dark")


class TestOnToggleConsoleTab:
    """Tests for MainWindow.on_toggle_console_tab."""

    def test_sets_preference_and_saves(
        self, launcher_window: MainWindow, qtbot: Any
    ) -> None:
        mock_prefs = launcher_window._ctx.mocks["preferences_controller"]
        mock_prefs.get.return_value = True

        launcher_window.on_toggle_console_tab(True)

        mock_prefs.set.assert_any_call("show_console_tab", True)
        mock_prefs.save_config.assert_called_once()

    def test_flushes_buffered_logs_when_shown(
        self, launcher_window: MainWindow, qtbot: Any
    ) -> None:
        mock_prefs = launcher_window._ctx.mocks["preferences_controller"]
        mock_prefs.get.return_value = True

        with (
            patch.object(
                launcher_window.tab_coordinator, "toggle_console_tab_visibility"
            ),
            patch.object(launcher_window, "_flush_log_queue") as mock_flush,
        ):
            launcher_window.on_toggle_console_tab(True)
            mock_flush.assert_called_once()

            mock_flush.reset_mock()
            launcher_window.on_toggle_console_tab(False)
            mock_flush.assert_not_called()

    def test_calls_tab_coordinator_when_available(
        self, launcher_window: MainWindow, qtbot: Any
    ) -> None:
        mock_prefs = launcher_window._ctx.mocks["preferences_controller"]
        mock_prefs.get.return_value = True

        with patch.object(
            launcher_window.tab_coordinator,
            "toggle_console_tab_visibility",
        ) as mock_toggle:
            launcher_window.on_toggle_console_tab(False)
            mock_toggle.assert_called_once_with(launcher_window.tabs, False)


class TestOnExitClicked:
    """Tests for MainWindow.on_exit_clicked."""

    def test_close_called(self, launcher_window: MainWindow, qtbot: Any) -> None:
        with patch.object(launcher_window, "close") as mock_close:
            launcher_window.on_exit_clicked()
            mock_close.assert_called_once()


class TestAppendLog:
    """Tests for MainWindow.append_log and _append_log."""

    def test_append_log_buffers_when_no_console(
        self, launcher_window: MainWindow, qtbot: Any
    ) -> None:
        """Messages are buffered when no ConsoleWidget is found in tabs."""
        # Clear tabs so there's no ConsoleWidget

        # Replace all existing tabs with dummy widgets
        while launcher_window.tabs.count() > 0:
            launcher_window.tabs.removeTab(0)
        launcher_window._log_queue.clear()
        launcher_window.append_log("test buffered message")
        assert "test buffered message" in launcher_window._log_queue

    def test_flush_log_queue_delivers_to_console(
        self, launcher_window: MainWindow, qtbot: Any
    ) -> None:
        """_flush_log_queue delivers buffered messages to a ConsoleWidget."""
        from gui.common.console_widget import ConsoleWidget

        # Find the existing ConsoleWidget in the tab bar (if any)
        console = None
        for i in range(launcher_window.tabs.count()):
            widget = launcher_window.tabs.widget(i)
            if isinstance(widget, ConsoleWidget):
                console = widget
                break

        if console is None:
            pytest.skip("No ConsoleWidget available in tabs")

        # Replace append_log with a mock to capture calls
        with patch.object(console, "append_log") as mock_append:
            launcher_window._log_queue.append("buffered msg 1")
            launcher_window._log_queue.append("buffered msg 2")

            launcher_window._flush_log_queue()

            assert len(launcher_window._log_queue) == 0
            mock_append.assert_any_call("buffered msg 1")
            mock_append.assert_any_call("buffered msg 2")

    def test_flush_log_queue_empty_noop(
        self, launcher_window: MainWindow, qtbot: Any
    ) -> None:
        launcher_window._log_queue.clear()
        launcher_window._flush_log_queue()
        assert len(launcher_window._log_queue) == 0


class TestCloseEvent:
    """Tests for MainWindow.closeEvent."""

    def test_close_event_saves_geometry_and_accepts(
        self, launcher_window: MainWindow, qtbot: Any
    ) -> None:
        event = MagicMock()
        with patch.object(launcher_window._geometry_manager, "save") as mock_save:
            launcher_window.closeEvent(event)
            mock_save.assert_called_once_with(launcher_window)
        event.accept.assert_called_once()

    def test_close_event_continues_on_geometry_error(
        self, launcher_window: MainWindow, qtbot: Any
    ) -> None:
        event = MagicMock()
        with patch.object(
            launcher_window._geometry_manager,
            "save",
            side_effect=OSError("disk full"),
        ):
            launcher_window.closeEvent(event)
        event.accept.assert_called_once()

    def test_close_event_schedules_async_shutdown_when_loop_running(
        self, launcher_window: MainWindow, qtbot: Any
    ) -> None:
        """With a running loop, closeEvent ignores the event and schedules shutdown."""
        event = MagicMock()

        shutdown_service = MagicMock()
        shutdown_service.shutdown_application_async = AsyncMock()
        launcher_window._ctx.mocks["shutdown_service"] = shutdown_service

        async def drive() -> None:
            async def _run() -> None:
                launcher_window.closeEvent(event)
                event.ignore.assert_called_once()
                event.accept.assert_not_called()
                assert launcher_window._shutdown_started
                pending = [
                    task
                    for task in asyncio.all_tasks()
                    if task is not asyncio.current_task()
                ]
                if pending:
                    await asyncio.gather(*pending)
                shutdown_service.shutdown_application_async.assert_awaited_once()

            await _run()

        asyncio.run(drive())
        assert launcher_window._shutdown_started


class TestMouseEvent:
    """Tests for MainWindow mouse event handlers."""

    def test_mouse_press_event_forwards_to_resize_handler(
        self, launcher_window: MainWindow, qtbot: Any
    ) -> None:
        from PyQt6.QtGui import QMouseEvent

        event = MagicMock(spec=QMouseEvent)
        launcher_window._resize_handler.handle_mouse_press = MagicMock(  # type: ignore
            return_value=True
        )
        with patch.object(QMainWindow, "mousePressEvent"):
            launcher_window.mousePressEvent(event)
            launcher_window._resize_handler.handle_mouse_press.assert_called_once_with(
                event
            )

    def test_mouse_move_event_forwards_to_resize_handler(
        self, launcher_window: MainWindow, qtbot: Any
    ) -> None:
        from PyQt6.QtGui import QMouseEvent

        event = MagicMock(spec=QMouseEvent)
        launcher_window._resize_handler.handle_mouse_move = MagicMock(return_value=True)  # type: ignore
        with patch.object(QMainWindow, "mouseMoveEvent"):
            launcher_window.mouseMoveEvent(event)
            launcher_window._resize_handler.handle_mouse_move.assert_called_once_with(
                event
            )

    def test_leave_event_forwards_to_resize_handler(
        self, launcher_window: MainWindow, qtbot: Any
    ) -> None:
        from PyQt6.QtCore import QEvent

        event = MagicMock(spec=QEvent)
        launcher_window._resize_handler.handle_leave = MagicMock()  # type: ignore
        with patch.object(QMainWindow, "leaveEvent"):
            launcher_window.leaveEvent(event)
            launcher_window._resize_handler.handle_leave.assert_called_once_with(event)

    def test_mouse_release_event_forwards_to_resize_handler(
        self, launcher_window: MainWindow, qtbot: Any
    ) -> None:
        from PyQt6.QtGui import QMouseEvent

        event = MagicMock(spec=QMouseEvent)
        launcher_window._resize_handler.handle_mouse_release = MagicMock(  # type: ignore
            return_value=True
        )
        with patch.object(QMainWindow, "mouseReleaseEvent"):
            launcher_window.mouseReleaseEvent(event)
            launcher_window._resize_handler.handle_mouse_release.assert_called_once_with(
                event
            )


class TestEventHandling:
    """Tests for MainWindow event/filter methods."""

    def test_event_filter_returns_false_for_non_resize_event(
        self, launcher_window: MainWindow, qtbot: Any
    ) -> None:
        from PyQt6.QtCore import QEvent, QObject

        obj = QObject()
        event = MagicMock(spec=QEvent)
        launcher_window._resize_handler.event_filter = MagicMock(return_value=False)  # type: ignore
        with patch.object(QMainWindow, "eventFilter") as mock_super:
            mock_super.return_value = False
            result = launcher_window.eventFilter(obj, event)
            assert result is False

    def test_event_filter_returns_true_for_resize_event(
        self, launcher_window: MainWindow, qtbot: Any
    ) -> None:
        from PyQt6.QtCore import QEvent, QObject

        obj = QObject()
        event = MagicMock(spec=QEvent)
        launcher_window._resize_handler.event_filter = MagicMock(return_value=True)  # type: ignore
        result = launcher_window.eventFilter(obj, event)
        assert result is True

    def test_change_event_window_state_triggers_handler(
        self, launcher_window: MainWindow, qtbot: Any
    ) -> None:
        from PyQt6.QtCore import QEvent

        event = MagicMock(spec=QEvent)
        event.type.return_value = QEvent.Type.WindowStateChange
        launcher_window._resize_handler.on_window_state_changed = MagicMock()  # type: ignore
        with patch.object(QMainWindow, "changeEvent"):
            launcher_window.changeEvent(event)
            launcher_window._resize_handler.on_window_state_changed.assert_called_once_with(
                launcher_window.windowState()
            )


class TestLogInitialStatus:
    """Tests for MainWindow initial status logging."""

    def test_log_initial_status_schedules_timer(
        self, launcher_window: MainWindow, qtbot: Any
    ) -> None:
        with patch("gui.main.main_window.single_shot") as mock_single_shot:
            launcher_window._log_initial_status()
            mock_single_shot.assert_called_once()

    def test_schedule_log_initial_status_aborts_after_max_attempts(
        self, launcher_window: MainWindow, qtbot: Any
    ) -> None:
        from gui.main.main_window import LOG_STATUS_MAX_ATTEMPTS

        launcher_window._log_status_attempts = LOG_STATUS_MAX_ATTEMPTS
        with patch("gui.common.background_tasks.schedule_and_track") as mock_schedule:
            launcher_window._schedule_log_initial_status()
            mock_schedule.assert_not_called()

    def test_schedule_log_initial_status_schedules_coro(
        self, launcher_window: MainWindow, qtbot: Any
    ) -> None:
        launcher_window._log_status_attempts = 0
        with patch("gui.main.main_window.schedule_and_track") as mock_schedule:
            launcher_window._schedule_log_initial_status()
            mock_schedule.assert_called_once()

    def test_schedule_log_initial_status_retries_on_runtime_error(
        self, launcher_window: MainWindow, qtbot: Any
    ) -> None:
        launcher_window._log_status_attempts = 0
        with (
            patch(
                "gui.main.main_window.schedule_and_track",
                side_effect=RuntimeError("no loop"),
            ),
            patch("gui.main.main_window.single_shot") as mock_single_shot,
        ):
            launcher_window._schedule_log_initial_status()
            mock_single_shot.assert_called_once()

    def test_async_log_initial_status_connected(
        self, launcher_window: MainWindow, qtbot: Any
    ) -> None:
        async def mock_connected() -> bool:
            return True

        launcher_window.steam_integration_service.is_steam_connected = mock_connected  # type: ignore
        asyncio.run(launcher_window._async_log_initial_status())

    def test_async_log_initial_status_disconnected(
        self, launcher_window: MainWindow, qtbot: Any
    ) -> None:
        async def mock_connected() -> bool:
            return False

        launcher_window.steam_integration_service.is_steam_connected = mock_connected  # type: ignore
        asyncio.run(launcher_window._async_log_initial_status())

    def test_async_log_initial_status_handles_oserror(
        self, launcher_window: MainWindow, qtbot: Any
    ) -> None:
        async def mock_connected() -> bool:
            raise OSError("network down")

        launcher_window.steam_integration_service.is_steam_connected = mock_connected  # type: ignore
        asyncio.run(launcher_window._async_log_initial_status())
