"""Actions buttons for selected server operations."""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

from PyQt6.QtWidgets import (
    QFrame,
    QHBoxLayout,
    QPushButton,
)

from core.i18n import _


class ActionsSection:
    """Actions section with server operation buttons."""

    def __init__(self) -> None:
        """Initialize the actions section."""
        self.save_server_button: QPushButton | None = None
        self.refresh_infos_button: QPushButton | None = None
        self.find_mods_button: QPushButton | None = None
        self.launch_steam_button: QPushButton | None = None
        self.actions_frame: QFrame | None = None

    def create_actions_frame(
        self,
        on_save_clicked: Callable[..., Any],
        on_refresh_clicked: Callable[..., Any],
        on_find_mods_clicked: Callable[..., Any],
        on_launch_steam_clicked: Callable[..., Any],
    ) -> QFrame:
        """Create the actions frame with buttons.

        Args:
            on_save_clicked: Callback for save button
            on_refresh_clicked: Callback for refresh button
            on_find_mods_clicked: Callback for find mods button
            on_launch_steam_clicked: Callback for launch steam button

        Returns:
            The actions frame widget

        """
        self.actions_frame = QFrame()
        self.actions_frame.setObjectName("ActionsWidget")
        actions_frame_layout = QHBoxLayout(self.actions_frame)
        actions_frame_layout.setContentsMargins(0, 0, 0, 0)

        actions_frame_layout.addLayout(
            self._create_mods_buttons_layout(
                on_save_clicked, on_refresh_clicked, on_find_mods_clicked
            )
        )
        actions_frame_layout.addLayout(
            self._create_launch_buttons_layout(on_launch_steam_clicked)
        )

        return self.actions_frame

    def _create_mods_buttons_layout(
        self,
        on_save_clicked: Callable[..., Any],
        on_refresh_clicked: Callable[..., Any],
        on_find_mods_clicked: Callable[..., Any],
    ) -> QHBoxLayout:
        """Create the mods-related buttons layout.

        Args:
            on_save_clicked: Callback for save button
            on_refresh_clicked: Callback for refresh button
            on_find_mods_clicked: Callback for find mods button

        Returns:
            The mods buttons layout

        """
        mods_buttons_layout = QHBoxLayout()

        self.save_server_button = self._create_button(
            "\u2b50 " + _("Add to Favorite"),
            _(
                "<div><b>Add to favorites</b><br>"
                "Pins this server in the list and includes its mod list in the "
                "required-mods computation used for launches and downloads.</div>"
            ),
            on_save_clicked,
            False,
        )
        mods_buttons_layout.addWidget(self.save_server_button)

        self.refresh_infos_button = self._create_button(
            "\U0001f504 " + _("Refresh Infos"),
            _(
                "<div><b>Refresh server infos</b><br>"
                "Re-queries this server live, bypassing all caches: ping, "
                "players, map, password status and mod list (A2S + selected "
                "API source).<br>Use after server settings changed or the "
                "displayed data looks stale.</div>"
            ),
            on_refresh_clicked,
            False,
        )
        mods_buttons_layout.addWidget(self.refresh_infos_button)

        self.find_mods_button = QPushButton("\U0001f50d " + _("Find Mods"))
        self.find_mods_button.setToolTip(
            _(
                "<div><b>Find server mods</b><br>"
                "Re-discovers the server's mod list: queries every enabled API "
                "source (DZSA, BattleMetrics, Steam), then falls back to a "
                "direct A2S query when they only report the modded status. "
                "The result replaces the displayed mod list.<br>"
                "Use this when the mod list is missing or wrong — e.g. the "
                "server blocks A2S queries. To only re-check the displayed "
                "list, use <b>Refresh</b> in the Server Mods panel.</div>"
            )
        )
        self.find_mods_button.setEnabled(False)
        self.find_mods_button.clicked.connect(on_find_mods_clicked)
        mods_buttons_layout.addWidget(self.find_mods_button)

        mods_buttons_layout.addStretch()
        return mods_buttons_layout

    def _create_launch_buttons_layout(
        self, on_launch_steam_clicked: Callable[..., Any]
    ) -> QHBoxLayout:
        """Create the launch-related buttons layout.

        Args:
            on_launch_steam_clicked: Callback for launch steam button

        Returns:
            The launch buttons layout

        """
        launch_buttons_layout = QHBoxLayout()

        self.launch_steam_button = self._create_button(
            "\U0001f680 " + _("Launch Steam"),
            _(
                "<div><b>Launch Steam client</b><br>"
                "Starts the Steam client — required for launching DayZ through "
                "Steam and for Workshop mod downloads to progress.</div>"
            ),
            on_launch_steam_clicked,
            True,
        )
        launch_buttons_layout.addWidget(self.launch_steam_button)

        return launch_buttons_layout

    @staticmethod
    def _create_button(
        text: str, tooltip: str, slot: Callable[..., Any], enabled: bool
    ) -> QPushButton:
        """Create a button with the given properties.

        Args:
            text: Button text
            tooltip: Button tooltip
            slot: Callback for button click
            enabled: Whether button should be enabled

        Returns:
            The created button

        """
        button = QPushButton(text)
        button.setToolTip(tooltip)
        button.clicked.connect(slot)
        button.setEnabled(enabled)
        return button

    def get_save_server_button(self) -> QPushButton | None:
        """Get the save server button."""
        return self.save_server_button

    def get_refresh_infos_button(self) -> QPushButton | None:
        """Get the refresh infos button."""
        return self.refresh_infos_button

    def get_find_mods_button(self) -> QPushButton | None:
        """Get the find mods button."""
        return self.find_mods_button

    def get_launch_steam_button(self) -> QPushButton | None:
        """Get the launch steam button."""
        return self.launch_steam_button

    def get_actions_frame(self) -> QFrame | None:
        """Get the actions frame."""
        return self.actions_frame
