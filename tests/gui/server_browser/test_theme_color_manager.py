"""Tests for ServerThemeColorManager color management."""

from __future__ import annotations

from typing import cast

import pytest
from PyQt6.QtWidgets import QApplication, QLabel

from gui.server_browser.theme_color_manager import ServerThemeColorManager
from gui.theme.colors import current_palette


@pytest.fixture(scope="session")
def qapp() -> QApplication:
    app = QApplication.instance()
    if app is None:
        app = QApplication([])
    return cast(QApplication, app)


@pytest.fixture
def label(qapp: QApplication) -> QLabel:
    return QLabel()


class TestSetLabelColor:
    """Tests for _set_label_color."""

    def test_with_color(self, label: QLabel) -> None:
        """Non-None color sets stylesheet with color and transparent background."""
        ServerThemeColorManager._set_label_color(label, "green")
        style = label.styleSheet()
        assert "color: green" in style
        assert "background: transparent" in style

    def test_without_color(self, label: QLabel) -> None:
        """None color clears text color but keeps transparent background."""
        label.setStyleSheet("color: red;")
        ServerThemeColorManager._set_label_color(label, None)
        style = label.styleSheet()
        assert "background: transparent" in style
        assert "color:" not in style


class TestUpdateVacColor:
    """Tests for update_vac_color."""

    def test_vac_true_uses_green(self, label: QLabel) -> None:
        """VAC-authorized servers get green text."""
        ServerThemeColorManager.update_vac_color(current_palette(), label, True)
        assert current_palette().TEXT_COLOR_GREEN in label.styleSheet()

    def test_vac_false_uses_red(self, label: QLabel) -> None:
        """VAC-not-authorized servers get red text."""
        ServerThemeColorManager.update_vac_color(current_palette(), label, False)
        assert current_palette().TEXT_COLOR_RED in label.styleSheet()

    def test_vac_none_uses_default(self, label: QLabel) -> None:
        """No VAC status uses default styling."""
        ServerThemeColorManager.update_vac_color(current_palette(), label, None)
        style = label.styleSheet()
        assert "background: transparent" in style
        assert current_palette().TEXT_COLOR_GREEN not in style
        assert current_palette().TEXT_COLOR_RED not in style


class TestUpdateStatusColor:
    """Tests for update_status_color."""

    def test_online_green(self, label: QLabel) -> None:
        """Online status gets green text."""
        ServerThemeColorManager.update_status_color(current_palette(), label, "online")
        assert current_palette().TEXT_COLOR_GREEN in label.styleSheet()

    def test_online_case_insensitive(self, label: QLabel) -> None:
        """Status check is case-insensitive."""
        ServerThemeColorManager.update_status_color(current_palette(), label, "ONLINE")
        assert current_palette().TEXT_COLOR_GREEN in label.styleSheet()

    def test_offline_red(self, label: QLabel) -> None:
        """Offline status gets red text."""
        ServerThemeColorManager.update_status_color(current_palette(), label, "offline")
        assert current_palette().TEXT_COLOR_RED in label.styleSheet()

    def test_unknown_status_default(self, label: QLabel) -> None:
        """Unknown status uses default styling."""
        ServerThemeColorManager.update_status_color(
            current_palette(), label, "maintenance"
        )
        style = label.styleSheet()
        assert "background: transparent" in style
        assert current_palette().TEXT_COLOR_GREEN not in style
        assert current_palette().TEXT_COLOR_RED not in style


class TestUpdatePingColor:
    """Tests for update_ping_color."""

    def test_low_ping_green(self, label: QLabel) -> None:
        """Ping below 100 gets green."""
        ServerThemeColorManager.update_ping_color(current_palette(), label, 50)
        assert current_palette().TEXT_COLOR_GREEN in label.styleSheet()

    def test_medium_ping_orange(self, label: QLabel) -> None:
        """Ping between 100 and 200 gets orange."""
        ServerThemeColorManager.update_ping_color(current_palette(), label, 150)
        assert current_palette().TEXT_COLOR_ORANGE in label.styleSheet()

    def test_high_ping_red(self, label: QLabel) -> None:
        """Ping 200+ gets red."""
        ServerThemeColorManager.update_ping_color(current_palette(), label, 250)
        assert current_palette().TEXT_COLOR_RED in label.styleSheet()

    def test_boundary_ping_99_green(self, label: QLabel) -> None:
        """Ping exactly 99 is green (below threshold)."""
        ServerThemeColorManager.update_ping_color(current_palette(), label, 99)
        assert current_palette().TEXT_COLOR_GREEN in label.styleSheet()

    def test_boundary_ping_100_orange(self, label: QLabel) -> None:
        """Ping exactly 100 is orange (at threshold)."""
        ServerThemeColorManager.update_ping_color(current_palette(), label, 100)
        assert current_palette().TEXT_COLOR_ORANGE in label.styleSheet()

    def test_boundary_ping_199_orange(self, label: QLabel) -> None:
        """Ping exactly 199 is orange (below red threshold)."""
        ServerThemeColorManager.update_ping_color(current_palette(), label, 199)
        assert current_palette().TEXT_COLOR_ORANGE in label.styleSheet()

    def test_boundary_ping_200_red(self, label: QLabel) -> None:
        """Ping exactly 200 is red (at threshold)."""
        ServerThemeColorManager.update_ping_color(current_palette(), label, 200)
        assert current_palette().TEXT_COLOR_RED in label.styleSheet()

    def test_none_ping_defaults_to_zero(self, label: QLabel) -> None:
        """None ping is treated as 0 (green)."""
        ServerThemeColorManager.update_ping_color(current_palette(), label, None)
        assert current_palette().TEXT_COLOR_GREEN in label.styleSheet()
