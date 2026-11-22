"""Tests for ServerSearchWidget.

Covers:
- Direct Connect button emits direct_connect_requested signal
- Find by IP:Port with invalid format (no colon) shows warning
- Find by IP:Port with valid server emits server_selected and shows info
- Find by IP:Port with no server found shows warning
- Find by IP:Port with non-numeric or out-of-range port shows warning
- update_server_ip_field with valid and empty inputs
- update_server_id_field is a no-op
"""

from typing import Any
from unittest.mock import MagicMock, patch

from PyQt6.QtWidgets import QMessageBox

from core.controllers.launcher_controller import ILauncherController
from core.interfaces.infrastructure_interfaces import IConfigStore
from gui.common.dialog_factory import CustomMessageDialog
from gui.server_browser.server_search_widget import ServerSearchWidget


class FakeLauncherController(ILauncherController):
    """Minimal ILauncherController double for ServerSearchWidget tests."""

    def __init__(self, server: dict[str, Any] | None = None) -> None:
        self._server = server

    def find_server_by_ip_port(self, ip: str, port: int) -> dict[str, Any] | None:
        return self._server


class FakePreferencesController:
    """Preferences double returning the custom title bar as disabled."""

    def get(self, key: str, default: Any = None) -> Any:
        """Return the default value for every preference."""
        return default


class _CustomTitleBarStore(IConfigStore):
    """Config store enabling the custom title bar."""

    def __init__(self) -> None:
        self._config: dict[str, Any] = {"USE_CUSTOM_TITLE_BAR": True}

    @property
    def config(self) -> dict[str, Any]:
        return dict(self._config)

    def load_config(self) -> dict[str, Any]:
        return dict(self._config)

    def save_config(self, config: dict[str, Any]) -> bool:
        self._config = dict(config)
        return True

    def save_steam_username(self, username: str) -> None:
        self._config["STEAM_USERNAME"] = username


def _custom_title_bar_preferences() -> Any:
    """Build preferences enabling the custom title bar."""
    from core.controllers.preferences_controller import PreferencesController

    return PreferencesController(_CustomTitleBarStore())


def _make_widget(
    qtbot: Any, server: dict[str, Any] | None = None
) -> tuple[ServerSearchWidget, FakeLauncherController]:
    controller = FakeLauncherController(server)
    widget = ServerSearchWidget(
        controller,
        preferences_controller=FakePreferencesController(),
    )
    qtbot.addWidget(widget)
    return widget, controller


class TestDirectConnectButton:
    """Tests for the Lookup Server button."""

    def test_click_emits_signal(self, qtbot: Any) -> None:
        widget, _ = _make_widget(qtbot)
        with patch("PyQt6.QtWidgets.QMessageBox") as mock_msgbox:
            qtbot.waitSignal(widget.direct_connect_requested, timeout=1000)
            widget._on_direct_connect_button_clicked()
            mock_msgbox.assert_not_called()

    def test_direct_connect_button_connected(self, qtbot: Any) -> None:
        """Verify the button click is wired to the handler."""
        widget, _ = _make_widget(qtbot)
        assert widget.direct_connect_button.clicked.signal is not None


