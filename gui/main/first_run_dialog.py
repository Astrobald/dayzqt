"""First run welcome dialog for DayZQt.

Displays detected paths and provides a button to open settings for configuration.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

from PyQt6.QtWidgets import QLabel, QPushButton, QTextEdit, QVBoxLayout

from core.i18n import _

from ..common.base_dialog import BaseDialog
from ..theming.theme_manager import IThemeManager


class FirstRunDialog(BaseDialog):
    """Welcome dialog shown on first run with detected paths information.

    Displays auto-detected Steam and DayZ paths and provides a button
    to open the settings window for further configuration.
    """

    def __init__(
        self,
        theme_manager: IThemeManager,
        steam_path: Path | None,
        game_path: Path | None,
        preferences_controller: Any | None = None,
        parent: Any | None = None,
    ) -> None:
        """Initialize the first run dialog.

        Args:
            theme_manager: Theme manager for applying application themes.
            steam_path: Detected Steam installation path, or None if not found.
            game_path: Detected DayZ installation path, or None if not found.
            preferences_controller: Optional preferences controller for custom title bar.
            parent: Optional parent widget.
        """
        self.steam_path = steam_path
        self.game_path = game_path
        super().__init__(
            theme_manager,
            preferences_controller=preferences_controller,
            title=_("Welcome to DayZQt"),
            parent=parent,
        )
        self.setFixedSize(500, 350)

    def _setup_content(self, main_layout: QVBoxLayout) -> None:
        """Set up the dialog content with path information and settings button.

        Args:
            main_layout: Main layout for dialog content.
        """
        # Welcome message
        welcome_label = QLabel(
            f"<h2>{_('Welcome to DayZQt!')}</h2>"
            f"<p>{_('This appears to be your first run. Here are the detected paths:')}</p>"
        )
        welcome_label.setWordWrap(True)
        main_layout.addWidget(welcome_label)

        # Path information
        path_text = self._format_path_info()
        path_display = QTextEdit()
        path_display.setReadOnly(True)
        path_display.setPlainText(path_text)
        path_display.setMaximumHeight(150)
        main_layout.addWidget(path_display)

        # Note
        note_label = QLabel(
            f"<small>{_('You can change these paths later in Settings > Environment.')}</small>"
        )
        note_label.setWordWrap(True)
        main_layout.addWidget(note_label)

        # Buttons
        open_settings_btn = QPushButton(_("Open Settings"))
        open_settings_btn.clicked.connect(self.accept)
        main_layout.addWidget(open_settings_btn)

        continue_btn = QPushButton(_("Continue"))
        continue_btn.clicked.connect(self.reject)
        main_layout.addWidget(continue_btn)

    def _format_path_info(self) -> str:
        """Format the detected path information for display.

        Returns:
            Formatted string with path information.
        """
        lines = []

        steam_status = (
            _("Found: {}").format(self.steam_path)
            if self.steam_path
            else _("Not found (using default)")
        )
        lines.append(_("Steam Path:\n  {}").format(steam_status))

        game_status = (
            _("Found: {}").format(self.game_path)
            if self.game_path
            else _("Not found (will use default)")
        )
        lines.append(_("DayZ Path:\n  {}").format(game_status))

        return "\n\n".join(lines)
