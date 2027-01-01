"""KdePaletteProvider - pure KDE kdeglobals/INI palette logic.

Extracted from gui/theming/theme_manager.py. Holds the methods that
locate and parse kdeglobals INI files and resolve the Qt style used
in Native mode; none of them depends on ThemeManager instance state.
"""

import configparser
import os
from pathlib import Path

from PyQt6.QtGui import QColor, QPalette

from core.utils.safe_logging import get_safe_logger
from gui.theme.palette_engine import PaletteEngine
from gui.theme.system_theme_detector import (
    is_kde_session,
    kde_color_value_to_hex,
    read_kde_config,
)

__all__ = ["KdePaletteProvider"]

logger = get_safe_logger(__name__)

#: Environment variable forcing a specific Qt style in Native mode
#: (e.g. ``DAYZQT_QT_STYLE=Breeze``). Useful when auto-detection misses
#: the KDE/Breeze Qt plugin.
_QT_STYLE_ENV = "DAYZQT_QT_STYLE"


class KdePaletteProvider:
    """Resolve kdeglobals INI files and the Native-mode Qt style."""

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
    def _kde_widget_style_from_ini() -> str | None:
        """Parse the kdeglobals INI files directly, without subprocesses.

        Used on the GUI thread where spawning ``kreadconfig`` would block.
        Paths follow the KConfig cascade (system defaults first, user
        config last) so the result matches what ``kreadconfig`` reports.
        """
        parser = KdePaletteProvider._kdeglobals_parser()
        if parser is None or not parser.has_option("KDE", "widgetStyle"):
            return None
        return parser.get("KDE", "widgetStyle").strip() or None

    @staticmethod
    def _kde_color_scheme_palette() -> QPalette | None:
        """Build a QPalette from the live kdeglobals ``[Colors:*]`` scheme.

        ``QStyle.standardPalette()`` caches the KDE color scheme and never
        reflects Look-and-Feel switches while the app runs, which leaves the
        derived palette stuck on the previous scheme. Parsing kdeglobals
        directly is cheap (a few hundred lines of INI) and always current.
        """
        parser = KdePaletteProvider._kdeglobals_parser()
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
        return KdePaletteProvider._kde_widget_style_from_ini()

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
        for env_var in (_QT_STYLE_ENV, "QT_STYLE_OVERRIDE"):
            desired = os.environ.get(env_var, "").strip()
            if not desired:
                continue
            key = KdePaletteProvider._registered_style_key(desired)
            if key is not None:
                return key
            logger.warning(
                "%s=%r does not match any registered Qt style; ignoring it",
                env_var,
                desired,
            )
        if is_kde_session():
            kde_style = KdePaletteProvider._kde_widget_style()
            if kde_style is not None:
                key = KdePaletteProvider._registered_style_key(kde_style)
                if key is not None:
                    return key
                logger.warning(
                    "KDE widgetStyle %r is not available as a Qt style; "
                    "falling back",
                    kde_style,
                )
            breeze = KdePaletteProvider._registered_style_key("breeze")
            if breeze is not None:
                return breeze
            logger.warning(
                "KDE Plasma detected but no usable Qt style plugin is "
                "available; falling back to Fusion"
            )
        return "Fusion"

    @staticmethod
    def _native_style_candidate() -> str:
        """Return the style key Native mode would select right now.

        Mirrors :meth:`_preferred_native_style_name` but reads kdeglobals
        INI files only — no ``kreadconfig`` subprocess — so it is cheap
        enough to run on the GUI thread for change detection. Used to
        notice Look-and-Feel switches that keep the same dark/light
        scheme and accent (e.g. Breeze Dark -> Oxygen Dark).
        """
        for env_var in (_QT_STYLE_ENV, "QT_STYLE_OVERRIDE"):
            desired = os.environ.get(env_var, "").strip()
            if not desired:
                continue
            key = KdePaletteProvider._registered_style_key(desired)
            if key is not None:
                return key
        if is_kde_session():
            kde_style = KdePaletteProvider._kde_widget_style_from_ini()
            if kde_style is not None:
                key = KdePaletteProvider._registered_style_key(kde_style)
                if key is not None:
                    return key
            breeze = KdePaletteProvider._registered_style_key("breeze")
            if breeze is not None:
                return breeze
        return "Fusion"
