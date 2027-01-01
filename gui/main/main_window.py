"""Main window module for DayZQt primary interface.

This module provides the main application window with tabbed interface for server
browsing, mod management, and console output. Uses component-based architecture
with explicit dependency injection via ApplicationContext.

Features:
    - Multi-tab interface (server browser, mod management, console).
    - Real-time status monitoring.
    - Theme support (Dark, Light, Native).
    - Modular settings system.
"""

import asyncio
import contextlib
import datetime
from pathlib import Path
from typing import TYPE_CHECKING, Any

from PyQt6.QtCore import Qt, QThreadPool
from PyQt6.QtCore import pyqtSlot as Slot  # pylint: disable=no-name-in-module
from PyQt6.QtGui import QIcon  # pylint: disable=no-name-in-module
from PyQt6.QtWidgets import (
    QFileDialog,
    QLabel,  # pylint: disable=no-name-in-module
    QMainWindow,
    QStatusBar,
    QTabWidget,
    QVBoxLayout,
    QWidget,
)

from core.config.default_config import DefaultConfig
from core.controllers.launcher_controller import ILauncherController
from core.i18n import _
from core.interfaces.infrastructure_interfaces import (
    IExternalLinkService,
    IPreferencesController,
    IServerManagerService,
)
from core.interfaces.mod_interfaces import IModMetadataProvider
from core.interfaces.mod_management_interface import IModManagementController
from core.interfaces.server_interfaces import IA2SQueryService, IServerSource
from core.interfaces.steam_interfaces import ISteamIntegrationService
from core.services.infra.connectivity_diagnostics import (
    ConnectivityDiagnostics,
)
from core.utils.dayz_log_analyzer import translate_signature
from core.utils.safe_logging import get_safe_logger
from gui.common.background_tasks import schedule_and_track
from gui.common.background_worker import ThreadMonitor
from gui.common.constants import UIConstants
from gui.common.custom_title_bar import TitleBarController
from gui.common.dialog_factory import DialogFactory
from gui.common.gui_thread_safe import gui_thread_safe, single_shot
from gui.common.workers import GenericWorker
from gui.main.log_display_service import LogDisplayService
from gui.main.main_window_components.frameless_events import FramelessEventsMixin
from gui.main.main_window_components.log_sink import LogSink
from gui.main.main_window_components.main import (
    MenuBarManager,
    StatusBarManager,
    TabCoordinator,
    ThemeController,
)
from gui.main.main_window_operations import (
    AcfManagementHandler,
    AcfRepairHandler,
    ConnectivityHandler,
    GameVerificationHandler,
    KeyboardShortcutHandler,
    ModOperationsHandler,
    ProcessManagementHandler,
    ServerSourceHandler,
    SettingsApplier,
    ShutdownHandler,
)
from gui.main.system_menu import SystemMenuController
from gui.main.window_geometry_manager import WindowGeometryManager
from gui.main.window_resize_handler import WindowResizeHandler
from gui.theming.theme_manager import IThemeManager

if TYPE_CHECKING:
    from core.interfaces.infrastructure_interfaces import IShutdownService
    from core.interfaces.mod_interfaces import ICacheManagerService, IModLockService

# Create a module-level logger with safe sanitization
logger = get_safe_logger(__name__)

# Maximum retries for the deferred initial-status log before giving up
LOG_STATUS_MAX_ATTEMPTS = 10


def get_window_icon() -> QIcon:
    """Get the application window icon from embedded resources or theme.

    Returns:
        QIcon instance for the application window icon.

    """
    from pathlib import Path

    icon_path = Path(__file__).parent.parent / "resources" / "images" / "dayzqt_512.png"
    if icon_path.exists():
        return QIcon(str(icon_path))
    return QIcon.fromTheme("applications-games")


