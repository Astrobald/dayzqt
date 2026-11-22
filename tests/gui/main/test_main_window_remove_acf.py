"""Tests for the on_remove_acf_entry_clicked functionality in main_window.py.

Simple validation tests that don't require full MainWindow initialization.
"""

from typing import Any
from unittest.mock import patch

import pytest


def _make_main_window(qapp: Any) -> Any:
    """Build a MainWindow with server refresh patched out.

    MainWindow creation triggers a background Steam API refresh that fails in
    the test environment; patching it avoids leaking pending tasks that would
    surface as exceptions in later tests.
    """
    from gui.composition_root import create_application_context
    from gui.main.main_window import MainWindow

    with (
        patch(
            "gui.server_browser.server_browser_tab.ServerBrowserTab"
            "._setup_auto_refresh",
            lambda *_: None,
        ),
        patch(
            "gui.server_browser.server_browser_controller"
            ".server_browser_controller.ServerBrowserController"
            ".refresh_servers",
            lambda *a, **kw: None,
        ),
    ):
        return MainWindow(ctx=create_application_context())


@pytest.mark.qt_test
class TestRemoveACFEntryValidation:
    """Tests for validation in on_remove_acf_entry_clicked."""

    def test_invalid_mod_id_shows_warning(self, qapp: Any) -> None:
        """Non-numeric mod ID shows warning dialog."""
        window = _make_main_window(qapp)

        with patch(
            "gui.main.main_window_operations.acf_management_handler.TextInputDialog.get_text_value"
        ) as mock_input:
            mock_input.return_value = ("abc", True)

            with patch(
                "gui.main.main_window_operations.acf_management_handler.DialogFactory.warning"
            ) as mock_warning:
                window.on_remove_acf_entry_clicked()

                mock_warning.assert_called_once()
                args = mock_warning.call_args[0]
                assert "Invalid Mod ID" in args[3]
                assert "abc" in args[4]

    def test_empty_mod_id_closes_dialog(self, qapp: Any) -> None:
        """Empty mod ID closes dialog without action."""
        window = _make_main_window(qapp)

        with patch(
            "gui.main.main_window_operations.acf_management_handler.TextInputDialog.get_text_value"
        ) as mock_input:
            mock_input.return_value = ("", True)

            with patch.object(window, "append_log") as mock_log:
                window.on_remove_acf_entry_clicked()

                mock_log.assert_not_called()

    def test_cancel_dialog_closes_without_action(self, qapp: Any) -> None:
        """Cancel button closes dialog without action."""
        window = _make_main_window(qapp)

        with patch(
            "gui.main.main_window_operations.acf_management_handler.TextInputDialog.get_text_value"
        ) as mock_input:
            mock_input.return_value = ("", False)

            with patch.object(window, "append_log") as mock_log:
                window.on_remove_acf_entry_clicked()

                mock_log.assert_not_called()
