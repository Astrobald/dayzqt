"""Settings window module for application configuration interface.

This module provides the SettingsWindow class that implements a comprehensive
settings dialog with modular pages for different configuration categories.

Features:
    - Modular settings pages with validation.
    - Scrollable interface for many options.
    - Real-time configuration updates.
    - Integration with preferences system.
"""

from typing import Any

from PyQt6.QtCore import QSize, Qt, pyqtSignal
from PyQt6.QtCore import pyqtSlot as Slot  # pylint: disable=no-name-in-module
from PyQt6.QtGui import QColor, QPalette
from PyQt6.QtWidgets import (
    QButtonGroup,  # pylint: disable=no-name-in-module
    QDialogButtonBox,
    QFrame,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPushButton,
    QScrollArea,
    QSizePolicy,
    QVBoxLayout,
    QWidget,
)

from core.config.default_config import DefaultConfig
from core.i18n import _
from core.interfaces.infrastructure_interfaces import IPreferencesController
from core.utils.safe_logging import get_safe_logger
from gui.common.base_dialog import BaseDialog
from gui.common.base_settings_page import BaseSettingsPage
from gui.common.dialog_factory import DialogFactory
from gui.common.gui_thread_safe import gui_thread_safe
from gui.theme.colors import ThemePalette, current_palette
from gui.theming.font_utils import get_header_font_css

from .settings.api_settings_page import ApiSettingsPage
from .settings.cache_settings_page import CacheSettingsPage
from .settings.environment_settings_page import EnvironmentSettingsPage
from .settings.general_settings_page import GeneralSettingsPage
from .settings.geolocation_settings_page import GeolocationSettingsPage
from .settings.mod_settings_page import ModSettingsPage
from .settings.network_settings_page import NetworkSettingsPage
from .settings.steam_settings_page import SteamSettingsPage
from .settings.validation_settings_page import ValidationSettingsPage


class DynamicSpacer(QWidget):
    """A spacer widget that dynamically adjusts its size to match the scroll area's viewport.

    Ensures proper scrolling behavior by providing a size hint that allows
    the last item in the scroll area to be scrolled to the top.

    Args:
        scroll_area: The scroll area this spacer is associated with.
        parent: Optional parent widget.

    """

    def __init__(self, scroll_area: QScrollArea, parent: QWidget | None = None):
        """Initialize the dynamic spacer.

        Args:
            scroll_area: The scroll area this spacer is associated with.
            parent: Optional parent widget.

        """
        super().__init__(parent)
        self.scroll_area = scroll_area
        self.setSizePolicy(QSizePolicy.Policy.Minimum, QSizePolicy.Policy.Expanding)

    def sizeHint(self) -> QSize:  # pylint: disable=invalid-name
        """Provide a size hint that ensures there's enough space to scroll the last item to the top.

        The hint's height is based on the viewport's height minus a small buffer.

        Returns:
            QSize with the calculated size hint.

        """
        viewport = self.scroll_area.viewport()
        if not viewport:
            return QSize(0, 0)

        viewport_height = viewport.height()
        buffer = 50
        return QSize(0, max(buffer, viewport_height - buffer))

    def minimumSizeHint(self) -> QSize:  # pylint: disable=invalid-name
        """Return a minimum size hint of 0 height to allow the widget to shrink.

        Returns:
            QSize with 0 height for minimum size.

        """
        return QSize(0, 0)


