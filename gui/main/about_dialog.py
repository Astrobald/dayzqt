"""About dialog module for DayZQt application information and licensing.

This module provides the AboutDialog class that displays information about the
DayZQt application including version, license, and third-party license information.
"""

from __future__ import annotations

import importlib.metadata
from pathlib import Path
from typing import Any

from PyQt6.QtCore import Qt, QUrl
from PyQt6.QtGui import QCloseEvent, QDesktopServices, QPixmap
from PyQt6.QtWidgets import (
    QGroupBox,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QTabWidget,
    QTextEdit,
    QVBoxLayout,
    QWidget,
)

from core.config.default_config import DefaultConfig
from core.i18n import _
from core.utils.safe_logging import get_safe_logger

from ..common.base_dialog import BaseDialog
from ..common.font_utils import get_font_manager
from ..common.theme_manager import IThemeManager

# Create a module-level logger
logger = get_safe_logger(__name__)


def get_version() -> str:
    """Get the application version from installed package metadata.

    Falls back to reading pyproject.toml if package is not installed.

    Returns:
        Version string (e.g., "0.3.1") or "dev" if unavailable.

    """
    # Prefer the source tree version when running from a checkout so that
    # `make update-version` (which bumps pyproject.toml) is reflected in About.
    pyproject_path = Path(__file__).parent.parent.parent / "pyproject.toml"
    if pyproject_path.exists():
        try:
            import tomllib

            with open(pyproject_path, "rb") as f:
                data = tomllib.load(f)
            version = data.get("project", {}).get("version")
            if isinstance(version, str):
                return version
        except (OSError, ValueError, KeyError, TypeError):
            pass

    try:
        return importlib.metadata.version("dayzqt")
    except importlib.metadata.PackageNotFoundError:
        return "dev"


