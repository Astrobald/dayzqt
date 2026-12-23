"""QSS stylesheet composition for the resolved application theme.

Builds the stylesheets applied to ``QApplication`` and to individual widgets:
the shared ``common.qss`` file with every ``{placeholder}`` token resolved
against the installed :class:`ThemePalette`, the tooltip stylesheet, and a
minimal fallback used when the QSS file cannot be read.

All methods are static and read the installed palette through
:func:`gui.theme.colors.current_palette`, so they stay trivially testable.
"""

from pathlib import Path

from PyQt6.QtGui import QColor

from core.utils.safe_logging import get_safe_logger
from gui.theme.colors import action_button_color, current_palette
from gui.theme.palette_engine import PaletteEngine
from gui.theme.palette_factory import input_surface

logger = get_safe_logger(__name__)

__all__ = ["ThemeStylesheetBuilder"]


class ThemeStylesheetBuilder:
    """Compose QSS stylesheets from the installed theme palette."""

    @staticmethod
    def tooltip_stylesheet() -> str:
        """Get CSS stylesheet for tooltips.

        An explicit ``TOOLTIP_BACKGROUND`` palette value wins; otherwise
        the background keeps only a subtle accent tint so the tooltip stays
        readable without the strong accent block: over the window base in
        light themes, over the raised surface in dark themes where the window
        base would make the tooltip indistinguishable from the background.
        The frame is the background shifted toward the primary colour: on
        dark themes the shift targets roughly +0.10 luminance over the fill
        so the border reads lighter than the background (as in Brume). When
        the primary sits too close to the fill in luminance for that shift
        to reach the target, mixing further toward it would only oversaturate
        the frame, so the fill is lightened toward white instead, keeping
        its hue family. On light themes the frame reads darker, one step
        toward the primary.
        """
        colors = current_palette()
        fg_color = colors.TOOLTIP_FOREGROUND
        primary = colors.HIGHLIGHT
        surface = colors.SURFACE0 if colors.is_dark else colors.BASE
        background = colors.TOOLTIP_BACKGROUND or PaletteEngine.mix_hex(
            surface, primary, 0.20
        )
        border_color = PaletteEngine.mix_hex(background, primary, 0.35)
        if colors.is_dark:
            bg_luminance = PaletteEngine.relative_luminance(
                *PaletteEngine.hex_to_rgb_tuple(background)
            )
            primary_luminance = PaletteEngine.relative_luminance(
                *PaletteEngine.hex_to_rgb_tuple(primary)
            )
            candidate = border_color
            candidate_luminance = bg_luminance
            span = primary_luminance - bg_luminance
            if span > 0:
                ratio = min(0.85, max(0.35, 0.10 / span))
                candidate = PaletteEngine.mix_hex(background, primary, ratio)
                candidate_luminance = PaletteEngine.relative_luminance(
                    *PaletteEngine.hex_to_rgb_tuple(candidate)
                )
            if candidate_luminance - bg_luminance >= 0.095:
                border_color = candidate
            else:
                white_ratio = min(0.50, max(0.05, 0.10 / (1.0 - bg_luminance)))
                border_color = PaletteEngine.mix_hex(background, "#ffffff", white_ratio)

        return f"""
            QToolTip {{
                background-color: {background};
                color: {fg_color};
                border: 1px solid {border_color};
                padding: 4px;
                border-radius: 3px;
            }}
        """

    @staticmethod
    def compose_stylesheet() -> str:
        """Return the full stylesheet for the current palette."""
        common = ThemeStylesheetBuilder.common_stylesheet() or ""
        tooltip = ThemeStylesheetBuilder.tooltip_stylesheet() or ""
        return common + tooltip

    @staticmethod
    def _common_qss_path() -> Path:
        """Return the path of the shared ``common.qss`` stylesheet."""
        return (
            Path(__file__).resolve().parent.parent
            / "resources"
            / "styles"
            / "common.qss"
        )

    @staticmethod
    def load_common_qss() -> str:
        """Load the raw common.qss file content without placeholder replacement."""
        with open(ThemeStylesheetBuilder._common_qss_path(), encoding="utf-8") as f:
            return f.read()

    @staticmethod
    def common_stylesheet() -> str:
        """Get the unified common stylesheet with theme variables replaced."""
        try:
            common_qss_path = ThemeStylesheetBuilder._common_qss_path()

            if not common_qss_path.exists():
                return ThemeStylesheetBuilder.fallback_stylesheet()

            with open(common_qss_path, encoding="utf-8") as f:
                stylesheet = f.read()

            theme_colors = ThemeStylesheetBuilder.css_color_map()
            replacements = ThemeStylesheetBuilder.placeholder_replacements(theme_colors)

            for placeholder, color in replacements.items():
                stylesheet = stylesheet.replace(placeholder, color)

            unresolved = PaletteEngine.find_unresolved_placeholders(stylesheet)
            if unresolved:
                logger.error(
                    "Unresolved placeholders in common.qss: %s", ", ".join(unresolved)
                )
                return ThemeStylesheetBuilder.fallback_stylesheet()

            return stylesheet

        except (AttributeError, FileNotFoundError, OSError, ValueError):
            logger.error("Failed to load common stylesheet")
            return ThemeStylesheetBuilder.fallback_stylesheet()

    @staticmethod
    def placeholder_replacements(theme_colors: dict[str, str]) -> dict[str, str]:
        """Map every ``{placeholder}`` of common.qss to a concrete color.

        Every token used by the stylesheet must be listed here: Qt discards the
        entire stylesheet as soon as one token remains unresolved.
        """
        primary = theme_colors.get("primary", "#007acc")
        secondary = theme_colors.get("secondary", "#808080")
        error = theme_colors.get("red", "#f44336")
        success = theme_colors.get("green", "#4caf50")
        warning = theme_colors.get("yellow", "#ff9800")
        text = theme_colors.get("text", "#333333")
        surface0 = theme_colors.get("surface0", "#cccccc")
        surface1 = theme_colors.get("surface1", "#f5f5f5")
        base = theme_colors.get("base", "#ffffff")

        # Soft disabled button: colors follow the theme so the disabled
        # state stays as visually unobtrusive as the enabled one. On dark
        # themes a bright border/fill reads as a bigger button, so the
        # block is kept flat and close to the enabled button's contrast.
        # The fill is its own palette colour (DISABLED_FILL), so a theme
        # can detach it from SURFACE0 (the input field color).
        subtext0 = theme_colors.get("subtext0", "#808080")
        disabled_fill = current_palette().DISABLED_FILL
        if current_palette().is_dark:
            disabled_frame = PaletteEngine.mix_hex(base, surface0, 0.20)
            disabled_frame_light = disabled_frame
            disabled_frame_dark = disabled_frame
        else:
            disabled_frame = PaletteEngine.mix_hex(surface0, subtext0, 0.30)
            disabled_frame_light = PaletteEngine.mix_hex(
                disabled_frame, "#ffffff", 0.30
            )
            disabled_frame_dark = PaletteEngine.mix_hex(disabled_frame, "#000000", 0.10)

        # Fusion outlines native inputs (spin boxes, combos) with
        # Window.darker(140); mirroring it keeps the styled QLineEdit on
        # the exact same frame.
        input_border = QColor(base).darker(140).name()

        # Blending toward ``text`` (lighter on dark themes, darker on light ones)
        # and toward ``base`` yields the same visual intent for both themes.
        replacements = {
            # Buttons
            # The primary button has no QSS background: its fill is the Button
            # role of the widget palette, painted by the native style.
            "{primary_text_color}": PaletteEngine.contrast_text(action_button_color()),
            "{secondary_color}": secondary,
            "{secondary_hover_color}": PaletteEngine.mix_hex(secondary, text, 0.25),
            "{secondary_hover_border}": PaletteEngine.mix_hex(secondary, text, 0.45),
            # Semantic colors
            "{error_color}": error,
            "{error_hover_color}": PaletteEngine.shade_hex(error, 0.85),
            "{error_hover_border}": PaletteEngine.shade_hex(error, 0.85),
            "{success_color}": success,
            "{success_border_color}": PaletteEngine.mix_hex(success, base, 0.45),
            "{success_bg_color}": PaletteEngine.mix_hex(success, base, 0.80),
            "{success_text_color}": success,
            "{warning_color}": warning,
            "{warning_border_color}": PaletteEngine.mix_hex(warning, base, 0.45),
            "{warning_bg_color}": PaletteEngine.mix_hex(warning, base, 0.80),
            "{warning_text_color}": warning,
            # Text
            "{text_color}": text,
            "{header_color}": text,
            "{caption_color}": theme_colors.get("subtext1", "#666666"),
            "{white_color}": "#ffffff",
            # Surfaces
            "{border_color}": surface0,
            "{mantle}": theme_colors.get("mantle", "#2d2d2d"),
            "{table_alternate_color}": surface1,
            "{table_grid_color}": surface0,
            "{table_selection_color}": primary,
            "{table_selection_text}": PaletteEngine.contrast_text(primary),
            "{table_header_bg}": surface1,
            "{table_header_text}": text,
            "{table_border_color}": surface0,
            "{list_background_color}": theme_colors.get(
                "list_background", current_palette().LIST_BACKGROUND
            ),
            "{list_alternate_background_color}": theme_colors.get(
                "list_alternate_background",
                current_palette().LIST_ALTERNATE_BACKGROUND,
            ),
            "{list_grid_color}": theme_colors.get(
                "list_grid_color", current_palette().LIST_GRID_COLOR
            ),
            "{dialog_bg_color}": base,
            "{dialog_border_color}": surface0,
            "{frame_color}": theme_colors.get(
                "frame_color", current_palette().FRAME_COLOR
            ),
            # Inputs — mirror what Fusion paints natively for a plain
            # input: the frame is Window.darker(140) and the field is the
            # Base role (see input_surface). QAbstractSpinBox gets no QSS
            # rule so its up/down buttons stay native Fusion.
            "{input_border_color}": input_border,
            "{input_bg_color}": input_surface(current_palette()).name(),
            "{input_text_color}": text,
            "{input_focus_border_color}": input_border,
            # Soft disabled button
            "{light_disabled_button_fill}": disabled_fill,
            "{light_disabled_button_text}": subtext0,
            "{light_disabled_button_frame}": disabled_frame,
            "{light_disabled_button_frame_light}": disabled_frame_light,
            "{light_disabled_button_frame_dark}": disabled_frame_dark,
            "{console_bg_color}": current_palette().CONSOLE_BG or "",
            "{console_fg_color}": current_palette().CONSOLE_FG or "",
            "{console_border_color}": current_palette().CONSOLE_BORDER or "",
            # Additional surfaces for group boxes, separators, hover states
            "{overlay1_color}": theme_colors.get(
                "overlay1", current_palette().OVERLAY1
            ),
            "{overlay2_color}": theme_colors.get(
                "overlay2", current_palette().OVERLAY2
            ),
            "{surface2_color}": theme_colors.get(
                "surface2", current_palette().SURFACE2
            ),
            "{mantle_color}": theme_colors.get("mantle", current_palette().MANTLE),
        }
        return replacements

    @staticmethod
    def fallback_stylesheet() -> str:
        """Get a minimal fallback stylesheet when common.qss is not available."""
        colors = current_palette()
        white_color = "#ffffff"
        secondary_color = colors.SECONDARY
        text_color = colors.TEXT
        border_color = colors.SURFACE0
        table_alternate_color = colors.SURFACE1
        table_grid_color = colors.SURFACE0
        table_selection_color = colors.PRIMARY
        return f"""
            QPushButton[class="primary"] {{
                color: {PaletteEngine.contrast_text(table_selection_color)};
                padding: 8px 16px;
                font-weight: bold;
            }}
            QPushButton.secondary {{
                background-color: {secondary_color};
                color: {text_color};
                border: 1px solid {border_color};
                border-radius: 4px;
                padding: 6px 12px;
            }}
            QTableWidget.styled {{
                alternate-background-color: {table_alternate_color};
                gridline-color: {table_grid_color};
                selection-background-color: {table_selection_color};
                selection-color: {white_color};
            }}
        """

    @staticmethod
    def css_color_map() -> dict[str, str]:
        """Build a color map from the installed palette for CSS substitution.

        In Native mode (when an accent color is set), uses HIGHLIGHT so that
        button styles and CSS placeholders reflect the system accent color.
        """
        colors = current_palette()
        primary = (
            colors.HIGHLIGHT if colors.accent_color is not None else colors.PRIMARY
        )
        return {
            "primary": primary,
            "secondary": colors.SECONDARY,
            "magenta": colors.MAGENTA,
            "red": colors.RED,
            "orange": colors.ORANGE,
            "yellow": colors.YELLOW,
            "green": colors.GREEN,
            "cyan": colors.CYAN,
            "blue": colors.BLUE,
            "text": colors.TEXT,
            "subtext1": colors.SUBTEXT1,
            "subtext0": colors.SUBTEXT0,
            "overlay2": colors.OVERLAY2,
            "overlay1": colors.OVERLAY1,
            "overlay0": colors.OVERLAY0,
            "surface2": colors.SURFACE2,
            "surface1": colors.SURFACE1,
            "surface0": colors.SURFACE0,
            "base": colors.BASE,
            "mantle": colors.MANTLE,
            "crust": colors.CRUST,
            "list_background": colors.LIST_BACKGROUND,
            "list_alternate_background": colors.LIST_ALTERNATE_BACKGROUND,
            "list_grid_color": colors.LIST_GRID_COLOR,
            "frame_color": colors.FRAME_COLOR,
        }
