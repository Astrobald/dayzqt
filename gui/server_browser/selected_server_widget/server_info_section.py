"""Server Info Section - Display server information in a grid layout.

This module provides the UI components for displaying server details
like rank, players, address, map, version, status, VAC, distance, and time.
"""

from __future__ import annotations

from PyQt6.QtCore import Qt
from PyQt6.QtWidgets import (
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QLabel,
)

from core.i18n import _


class ServerInfoSection:
    """Server information display section with grid layout."""

    def __init__(self) -> None:
        """Initialize the server info section."""
        self.server_name_label: QLabel = QLabel(_("No server selected"))
        self.rank_label: QLabel = QLabel("-")
        self.player_count_label: QLabel = QLabel("-")
        self.game_address_label: QLabel = QLabel("-")
        self.query_address_label: QLabel = QLabel("-")
        self.mods_label: QLabel = QLabel("-")
        self.map_label: QLabel = QLabel("-")
        self.version_label: QLabel = QLabel("-")
        self.environment_label: QLabel = QLabel("-")
        self.vac_label: QLabel = QLabel("-")
        self.password_label: QLabel = QLabel("-")
        self.distance_label: QLabel = QLabel("-")
        self.time_label: QLabel = QLabel("-")
        self.motd_caption_label: QLabel = QLabel(_("MOTD:"))
        self.motd_label: QLabel = QLabel("")
        # The formatter HTML-escapes the remote text and only wraps http(s)
        # URLs in anchors; external opening is routed through linkActivated.
        self.motd_label.setTextFormat(Qt.TextFormat.RichText)
        self.motd_label.setOpenExternalLinks(False)
        self.motd_label.setWordWrap(True)
        # TextBrowserInteraction = selectable + mouse/keyboard link access;
        # TextSelectableByMouse alone would mask LinksAccessibleByMouse and
        # leave the anchors unclickable (selection instead of activation).
        self.motd_label.setTextInteractionFlags(
            Qt.TextInteractionFlag.TextBrowserInteraction
        )
        self.motd_caption_label.setVisible(False)
        self.motd_label.setVisible(False)

    def create_server_name_layout(self) -> QHBoxLayout:
        """Create the server name layout."""
        server_name_layout = QHBoxLayout()
        self.server_name_label.setOpenExternalLinks(False)
        self.server_name_label.setTextFormat(Qt.TextFormat.RichText)
        self.server_name_label.setWordWrap(True)
        server_name_layout.addWidget(QLabel(_("Server:")))
        server_name_layout.addWidget(self.server_name_label, 1)
        return server_name_layout

    def create_details_frame(self) -> QFrame:
        """Create the server details frame with grid layout."""
        details_frame = QFrame()
        details_frame.setFrameStyle(QFrame.Shape.Box)
        details_layout = QGridLayout(details_frame)
        details_layout.setContentsMargins(10, 10, 10, 10)
        details_layout.setSpacing(5)

        # Set fixed width for label columns
        details_layout.setColumnMinimumWidth(0, 70)
        details_layout.setColumnMinimumWidth(2, 70)
        # Make value columns stretchable
        details_layout.setColumnStretch(1, 1)
        details_layout.setColumnStretch(3, 1)

        # Row 0: Status and Password protection
        self._add_detail_row(
            details_layout,
            0,
            _("Status:"),
            self.environment_label,
            _("Password:"),
            self.password_label,
        )
        # Row 1: Game Address and Query Address
        self._add_detail_row(
            details_layout,
            1,
            _("Game Address:"),
            self.game_address_label,
            _("Query Address:"),
            self.query_address_label,
        )
        # Row 2: Rank and Players
        self._add_detail_row(
            details_layout,
            2,
            _("Rank:"),
            self.rank_label,
            _("Players:"),
            self.player_count_label,
        )
        # Row 3: Map and Mods
        self._add_detail_row(
            details_layout, 3, _("Map:"), self.map_label, _("Mods:"), self.mods_label
        )
        # Row 4: Distance and Time
        self._add_detail_row(
            details_layout,
            4,
            _("Distance:"),
            self.distance_label,
            _("Time:"),
            self.time_label,
        )
        # Row 5: Version and VAC
        self._add_detail_row(
            details_layout,
            5,
            _("Version:"),
            self.version_label,
            _("VAC:"),
            self.vac_label,
        )
        # Row 6: MOTD (full width, only when the server exposes one)
        self.motd_caption_label.setStyleSheet("background: transparent;")
        self.motd_label.setStyleSheet("background: transparent;")
        details_layout.addWidget(self.motd_caption_label, 6, 0)
        details_layout.addWidget(self.motd_label, 6, 1, 1, 3)

        return details_frame

    def _add_detail_row(
        self,
        layout: QGridLayout,
        row: int,
        label1_text: str,
        label1: QLabel,
        label2_text: str,
        label2: QLabel,
    ) -> None:
        """Add a row of detail labels to the grid layout."""
        layout.addWidget(QLabel(label1_text), row, 0)
        label1.setStyleSheet("background: transparent;")
        layout.addWidget(label1, row, 1)

        layout.addWidget(QLabel(label2_text), row, 2)
        label2.setStyleSheet("background: transparent;")
        layout.addWidget(label2, row, 3)

    def get_server_name_label(self) -> QLabel:
        """Get the server name label."""
        return self.server_name_label

    def get_distance_label(self) -> QLabel:
        """Get the distance label."""
        return self.distance_label