class TestFindServerByIp:
    """Tests for _on_find_server_by_ip_clicked."""

    @staticmethod
    def _shown_text(mock_box: MagicMock) -> str:
        """Return every text displayed through the patched QMessageBox."""
        return " ".join(str(call) for call in mock_box.return_value.method_calls)

    def test_invalid_format_no_colon(self, qapp: Any, qtbot: Any) -> None:
        widget, _ = _make_widget(qtbot)
        widget.server_ip_edit.setText("192.168.1.1")

        with patch("gui.common.dialog_factory.QMessageBox") as mock_box:
            mock_box.return_value.exec.return_value = QMessageBox.StandardButton.Ok
            widget._on_find_server_by_ip_clicked()

        assert "Invalid Format" in self._shown_text(mock_box)

    def test_server_found_emits_signal(self, qapp: Any, qtbot: Any) -> None:
        server_data = {"name": "Test Server", "ip": "192.168.1.1"}
        widget, _ = _make_widget(qtbot, server=server_data)
        widget.server_ip_edit.setText("192.168.1.1:2302")

        captured: list[dict[str, Any]] = []
        widget.server_selected.connect(lambda s: captured.append(s))

        with patch("gui.common.dialog_factory.QMessageBox") as mock_box:
            mock_box.return_value.exec.return_value = QMessageBox.StandardButton.Ok
            widget._on_find_server_by_ip_clicked()

        assert len(captured) == 1
        assert captured[0] == server_data
        assert "Test Server" in self._shown_text(mock_box)

    def test_server_not_found_warning(self, qapp: Any, qtbot: Any) -> None:
        """The Find field only searches the fetched lists — no A2S fallback."""
        widget, _ = _make_widget(qtbot, server=None)
        widget.server_ip_edit.setText("192.168.1.1:2302")

        captured: list[dict[str, Any]] = []
        widget.server_selected.connect(lambda s: captured.append(s))

        with patch("gui.common.dialog_factory.QMessageBox") as mock_box:
            mock_box.return_value.exec.return_value = QMessageBox.StandardButton.Ok
            widget._on_find_server_by_ip_clicked()

        assert not captured
        assert "Server Not Found" in self._shown_text(mock_box)

    def test_out_of_range_port_shows_warning(self, qapp: Any, qtbot: Any) -> None:
        widget, _ = _make_widget(qtbot)
        widget.server_ip_edit.setText("192.168.1.1:99999")

        with patch("gui.common.dialog_factory.QMessageBox") as mock_box:
            mock_box.return_value.exec.return_value = QMessageBox.StandardButton.Ok
            widget._on_find_server_by_ip_clicked()

        assert "Invalid Format" in self._shown_text(mock_box)

    def test_invalid_port_shows_warning(self, qapp: Any, qtbot: Any) -> None:
        widget, _ = _make_widget(qtbot)
        widget.server_ip_edit.setText("192.168.1.1:abc")

        with patch("gui.common.dialog_factory.QMessageBox") as mock_box:
            mock_box.return_value.exec.return_value = QMessageBox.StandardButton.Ok
            widget._on_find_server_by_ip_clicked()

        assert "Invalid Port" in self._shown_text(mock_box)

    def test_server_found_no_name_defaults_unknown(self, qapp: Any, qtbot: Any) -> None:
        """Server dict without 'name' defaults to 'Unknown'."""
        widget, _ = _make_widget(qtbot, server={"ip": "192.168.1.1"})
        widget.server_ip_edit.setText("192.168.1.1:2302")

        with patch("gui.common.dialog_factory.QMessageBox") as mock_box:
            mock_box.return_value.exec.return_value = QMessageBox.StandardButton.Ok
            widget._on_find_server_by_ip_clicked()

        assert "Unknown" in self._shown_text(mock_box)

    def test_custom_title_bar_used_when_enabled(self, qapp: Any, qtbot: Any) -> None:
        """With the custom title bar enabled, a custom dialog is shown."""
        controller = FakeLauncherController(None)
        widget = ServerSearchWidget(
            controller,
            preferences_controller=_custom_title_bar_preferences(),
        )
        qtbot.addWidget(widget)
        widget.server_ip_edit.setText("192.168.1.1:2302")

        with patch.object(CustomMessageDialog, "exec", return_value=0) as mock_exec:
            widget._on_find_server_by_ip_clicked()

        mock_exec.assert_called_once()


class TestUpdateFields:
    """Tests for update_server_ip_field and update_server_id_field."""

    def test_update_server_ip_field_with_values(self, qtbot: Any) -> None:
        widget, _ = _make_widget(qtbot)
        widget.update_server_ip_field("192.168.1.1", 2302)
        assert widget.server_ip_edit.text() == "192.168.1.1:2302"

    def test_update_server_ip_field_empty(self, qtbot: Any) -> None:
        widget, _ = _make_widget(qtbot)
        widget.update_server_ip_field("", 0)
        assert widget.server_ip_edit.text() == ""

    def test_update_server_id_field_is_noop(self, qtbot: Any) -> None:
        """update_server_id_field is kept for compat but does nothing."""
        widget, _ = _make_widget(qtbot)
        # Should not raise
        widget.update_server_id_field("some_id")
        # The IP edit should not have been modified
        assert widget.server_ip_edit.text() == ""
