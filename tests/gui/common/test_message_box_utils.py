"""Tests for gui.common.message_box_utils."""

from __future__ import annotations

from typing import Any
from unittest.mock import patch

import pytest
from PyQt6.QtCore import QCoreApplication
from PyQt6.QtWidgets import QApplication, QMessageBox, QWidget

from gui.common import message_box_utils
from gui.common.message_box_utils import (
    get_active_parent,
    show_critical,
    show_information,
    show_question,
    show_warning,
)


@pytest.fixture
def qapp_fixture(qapp: QApplication) -> QApplication:
    return qapp


class TestGetActiveParent:
    """Tests for get_active_parent."""

    def test_returns_none_when_no_active_window(
        self, qapp_fixture: QApplication
    ) -> None:
        app: QCoreApplication | None = QApplication.instance()
        with (
            patch.object(app, "activeWindow", return_value=None),
            patch.object(app, "topLevelWidgets", return_value=[]),
        ):
            result = get_active_parent()
            assert result is None

    def test_returns_active_window(self, qapp_fixture: QApplication) -> None:
        app: QCoreApplication | None = QApplication.instance()
        widget = QWidget()
        with patch.object(app, "activeWindow", return_value=widget):
            result = get_active_parent()
            assert result is widget
        widget.deleteLater()


class TestShowCritical:
    """Tests for show_critical."""

    def test_calls_qmessagebox_critical(self, qapp_fixture: QApplication) -> None:
        parent = QWidget()
        with patch.object(QMessageBox, "critical") as mock_critical:
            show_critical("Error", "Something went wrong", parent=parent)
            mock_critical.assert_called_once_with(
                parent, "Error", "Something went wrong"
            )
        parent.deleteLater()

    def test_resolves_parent_when_none(self, qapp_fixture: QApplication) -> None:
        with (
            patch.object(QMessageBox, "critical") as mock_critical,
            patch.object(message_box_utils, "get_active_parent", return_value=None),
        ):
            show_critical("Error", "Something went wrong", parent=None)
            mock_critical.assert_called_once_with(None, "Error", "Something went wrong")


class TestShowWarning:
    """Tests for show_warning."""

    def test_calls_qmessagebox_warning(self, qapp_fixture: QApplication) -> None:
        parent = QWidget()
        with patch.object(QMessageBox, "warning") as mock_warning:
            show_warning("Warn", "Be careful", parent=parent)
            mock_warning.assert_called_once_with(parent, "Warn", "Be careful")
        parent.deleteLater()


class TestShowInformation:
    """Tests for show_information."""

    def test_calls_qmessagebox_information(self, qapp_fixture: QApplication) -> None:
        parent = QWidget()
        with patch.object(QMessageBox, "information") as mock_info:
            show_information("Info", "All good", parent=parent)
            mock_info.assert_called_once_with(parent, "Info", "All good")
        parent.deleteLater()


class TestShowQuestion:
    """Tests for show_question."""

    def test_calls_qmessagebox_question(self, qapp_fixture: QApplication) -> None:
        parent = QWidget()
        expected_buttons = (
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No
        )
        with patch.object(
            QMessageBox, "question", return_value=QMessageBox.StandardButton.Yes
        ) as mock_question:
            result = show_question("Question", "OK?", parent=parent)
            assert result == QMessageBox.StandardButton.Yes
            mock_question.assert_called_once_with(
                parent,
                "Question",
                "OK?",
                expected_buttons,
                QMessageBox.StandardButton.No,
            )
        parent.deleteLater()

    def test_returns_no_when_user_clicks_no(self, qapp_fixture: QApplication) -> None:
        with patch.object(
            QMessageBox, "question", return_value=QMessageBox.StandardButton.No
        ):
            result = show_question("Question", "OK?", parent=None)
            assert result == QMessageBox.StandardButton.No


class TestGetActiveParentVisibleWidget:
    """Cover the visible top-level widget fallback."""

    def test_returns_visible_top_level_widget(
        self, qapp_fixture: QApplication, qtbot: Any
    ) -> None:
        app: QCoreApplication | None = QApplication.instance()
        widget = QWidget()
        widget.show()
        qtbot.addWidget(widget)
        try:
            with (
                patch.object(app, "activeWindow", return_value=None),
                patch.object(
                    app,
                    "topLevelWidgets",
                    return_value=[widget],
                ),
            ):
                assert get_active_parent() is widget
        finally:
            widget.hide()
            widget.deleteLater()


class TestCustomDialogPaths:
    """Cover DialogFactory branches of the show_* helpers."""

    def _patch_custom(self, method: str) -> Any:
        return (
            patch.object(
                __import__(
                    "gui.common.dialog_factory",
                    fromlist=["DialogFactory"],
                ).DialogFactory,
                "should_use_custom_dialogs",
                return_value=True,
            ),
            patch.object(
                __import__(
                    "gui.common.dialog_factory",
                    fromlist=["DialogFactory"],
                ).DialogFactory,
                method,
            ),
        )

    def test_show_critical_custom(self, qapp_fixture: QApplication) -> None:
        parent = QWidget()
        custom_patch, warn_patch = self._patch_custom("critical")
        with custom_patch, warn_patch as mock_crit:
            show_critical("T", "M", parent=parent)
        mock_crit.assert_called_once()
        parent.deleteLater()

    def test_show_warning_custom(self, qapp_fixture: QApplication) -> None:
        parent = QWidget()
        custom_patch, warn_patch = self._patch_custom("warning")
        with custom_patch, warn_patch as mock_warn:
            show_warning("T", "M", parent=parent)
        mock_warn.assert_called_once()
        parent.deleteLater()

    def test_show_information_custom(self, qapp_fixture: QApplication) -> None:
        parent = QWidget()
        custom_patch, info_patch = self._patch_custom("information")
        with custom_patch, info_patch as mock_info:
            show_information("T", "M", parent=parent)
        mock_info.assert_called_once()
        parent.deleteLater()

    def test_show_question_custom(self, qapp_fixture: QApplication) -> None:
        parent = QWidget()
        custom_patch, question_patch = self._patch_custom("question")
        with custom_patch, question_patch as mock_q:
            mock_q.return_value = int(QMessageBox.StandardButton.Yes)
            result = show_question("T", "M", parent=parent)
        mock_q.assert_called_once()
        assert isinstance(result, QMessageBox.StandardButton)
        parent.deleteLater()


class TestParentResolution:
    """Cover parent=None -> get_active_parent() resolution."""

    def test_show_warning_resolves_parent(self, qapp_fixture: QApplication) -> None:
        with (
            patch.object(message_box_utils, "get_active_parent") as mock_parent,
            patch.object(QMessageBox, "warning") as mock_warning,
        ):
            show_warning("T", "M", parent=None)
        mock_parent.assert_called_once()
        mock_warning.assert_called_once_with(mock_parent.return_value, "T", "M")

    def test_show_information_resolves_parent(self, qapp_fixture: QApplication) -> None:
        with (
            patch.object(message_box_utils, "get_active_parent") as mock_parent,
            patch.object(QMessageBox, "information") as mock_info,
        ):
            show_information("T", "M", parent=None)
        mock_info.assert_called_once_with(mock_parent.return_value, "T", "M")

    def test_show_question_resolves_parent(self, qapp_fixture: QApplication) -> None:
        with (
            patch.object(message_box_utils, "get_active_parent") as mock_parent,
            patch.object(
                QMessageBox,
                "question",
                return_value=QMessageBox.StandardButton.No,
            ) as mock_q,
        ):
            show_question("T", "M", parent=None)
        mock_parent.assert_called_once()
        mock_q.assert_called_once()
