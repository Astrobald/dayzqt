"""Theme Manager - Application Theming System.

This module provides comprehensive theming support for the DayZQt application,
enabling dynamic visual appearance changes based on user preferences. The system
supports multiple themes (Dark, Light, Native, plus JSON-defined themes such
as Brume) and provides consistent styling across all UI components.

The theme manager integrates with Qt's stylesheet system and provides:
- Dynamic theme switching without application restart
- Comprehensive color palettes for consistent appearance
- Component-specific styling methods for fine-grained control
- Integration with application preferences for persistence

Architecture:
- IThemeManager: Interface defining theme management contract
- ThemeManager: Orchestrates palette installation, stylesheet application and
  OS theme monitoring; delegates the actual work to focused modules:
    - gui.theme.system_theme_detector: OS dark/light and accent probing
    - gui.theme.palette_factory: QPalette construction
    - gui.theme.stylesheet_builder: QSS composition
- Stylesheet integration: Dynamic loading and variable substitution

Key Features:
- Theme persistence: User theme choice saved in preferences
- Real-time switching: Immediate theme changes without restart
- Component styling: Specialized methods for different UI elements
- Fallback handling: Graceful degradation if theme files are missing
- Performance optimized: Efficient stylesheet loading and caching

Usage:
    theme_manager = ThemeManager(preferences_controller)
    theme_manager.apply_theme()  # Apply current theme
    color = theme_manager.get_primary_color()
"""

import configparser
import contextlib
import os
import subprocess
import threading
from abc import ABC, abstractmethod
from collections.abc import Callable
from pathlib import Path
from typing import Any, Optional, cast

from PyQt6.QtCore import (
    QCoreApplication,
    QFileSystemWatcher,
    QObject,
    Qt,
    pyqtSignal,
)
from PyQt6.QtGui import QColor, QPalette
from PyQt6.QtWidgets import QApplication

from core.i18n import _
from core.interfaces.infrastructure_interfaces import IPreferencesController
from core.utils.safe_logging import get_safe_logger
from gui.colored_logging import update_formatter_palettes
from gui.theme import theme_registry
from gui.theme.colors import (
    ThemePalette,
    build_palette,
    current_palette,
    install_favorite_colors,
    install_highlight,
    install_palette,
    theme_primary_color,
    theme_text_color,
)
from gui.theme.palette_engine import PaletteEngine
from gui.theme.palette_factory import (
    build_dark_palette,
    build_light_palette,
    build_native_palette,
    input_surface,
    theme_palette_from_qpalette,
)
from gui.theme.stylesheet_builder import ThemeStylesheetBuilder
from gui.theme.system_theme_detector import (
    detect_system_accent_color,
    detect_system_dark,
    is_kde_session,
    kde_color_value_to_hex,
    probe_system_dark,
    qt_color_scheme_is_dark,
    read_kde_config,
    window_palette_is_dark,
)

logger = get_safe_logger(__name__)

__all__ = [
    "FallbackHTMLColors",
    "IThemeManager",
    "ThemeManager",
    "get_available_themes",
]


class FallbackHTMLColors:
    """Fallback HTML color codes when colored_logging is not available."""

    @staticmethod
    def get_colors() -> dict[str, str]:
        """Get default color mapping."""
        return {
            "black": "#000000",
            "red": "#ff0000",
            "green": "#00ff00",
            "yellow": "#ffff00",
            "blue": "#0000ff",
            "magenta": "#ff00ff",
            "cyan": "#00ffff",
            "white": "#ffffff",
            "bright_black": "#808080",
            "bright_red": "#ff6666",
            "bright_green": "#66ff66",
            "bright_yellow": "#ffff66",
            "bright_blue": "#6666ff",
            "bright_magenta": "#ff66ff",
            "bright_cyan": "#66ffff",
            "bright_white": "#ffffff",
        }


def get_available_themes() -> list[str]:
    """Get list of available themes (Native, Light, Dark + JSON themes)."""
    return theme_registry.get_available_themes()


class IThemeManager(ABC):
    """Interface for theme management services.

    Defines the contract for services that manage UI themes, including widget
    registration for theme updates and triggering theme refreshes.
    """

    @abstractmethod
    def apply_theme(self) -> None:
        """Apply the current theme based on user preferences."""

    @abstractmethod
    def register_theme_change_callback(self, callback: Callable[[], None]) -> None:
        """Register a callback to be called when theme changes."""

    @abstractmethod
    def unregister_theme_change_callback(self, callback: Callable[[], None]) -> None:
        """Unregister a theme change callback."""

    @abstractmethod
    def get_primary_color(self) -> QColor | None:
        """Get the primary color from the currently active theme."""

    @abstractmethod
    def get_text_color(self) -> QColor | None:
        """Get the text color from the currently active theme."""

    @abstractmethod
    def register_themeable_widget(self, widget: Any) -> None:
        """Register a widget for theme updates.

        Args:
            widget: The widget to register for theme updates.

        """

    @abstractmethod
    def unregister_themeable_widget(self, widget: Any) -> None:
        """Unregisters a widget from theme updates.

        Args:
            widget: The widget to unregister from theme updates.

        """


