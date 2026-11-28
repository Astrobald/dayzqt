"""Font Utilities - System Font Management.

Provides utilities for accessing and using system font settings
instead of hardcoded values throughout the application.
"""

import threading
from typing import Optional

from PyQt6.QtGui import QFont, QFontDatabase, QFontInfo

from core.config.default_config import DefaultConfig
from core.utils.safe_logging import get_safe_logger

logger = get_safe_logger(__name__)


class FontManager:
    """Manages font settings using system defaults and preferences."""

    _instance: Optional["FontManager"] = None
    _lock: threading.Lock = threading.Lock()
    _initialized: bool = False

    def __new__(cls) -> "FontManager":
        """Singleton pattern to ensure consistent font management."""
        if cls._instance is None:
            with cls._lock:
                if cls._instance is None:  # Double-checked locking
                    cls._instance = super().__new__(cls)
                    cls._initialized = False
        return cls._instance

    def __init__(self) -> None:
        """Initialize font manager with system font detection."""
        if self._initialized:
            return

        # Use safe defaults that don't require QApplication
        self._initialized = True
        self._fallback_size = DefaultConfig.WIDGET_FONT_FALLBACK_SIZE
        self._fallback_family = "Arial"
        self._system_font: QFont | None = None
        self._system_font_info: QFontInfo | None = None
        self._monospace_fonts = self._detect_monospace_fonts()

        logger.debug(
            f"Font manager initialized with defaults: {self._fallback_family} {self._fallback_size}pt"
        )
        logger.debug(
            f"Available monospace fonts: {self._monospace_fonts[:5]}..."
        )  # Show first 5

    def initialize_with_qapplication(self) -> None:
        """Initialize with actual QApplication font information."""
        try:
            from PyQt6.QtCore import QCoreApplication
            from PyQt6.QtGui import QGuiApplication
            from PyQt6.QtWidgets import QApplication

            app: QCoreApplication | None = QApplication.instance()
            if isinstance(app, QApplication):
                self._system_font = app.font()
                assert self._system_font is not None
                self._system_font_info = QFontInfo(self._system_font)

                # Update fallbacks with actual system values
                system_size = self._system_font.pointSize()
                if system_size > 0:
                    self._fallback_size = system_size

                system_family = self._system_font.family()
                if system_family:
                    self._fallback_family = system_family

                logger.debug(
                    f"Updated with system font: {self._fallback_family} {self._fallback_size}pt"
                )
            elif app:
                # Fallback to QGuiApplication font() method
                self._system_font = QGuiApplication.font()
                assert self._system_font is not None
                self._system_font_info = QFontInfo(self._system_font)

                # Update fallbacks with actual system values
                system_size = self._system_font.pointSize()
                if system_size > 0:
                    self._fallback_size = system_size

                system_family = self._system_font.family()
                if system_family:
                    self._fallback_family = system_family

                logger.debug(
                    f"Updated with QGuiApplication font: {self._fallback_family} {self._fallback_size}pt"
                )

            # The constructor may have run before QApplication existed, in
            # which case the monospace list is the unfiltered preference
            # order; re-detect now that font databases are available.
            self._monospace_fonts = self._detect_monospace_fonts()
        except (AttributeError, RuntimeError, ImportError):
            logger.warning("Failed to initialize with QApplication")

    def get_system_font_size(self) -> int:
        """Get the system default font size in points."""
        return self._fallback_size

    def get_system_font_family(self) -> str:
        """Get the system default font family."""
        return self._fallback_family

    def get_monospace_font_size(self) -> int:
        """Get appropriate monospace font size (typically 1-2pt smaller)."""
        # Monospace fonts are typically smaller for better readability
        base_size = self.get_system_font_size()
        return max(base_size - 1, 8)  # Minimum 8pt for readability

    def get_console_font_size(self) -> int:
        """Get console font size (typically smaller for terminal-like display)."""
        base_size = self.get_system_font_size()
        return max(base_size - 2, 8)  # Minimum 8pt for readability

    def get_header_font_size(self, multiplier: float = 1.2) -> int:
        """Get header font size with multiplier."""
        base_size = self.get_system_font_size()
        return int(base_size * multiplier)

    def get_title_font_size(self, multiplier: float = 1.1) -> int:
        """Get title font size with multiplier."""
        base_size = self.get_system_font_size()
        return int(base_size * multiplier)

    @staticmethod
    def _detect_monospace_fonts() -> list[str]:
        """Detect available monospace fonts on the system.

        Returns:
            List of available monospace font family names, ordered by preference

        """
        # Common monospace fonts in order of preference
        preferred_monospace = [
            "Consolas",  # Windows
            "Monaco",  # macOS
            "DejaVu Sans Mono",  # Cross-platform
            "Liberation Mono",  # Linux
            "Ubuntu Mono",  # Ubuntu/Linux
            "Source Code Pro",  # Adobe/Adobe
            "Fira Code",  # Mozilla
            "IBM Plex Mono",  # IBM
            "JetBrains Mono",  # JetBrains
            "Courier New",  # Windows fallback
            "Courier",  # Classic
            "monospace",  # Generic CSS fallback
        ]

        # QFontDatabase requires a QApplication instance; if not available, use fallback
        try:
            from PyQt6.QtWidgets import QApplication

            if QApplication.instance() is None:
                logger.debug("QApplication not available, using fallback font list")
                return preferred_monospace
        except ImportError:
            return preferred_monospace

        # Actually check which fonts are available on the system using QFontDatabase
        available_fonts = []
        try:
            # QFontDatabase static API (PyQt6): no instance needed
            system_fonts = QFontDatabase.families()
            # Convert to set for faster lookup (case-insensitive)
            system_fonts_lower = {f.lower() for f in system_fonts}

            for font in preferred_monospace:
                # Check if font is available (case-insensitive match)
                if font.lower() in system_fonts_lower:
                    available_fonts.append(font)

            if available_fonts:
                logger.debug(f"Detected available monospace fonts: {available_fonts}")
                return available_fonts
            else:
                logger.debug("No preferred monospace fonts found, using system default")
                return ["monospace"]
        except (AttributeError, RuntimeError, TypeError, ValueError, ImportError) as e:
            logger.debug(f"QFontDatabase error: {e}, using fallback list")
            return (
                preferred_monospace  # Fallback to hardcoded list if QFontDatabase fails
            )

    def get_best_monospace_font(self) -> str:
        """Get the best available monospace font for the current system.

        Returns:
            The best monospace font family name available

        """
        if self._monospace_fonts:
            return self._monospace_fonts[0]

        # Ultimate fallback
        logger.warning("No monospace fonts detected, using system default")
        return self.get_system_font_family()

    def get_monospace_font_family(self) -> str:
        """Get the best monospace font family for console/terminal use."""
        return self.get_best_monospace_font()

    def get_monospace_css_family(self) -> str:
        """Get CSS font-family string with appropriate fallbacks for monospace fonts.

        Returns:
            CSS font-family string with fallbacks

        """
        best_font = self.get_best_monospace_font()

        # Quote the font name if it contains spaces (CSS requirement)
        quoted_font = f"'{best_font}'" if " " in best_font else best_font

        # Create fallback list based on best font detected
        if (
            best_font == "Consolas"
            or best_font == "Monaco"
            or best_font in ["DejaVu Sans Mono", "Liberation Mono"]
        ):
            return f"{quoted_font}, 'Courier New', monospace"
        elif best_font in [
            "Ubuntu Mono",
            "Source Code Pro",
            "Fira Code",
            "IBM Plex Mono",
            "JetBrains Mono",
        ]:
            return f"{quoted_font}, 'DejaVu Sans Mono', monospace"
        else:
            # Generic fallback
            return f"{quoted_font}, 'Courier New', monospace"

    def create_scaled_font(
        self,
        base_size: int | None = None,
        bold: bool = False,
        italic: bool = False,
        family: str | None = None,
    ) -> QFont:
        """Create a font scaled from system defaults.

        Args:
            base_size: Base size in points (uses system default if None)
            bold: Whether font should be bold
            italic: Whether font should be italic
            family: Font family (uses system default if None)

        Returns:
            QFont: Configured font instance

        """
        font = QFont()

        if family:
            font.setFamily(family)
        else:
            font.setFamily(self.get_system_font_family())

        if base_size:
            font.setPointSize(base_size)
        else:
            font.setPointSize(self.get_system_font_size())

        font.setBold(bold)
        font.setItalic(italic)

        return font

    def get_font_css(
        self,
        size_type: str = "default",
        bold: bool = False,
        italic: bool = False,
        family: str | None = None,
    ) -> str:
        """Get CSS font properties as a string.

        Args:
            size_type: 'default', 'console', 'monospace', 'header', 'title'
            bold: Whether font should be bold
            italic: Whether font should be italic
            family: Font family (uses system default if None)

        Returns:
            str: CSS font properties

        """
        # Determine size based on type
        if size_type == "console":
            size = self.get_console_font_size()
        elif size_type == "monospace":
            size = self.get_monospace_font_size()
        elif size_type == "header":
            size = self.get_header_font_size()
        elif size_type == "title":
            size = self.get_title_font_size()
        else:
            size = self.get_system_font_size()

        # Determine family
        if family:
            font_family = family
        elif size_type in ("console", "monospace"):
            # Use the best available monospace font with CSS fallbacks
            font_family = self.get_monospace_css_family()
        else:
            font_family = self.get_system_font_family()

        # Build CSS
        if (
            " " in font_family
            and "'" not in font_family
            and '"' not in font_family
            and "," not in font_family
        ):
            font_family = f"'{font_family}'"
        css_parts = [f"font-family: {font_family}", f"font-size: {size}pt"]

        if bold:
            css_parts.append("font-weight: bold")
        if italic:
            css_parts.append("font-style: italic")

        return "; ".join(css_parts)