class AboutDialog(BaseDialog):
    """About dialog displaying application info and third-party licenses.

    This dialog provides two tabs: About (application information) and
    Third-Party Licenses (license information for dependencies).
    """

    def __init__(
        self,
        theme_manager: IThemeManager,
        preferences_controller: Any | None = None,
        parent: QWidget | None = None,
    ) -> None:
        """Initialize the About dialog.

        Args:
            theme_manager: Theme manager for applying application themes.
            preferences_controller: Optional preferences controller for custom title bar.
            parent: Optional parent widget.

        """
        super().__init__(
            theme_manager=theme_manager,
            preferences_controller=preferences_controller,
            title=_("About DayZQt (Beta)"),
            parent=parent,
        )
        self.setMinimumSize(
            DefaultConfig.ABOUT_WINDOW_MIN_WIDTH,
            DefaultConfig.ABOUT_WINDOW_MIN_HEIGHT,
        )
        self.setMaximumSize(
            DefaultConfig.ABOUT_WINDOW_MAX_WIDTH,
            DefaultConfig.ABOUT_WINDOW_MAX_HEIGHT,
        )

    def _setup_content(self, main_layout: QVBoxLayout) -> None:
        """Set up the dialog content with tabs and close button.

        Args:
            main_layout: Main layout for dialog content.

        """
        main_layout.setSpacing(15)
        # AboutDialog uses larger margins (25px) than the default (20px)

        # Create tab widget (document mode: window background under any
        # native Qt style, e.g. Breeze paints its own pane colour)
        tab_widget = QTabWidget()
        tab_widget.setDocumentMode(True)
        tab_widget.addTab(self._create_about_tab(), _("About"))
        tab_widget.addTab(self._create_licenses_tab(), _("Third-Party Licenses"))

        main_layout.addWidget(tab_widget)

        # Close button
        close_button = QPushButton(_("Close"))
        close_button.clicked.connect(self.accept)
        close_button.setProperty("default", True)

        button_layout = QHBoxLayout()
        button_layout.addStretch()
        button_layout.addWidget(close_button)

        main_layout.addLayout(button_layout)

    def _create_about_tab(self) -> QWidget:
        """Create the About tab with application information.

        Returns:
            QWidget containing the About tab content.

        """
        widget = QWidget()
        layout = QVBoxLayout(widget)
        layout.setSpacing(15)

        # Application logo
        layout.addStretch()
        logo_label = QLabel()
        logo_path = (
            Path(__file__).parent.parent / "resources" / "images" / "dayzqt_512.png"
        )
        if logo_path.exists():
            pixmap = QPixmap(str(logo_path))
            scaled_pixmap = pixmap.scaled(
                256,
                256,
                Qt.AspectRatioMode.KeepAspectRatio,
                Qt.TransformationMode.SmoothTransformation,
            )
            logo_label.setPixmap(scaled_pixmap)
            logo_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
            layout.addWidget(logo_label)
        layout.addStretch()

        # Main content
        version = get_version()
        about_html = f"""
            <h2>{_("DayZQt (Beta)")}</h2>
            <p>{_("A modern, open-source launcher for DayZ with server browser and mod management.")}</p>
            <p><b>{_("Version:")}</b> {version}</p>
            <p><b>{_("License:")}</b> GPL-3.0-or-later</p>
            <p><b>{_("Author:")}</b> DayZQt Team</p>
            <p><a href='https://github.com/Astrobald/dayzqt'>{_("GitHub Repository")}</a></p>
        """

        about_label = QLabel(about_html)
        font_manager = get_font_manager()
        about_font = font_manager.create_scaled_font(
            base_size=font_manager.get_system_font_size()
        )
        about_label.setFont(about_font)
        about_label.setTextFormat(Qt.TextFormat.RichText)
        about_label.setWordWrap(True)
        about_label.setOpenExternalLinks(True)

        layout.addWidget(about_label)

        # Support / donation buttons
        thanks_label = QLabel(_("Thank you to all donors supporting this project."))
        thanks_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        thanks_label.setWordWrap(True)
        layout.addWidget(thanks_label)

        support_layout = QHBoxLayout()
        support_layout.addStretch()

        kofi_button = QPushButton(_("Ko-fi"))
        kofi_button.setStyleSheet(
            "background-color: #29ABE2; color: white; font-weight: bold;"
        )
        kofi_button.clicked.connect(
            lambda: QDesktopServices.openUrl(QUrl(DefaultConfig.KO_FI_URL))
        )
        support_layout.addWidget(kofi_button)

        paypal_button = QPushButton(_("PayPal"))
        paypal_button.setStyleSheet(
            "background-color: #003087; color: white; font-weight: bold;"
        )
        paypal_button.clicked.connect(
            lambda: QDesktopServices.openUrl(QUrl(DefaultConfig.PAYPAL_URL))
        )
        support_layout.addWidget(paypal_button)

        support_layout.addStretch()
        layout.addLayout(support_layout)

        layout.addStretch()

        return widget

    def _create_licenses_tab(self) -> QWidget:
        """Create the Third-Party Licenses tab.

        Returns:
            QWidget containing the licenses tab with license viewer.

        """
        widget = QWidget()
        layout = QVBoxLayout(widget)
        layout.setSpacing(15)

        # License information
        licenses_info = f"""
            <p>{_("This application uses the following third-party libraries and services:")}</p>
            <ul>
                <li><b>python-a2s</b> - {_("MIT License")} ({_("A2S protocol query library")})</li>
                <li><b>dayzquery</b> - {_("MIT License")} ({_("DayZ-specific A2S queries")})</li>
                <li><b>DB-IP Country Lite</b> - {_("Creative Commons Attribution 4.0")} ({_("IP geolocation database")})</li>
                <li><b>IP-API.com</b> - {_("Terms of Service")} ({_("Online geolocation API, non-commercial use")})</li>
            </ul>
            <p>{_("Full license texts are available in the <code>gui/vendor/licenses/</code> directory.")}</p>
        """

        licenses_label = QLabel(licenses_info)
        font_manager = get_font_manager()
        licenses_font = font_manager.create_scaled_font(
            base_size=font_manager.get_system_font_size()
        )
        licenses_label.setFont(licenses_font)
        licenses_label.setTextFormat(Qt.TextFormat.RichText)
        licenses_label.setWordWrap(True)
        licenses_label.setOpenExternalLinks(True)

        layout.addWidget(licenses_label)

        # License files viewer
        self.licenses_group = QGroupBox(_("License Files"))
        licenses_layout = QVBoxLayout(self.licenses_group)
        # Extra top margin so the group-box title does not collide with its
        # first field under native styles (e.g. Breeze on KDE Plasma).
        margins = licenses_layout.contentsMargins()
        licenses_layout.setContentsMargins(
            margins.left(),
            margins.top() + DefaultConfig.FORM_LAYOUT_VERTICAL_SPACING,
            margins.right(),
            margins.bottom(),
        )

        # Text edit for license content (has its own scrollbars)
        self.license_text = QTextEdit()
        self.license_text.setReadOnly(True)
        self.license_text.setMinimumHeight(DefaultConfig.DIALOG_LICENSE_TEXT_MIN_HEIGHT)

        licenses_layout.addWidget(self.license_text)

        # License file buttons
        buttons_layout = QHBoxLayout()

        license_files = [
            ("python-a2s", "licenses/python-a2s_LICENSE"),
            ("dayzquery", "licenses/dayzquery_LICENSE"),
            ("DB-IP", "licenses/DB-IP_LICENSE"),
            ("IP-API", "licenses/IP-API_LICENSE"),
        ]

        for name, path in license_files:
            button = QPushButton(_("{} License").format(name))
            button.clicked.connect(
                lambda checked, p=path, n=name: self._load_license_file(p, n)
            )
            button.setMinimumHeight(DefaultConfig.DIALOG_LICENSE_BUTTON_MIN_HEIGHT)
            buttons_layout.addWidget(button)

        licenses_layout.addLayout(buttons_layout)
        layout.addWidget(self.licenses_group)

        # Load first license by default
        self._load_license_file("licenses/python-a2s_LICENSE", "python-a2s")

        return widget

    def _load_license_file(
        self, relative_path: str, license_name: str | None = None
    ) -> None:
        """Load and display a license file in the text viewer.

        Args:
            relative_path: Path to the license file relative to gui/vendor/.
            license_name: Optional name to display in the group box title.

        """
        try:
            # Get the project root directory
            project_root = Path(__file__).parent.parent.parent
            license_path = project_root / "gui" / "vendor" / relative_path

            if license_path.exists():
                content = license_path.read_text(encoding="utf-8")
                self.license_text.setPlainText(content)
                # Update the group box title with the license name
                if license_name:
                    self.licenses_group.setTitle(_("{} License").format(license_name))
            else:
                self.license_text.setPlainText(
                    _("License file not found: {}").format(license_path)
                )
                logger.warning(f"License file not found: {license_path}")
        except (OSError, ValueError, KeyError, TypeError) as e:
            self.license_text.setPlainText(
                _("Error loading license file: {}").format(e)
            )
            logger.error(f"Error loading license file: {e}")

    def closeEvent(self, a0: QCloseEvent | None) -> None:
        """Handle dialog close event.

        Args:
            a0: Close event to handle.

        """
        if a0 is not None:
            a0.accept()
        super().closeEvent(a0)