class SystemThemeNotifier(QObject):
    """Internal signal bridge for cross-thread system theme notifications.

    Lets the GNOME GSettings monitor thread notify the GUI thread that the OS
    dark/light scheme changed, without touching Qt widgets from a worker thread.
    The signal is emitted from a background thread and delivered via Qt's queued
    connection mechanism to the GUI thread.
    """

    systemThemeChanged = pyqtSignal(object, object)
    nativeSchemeProbed = pyqtSignal(object, object, object)


class ThemeManagerSignals(QObject):
    """Qt signals for ThemeManager."""

    theme_changed = pyqtSignal()


class ThemeManager(IThemeManager):
    """Service for managing application themes."""

    def __init__(self, preferences_controller: IPreferencesController):
        """Initialize the ThemeManager."""
        self.preferences_controller = preferences_controller
        self._default_palette: QPalette | None = None
        self._signals = ThemeManagerSignals()
        self._system_notifier: SystemThemeNotifier | None = None
        self._gsettings_thread: threading.Thread | None = None
        self._gsettings_proc: subprocess.Popen[str] | None = None
        self._gsettings_stop: bool = False
        self._kde_watcher: QFileSystemWatcher | None = None
        self._last_system_dark: bool | None = None
        self._last_accent_color: str | None = None
        self._current_theme_mode: str = "Dark"
        self._native_probe_id: int = 0
        self._native_style_name: str | None = None
        self._theme_issue_notified: bool = False

    @property
    def theme_changed(self) -> Any:
        """Signal emitted when theme changes."""
        return self._signals.theme_changed

    def register_theme_change_callback(self, callback: Callable[[], None]) -> None:
        """Register a callback to be called when theme changes."""
        self._signals.theme_changed.connect(
            callback, Qt.ConnectionType.UniqueConnection  # type: ignore[call-arg]
        )

    def unregister_theme_change_callback(self, callback: Callable[[], None]) -> None:
        """Unregister a theme change callback."""
        with contextlib.suppress(TypeError, RuntimeError):
            self._signals.theme_changed.disconnect(callback)

    def cleanup(self) -> None:
        """Release monitoring resources (thread, signal connections).

        Safe to call multiple times and when no monitor is active.
        """
        self._stop_system_monitor()
        if self._system_notifier is not None:
            with contextlib.suppress(TypeError, RuntimeError):
                self._system_notifier.systemThemeChanged.disconnect(
                    self._on_system_theme_changed
                )
                self._system_notifier.nativeSchemeProbed.disconnect(
                    self._on_native_scheme_probed
                )
            self._system_notifier = None
        # Drop any in-flight Native probe so it cannot repaint during shutdown.
        self._native_probe_id += 1

        app: QCoreApplication | None = QApplication.instance()
        if app is not None:
            with contextlib.suppress(TypeError, RuntimeError):
                app.aboutToQuit.disconnect(self.cleanup)

    def _notify_theme_change(self) -> None:
        """Notify all registered callbacks that theme has changed."""
        self._signals.theme_changed.emit()

    @staticmethod
    def _update_server_list_favorite_colors() -> None:
        """Set server-list favorite colors from the installed accent color.

        Uses HIGHLIGHT for background and TEXT for the unselected text,
        matching the color of regular server rows. Selected rows are
        painted by the view with HighlightedText, so this only affects
        non-selected favorites.
        """
        palette = current_palette()
        highlight = palette.HIGHLIGHT
        text = palette.TEXT

        # JSON themes may pin their own favorite tints via
        # SERVER_LIST_FAVORITE_BG/FG; only derive the missing ones.
        install_favorite_colors(
            (
                palette.SERVER_LIST_FAVORITE_BG
                if palette.SERVER_LIST_FAVORITE_BG is not None
                else ThemeManager._hex_to_rgba_tuple(highlight, 0.25)
            ),
            (
                palette.SERVER_LIST_FAVORITE_FG
                if palette.SERVER_LIST_FAVORITE_FG is not None
                else ThemeManager._hex_to_rgb_tuple(text)
            ),
        )

    @staticmethod
    def _hex_to_rgb_tuple(hex_color: str) -> tuple[int, int, int]:
        """Convert hex color string to RGB tuple."""
        return PaletteEngine.hex_to_rgb_tuple(hex_color)

    @staticmethod
    def _hex_to_rgba_tuple(
        hex_color: str, alpha: float = 1.0
    ) -> tuple[int, int, int, int]:
        """Convert hex color string to RGBA tuple with alpha (0.0-1.0)."""
        return PaletteEngine.hex_to_rgba_tuple(hex_color, alpha)

    def register_themeable_widget(self, widget: Any) -> None:
        """Register a widget that has an update_theme() method for theme changes.

        Args:
            widget: Widget instance with update_theme() method

        """
        if not callable(getattr(widget, "update_theme", None)):
            logger.warning(
                f"Widget {widget.__class__.__name__} does not have callable update_theme() method"
            )
            return
        self._signals.theme_changed.connect(widget.update_theme)

    def _notify_theme_issues_once(self, theme_mode: str) -> None:
        """Show one-time toasts for unresolvable themes and invalid theme files.

        Theme JSON files that fail to load are only logged; without a
        notification the user never learns their custom theme was ignored.
        Runs at most once per session on the first :meth:`apply_theme` call.
        """
        if self._theme_issue_notified:
            return
        self._theme_issue_notified = True
        try:
            from gui.common.toast_notification import ToastLevel, show_toast
        except ImportError:
            return
        if theme_mode != "Native" and theme_registry.resolve_theme(theme_mode) is None:
            show_toast(
                _("Theme '{}' is not available; Dark is used instead.").format(
                    theme_mode
                ),
                ToastLevel.WARNING,
            )
        errors = theme_registry.theme_load_errors()
        if errors:
            names = ", ".join(error.split(":", 1)[0] for error in errors[:3])
            if len(errors) > 3:
                names += ", ..."
            show_toast(
                _("Some theme files could not be loaded and were ignored: {}").format(
                    names
                ),
                ToastLevel.WARNING,
            )

    def apply_theme(self) -> None:
        """Apply the current theme based on user preferences."""
        theme_mode = self.preferences_controller.get("theme_mode", "Dark")
        self._current_theme_mode = theme_mode
        # Invalidate any in-flight Native probe: its result must not repaint
        # over a theme applied after it was started.
        self._native_probe_id += 1

        app = cast(QApplication, QApplication.instance())
        if not app:
            return
        self._notify_theme_issues_once(theme_mode)

        if theme_mode == "Native":
            self._apply_provisional_native_theme(app)
            self._probe_native_scheme_async()
            return

        definition = theme_registry.resolve_theme(theme_mode)
        if definition is None:
            logger.warning("Unknown theme %r; falling back to Dark", theme_mode)
            definition = theme_registry.resolve_theme("Dark")
        if definition is None:
            return
        self._apply_resolved_theme(
            app,
            palette=definition.build_palette(),
            theme_mode=definition.name,
            sync_highlight=definition.sync_highlight,
        )
        self._stop_system_monitor()

    def _apply_resolved_theme(
        self,
        app: QApplication,
        *,
        palette: ThemePalette,
        theme_mode: str,
        sync_highlight: bool = False,
        notify: bool = True,
    ) -> None:
        """Write the palette, repaint, and notify — in that order.

        Single entry point for every theme switch, so the Dark, Light and
        Native paths cannot drift apart. The order matters and must not be
        rearranged:

        1. ``install_palette`` installs the new palette, which every later
           step reads;
        2. the Qt palette is installed, which re-polishes the widgets;
        3. the favorite-row tints are derived from ``HIGHLIGHT``/``TEXT`` —
           after the theme apply, because Native mode may replace the
           palette with one derived from the Qt style;
        4. the stylesheet is installed, which re-polishes them again;
        5. widgets are notified last, so their repaint runs against the final
           palette and stylesheet instead of the previous ones.

        ``accent_color`` is baked into ``palette`` by the caller: ``None``
        outside Native mode, where the accent is not part of the palette; in
        that case ``HIGHLIGHT`` follows ``PRIMARY``. Themes with their own
        accent (Native, or a JSON theme declaring ``accent_color``) carry
        their own ``HIGHLIGHT``.
        """
        install_palette(palette)
        if sync_highlight:
            install_highlight(current_palette().PRIMARY)

        if theme_mode == "Native":
            self._apply_native_theme(app)
        elif palette.is_dark:
            self._apply_dark_theme(app)
        else:
            self._apply_light_theme(app)

        self._update_server_list_favorite_colors()
        app.setStyleSheet(self._compose_stylesheet())
        # The console formatter resolves the log colours when a record is
        # formatted, so it must follow the fully resolved palette; without
        # this, records keep the colours installed at startup, which shows
        # near-white text on a light console.
        update_formatter_palettes(current_palette())
        if notify:
            self._notify_theme_change()

    def _compose_stylesheet(self) -> str:
        """Return the full stylesheet for the current palette."""
        return ThemeStylesheetBuilder.compose_stylesheet()

    def _ensure_fusion_style(self, app: QApplication) -> None:
        """Switch to the Fusion style only when it is not already active.

        Recreating an identical style re-polishes every widget and has
        triggered Qt segfaults when the application already holds many
        widgets.
        """
        style = app.style()
        if style is not None and style.objectName() == "fusion":
            self._native_style_name = None
            return
        try:
            app.setStyle("Fusion")
        except (AttributeError, RuntimeError):
            logger.debug("Could not set Fusion style")
        # Fusion replaced whatever style was active, so the cached native
        # style name no longer describes app.style() and must be forgotten;
        # otherwise a later return to Native mode would skip setStyle and
        # keep painting with Fusion.
        self._native_style_name = None

    def _apply_dark_theme(self, app: QApplication) -> None:
        """Apply the dark theme."""
        app.setStyleSheet("")
        self._ensure_fusion_style(app)
        app.setPalette(self._build_dark_palette())
        for widget in QApplication.allWidgets():
            widget.update()
        logger.info("Dark theme applied")

    def _apply_light_theme(self, app: QApplication) -> None:
        """Apply the light theme."""
        app.setStyleSheet("")
        self._ensure_fusion_style(app)
        app.setPalette(self._build_light_palette())
        for widget in QApplication.allWidgets():
            widget.update()
        logger.info("Light theme applied")

    def _apply_native_theme(self, app: QApplication) -> None:
        """Apply the native theme using the Qt style of the environment.

        The style is resolved by :meth:`_preferred_native_style_name`:
        ``DAYZQT_QT_STYLE`` first, then ``QT_STYLE_OVERRIDE``, then the
        ``widgetStyle`` configured in ``kdeglobals`` under KDE Plasma, and
        finally ``Breeze``/``Fusion`` as fallbacks. When the style's own
        palette matches the resolved scheme, the theme colors are derived
        from it so the app follows the environment palette (e.g. Oxygen
        brown); otherwise the fixed native palette is used.
        """
        app.setStyleSheet("")
        style_name = self._ensure_native_style(app)
        logger.info("Native theme applied with Qt style %r", style_name)
        if not self._apply_style_derived_palette(app):
            app.setPalette(self._build_native_palette())
        for widget in QApplication.allWidgets():
            widget.update()

    @staticmethod
    def _apply_style_derived_palette(app: QApplication) -> bool:
        """Derive the theme palette from the active Qt style's own palette.

        ``QStyle.standardPalette()`` exposes the colors the style paints
        natively (brown for Oxygen dark, blue-grey for Breeze, ...). When its
        luminance matches the resolved scheme, the :class:`ThemePalette` is
        rebuilt from those colors so the QSS follows the style instead of the
        fixed DayZQt grays, and the application palette keeps the style colors
        with only the highlight swapped for the system accent.

        Returns True when the derived palette was installed; False when the
        style palette is unusable or contradicts the scheme (e.g. Fusion's
        light standard palette under a dark scheme), in which case the caller
        falls back to :meth:`_build_native_palette`.
        """
        style_palette: QPalette | None = None
        if is_kde_session():
            # Under Plasma the authoritative colors live in kdeglobals;
            # QStyle.standardPalette() caches them and never tracks
            # Look-and-Feel switches while the app runs.
            style_palette = ThemeManager._kde_color_scheme_palette()
        if style_palette is None:
            style = app.style()
            if style is None:
                return False
            style_palette = style.standardPalette()
        window = style_palette.color(QPalette.ColorRole.Window)
        if not window.isValid():
            return False
        window_hex = window.name()
        red, green, blue = PaletteEngine.hex_to_rgb_tuple(window_hex)
        colors = current_palette()
        if PaletteEngine.is_dark_rgb(red, green, blue) != colors.is_dark:
            return False

        derived = theme_palette_from_qpalette(
            style_palette, colors.is_dark, colors.accent_color
        )
        install_palette(derived)

        app_palette = QPalette(style_palette)
        highlight = QColor(derived.HIGHLIGHT)
        app_palette.setColor(QPalette.ColorRole.Highlight, highlight)
        app_palette.setColor(
            QPalette.ColorRole.HighlightedText,
            QColor(PaletteEngine.contrast_text(derived.HIGHLIGHT)),
        )
        app_palette.setColor(QPalette.ColorRole.Link, highlight)
        app.setPalette(app_palette)
        logger.debug("Native theme follows style palette (window=%s)", window_hex)
        return True

    #: Environment variable forcing a specific Qt style in Native mode
    #: (e.g. ``DAYZQT_QT_STYLE=Breeze``). Useful when auto-detection misses
    #: the KDE/Breeze Qt plugin.
    _QT_STYLE_ENV = "DAYZQT_QT_STYLE"

    #: ``kdeglobals`` files watched for live Plasma theme changes: the user
    #: config first, then the Look-and-Feel defaults directory.
    _KDE_GLOBALS_PATHS = (
        Path.home() / ".config" / "kdeglobals",
        Path.home() / ".config" / "kdedefaults" / "kdeglobals",
    )

    @staticmethod
    def _registered_style_key(desired: str) -> str | None:
        """Return the ``QStyleFactory`` key matching ``desired``, or None."""
        try:
            from PyQt6.QtWidgets import QStyleFactory

            style_keys = QStyleFactory.keys()
            for key in style_keys:
                if key.lower() == desired.lower():
                    return key
        except (ImportError, RuntimeError):
            pass
        return None

    @staticmethod
    def _kde_widget_style() -> str | None:
        """Return the Qt style configured by KDE Plasma, if any.

        Plasma records the widget style as ``widgetStyle`` in the ``[KDE]``
        group of ``kdeglobals`` (e.g. ``Breeze``, ``Oxygen``). Look-and-
        Feel packages write it to ``kdedefaults``, so kreadconfig is
        preferred; the INI files are parsed directly as a fallback.
        """
        value = read_kde_config("KDE", "widgetStyle")
        if value:
            return value.strip()
        return ThemeManager._kde_widget_style_from_ini()

    @staticmethod
    def _kde_globals_ini_paths() -> list[Path]:
        """Return kdeglobals files in KConfig cascade order for INI parsing.

        Mirrors what ``kreadconfig`` resolves: every ``XDG_CONFIG_DIRS``
        entry contributes a ``kdedefaults`` file and a regular one, then
        ``XDG_CONFIG_HOME`` (default ``~/.config``) contributes its pair
        last so user settings win. All ``kdedefaults`` are read before all
        regular files, matching KConfig's defaults-below-config rule.
        """
        config_dirs = [
            Path(directory)
            for directory in os.environ.get("XDG_CONFIG_DIRS", "/etc/xdg").split(":")
            if directory
        ]
        config_home = Path(os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config")
        dirs = list(dict.fromkeys([*config_dirs, config_home]))
        return [d / "kdedefaults" / "kdeglobals" for d in dirs] + [
            d / "kdeglobals" for d in dirs
        ]

    @classmethod
    def _kdeglobals_parser(cls) -> configparser.ConfigParser | None:
        """Return the merged kdeglobals INI, or None when unreadable."""
        paths = [p for p in cls._kde_globals_ini_paths() if p.is_file()]
        if not paths:
            return None
        parser = configparser.ConfigParser()
        try:
            parser.read(paths, encoding="utf-8")
        except configparser.Error:
            return None
        return parser

    @staticmethod
    def _kde_color_scheme_palette() -> QPalette | None:
        """Build a QPalette from the live kdeglobals ``[Colors:*]`` scheme.

        ``QStyle.standardPalette()`` caches the KDE color scheme and never
        reflects Look-and-Feel switches while the app runs, which leaves the
        derived palette stuck on the previous scheme. Parsing kdeglobals
        directly is cheap (a few hundred lines of INI) and always current.
        """
        parser = ThemeManager._kdeglobals_parser()
        if parser is None:
            return None

        def color(group: str, key: str) -> str | None:
            section = f"Colors:{group}"
            if not parser.has_option(section, key):
                return None
            return kde_color_value_to_hex(parser.get(section, key))

        def required(group: str, key: str) -> QColor | None:
            hexcolor = color(group, key)
            return QColor(hexcolor) if hexcolor else None

        window = required("Window", "BackgroundNormal")
        if window is None:
            return None

        palette = QPalette()
        palette.setColor(QPalette.ColorRole.Window, window)
        explicit: dict[QPalette.ColorRole, QColor] = {}
        for role, group, key in (
            (QPalette.ColorRole.WindowText, "Window", "ForegroundNormal"),
            (QPalette.ColorRole.Text, "Window", "ForegroundNormal"),
            (QPalette.ColorRole.Base, "View", "BackgroundNormal"),
            (QPalette.ColorRole.AlternateBase, "View", "BackgroundAlternate"),
            (QPalette.ColorRole.Button, "Button", "BackgroundNormal"),
            (QPalette.ColorRole.ButtonText, "Button", "ForegroundNormal"),
            (QPalette.ColorRole.Highlight, "Selection", "BackgroundNormal"),
            (
                QPalette.ColorRole.HighlightedText,
                "Selection",
                "ForegroundNormal",
            ),
            (QPalette.ColorRole.ToolTipBase, "Tooltip", "BackgroundNormal"),
            (QPalette.ColorRole.ToolTipText, "Tooltip", "ForegroundNormal"),
            (QPalette.ColorRole.PlaceholderText, "Window", "ForegroundInactive"),
            (QPalette.ColorRole.Link, "Window", "ForegroundLink"),
        ):
            qcolor = required(group, key)
            if qcolor is not None:
                explicit[role] = qcolor
                palette.setColor(role, qcolor)

        # QPalette() defaults are valid colors, so a missing kdeglobals
        # entry would silently yield dark text on a dark window; guarantee
        # readable text roles from the sampled window/highlight instead.
        window_hex = window.name()
        text = explicit.get(QPalette.ColorRole.WindowText) or QColor(
            PaletteEngine.contrast_text(window_hex)
        )
        palette.setColor(QPalette.ColorRole.WindowText, text)
        palette.setColor(QPalette.ColorRole.Text, text)
        highlight = explicit.get(QPalette.ColorRole.Highlight)
        if highlight is not None:
            palette.setColor(
                QPalette.ColorRole.HighlightedText,
                explicit.get(QPalette.ColorRole.HighlightedText)
                or QColor(PaletteEngine.contrast_text(highlight.name())),
            )
        if QPalette.ColorRole.PlaceholderText not in explicit:
            palette.setColor(
                QPalette.ColorRole.PlaceholderText,
                QColor(PaletteEngine.mix_hex(text.name(), window_hex, 0.5)),
            )
        if QPalette.ColorRole.Link not in explicit:
            palette.setColor(
                QPalette.ColorRole.Link,
                highlight or QColor(PaletteEngine.contrast_text(window_hex)),
            )
        return palette

    @staticmethod
    def _kde_widget_style_from_ini() -> str | None:
        """Parse the kdeglobals INI files directly, without subprocesses.

        Used on the GUI thread where spawning ``kreadconfig`` would block.
        Paths follow the KConfig cascade (system defaults first, user
        config last) so the result matches what ``kreadconfig`` reports.
        """
        parser = ThemeManager._kdeglobals_parser()
        if parser is None or not parser.has_option("KDE", "widgetStyle"):
            return None
        return parser.get("KDE", "widgetStyle").strip() or None

    @staticmethod
    def _preferred_native_style_name() -> str:
        """Return the Qt style name to use in Native mode.

        Native means "the style of the user's environment", resolved in
        this order:

        1. ``DAYZQT_QT_STYLE`` environment variable (manual override);
        2. ``QT_STYLE_OVERRIDE`` environment variable (Qt-level override);
        3. the ``widgetStyle`` recorded by KDE Plasma in kdeglobals;
        4. ``Breeze`` under KDE Plasma when available;
        5. ``Fusion`` everywhere else (Fusion-calibrated QSS).
        """
        for env_var in (ThemeManager._QT_STYLE_ENV, "QT_STYLE_OVERRIDE"):
            desired = os.environ.get(env_var, "").strip()
            if not desired:
                continue
            key = ThemeManager._registered_style_key(desired)
            if key is not None:
                return key
            logger.warning(
                "%s=%r does not match any registered Qt style; ignoring it",
                env_var,
                desired,
            )
        if is_kde_session():
            kde_style = ThemeManager._kde_widget_style()
            if kde_style is not None:
                key = ThemeManager._registered_style_key(kde_style)
                if key is not None:
                    return key
                logger.warning(
                    "KDE widgetStyle %r is not available as a Qt style; "
                    "falling back",
                    kde_style,
                )
            breeze = ThemeManager._registered_style_key("breeze")
            if breeze is not None:
                return breeze
            logger.warning(
                "KDE Plasma detected but no usable Qt style plugin is "
                "available; falling back to Fusion"
            )
        return "Fusion"

    def _native_style_candidate(self) -> str:
        """Return the style key Native mode would select right now.

        Mirrors :meth:`_preferred_native_style_name` but reads kdeglobals
        INI files only — no ``kreadconfig`` subprocess — so it is cheap
        enough to run on the GUI thread for change detection. Used to
        notice Look-and-Feel switches that keep the same dark/light
        scheme and accent (e.g. Breeze Dark -> Oxygen Dark).
        """
        for env_var in (ThemeManager._QT_STYLE_ENV, "QT_STYLE_OVERRIDE"):
            desired = os.environ.get(env_var, "").strip()
            if not desired:
                continue
            key = ThemeManager._registered_style_key(desired)
            if key is not None:
                return key
        if is_kde_session():
            kde_style = ThemeManager._kde_widget_style_from_ini()
            if kde_style is not None:
                key = ThemeManager._registered_style_key(kde_style)
                if key is not None:
                    return key
            breeze = ThemeManager._registered_style_key("breeze")
            if breeze is not None:
                return breeze
        return "Fusion"

    def _ensure_native_style(self, app: QApplication) -> str:
        """Switch to the preferred native style when not already active.

        Returns the style name that was applied (or already active).

        Recreating an identical style re-polishes every widget and has
        triggered Qt segfaults when the application already holds many
        widgets. Third-party styles (e.g. KVantum) can report an
        ``objectName()`` that differs from their ``QStyleFactory`` key, so
        the last requested style name is remembered as well.
        """
        style_name = ThemeManager._preferred_native_style_name()
        style = app.style()
        if style is not None and style.objectName().lower() == style_name.lower():
            self._native_style_name = style_name
            return style_name
        if self._native_style_name == style_name:
            return style_name
        try:
            app.setStyle(style_name)
        except (AttributeError, RuntimeError):
            logger.warning(
                "Could not set Qt style %r; keeping current style", style_name
            )
            applied = app.style()
            return applied.objectName() if applied is not None else style_name
        self._native_style_name = style_name
        applied = app.style()
        return applied.objectName() if applied is not None else style_name

    def _ensure_system_notifier(self) -> SystemThemeNotifier:
        """Return the cross-thread notifier, creating and wiring it once."""
        if self._system_notifier is None:
            self._system_notifier = SystemThemeNotifier()
            self._system_notifier.systemThemeChanged.connect(
                self._on_system_theme_changed
            )
            self._system_notifier.nativeSchemeProbed.connect(
                self._on_native_scheme_probed
            )
        return self._system_notifier

    def _apply_provisional_native_theme(self, app: QApplication) -> None:
        """Paint an immediate Qt-only guess before the async probe resolves.

        Without it the first frame uses the platform defaults (e.g. the
        Oxygen browns) and the resolved palette lands a few hundred ms
        later, producing a visible flash. The guess uses style hints and
        the window palette only — no subprocesses — so it is instant; the
        probe result overwrites it when it arrives.
        """
        qt_dark = qt_color_scheme_is_dark(app)
        is_dark = qt_dark if qt_dark is not None else window_palette_is_dark(app)
        self._apply_resolved_theme(
            app,
            palette=build_palette(is_dark, None),
            theme_mode="Native",
        )

    def _probe_native_scheme_async(self) -> None:
        """Probe the OS scheme on a worker thread, then apply on the GUI thread.

        The probes spawn ``gsettings``/``kreadconfig`` subprocesses with a
        multi-second timeout each; running them on the GUI thread could freeze
        the interface at startup or when the user switches to Native.
        """
        probe_id = self._native_probe_id
        notifier = self._ensure_system_notifier()
        thread = threading.Thread(
            target=self._native_probe_worker,
            args=(notifier, probe_id),
            name="dayzqt-native-theme-probe",
            daemon=True,
        )
        thread.start()
        logger.debug("Native theme probe started")

    @staticmethod
    def _probe_subprocesses() -> tuple[bool | None, str | None]:
        """Run the subprocess-only OS probes; safe on a worker thread."""
        try:
            return probe_system_dark(), detect_system_accent_color()
        except Exception:  # pylint: disable=broad-exception-caught
            logger.exception("Native theme probe failed")
            return None, None

    @staticmethod
    def _native_probe_worker(notifier: SystemThemeNotifier, probe_id: int) -> None:
        """Worker-thread body: subprocess-only probes, no Qt access."""
        is_dark, accent_color = ThemeManager._probe_subprocesses()
        notifier.nativeSchemeProbed.emit(probe_id, is_dark, accent_color)

    def _on_native_scheme_probed(
        self, probe_id: int, probed_dark: Any, probed_accent: Any
    ) -> None:
        """Apply the Native palette once the worker-thread probe resolves."""
        if probe_id != self._native_probe_id:
            return
        app: QCoreApplication | None = QApplication.instance()
        if not isinstance(app, QApplication):
            return
        is_dark = (
            probed_dark
            if isinstance(probed_dark, bool)
            else self._detect_system_dark(app)
        )
        accent_color = (
            probed_accent
            if isinstance(probed_accent, str)
            else self._detect_system_accent_color()
        )
        self._apply_resolved_theme(
            app,
            palette=build_palette(is_dark, accent_color),
            theme_mode="Native",
        )
        self._start_system_monitor(is_dark=is_dark, accent_color=accent_color)

    def _start_system_monitor(
        self, is_dark: bool | None = None, accent_color: str | None = None
    ) -> None:
        """Start real-time OS theme monitoring (Native mode only).

        Args:
            is_dark: Precomputed dark/light scheme; detected when omitted.
            accent_color: Precomputed accent; detected when omitted.

        """
        app = cast(QApplication, QApplication.instance())
        self._last_system_dark = (
            is_dark if isinstance(is_dark, bool) else self._detect_system_dark(app)
        )
        self._last_accent_color = (
            accent_color
            if isinstance(accent_color, str)
            else self._detect_system_accent_color()
        )

        self._ensure_system_notifier()

        style_hints = app.styleHints()
        if style_hints is not None:
            with contextlib.suppress(TypeError, RuntimeError):
                style_hints.colorSchemeChanged.connect(
                    self._on_qt_color_scheme_changed,
                    Qt.ConnectionType.UniqueConnection,  # type: ignore[call-arg]
                )

        if is_kde_session():
            self._start_kde_watcher()
        elif self._gsettings_thread is None or not self._gsettings_thread.is_alive():
            self._gsettings_stop = False
            self._gsettings_thread = threading.Thread(
                target=self._gsettings_monitor_loop,
                name="dayzqt-gnome-theme-monitor",
                daemon=True,
            )
            self._gsettings_thread.start()
            with contextlib.suppress(TypeError, RuntimeError):
                app.aboutToQuit.connect(
                    self.cleanup,
                    Qt.ConnectionType.UniqueConnection,  # type: ignore[call-arg]
                )
            logger.debug("System theme monitor started (Native mode)")

    def _stop_system_monitor(self) -> None:
        """Stop OS theme monitoring when leaving Native mode."""
        logger.debug("System theme monitor stopping")
        self._gsettings_stop = True
        # Terminate the monitor process so the reader thread sees EOF and
        # exits even when gsettings produces no further events.
        proc = self._gsettings_proc
        if proc is not None:
            with contextlib.suppress(OSError, subprocess.SubprocessError):
                proc.terminate()
            with contextlib.suppress(OSError, subprocess.SubprocessError):
                proc.wait(timeout=1.0)
        app: QCoreApplication | None = QApplication.instance()
        style_hints = app.styleHints() if isinstance(app, QApplication) else None
        if style_hints is not None:
            with contextlib.suppress(TypeError, RuntimeError):
                style_hints.colorSchemeChanged.disconnect(
                    self._on_qt_color_scheme_changed
                )
        thread = self._gsettings_thread
        self._gsettings_thread = None
        self._gsettings_proc = None
        if thread is not None and thread.is_alive():
            thread.join(timeout=1.0)
        watcher = self._kde_watcher
        self._kde_watcher = None
        if watcher is not None:
            with contextlib.suppress(TypeError, RuntimeError):
                watcher.fileChanged.disconnect(self._on_kde_config_changed)
            watcher.deleteLater()
        if isinstance(app, QApplication):
            with contextlib.suppress(TypeError, RuntimeError):
                app.aboutToQuit.disconnect(self.cleanup)
        self._last_system_dark = None
        self._last_accent_color = None

    def _on_qt_color_scheme_changed(self, scheme: Optional["Qt.ColorScheme"]) -> None:
        """React to Qt's native color scheme change signal."""
        app = cast(QApplication, QApplication.instance())
        if scheme is not None:
            is_dark = scheme == Qt.ColorScheme.Dark
        else:
            is_dark = self._detect_system_dark(app)
        self._apply_system_theme_if_changed(is_dark)

    def _on_system_theme_changed(
        self, probed_dark: Any = None, probed_accent: Any = None
    ) -> None:
        """React to a GSettings change (color-scheme or accent-color).

        The monitor thread pre-computes both values with subprocess probes;
        ``None`` means the probe was inconclusive and the GUI-side detection
        (which may need ``QApplication``) must run instead.
        """
        app = cast(QApplication, QApplication.instance())
        is_dark = (
            probed_dark
            if isinstance(probed_dark, bool)
            else self._detect_system_dark(app)
        )
        accent_color = (
            probed_accent
            if isinstance(probed_accent, str)
            else self._detect_system_accent_color()
        )
        self._reapply_native_theme_if_changed(app, is_dark, accent_color)

    def _reapply_native_theme_if_changed(
        self, app: QApplication, is_dark: bool, accent_color: str | None
    ) -> None:
        """Re-apply the native theme if brightness or accent changed."""
        if self._current_theme_mode != "Native":
            return
        # The style is part of the change key: a Look-and-Feel switch can
        # keep the same dark/light scheme and accent (Breeze Dark ->
        # Oxygen Dark) while widgetStyle — and therefore the derived
        # palette — must still be re-applied.
        style_candidate = self._native_style_candidate()
        if (
            self._last_system_dark == is_dark
            and self._last_accent_color == accent_color
            and self._native_style_name == style_candidate
        ):
            return
        self._last_system_dark = is_dark
        self._last_accent_color = accent_color
        logger.info(f"System theme changed (dark={is_dark}, accent={accent_color})")
        self._apply_resolved_theme(
            app,
            palette=build_palette(is_dark, accent_color),
            theme_mode="Native",
        )

    def _apply_system_theme_if_changed(self, is_dark: bool) -> None:
        """Re-apply the native theme when notified by Qt colorScheme signal."""
        if self._last_system_dark == is_dark:
            return
        app = cast(QApplication, QApplication.instance())
        self._reapply_native_theme_if_changed(
            app, is_dark, self._detect_system_accent_color()
        )

    def _gsettings_monitor_loop(self) -> None:
        """Background thread: stream GNOME interface schema changes via gsettings.

        Monitors the entire org.gnome.desktop.interface schema so that
        color-scheme AND accent-color changes are both caught.
        """
        try:
            proc = subprocess.Popen(
                ["gsettings", "monitor", "org.gnome.desktop.interface"],
                stdout=subprocess.PIPE,
                stderr=subprocess.DEVNULL,
                text=True,
                bufsize=1,
            )
        except (OSError, subprocess.SubprocessError):
            return

        self._gsettings_proc = proc
        try:
            if proc.stdout is not None:
                for _line in proc.stdout:
                    if self._gsettings_stop:
                        break
                    if self._system_notifier is not None:
                        # Probe here, off the GUI thread: each detection step
                        # spawns subprocesses that would otherwise block the
                        # UI on every schema change event.
                        self._system_notifier.systemThemeChanged.emit(
                            probe_system_dark(), detect_system_accent_color()
                        )
        finally:
            if self._gsettings_proc is proc:
                self._gsettings_proc = None
            proc.terminate()
            try:
                proc.wait(timeout=2)
            except subprocess.TimeoutExpired:
                proc.kill()

    def _start_kde_watcher(self) -> None:
        """Watch kdeglobals files so Plasma theme switches are caught live.

        KConfig rewrites ``kdeglobals`` in place on every Look-and-Feel or
        color-scheme change; ``QFileSystemWatcher`` reports each write on
        the GUI thread, and the actual probes run on a short-lived worker
        thread so the UI never blocks on ``kreadconfig``.
        """
        if self._kde_watcher is not None:
            return
        watcher = QFileSystemWatcher()
        for path in self._KDE_GLOBALS_PATHS:
            if path.is_file():
                watcher.addPath(str(path))
        if not watcher.files():
            logger.debug("No kdeglobals file to watch; KDE live updates off")
            watcher.deleteLater()
            return
        watcher.fileChanged.connect(self._on_kde_config_changed)
        self._kde_watcher = watcher
        logger.debug("KDE theme monitor started (watching %s)", watcher.files())

    def _on_kde_config_changed(self, path: str) -> None:
        """React to a kdeglobals write: re-probe off the GUI thread."""
        watcher = self._kde_watcher
        # QFileSystemWatcher drops paths that were deleted or replaced;
        # re-add so subsequent writes keep being reported.
        if watcher is not None and Path(path).is_file() and path not in watcher.files():
            watcher.addPath(path)
        notifier = self._system_notifier
        if notifier is None:
            return
        thread = threading.Thread(
            target=self._kde_probe_worker,
            args=(notifier,),
            name="dayzqt-kde-theme-probe",
            daemon=True,
        )
        thread.start()

    @staticmethod
    def _kde_probe_worker(notifier: SystemThemeNotifier) -> None:
        """Worker-thread body for kdeglobals change events."""
        is_dark, accent_color = ThemeManager._probe_subprocesses()
        notifier.systemThemeChanged.emit(is_dark, accent_color)

    @staticmethod
    def _detect_system_dark(app: QApplication) -> bool:
        """Detect whether the OS uses a dark color scheme."""
        return detect_system_dark(app)

    @staticmethod
    def _detect_system_accent_color() -> str | None:
        """Detect the system accent color via gsettings or KDE config."""
        return detect_system_accent_color()

    @staticmethod
    def _input_surface(colors: "ThemePalette") -> QColor:
        """Return the palette Base role: the fill Fusion gives input fields.

        One step away from Window so the checkbox/radio indicators, which
        Fusion also paints with Base, stay visible on the window surface.
        """
        return input_surface(colors)

    @staticmethod
    def _build_dark_palette() -> QPalette:
        """Build a dark Fusion palette from the installed theme colors."""
        return build_dark_palette()

    @staticmethod
    def _build_light_palette() -> QPalette:
        """Build a light Fusion palette from the installed theme colors."""
        return build_light_palette()

    @staticmethod
    def _build_native_palette() -> QPalette:
        """Build a Fusion palette for the native theme.

        Reads the installed palette, which is set before calling this method
        via install_palette(build_palette(is_dark, accent_color)).
        """
        return build_native_palette()

    def get_primary_color(self) -> QColor | None:
        """Get the primary color from the currently active theme.

        In Native mode, returns the system accent color (HIGHLIGHT).
        In Light/Dark modes, returns the fixed PRIMARY color.
        """
        return QColor(theme_primary_color())

    def get_text_color(self) -> QColor | None:
        """Get the text color from the currently active theme."""
        return QColor(theme_text_color())

    def unregister_themeable_widget(self, widget: Any) -> None:
        """Unregister a widget from theme updates."""
        with contextlib.suppress(TypeError, RuntimeError):
            self._signals.theme_changed.disconnect(widget.update_theme)