class MainWindow(  # pyright: ignore[reportIncompatibleMethodOverride]
    FramelessEventsMixin, QMainWindow
):  # pylint: disable=too-many-instance-attributes
    """Main application window for DayZQt with tabbed interface.

    Provides the primary user interface for DayZQt including server browsing,
    mod management, and console output. Uses component managers for status
    bar, menu bar, tabs, and theme coordination.

    Args:
        ctx: Application context for dependency injection.
        steam_integration_service: Optional Steam integration service.
        external_link_service: Optional external link service.
        server_source: Optional server data source.
        server_manager_service: Optional server manager service.
        preferences_controller: Optional preferences controller.
        a2s_query_service: Optional A2S query service.
        mod_metadata_provider: Optional mod metadata provider.
        launcher_controller: Optional launcher controller.
        theme_manager: Optional theme manager.
        mod_management_controller: Optional mod management controller.
        **kwargs: Additional keyword arguments for QMainWindow.

    """

    def __init__(
        self,
        ctx: Any,
        steam_integration_service: ISteamIntegrationService | None = None,
        external_link_service: IExternalLinkService | None = None,
        server_source: IServerSource | None = None,
        server_manager_service: IServerManagerService | None = None,
        preferences_controller: IPreferencesController | None = None,
        a2s_query_service: IA2SQueryService | None = None,
        mod_metadata_provider: IModMetadataProvider | None = None,
        launcher_controller: ILauncherController | None = None,
        theme_manager: IThemeManager | None = None,
        mod_management_controller: IModManagementController | None = None,
        **kwargs: Any,
    ) -> None:
        """Initialize the MainWindow."""
        super().__init__(**kwargs)
        self._apply_window_defaults()
        # Region internal attributes
        self._ctx = ctx
        self._shutdown_started: bool = False
        self._shutdown_completed: bool = False
        self._diagnostic_report_busy: bool = False
        # Endregion

        self._resolve_core_services(
            steam_integration_service=steam_integration_service,
            external_link_service=external_link_service,
            server_source=server_source,
            server_manager_service=server_manager_service,
            preferences_controller=preferences_controller,
            a2s_query_service=a2s_query_service,
            mod_metadata_provider=mod_metadata_provider,
            launcher_controller=launcher_controller,
            theme_manager=theme_manager,
            mod_management_controller=mod_management_controller,
        )

        self._init_internal_state()

        self._initialize_services()

        # Ensure all required services are available
        assert (
            self.steam_integration_service is not None
        ), "steam_integration_service is required"
        assert (
            self.preferences_controller is not None
        ), "preferences_controller is required"
        assert self.theme_manager is not None, "theme_manager is required"
        assert self.launcher_controller is not None, "launcher_controller is required"
        assert (
            self.mod_management_controller is not None
        ), "mod_management_controller is required"

        self._create_menu_and_theme_controllers()
        self._connect_menu_handlers()

        # Initialize UI
        self.tabs: QTabWidget
        self._status_bar: QStatusBar
        self._cached_steam_library_paths: list[Path] | None = None

        # Restore saved geometry BEFORE building the UI so that the
        # FramelessWindowHint setup and centering logic in _setup_ui do not
        # overwrite it.
        self._geometry_manager = WindowGeometryManager(self.preferences_controller)
        self._geometry_manager.restore(self)

        self._setup_ui()
        self._setup_main_content()

        self._create_settings_handlers()

        self._finish_initialization()

    def _apply_window_defaults(self) -> None:
        """Apply the default title, icon, and window geometry."""
        self.setWindowTitle(_("DayZQt (Beta)"))
        self.setWindowIcon(get_window_icon())
        self.setMinimumSize(
            DefaultConfig.MAIN_WINDOW_MIN_WIDTH, DefaultConfig.MAIN_WINDOW_MIN_HEIGHT
        )

        # Set default window size from DefaultConfig
        self.resize(DefaultConfig.MAIN_WINDOW_WIDTH, DefaultConfig.MAIN_WINDOW_HEIGHT)

    def _resolve_core_services(
        self,
        steam_integration_service: ISteamIntegrationService | None = None,
        external_link_service: IExternalLinkService | None = None,
        server_source: IServerSource | None = None,
        server_manager_service: IServerManagerService | None = None,
        preferences_controller: IPreferencesController | None = None,
        a2s_query_service: IA2SQueryService | None = None,
        mod_metadata_provider: IModMetadataProvider | None = None,
        launcher_controller: ILauncherController | None = None,
        theme_manager: IThemeManager | None = None,
        mod_management_controller: IModManagementController | None = None,
    ) -> None:
        """Resolve injected services, falling back to the application context."""
        # Resolve core services from context.
        self.steam_integration_service = steam_integration_service or self._ctx.get(
            "steam_integration_service"
        )
        self.external_link_service = external_link_service or self._ctx.get(
            "external_link_service"
        )
        self.server_source = server_source or self._ctx.get("server_source")
        self.server_manager_service = server_manager_service or self._ctx.get(
            "server_manager_service"
        )
        self.preferences_controller = preferences_controller or self._ctx.get(
            "preferences_controller"
        )
        self.a2s_query_service = a2s_query_service or self._ctx.get("a2s_query_service")
        self.mod_metadata_provider = mod_metadata_provider or self._ctx.get(
            "mod_metadata_provider"
        )
        self.launcher_controller = launcher_controller or self._ctx.get(
            "launcher_controller"
        )
        self.theme_manager = theme_manager or self._ctx.get("theme_manager")
        self.mod_management_controller = mod_management_controller or self._ctx.get(
            "mod_management_controller"
        )
        if self.mod_management_controller is not None:
            from gui.common.message_box_utils import show_critical

            signals = getattr(self.mod_management_controller, "signals", None)
            if signals is not None:
                signals.error_occurred.connect(show_critical)
        threadpool: QThreadPool | None = QThreadPool.globalInstance()
        self.threadpool = threadpool
        assert self.threadpool is not None, "Global thread pool should never be None"

    def _init_internal_state(self) -> None:
        """Initialize internal state, handlers, and the status bar manager."""
        # Log sink buffers messages until the console tab exists; the
        # shared list keeps ``self._log_queue`` readable/writable for
        # callers and tests.
        self._log_sink = LogSink(lambda: getattr(self, "tabs", None))
        self._log_queue: list[str] = self._log_sink.queue
        # Shutdown orchestration (async loop vs synchronous fallback).
        self._shutdown_handler = ShutdownHandler(self)
        # Counter for bounded retry of the deferred Steam-status log
        self._log_status_attempts: int = 0

        # Custom title bar flag (initialized in _setup_ui)
        self._use_custom_title_bar: bool = False

        # Last known Steam services reachability (None until first check);
        # drives the offline banner and Steam-dependent actions.
        self._services_available: bool | None = None

        # Window resize handler for custom title bar functionality
        self._resize_handler = WindowResizeHandler(self)

        # System menu (Alt+Space) for frameless windows
        self._system_menu_controller = SystemMenuController(self)

        # Flag set by WindowGeometryManager.restore when a saved geometry is
        # applied, used to avoid re-centering the window on top of it.
        self._geometry_restored = False

        # Tab coordinator is created in _setup_main_content, after the UI shell exists
        self.tab_coordinator: TabCoordinator | None = None

        # Status bar manager — created early so _initialize_services() can
        # pass it to handlers. setup_status_bar() is called later in _setup_ui().
        self.thread_monitor = ThreadMonitor()
        self.status_bar_manager: StatusBarManager = StatusBarManager(
            self.steam_integration_service,
            thread_monitor=self.thread_monitor,
            servers_cache_service=getattr(self, "servers_cache_service", None),
        )
        self.status_bar_manager.setParent(self)

        # Connectivity diagnostics for enriched degraded-state feedback
        self._connectivity_diagnostics = ConnectivityDiagnostics()
        self._connectivity_handler = ConnectivityHandler(
            self._connectivity_diagnostics, self
        )

    def _create_menu_and_theme_controllers(self) -> None:
        """Create the menu bar and theme component managers."""
        # Initialize components using composition
        self.menu_bar_manager: MenuBarManager = MenuBarManager(
            self.preferences_controller
        )
        self.theme_controller: ThemeController = ThemeController(
            self.theme_manager, self.preferences_controller
        )

    def _connect_menu_handlers(self) -> None:
        """Connect menu actions to their window handlers."""
        # Connect menu handlers
        self.menu_bar_manager.connect_settings_handler(self.on_settings_clicked)
        self.menu_bar_manager.connect_verify_files_handler(self.on_verify_files_clicked)
        self.menu_bar_manager.connect_kill_dayz_handler(self.on_stop_dayz_clicked)
        self.menu_bar_manager.connect_force_update_mods_handler(
            lambda: self._mod_operations_handler.on_force_update_mods_clicked(self)
        )
        self.menu_bar_manager.connect_clean_unused_mods_handler(
            lambda: self._mod_operations_handler.on_clean_unused_mods_clicked(self)
        )
        self.menu_bar_manager.connect_remove_acf_entry_handler(
            lambda: self._acf_handler.on_remove_acf_entry_clicked(self)
        )
        self.menu_bar_manager.connect_repair_acf_handler(
            lambda: self._acf_repair_handler.on_repair_acf_clicked(self)
        )
        self.menu_bar_manager.connect_toggle_console_tab_handler(
            self.on_toggle_console_tab
        )
        self.menu_bar_manager.connect_theme_change_handler(self.on_theme_changed)
        self.menu_bar_manager.connect_about_handler(self.on_about_clicked)
        self.menu_bar_manager.connect_keyboard_shortcuts_handler(
            self.on_keyboard_shortcuts_clicked
        )
        self.menu_bar_manager.connect_diagnostic_report_handler(
            self.on_save_diagnostic_report
        )
        self.menu_bar_manager.connect_crash_diagnostic_handler(
            self.on_crash_diagnostic_clicked
        )
        self.menu_bar_manager.connect_exit_handler(self.on_exit_clicked)
        self.menu_bar_manager.connect_recent_servers_provider(
            self._get_recent_server_entries
        )
        self.menu_bar_manager.connect_reconnect_handler(
            self._on_reconnect_recent_server
        )
        self.menu_bar_manager.connect_clear_recent_handler(
            self._on_clear_recent_history
        )

    def _get_recent_server_entries(self) -> list[tuple[str, str]]:
        """List recent servers as (identity, label) pairs for the Recent menu."""
        store = self._ctx.get_initialized("recent_visits_store")
        if store is None:
            return []
        try:
            ids = store.list_recent_ids()[:8]
        except OSError:
            return []
        entries: list[tuple[str, str]] = []
        for server_id in ids:
            record = store.get_record(server_id)
            name = str((record or {}).get("name") or "").strip()
            entries.append((server_id, name or self._recent_fallback_label(server_id)))
        return entries

    @staticmethod
    def _recent_fallback_label(server_id: str) -> str:
        """Return a readable ``ip:port`` label when no server name is stored."""
        candidate = server_id
        for prefix in ("steam_", "dzsa_"):
            if candidate.startswith(prefix):
                candidate = candidate[len(prefix) :]
                break
        if "_" in candidate:
            ip, _, port = candidate.rpartition("_")
            if "." in ip and port.isdigit():
                return f"{ip}:{port}"
        return server_id

    def _on_reconnect_recent_server(self, server_id: str) -> None:
        """Reconnect to a server picked from the Recent menu."""
        if self.tab_coordinator is None:
            return
        tab = self.tab_coordinator.get_server_browser_tab()
        if tab is None:
            return
        # The Recent menu is global: bring the Server Browser tab forward
        # so the selection is actually visible to the user.
        index = self.tabs.indexOf(tab)
        if index != -1:
            self.tabs.setCurrentIndex(index)
        tab.reconnect_to_server(server_id)

    def _on_clear_recent_history(self) -> None:
        """Clear the recent servers history from the Recent menu."""
        if self.tab_coordinator is None:
            return
        tab = self.tab_coordinator.get_server_browser_tab()
        if tab is not None:
            tab.clear_recent_history()

    def _create_settings_handlers(self) -> None:
        """Create the server-source and settings-applier handlers."""
        # Record the source the browser was built with so the first change
        # made in Settings is detected and applied at runtime.
        if self.preferences_controller.get("_previous_server_source", None) is None:
            self.preferences_controller.set(
                "_previous_server_source",
                self.preferences_controller.get(
                    "server_source", DefaultConfig.SERVER_SOURCE
                ),
            )

        # Initialize server source handler (needs tab_coordinator)
        self._server_source_handler = ServerSourceHandler(
            preferences_controller=self.preferences_controller,
            tab_coordinator=self.tab_coordinator,
            append_log=self.append_log,
            server_source_factory=self._ctx.get("server_source_factory"),
        )

        # Initialize settings applier (needs menu_bar_manager)
        self._settings_applier = SettingsApplier(
            preferences_controller=self.preferences_controller,
            theme_manager=self.theme_manager,
            menu_bar_manager=self.menu_bar_manager,
            append_log=self.append_log,
            server_source_factory=self._ctx.get("server_source_factory"),
            ctx=self._ctx,
        )

    def _finish_initialization(self) -> None:
        """Apply the initial theme, shortcuts, and tab order."""
        # Apply initial theme
        self.theme_controller.apply_initial_theme()

        # Setup keyboard shortcuts
        self._keyboard_shortcut_handler = KeyboardShortcutHandler(self)
        self._keyboard_shortcut_handler.setup()

        # Setup keyboard-accessible tab order
        self._setup_tab_order()

    def _setup_tab_order(self) -> None:
        """Define the keyboard tab order for the main window.

        Follows the visual reading order: title bar / menu bar, then tabs,
        then status bar. Icon-only buttons in the custom title bar receive
        accessible names for screen readers.
        """
        if self._use_custom_title_bar:
            title_bar_controller = getattr(self, "_title_bar_controller", None)
            if title_bar_controller is not None:
                custom_title_bar = title_bar_controller.get_custom_title_bar()
                if custom_title_bar is not None:
                    minimize_button = getattr(custom_title_bar, "minimize_button", None)
                    maximize_button = getattr(custom_title_bar, "maximize_button", None)
                    close_button = getattr(custom_title_bar, "close_button", None)
                    menu_bar = self.menuBar()
                    if (
                        minimize_button is not None
                        and menu_bar is not None
                        and maximize_button is not None
                        and close_button is not None
                    ):
                        QWidget.setTabOrder(minimize_button, maximize_button)
                        QWidget.setTabOrder(maximize_button, close_button)
                        QWidget.setTabOrder(close_button, menu_bar)
                    if menu_bar is not None and hasattr(self, "tabs"):
                        QWidget.setTabOrder(menu_bar, self.tabs)
                    if hasattr(self, "tabs"):
                        status_bar = getattr(self, "_status_bar", None)
                        if status_bar is not None:
                            QWidget.setTabOrder(self.tabs, status_bar)
                    if minimize_button is not None:
                        minimize_button.setAccessibleName(_("Minimize"))
                    if maximize_button is not None:
                        maximize_button.setAccessibleName(_("Maximize"))
                    if close_button is not None:
                        close_button.setAccessibleName(_("Close"))
                    return
        menu_bar = self.menuBar()
        if menu_bar is not None and hasattr(self, "tabs"):
            QWidget.setTabOrder(menu_bar, self.tabs)
        if hasattr(self, "tabs"):
            status_bar = getattr(self, "_status_bar", None)
            if status_bar is not None:
                QWidget.setTabOrder(self.tabs, status_bar)

    def _initialize_services(self) -> None:
        """Initialize all required services with dependency injection."""
        # Core services were already resolved in __init__ via
        # ``param or self._ctx.get(...)``; only the remaining services are
        # resolved here.

        # Initialize services that don't support injection yet
        self.log_display_service = LogDisplayService(self)
        # cache_manager_service is now injected via DI from composition_root
        self.cache_manager_service: ICacheManagerService = self._ctx.get(
            "cache_manager_service"
        )
        with contextlib.suppress(Exception):
            self.status_bar_manager.servers_cache_service = self._ctx.get(
                "servers_cache_service"
            )
        self.mod_lock_service: IModLockService = self._ctx.get("mod_lock_service")
        self.gui_bridge_service = self._ctx.get("gui_bridge_service")
        self.mod_business_logic_service = self._ctx.get("mod_business_logic_service")
        self.acf_manager = self._ctx.get("acf_manager")
        self.application_context = self._ctx

        # Initialize operation handlers
        self._mod_operations_handler = ModOperationsHandler(
            mod_management_controller=self.mod_management_controller,
            mod_lock_service=self.mod_lock_service,
            append_log=self.append_log,
            gui_bridge_service=self.gui_bridge_service,
            async_runtime=self._ctx.get("async_runtime"),
            mod_management_facade=self._ctx.get("mod_management_facade"),
            mod_metadata_provider=self.mod_metadata_provider,
            mod_business_logic_service=self.mod_business_logic_service,
            cache_manager_service=self.cache_manager_service,
            status_bar_manager=self.status_bar_manager,
            application_context=self.application_context,
            theme_manager=self.theme_manager,
            preferences_controller=self.preferences_controller,
            force_update_service=self._ctx.get("force_update_service"),
            steam_integration_service=self.steam_integration_service,
            launcher_controller=self.launcher_controller,
        )
        self._acf_handler = AcfManagementHandler(
            mod_lock_service=self.mod_lock_service,
            append_log=self.append_log,
            gui_bridge_service=self.gui_bridge_service,
            async_runtime=self._ctx.get("async_runtime"),
            acf_manager=self.acf_manager,
            steam_integration_service=self.steam_integration_service,
            mod_business_logic_service=self.mod_business_logic_service,
            mod_metadata_provider=self.mod_metadata_provider,
            preferences_controller=self._ctx.get("preferences_controller"),
            mod_management_facade=self._ctx.get("mod_management_facade"),
            theme_manager=self.theme_manager,
            launcher_controller=self.launcher_controller,
        )
        self._acf_repair_handler = AcfRepairHandler(
            mod_lock_service=self.mod_lock_service,
            append_log=self.append_log,
            gui_bridge_service=self.gui_bridge_service,
            async_runtime=self._ctx.get("async_runtime"),
            acf_manager=self.acf_manager,
            steam_integration_service=self.steam_integration_service,
            mod_business_logic_service=self.mod_business_logic_service,
            mod_metadata_provider=self.mod_metadata_provider,
            preferences_controller=self._ctx.get("preferences_controller"),
            mod_management_facade=self._ctx.get("mod_management_facade"),
            theme_manager=self.theme_manager,
            launcher_controller=self.launcher_controller,
        )
        self._verification_handler = GameVerificationHandler(
            append_log=self.append_log,
            dayzqt=self._ctx.get("dayzqt"),
        )
        self._process_handler = ProcessManagementHandler(
            launcher_controller=self.launcher_controller,
            append_log=self.append_log,
            gui_bridge_service=self.gui_bridge_service,
            async_runtime=self._ctx.get("async_runtime"),
            cancel_launch_preparation=self._cancel_active_launch_preparation,
        )

        self._log_initial_status()

    def _cancel_active_launch_preparation(self) -> None:
        """Cancel any in-progress launch preparation in the server browser tab."""
        tab_coordinator = self.tab_coordinator
        if tab_coordinator is None:
            return
        tab = tab_coordinator.get_server_browser_tab()
        if tab is not None:
            tab.selected_server_widget.cancel_launch_preparation()

    def _setup_ui(self) -> None:
        """Set up the main window UI using composition."""
        # Ensure required services are available
        assert (
            self.preferences_controller is not None
        ), "preferences_controller is required"
        assert self.theme_manager is not None, "theme_manager is required"

        # Setup custom title bar if enabled
        use_custom_title_bar = self.preferences_controller.get(
            "USE_CUSTOM_TITLE_BAR", DefaultConfig.USE_CUSTOM_TITLE_BAR
        )

        if use_custom_title_bar:
            self._use_custom_title_bar = True
            self._resize_handler.set_custom_title_bar_enabled(True)
            self.setAttribute(Qt.WidgetAttribute.WA_MouseTracking, True)
            self._title_bar_controller = TitleBarController(
                main_window=self,
                theme_manager=self.theme_manager,
                use_custom_title_bar=True,
            )
            preferences_controller = self.preferences_controller
            self.theme_manager.register_theme_change_callback(
                lambda: self._title_bar_controller.update_theme(
                    preferences_controller.get("theme_mode", "Dark")
                )
            )
            # Event filter on children is installed later in
            # _setup_main_content, after the tab widgets are created,
            # so border-resize works when hovering them.

        # Create main container widget that will hold everything
        main_container = QWidget()
        main_layout = QVBoxLayout(main_container)
        # Draw the app-frame outline only when the window actually has no
        # OS frame: TitleBarController sets FramelessWindowHint when the
        # custom title bar is built successfully, so keying on the flag
        # keeps the frame in sync even on a degraded title bar build.
        framed = bool(self.windowFlags() & Qt.WindowType.FramelessWindowHint)
        if framed:
            # The object name lets common.qss draw the uniform window frame
            # around the title bar, menu bar, tab content and status bar.
            # The inset keeps the children off the app-frame border so the
            # frame stays visible (children such as QTabWidget would
            # otherwise paint their own frame over it) and leaves a
            # breathing gap between the frame outline and content.
            main_container.setObjectName(UIConstants.APP_FRAME_OBJECT_NAME)
            inset = UIConstants.APP_FRAME_INSET
            main_layout.setContentsMargins(inset, inset, inset, inset)
        else:
            # Native window: the OS frame encloses the client area, so the
            # container must not draw any outline of its own.
            main_layout.setContentsMargins(0, 0, 0, 0)
        main_layout.setSpacing(0)

        # Add custom title bar at the TOP of the main container
        if use_custom_title_bar and hasattr(self, "_title_bar_controller"):
            custom_title_bar = self._title_bar_controller.get_custom_title_bar()
            if custom_title_bar:
                main_layout.addWidget(custom_title_bar)

            # Hide the native menu bar and create custom menu bar in layout
            self.menu_bar_manager.setup_menu_bar(self, hide_native=True)
            # Add custom menu bar to layout if it was created
            if self.menu_bar_manager.custom_menu_bar is not None:
                main_layout.addWidget(self.menu_bar_manager.custom_menu_bar)
        else:
            # Setup normal menu bar when not using custom title bar
            self.menu_bar_manager.setup_menu_bar(self, hide_native=False)

        # Degraded-mode banner: visible while Steam services are unreachable.
        self._offline_banner = QLabel(
            _(
                "\u26a0 Steam services unreachable \u2014 game launch and mod "
                "downloads are disabled. Check your internet connection."
            )
        )
        self._offline_banner.setObjectName("offline-banner")
        self._offline_banner.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self._offline_banner.setVisible(False)
        main_layout.addWidget(self._offline_banner)
        self.status_bar_manager.availability_changed.connect(
            self._on_services_availability_changed
        )

        # Create the content area (tabs). Document mode drops the styled
        # pane so the tab content uses the window background under every
        # Qt style (Breeze paints its own pane colour otherwise).
        self.tabs = QTabWidget()
        self.tabs.setDocumentMode(True)
        main_layout.addWidget(self.tabs)

        # Show a loading message initially
        loading_label = QLabel(_("Loading server browser..."))
        loading_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.tabs.addTab(loading_label, _("Server Browser"))

        # Integrated status bar: last row of the container, so it sits
        # inside the app-frame outline instead of as a QMainWindow dock.
        self._status_bar = QStatusBar()
        main_layout.addWidget(self._status_bar)

        # Set main container as central widget
        self.setCentralWidget(main_container)

        self.status_bar_manager.setup_status_bar(self._status_bar)

    def _setup_main_content(self) -> None:
        """Create the tab coordinator, populate the tabs and wire the status bar."""
        # Ensure required services are available
        assert self.server_source is not None, "server_source is required"
        assert (
            self.preferences_controller is not None
        ), "preferences_controller is required"
        assert self.launcher_controller is not None, "launcher_controller is required"
        assert (
            self.steam_integration_service is not None
        ), "steam_integration_service is required"
        assert self.theme_manager is not None, "theme_manager is required"
        assert (
            self.mod_management_controller is not None
        ), "mod_management_controller is required"

        self.tab_coordinator = TabCoordinator(
            server_source=self.server_source,
            preferences_controller=self.preferences_controller,
            launcher_controller=self.launcher_controller,
            server_manager_service=self.server_manager_service,
            a2s_query_service=self.a2s_query_service,
            mod_metadata_provider=self.mod_metadata_provider,
            steam_integration_service=self.steam_integration_service,
            theme_manager=self.theme_manager,
            log_display_service=self.log_display_service,
            ctx=self._ctx,
        )
        self.tabs.removeTab(0)  # Remove the loading label
        assert self.tab_coordinator is not None
        self.tab_coordinator.setup_tabs(self.tabs)

        # Flush any buffered logs to the newly created console FIRST
        self._flush_log_queue()

        # THEN log the initialization success
        logger.info("UI components initialized.")

        # Wire the status bar manager to the server browser tab for
        # live server-count and mod-count indicators.
        self._wire_status_bar_to_server_browser()
        self._wire_server_browser_cleanup_request()

        # Install the resize event filter on all children AFTER the tab
        # widgets have been created. Installing it earlier (in _setup_ui)
        # would miss the tab widgets that cover the window borders, making
        # border-resize fail when hovering them.
        if self._use_custom_title_bar:
            self._resize_handler.install_event_filter_on_children(self)

    def _wire_status_bar_to_server_browser(self) -> None:
        """Connect the status bar manager to the server browser tab signals.

        Wires server-address, mod-count, and refresh-busy indicators so the
        status bar reflects live state from the server browser.
        """
        assert self.tab_coordinator is not None
        server_browser_tab = self.tab_coordinator.get_server_browser_tab()
        if server_browser_tab is None:
            return
        # Replay the last known availability so late-created widgets match
        # the current degraded state.
        if self._services_available is not None:
            server_browser_tab.set_services_available(self._services_available)
        controller = server_browser_tab.controller
        controller.signals.refresh_started.connect(
            lambda: self.status_bar_manager.begin_busy(_("Refreshing servers..."))
        )
        controller.signals.refresh_finished.connect(self.status_bar_manager.end_busy)
        controller.signals.refresh_finished.connect(
            self._update_status_bar_cache_freshness
        )

        mods_widget = getattr(
            getattr(server_browser_tab, "mods_panel", None), "widget", None
        )
        if mods_widget is not None and hasattr(mods_widget, "mod_count_updated"):
            mods_widget.mod_count_updated.connect(
                self.status_bar_manager.update_mod_count
            )
        if mods_widget is not None and hasattr(mods_widget, "mods_status_changed"):
            mods_widget.mods_status_changed.connect(
                lambda: self._refresh_mod_update_count(server_browser_tab)
            )

        # Pre-launch mods summary pinned to the right end of the tab bar.
        self._summary_corner_label = QLabel()
        self._summary_corner_label.setContentsMargins(0, 0, 6, 6)
        self._summary_corner_label.setVisible(False)
        self._summary_message = ""
        self.tabs.setCornerWidget(self._summary_corner_label, Qt.Corner.TopRightCorner)
        self.tabs.currentChanged.connect(self._on_tab_changed_summary_visibility)
        if mods_widget is not None and hasattr(mods_widget, "summary_message_changed"):
            mods_widget.summary_message_changed.connect(self._on_mods_summary_message)

        # Server address indicator: update when a server is selected,
        # clear when the mods list is hidden (right panel collapsed).
        def _on_server_selected(server: dict[str, Any]) -> None:
            self.status_bar_manager.update_server_address(
                str(server.get("ip", "")),
                server.get("port", ""),
            )
            # Update server count
            controller = server_browser_tab.controller
            total_count = controller.get_total_servers_count()
            filtered_count = controller.get_filtered_servers_count()
            self.status_bar_manager.update_server_count(filtered_count, total_count)
            self._update_status_bar_cache_freshness()
            # Mod statuses are still loading at selection time; the real
            # count is refreshed when mods_status_changed fires.
            self._refresh_mod_update_count(server_browser_tab)

        server_browser_tab.server_selected.connect(_on_server_selected)
        server_browser_tab.table_panel.hide_mods_requested.connect(
            self.status_bar_manager.clear_server_address
        )
        server_browser_tab.table_panel.hide_mods_requested.connect(
            self.status_bar_manager.clear_mod_count
        )
        server_browser_tab.table_panel.hide_mods_requested.connect(
            self.status_bar_manager.clear_mod_update_count
        )
        server_browser_tab.server_count_changed.connect(
            self.status_bar_manager.update_server_count
        )

    def _on_mods_summary_message(self, msg: str) -> None:
        """Display the mods pre-launch summary in the tab-bar corner."""
        self._summary_message = msg
        label = self._summary_corner_label
        label.setText(msg)
        label.setToolTip(msg)
        label.setVisible(bool(msg) and not self.tabs.currentIndex())

    def _on_tab_changed_summary_visibility(self, index: int) -> None:
        """Keep the summary corner visible only on the Server Browser tab."""
        self._summary_corner_label.setVisible(bool(self._summary_message) and not index)

    def _refresh_mod_update_count(self, server_browser_tab: Any) -> None:
        """Refresh the status-bar mod update count for the current server."""
        mods_panel = getattr(server_browser_tab, "mods_panel", None)
        widget = getattr(mods_panel, "widget", None) if mods_panel else None
        if widget is None or not widget.has_current_mods:
            self.status_bar_manager.clear_mod_update_count()
            return
        try:
            count = len(widget.get_mods_needing_update())
        except (AttributeError, TypeError):
            self.status_bar_manager.clear_mod_update_count()
            return
        self.status_bar_manager.update_mod_update_count(count)

    def _wire_server_browser_cleanup_request(self) -> None:
        """Route the favorite-removal cleanup offer to the mod handler."""
        assert self.tab_coordinator is not None
        server_browser_tab = self.tab_coordinator.get_server_browser_tab()
        if server_browser_tab is None:
            return
        server_browser_tab.cleanup_unused_mods_requested.connect(
            self.on_clean_unused_mods_clicked
        )

    def _on_services_availability_changed(self, available: bool) -> None:
        """React to Steam services reachability flips.

        Shows/hides the offline banner and forwards the state to the server
        browser tab so Steam-dependent actions can be disabled.
        Runs connectivity diagnostics when services become unavailable to
        provide detailed feedback via toasts.
        """
        self._services_available = available
        self._offline_banner.setVisible(not available)
        if self.tab_coordinator is not None:
            server_browser_tab = self.tab_coordinator.get_server_browser_tab()
            if server_browser_tab is not None:
                server_browser_tab.set_services_available(available)

        if not available:
            self._connectivity_handler.run_diagnostics_and_notify()

    def _update_status_bar_cache_freshness(self) -> None:
        """Refresh the cache freshness indicator from the active server source."""
        try:
            controller = None
            if self.tab_coordinator is not None:
                sbt = self.tab_coordinator.get_server_browser_tab()
                if sbt is not None:
                    controller = sbt.controller
            cache_service = getattr(
                self.status_bar_manager, "servers_cache_service", None
            )
            cache_key = None
            if controller is not None:
                source = getattr(controller, "server_source", None)
                cache_key = getattr(source, "cache_key", None)
            if cache_key is not None:
                self.status_bar_manager.set_cache_key(str(cache_key))
            if cache_service is not None and cache_key is not None:
                age = cache_service.get_cache_age(str(cache_key))
                self.status_bar_manager.update_cache_freshness(age)
            else:
                self.status_bar_manager.refresh_cache_freshness()
        except Exception as e:
            logger.debug("Cache freshness update failed: %s", e)
            self.status_bar_manager.clear_cache_freshness()

    @Slot(str)
    def _append_log(self, msg: str) -> None:
        """Append a log message to the console widget.

        Args:
            msg: The log message to append.

        """
        self._log_sink.append(msg)

    def _flush_log_queue(self) -> None:
        """Flush buffered log messages to the console."""
        self._log_sink.flush()

    def append_log(self, msg: str) -> None:
        """Public method to append a log message to the console widget.

        Args:
            msg: The log message to append.

        """
        self._append_log(msg)

    def _log_initial_status(self) -> None:
        """Log initial status of Steam connection."""
        # Use single_shot with small delay to ensure event loop is ready
        self._log_status_attempts = 0
        single_shot(1, self._schedule_log_initial_status)

    def _schedule_log_initial_status(self) -> None:
        """Schedule async log when event loop is available.

        Bounded retry: stop after a few attempts to avoid an infinite
        re-schedule loop if RuntimeError keeps firing.
        """
        self._log_status_attempts += 1
        if self._log_status_attempts > LOG_STATUS_MAX_ATTEMPTS:
            logger.warning(
                "Aborting initial Steam status log after %d attempts",
                self._log_status_attempts,
            )
            return
        coro = self._async_log_initial_status()
        try:
            schedule_and_track(coro, name="async_log_initial_status")
        except RuntimeError:
            coro.close()
            single_shot(10, self._schedule_log_initial_status)

    async def _async_log_initial_status(self) -> None:
        """Async helper for logging initial status."""
        try:
            # Ensure required services are available
            assert (
                self.steam_integration_service is not None
            ), "steam_integration_service is required"

            if await self.steam_integration_service.is_steam_connected():
                logger.info("\U0001f310 Internet: Connected to Steam services")
            else:
                logger.warning("\u26a0\ufe0f Internet: Cannot reach Steam services")
        except (OSError, RuntimeError) as e:
            logger.error("Error checking initial status: %s", e)

    @Slot()
    def on_settings_clicked(self) -> None:
        """Open settings window and handle configuration changes."""
        self._settings_applier.on_settings_clicked(self, self.tab_coordinator)

    @Slot()
    def on_verify_files_clicked(self) -> None:
        """Handle the verify game files menu action."""
        self._verification_handler.on_verify_files_clicked(self)

    @Slot()
    @gui_thread_safe
    def on_stop_dayz_clicked(self) -> None:
        """Handle the stop DayZ process menu action."""
        self._process_handler.on_stop_dayz_clicked(self)

    @Slot()
    @gui_thread_safe
    def on_force_update_mods_clicked(self) -> None:
        """Handle the force update mods menu action."""
        self._mod_operations_handler.on_force_update_mods_clicked(self)

    @Slot()
    def on_remove_acf_entry_clicked(self) -> None:
        """Handle the remove ACF entry menu action - opens dialog for manual mod removal."""
        self._acf_handler.on_remove_acf_entry_clicked(self)

    @Slot()
    def on_clean_unused_mods_clicked(self) -> None:
        """Handle the clean unused mods menu action."""
        self._mod_operations_handler.on_clean_unused_mods_clicked(self)

    @Slot(bool)
    def on_toggle_console_tab(self, checked: bool) -> None:
        """Handle toggling the console tab visibility.

        Args:
            checked: Whether the console tab should be visible.

        """
        # Ensure required services are available
        assert (
            self.preferences_controller is not None
        ), "preferences_controller is required"

        self.preferences_controller.set("show_console_tab", checked)
        self.preferences_controller.save_config()
        if self.tab_coordinator is not None:
            self.tab_coordinator.toggle_console_tab_visibility(self.tabs, checked)
            if checked:
                self._flush_log_queue()
        logger.info("Console tab visibility set to: %s", checked)

    @Slot(str)
    def on_theme_changed(self, theme_mode: str) -> None:
        """Handle theme change from menu bar."""
        self._settings_applier.on_theme_changed(theme_mode)

    @Slot()
    def on_about_clicked(self) -> None:
        """Handle the about menu action."""
        # Ensure required services are available
        assert self.theme_manager is not None, "theme_manager is required"

        from .about_dialog import AboutDialog

        dialog = AboutDialog(
            self.theme_manager,
            preferences_controller=self.preferences_controller,
            parent=self,
        )
        dialog.exec()

    def on_keyboard_shortcuts_clicked(self) -> None:
        """Handle the keyboard shortcuts menu action."""
        shortcuts_text = _(
            "<b>Keyboard shortcuts</b><br><br>"
            "<table>"
            "<tr><td><b>F11</b></td><td>Toggle fullscreen</td></tr>"
            "<tr><td><b>Ctrl+M</b></td><td>Minimize window</td></tr>"
            "<tr><td><b>Esc</b></td><td>Exit fullscreen</td></tr>"
            "<tr><td><b>Ctrl+F</b></td><td>Focus server browser search</td></tr>"
            "<tr><td><b>Ctrl+R</b></td><td>Refresh server list</td></tr>"
            "<tr><td><b>Ctrl+Q</b></td><td>Quit application</td></tr>"
            "<tr><td><b>Ctrl+Shift+L</b></td><td>Toggle left panel (server browser)</td></tr>"
            "<tr><td><b>Ctrl+Shift+M</b></td><td>Toggle mods list (server browser)</td></tr>"
            "<tr><td><b>Double-click</b></td><td>Launch a server</td></tr>"
            "</table>"
        )
        DialogFactory.information(
            self,
            self.theme_manager,
            self.preferences_controller,
            _("Keyboard shortcuts"),
            shortcuts_text,
        )

    @Slot()
    def on_exit_clicked(self) -> None:
        """Handle the exit menu action."""
        self.close()

    @Slot()
    def on_save_diagnostic_report(self) -> None:
        """Handle the save diagnostic report menu action."""
        from .diagnostic_report import generate_diagnostic_report

        file_path, _file_filter = QFileDialog.getSaveFileName(
            self,
            _("Save Diagnostic Report"),
            str(
                Path.home()
                / f"dayzqt_diagnostic_{datetime.datetime.now().strftime('%Y%m%d_%H%M%S')}.json"
            ),
            _("JSON Files (*.json);;All Files (*)"),
        )
        if not file_path:
            return

        output_path = Path(file_path)
        self._diagnostic_report_busy = True
        self.menu_bar_manager.set_diagnostic_report_action_enabled(False)

        def _on_report_done(success: bool) -> None:
            self._diagnostic_report_busy = False
            self.menu_bar_manager.set_diagnostic_report_action_enabled(True)
            if success:
                DialogFactory.information(
                    self,
                    self.theme_manager,
                    self.preferences_controller,
                    _("Diagnostic Report Saved"),
                    _("Diagnostic report saved to:\n{}").format(output_path),
                )
            else:
                DialogFactory.warning(
                    self,
                    self.theme_manager,
                    self.preferences_controller,
                    _("Diagnostic Report Failed"),
                    _("Failed to generate diagnostic report. Check logs for details."),
                )

        # The report probes Steam/A2S services with bounded waits; run it off
        # the GUI thread so the window stays responsive.
        worker = GenericWorker(generate_diagnostic_report, self, output_path)
        worker.signals.result.connect(_on_report_done)
        worker.signals.error.connect(lambda _msg: _on_report_done(False))
        # Keep a strong reference: QRunnable objects can be GC'd while the
        # pool is still running them.
        self._diagnostic_report_worker = worker
        pool: QThreadPool | None = QThreadPool.globalInstance()
        if pool is not None:
            pool.start(worker)

    def on_crash_diagnostic_clicked(self) -> None:
        """Handle the Crash diagnostic menu action."""
        diagnostic = self.launcher_controller.last_crash_diagnostic
        if diagnostic is None:
            text = _("No crash detected for the last launch.")
        else:
            signatures = sorted(
                diagnostic.signatures,
                key=lambda s: {"critical": 0, "high": 1, "medium": 2, "low": 3}.get(
                    s.severity, 9
                ),
            )
            if not signatures:
                latest = diagnostic.latest_log_path
                detail = ""
                if latest is not None:
                    detail = "\n" + _("Logs: {}").format(str(latest))
                text = _(
                    "The last launch crashed, but no known crash signature "
                    "was found in the logs.{}"
                ).format(detail)
            else:
                titles = {
                    "access_violation": _("Access violation"),
                    "out_of_memory": _("Out of memory"),
                    "d3d_device_lost": _("Graphics device lost"),
                    "stack_overflow": _("Stack overflow"),
                    "missing_mod": _("Missing mod"),
                    "connection_timeout": _("Connection timed out"),
                    "file_not_found": _("File not found"),
                    "assertion_failure": _("Assertion failed"),
                }
                lines: list[str] = []
                for sig in signatures:
                    title = titles.get(sig.name, sig.name)
                    explanation, fix_suggestion = translate_signature(sig)
                    lines.append(f"\u2022 {title} ({sig.severity}): {explanation}")
                    lines.append(f"  {_('Fix')}: {fix_suggestion}")
                text = "\n".join(lines)

        DialogFactory.information(
            self,
            self.theme_manager,
            self.preferences_controller,
            _("Crash Diagnostic"),
            text,
        )

    def closeEvent(  # pyright: ignore[reportIncompatibleMethodOverride]
        self, event: Any
    ) -> None:  # pylint: disable=invalid-name
        """Handle the close event to clean up resources.

        When a Qt-compatible event loop is running, the shutdown is
        scheduled asynchronously and the window closes again once it
        completes; without a running event loop the shutdown runs
        synchronously before the event is accepted.

        Args:
            event: The close event to handle.

        """
        if self._shutdown_started:
            if self._shutdown_completed:
                # Second pass after the asynchronous shutdown completed.
                event.accept()
            else:
                # Shutdown still in flight: accepting here would close
                # the window (and stop the loop) mid-shutdown.
                event.ignore()
            return

        try:
            self._geometry_manager.save(self)
        except (AttributeError, RuntimeError, OSError) as e:
            logger.error("Failed to save window geometry: %s", e)

        try:
            # Flush pending preference writes (selected server, splitter
            # sizes, panel visibility...) that were set() without an
            # explicit save during the session.
            preferences_controller = getattr(self, "preferences_controller", None)
            if preferences_controller is not None:
                preferences_controller.save_config()
        except (AttributeError, RuntimeError, OSError) as e:
            logger.error("Failed to save preferences on close: %s", e)

        try:
            # TitleBarController cleanup (disconnect signals, deleteLater).
            title_bar_controller = getattr(self, "_title_bar_controller", None)
            if title_bar_controller is not None and hasattr(
                title_bar_controller, "cleanup"
            ):
                title_bar_controller.cleanup()
        except (AttributeError, RuntimeError) as e:
            logger.error("Failed to cleanup title bar controller: %s", e)

        self._shutdown_started = True
        if self._start_async_shutdown():
            event.ignore()
            return

        self._shutdown_sync()
        self._shutdown_completed = True
        event.accept()

    def _start_async_shutdown(self) -> bool:
        """Schedule the asynchronous shutdown sequence.

        Returns:
            True when the shutdown was scheduled on a running event
            loop, False when no event loop is available.
        """
        return self._shutdown_handler.start_async()

    def _build_shutdown_service(self) -> "IShutdownService":
        """Resolve the registered IShutdownService from the context."""
        service: IShutdownService = self._ctx.get("shutdown_service")
        return service

    async def _shutdown_then_close(self) -> None:
        """Run the asynchronous shutdown, then close the window."""
        await self._shutdown_handler.shutdown_then_close()

    @staticmethod
    def _on_shutdown_task_done(task: asyncio.Task[None]) -> None:
        """Log an exception raised by the asynchronous shutdown task."""
        ShutdownHandler.on_task_done(task)

    def _shutdown_sync(self) -> None:
        """Run the synchronous shutdown sequence when no loop is running."""
        self._shutdown_handler.shutdown_sync()