class SettingsWindow(BaseDialog):
    """Settings window with comprehensive application configuration interface.

    Provides a comprehensive settings interface for DayZQt, organized into
    categorized sections on a single scrollable page with navigation bookmarks.

    The whole window paints from its ``SETTINGS_SURFACE`` rather than
    the palette ``Window`` role, which lifts the dialog one step above the
    desktop-facing background without altering the main window.

    Features:
        - Single scrollable page with all settings visible.
        - Category bookmarks in the left column for quick navigation.
        - Real-time validation and feedback.
        - Persistent configuration storage.
        - Theme integration and visual consistency.

    Settings Categories:
        - General: Basic application settings and user preferences.
        - APIs: External service API key configuration.
        - Steam: Steam integration and authentication settings.
        - Network: Network and geolocation configuration.
        - Cache: Caching and performance optimization settings.
        - Geolocation: Location and distance calculation settings.
        - Mods: Mod download and update behavior.
        - Validation: Security and validation configuration.
        - Environment: Environment variables (audio, Steam overlay, etc.).

    Args:
        preferences_controller: Controller for application preferences.
        ctx: Application context used to resolve optional services.
        parent: Optional parent widget.

    """

    settings_saved = pyqtSignal()
    logger = get_safe_logger(__name__)

    @staticmethod
    def _try_get(ctx: Any, name: str) -> Any | None:
        """Resolve an optional service from the context, None when unavailable."""
        try:
            return ctx.get(name)
        except (ImportError, AttributeError, KeyError, TypeError, RuntimeError):
            return None

    def __init__(
        self,
        preferences_controller: IPreferencesController,
        ctx: Any | None = None,
        parent: QWidget | None = None,
        palette: ThemePalette | None = None,
    ) -> None:
        """Initialize the SettingsWindow.

        Args:
            preferences_controller: Source of user preferences.
            ctx: Application context; required, see below.
            parent: Parent widget.
            palette: Theme used for the window surface. Defaults to the
                installed one; refreshed on theme change.

        """
        self._palette = palette if palette is not None else current_palette()

        if ctx is None:
            raise RuntimeError(
                "SettingsWindow requires ApplicationContext. "
                "Pass ctx=create_application_context() when creating the window."
            )

        theme_manager = ctx.get("theme_manager")
        if theme_manager is None:
            raise RuntimeError(
                "SettingsWindow requires ApplicationContext. "
                "Pass ctx=create_application_context() when creating the window."
            )

        self._gui_bridge_service = self._try_get(ctx, "gui_bridge_service")
        workshop_api_client = self._try_get(ctx, "workshop_api_client")
        steam_ownership_verifier = self._try_get(ctx, "steam_ownership_verifier")
        servers_cache_service = self._try_get(ctx, "servers_cache_service")
        path_auto_detector = self._try_get(ctx, "path_auto_detector")
        steam_launch_options_service = self._try_get(
            ctx, "steam_launch_options_service"
        )
        geolocation_service = self._try_get(ctx, "geolocation_service")
        async_runtime = self._try_get(ctx, "async_runtime")

        self.general_page = GeneralSettingsPage(preferences_controller)
        self.api_page = ApiSettingsPage(preferences_controller)
        self.steam_page = SteamSettingsPage(
            preferences_controller,
            gui_bridge_service=self._gui_bridge_service,
            path_auto_detector=path_auto_detector,
        )
        self.network_page = NetworkSettingsPage(preferences_controller)
        self.cache_page = CacheSettingsPage(
            preferences_controller,
            servers_cache_service=servers_cache_service,
        )
        self.geolocation_page = GeolocationSettingsPage(
            preferences_controller,
            geolocation_service=geolocation_service,
        )
        mods_cache_service = self._try_get(ctx, "mods_cache_service")
        self.mod_page = ModSettingsPage(
            preferences_controller, mods_cache_service=mods_cache_service
        )
        self.validation_page = ValidationSettingsPage(
            preferences_controller,
            workshop_api_client=workshop_api_client,
            steam_ownership_verifier=steam_ownership_verifier,
            async_runtime=async_runtime,
        )
        self.environment_page = EnvironmentSettingsPage(
            preferences_controller,
            path_auto_detector=path_auto_detector,
            steam_launch_options_service=steam_launch_options_service,
        )

        super().__init__(
            theme_manager=theme_manager,
            preferences_controller=preferences_controller,
            title=_("Settings"),
            parent=parent,
        )

        self.setMinimumSize(
            DefaultConfig.SETTINGS_WINDOW_MIN_WIDTH,
            DefaultConfig.SETTINGS_WINDOW_MIN_HEIGHT,
        )
        self.setMaximumSize(
            DefaultConfig.SETTINGS_WINDOW_MAX_WIDTH,
            DefaultConfig.SETTINGS_WINDOW_MAX_HEIGHT,
        )
        self.resize(
            DefaultConfig.SETTINGS_WINDOW_MAX_WIDTH,
            DefaultConfig.SETTINGS_WINDOW_MAX_HEIGHT,
        )

        self.network_page.server_source_changed.connect(
            self.geolocation_page.on_server_source_changed
        )

        self.api_page.battlemetrics_api_enabled_changed.connect(
            self.network_page.set_battlemetrics_api_enabled
        )

        self.api_page.dzsa_api_enabled_changed.connect(
            self.network_page.set_dzsa_api_enabled
        )

        self._load_config_to_ui()
        self._setup_tab_order()

    def _apply_surface_color(self) -> None:
        """Paint the whole window from the injected ``SETTINGS_SURFACE``.

        The surface is applied to the palette of every widget that actually
        fills a background: the dialog, the scroll area viewport, the page
        widget and the category rail. Setting it only on the dialog is not
        enough — those children resolve their own palette from the
        application palette when the style polishes them, so they would keep
        painting the old ``Window`` colour.

        Only the ``Window`` role is touched, so inputs, buttons and text keep
        their themed values.
        """
        surface = QColor(self._palette.SETTINGS_SURFACE)
        targets: list[QWidget] = [self]
        for widget in self.findChildren(QWidget):
            if widget.autoFillBackground():
                targets.append(widget)
        for widget in targets:
            widget_palette = widget.palette()
            widget_palette.setColor(QPalette.ColorRole.Window, surface)
            widget_palette.setColor(
                QPalette.ColorGroup.Disabled, QPalette.ColorRole.Window, surface
            )
            widget.setPalette(widget_palette)
            widget.setAutoFillBackground(True)

    def _on_theme_changed(self) -> None:
        """Re-apply the surface color when the theme changes.

        ``self._palette`` is refreshed first so the Settings-specific override
        of ``_apply_surface_color`` uses the new palette; ``super()`` then
        handles the title bar and the base surface pass.
        """
        self._palette = current_palette()
        super()._on_theme_changed()

    def _setup_tab_order(self) -> None:
        """Define the keyboard tab order for the settings window.

        Follows the visual reading order: filter, category buttons, scroll
        area, reset button, save button, cancel button.
        """
        first_button = self.category_button_group.button(0)
        if first_button is None:
            return
        QWidget.setTabOrder(self._filter_edit, first_button)
        buttons = self.category_button_group.buttons()
        for i in range(len(buttons) - 1):
            current_button = self.category_button_group.button(i)
            next_button = self.category_button_group.button(i + 1)
            if current_button is not None and next_button is not None:
                QWidget.setTabOrder(current_button, next_button)
        last_button = self.category_button_group.button(len(buttons) - 1)
        if last_button is not None:
            QWidget.setTabOrder(last_button, self.scroll_area)
        QWidget.setTabOrder(self.scroll_area, self.findChild(QPushButton, "Reset"))
        button_box = self.findChild(QDialogButtonBox)
        save_button = button_box.button(QDialogButtonBox.StandardButton.Save)
        cancel_button = button_box.button(QDialogButtonBox.StandardButton.Cancel)
        reset_button = self.findChild(QPushButton, "Reset")
        QWidget.setTabOrder(reset_button, save_button)
        QWidget.setTabOrder(save_button, cancel_button)

    def _setup_content(
        self, main_layout: QVBoxLayout
    ) -> None:  # pylint: disable=too-many-locals,too-many-statements
        """Set up the settings window content with navigation and pages.

        Args:
            main_layout: Main layout for the settings window content.

        """
        main_layout.setSpacing(0)

        content_hbox = QHBoxLayout()
        content_hbox.setContentsMargins(10, 0, 10, 0)
        content_hbox.setSpacing(0)
        main_layout.addLayout(content_hbox, 1)

        left_panel = QWidget()
        left_panel.setFixedWidth(DefaultConfig.PANEL_SETTINGS_LEFT_WIDTH)
        content_hbox.addWidget(left_panel)

        self.categories_layout = QVBoxLayout(left_panel)
        self.categories_layout.setContentsMargins(0, 0, 0, 0)
        self.categories_layout.setSpacing(4)

        self.category_button_group = QButtonGroup(self)
        self.category_button_group.setExclusive(True)

        self.scroll_area = QScrollArea()
        self.scroll_area.setWidgetResizable(True)
        self.scroll_area.setHorizontalScrollBarPolicy(
            Qt.ScrollBarPolicy.ScrollBarAlwaysOff
        )
        self.scroll_area.setFrameShape(QFrame.Shape.NoFrame)
        content_hbox.addWidget(self.scroll_area)

        self.content_widget = QWidget()
        self.content_layout = QVBoxLayout(self.content_widget)
        self.content_layout.setContentsMargins(10, 10, 10, 10)
        self.content_layout.setSpacing(10)

        categories = [
            (_("General"), "\u2699\ufe0f", self.general_page),
            (_("APIs"), "\U0001f511", self.api_page),
            (_("Steam"), "\U0001f3ae", self.steam_page),
            (_("Environment"), "\U0001f527", self.environment_page),
            (_("Network"), "\U0001f310", self.network_page),
            (_("Cache"), "\U0001f4be", self.cache_page),
            (_("Geolocation"), "\U0001f30d", self.geolocation_page),
            (_("Mods"), "\U0001f4e6", self.mod_page),
            (_("Validation"), "\U0001f512", self.validation_page),
        ]

        self.section_widgets: dict[str, QLabel] = {}
        self._category_buttons: list[QPushButton] = []
        self._section_containers: dict[str, QWidget] = {}

        for i, (category_name, icon, page_widget) in enumerate(categories):
            button = QPushButton(f"{icon} {category_name}")
            button.setCheckable(True)
            button.setProperty("class", "settings-category")
            button.setStyleSheet(get_header_font_css(bold=True))
            style = button.style()
            if style is not None:
                style.unpolish(button)
                style.polish(button)
            self.categories_layout.addWidget(button)
            self.category_button_group.addButton(button, i)
            self._category_buttons.append(button)

            section_header = QLabel(f"{icon} {category_name}")
            section_header.setStyleSheet(get_header_font_css(bold=True))
            self.content_layout.addWidget(section_header)

            self.section_widgets[category_name] = section_header

            section_container = QWidget()
            section_layout = QVBoxLayout(section_container)
            section_layout.setContentsMargins(0, 0, 0, 0)

            page_widget.setParent(section_container)
            section_layout.addWidget(page_widget)

            self.content_layout.addWidget(section_container)
            self._section_containers[category_name] = section_container

        self._filter_edit = QLineEdit()
        self._filter_edit.setPlaceholderText("\U0001f50d " + _("Filter categories…"))
        self._filter_edit.setClearButtonEnabled(True)
        self._filter_edit.textChanged.connect(self._apply_filter)
        self.categories_layout.insertWidget(0, self._filter_edit)

        self.categories_layout.addStretch()

        self._no_match_label = QLabel(_("No category matches this filter."))
        self._no_match_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self._no_match_label.setVisible(False)
        self.content_layout.addWidget(self._no_match_label)

        spacer = DynamicSpacer(self.scroll_area)
        self.content_layout.addWidget(spacer)

        self.scroll_area.setWidget(self.content_widget)

        self.category_button_group.idClicked.connect(self._scroll_to_section)

        first_button = self.category_button_group.button(0)
        if first_button:
            first_button.setChecked(True)

        button_layout = QHBoxLayout()
        button_layout.setContentsMargins(10, 10, 10, 10)

        reset_button = QPushButton("\U0001f504 " + _("Reset to Defaults"))
        reset_button.setObjectName("Reset")
        reset_button.setToolTip(
            _(
                "Reset all settings to their default values.\n"
                "This will restore the application to its initial configuration.\n"
                "Use this if you're experiencing issues or want a clean start."
            )
        )
        reset_button.clicked.connect(self.on_reset_clicked)
        button_layout.addWidget(reset_button)

        button_layout.addStretch()

        button_box = QDialogButtonBox()
        button_box.addButton(QDialogButtonBox.StandardButton.Save)
        button_box.addButton(QDialogButtonBox.StandardButton.Cancel)
        button_box.accepted.connect(self.on_save_clicked)
        button_box.rejected.connect(self.reject)

        button_layout.addWidget(button_box)
        main_layout.addLayout(button_layout)

    def _scroll_to_section(self, row: int) -> None:
        """Scroll to the section corresponding to the selected category.

        Args:
            row: The index of the category that was selected.

        """
        categories = [
            _("General"),
            _("APIs"),
            _("Steam"),
            _("Environment"),
            _("Network"),
            _("Cache"),
            _("Geolocation"),
            _("Mods"),
            _("Validation"),
        ]
        scroll_bar = self.scroll_area.verticalScrollBar()
        if not scroll_bar:
            return

        if not row:
            scroll_bar.setValue(0)
            return

        if 0 <= row < len(categories):
            category_name = categories[row]
            section_header = self.section_widgets.get(category_name)
            if section_header:
                y_pos = section_header.pos().y() - 10
                scroll_bar.setValue(y_pos)

    def _apply_filter(self, text: str) -> None:
        """Show/hide category buttons and sections based on the filter text.

        Case-insensitive substring match on the category name.

        Args:
            text: The current content of the filter QLineEdit.

        """
        needle = text.strip().lower()
        any_visible = False
        for button, (category_name, section_header) in zip(
            self._category_buttons, self.section_widgets.items(), strict=True
        ):
            label = button.text().split(" ", 1)[-1].lower()
            visible = not needle or needle in label
            any_visible = any_visible or visible
            button.setVisible(visible)
            section_header.setVisible(visible)
            self._section_containers[category_name].setVisible(visible)
        self._no_match_label.setVisible(bool(needle) and not any_visible)

    def _load_config_to_ui(self) -> None:
        """Load configuration into all settings pages."""
        assert self.preferences_controller is not None
        self.general_page.load_config(self.preferences_controller)
        self.api_page.load_config(self.preferences_controller)
        self.steam_page.load_config(self.preferences_controller)
        self.network_page.load_config(self.preferences_controller)
        self.cache_page.load_config(self.preferences_controller)
        self.geolocation_page.load_config(self.preferences_controller)
        self.mod_page.load_config(self.preferences_controller)
        self.validation_page.load_config(self.preferences_controller)
        self.environment_page.load_config(self.preferences_controller)

    @Slot()
    def on_save_clicked(self) -> None:
        """Save configuration from all settings pages."""
        assert self.preferences_controller is not None
        if hasattr(self.steam_page, "steam_id_edit"):
            steam_id = self.steam_page.steam_id_edit.text().strip()
            if steam_id and not self._validate_steam_id(steam_id):
                DialogFactory.warning(
                    self,
                    self.theme_manager,
                    self.preferences_controller,
                    _("Invalid Steam ID"),
                    _("Steam ID must be a 17-digit number starting with 7656119."),
                )
                return

        validation_errors: list[str] = []
        for page in (
            self.general_page,
            self.api_page,
            self.steam_page,
            self.network_page,
            self.cache_page,
            self.geolocation_page,
            self.mod_page,
            self.validation_page,
            self.environment_page,
        ):
            validation_errors.extend(page.validate_inputs())
        if validation_errors:
            BaseSettingsPage.show_validation_dialog(
                _("Invalid Settings"),
                "\n".join(f"\u2022 {error}" for error in validation_errors),
                parent=self,
                theme_manager=self.theme_manager,
                preferences_controller=self.preferences_controller,
            )
            return

        self.general_page.save_config(self.preferences_controller)
        self.api_page.save_config(self.preferences_controller)
        self.steam_page.save_config(self.preferences_controller)
        self.network_page.save_config(self.preferences_controller)
        self.cache_page.save_config(self.preferences_controller)
        self.geolocation_page.save_config(self.preferences_controller)
        self.mod_page.save_config(self.preferences_controller)
        self.validation_page.save_config(self.preferences_controller)
        self.environment_page.save_config(self.preferences_controller)

        self.preferences_controller.save_config()

        self.settings_saved.emit()

        # Feedback: a discreet status-bar message plus an (adaptive) toast.
        status_bar_manager = getattr(self.parentWidget(), "status_bar_manager", None)
        if status_bar_manager is not None:
            status_bar_manager.show_message(_("Settings saved."))

        from gui.common.toast_notification import ToastLevel, show_toast

        # Anchor to the parent window: the dialog closes right after, which
        # would destroy a toast parented to itself.
        show_toast(
            _("Settings saved."),
            level=ToastLevel.SUCCESS,
            parent=self.parentWidget(),
        )

        self.accept()

    @Slot()
    @gui_thread_safe
    def on_reset_clicked(self) -> None:
        """Reset all settings to their default values."""
        assert self.preferences_controller is not None
        gui_bridge = self._gui_bridge_service
        if gui_bridge is None:
            self.logger.error("Cannot reset settings: gui_bridge_service unavailable")
            return
        try:
            reply = gui_bridge.show_confirmation(
                _("Reset to Defaults"),
                _(
                    "This will reset ALL settings to their default values.\n\n"
                    "\u26a0\ufe0f Warning: This action cannot be undone!\n\n"
                    "\u2022 All your current configuration will be lost\n"
                    "\u2022 API keys will be cleared\n"
                    "\u2022 Custom paths will be reset\n"
                    "\u2022 All preferences will return to initial values\n\n"
                    "Are you sure you want to continue?"
                ),
                self,
            )

            if reply:
                self.general_page.reset_to_defaults(self.preferences_controller)
                self.api_page.reset_to_defaults(self.preferences_controller)
                self.steam_page.reset_to_defaults(self.preferences_controller)
                self.network_page.reset_to_defaults(self.preferences_controller)
                self.cache_page.reset_to_defaults(self.preferences_controller)
                self.geolocation_page.reset_to_defaults(self.preferences_controller)
                self.mod_page.reset_to_defaults(self.preferences_controller)
                self.validation_page.reset_to_defaults(self.preferences_controller)
                self.environment_page.reset_to_defaults(self.preferences_controller)

                from gui.common.toast_notification import ToastLevel, show_toast

                show_toast(
                    _(
                        "Settings have been reset to their default values. "
                        "Click Save to apply them."
                    ),
                    level=ToastLevel.SUCCESS,
                    parent=self,
                )
        except (
            OSError,
            ValueError,
            KeyError,
            TypeError,
            AttributeError,
            RuntimeError,
            ImportError,
        ) as e:  # pylint: disable=broad-exception-caught
            self.logger.error("Failed to reset settings: %s", e)

    @staticmethod
    def _validate_steam_id(steam_id: str) -> bool:
        """Validate Steam ID format.

        Args:
            steam_id: The Steam ID string to validate.

        Returns:
            True if the Steam ID is valid (17 digits starting with 7656119), False otherwise.

        """
        return (
            steam_id.isdigit()
            and len(steam_id) == 17
            and steam_id.startswith("7656119")
        )