# Global instance for easy access
_font_manager = FontManager()


def get_font_manager() -> FontManager:
    """Get the global font manager instance."""
    return _font_manager


def get_system_font_size() -> int:
    """Return the system font size."""
    return _font_manager.get_system_font_size()


def get_console_font_size() -> int:
    """Return the console font size."""
    return _font_manager.get_console_font_size()


def get_font_css(
    size_type: str = "default",
    bold: bool = False,
    italic: bool = False,
    family: str | None = None,
) -> str:
    """Return CSS font properties."""
    return _font_manager.get_font_css(size_type, bold, italic, family)


def get_console_font_css(bold: bool = False, italic: bool = False) -> str:
    """Return the console font CSS."""
    return _font_manager.get_font_css("console", bold, italic)


def get_monospace_font_css(bold: bool = False, italic: bool = False) -> str:
    """Return the monospace font CSS."""
    return _font_manager.get_font_css("monospace", bold, italic)


def get_header_font_css(bold: bool = True, italic: bool = False) -> str:
    """Return the header font CSS."""
    return _font_manager.get_font_css("header", bold, italic)


def get_title_font_css(bold: bool = True, italic: bool = False) -> str:
    """Return the title font CSS."""
    return _font_manager.get_font_css("title", bold, italic)


def get_system_font_css(bold: bool = False, italic: bool = False) -> str:
    """Return the system font CSS."""
    return _font_manager.get_font_css("default", bold, italic)


def initialize_font_manager() -> None:
    """Initialize font manager with QApplication information."""
    _font_manager.initialize_with_qapplication()
