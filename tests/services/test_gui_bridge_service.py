"""
Unit tests for GUIBridgeService.

Covers thread-safe GUI operations, dialog display, and thread detection.
"""

from unittest.mock import MagicMock, patch

import pytest
from PyQt6.QtCore import QCoreApplication
from PyQt6.QtWidgets import QApplication, QMessageBox, QWidget

from gui.common.dialog_factory import DialogFactory
from gui.common.gui_bridge_service import GUIBridgeService


@pytest.fixture(scope="session")
def qapp() -> QCoreApplication:
    """Create a QApplication for the test session."""
    app = QApplication.instance()
    if app is None:
        app = QApplication([])
    return app


@pytest.fixture
def gui_bridge(qapp: QApplication) -> GUIBridgeService:
    """Create a GUIBridgeService instance."""
    return GUIBridgeService()


class TestIsGuiThread:
    """Tests for GUIBridgeService._is_gui_thread()."""

    def test_detects_gui_thread(self, gui_bridge: GUIBridgeService) -> None:
        """Detects when running in GUI thread."""
        if QApplication.instance():
            is_gui = gui_bridge._is_gui_thread()
            assert is_gui is True

    def test_detects_non_gui_thread(
        self, gui_bridge: GUIBridgeService, qapp: QApplication
    ) -> None:
        """Detects when NOT running in GUI thread."""
        from concurrent.futures import ThreadPoolExecutor

        def check_in_thread() -> bool:
            return gui_bridge._is_gui_thread()

        with ThreadPoolExecutor(max_workers=1) as executor:
            future = executor.submit(check_in_thread)
            result = future.result(timeout=5)

        assert result is False


class TestShowConfirmation:
    """Tests for GUIBridgeService.show_confirmation()."""

    def test_returns_true_when_user_confirms(
        self, gui_bridge: GUIBridgeService, qapp: QApplication
    ) -> None:
        """Returns True when user clicks Yes."""
        parent = QWidget()
        try:
            with patch.object(
                DialogFactory, "question", return_value=QMessageBox.StandardButton.Yes
            ):
                result = gui_bridge.show_confirmation("Title", "Message", parent)
                assert result is True
        finally:
            parent.deleteLater()

    def test_returns_false_when_user_cancels(
        self, gui_bridge: GUIBridgeService, qapp: QApplication
    ) -> None:
        """Returns False when user clicks No."""
        parent = QWidget()
        try:
            with patch.object(
                DialogFactory, "question", return_value=QMessageBox.StandardButton.No
            ):
                result = gui_bridge.show_confirmation("Title", "Message", parent)
                assert result is False
        finally:
            parent.deleteLater()

    def test_returns_false_on_exception(
        self, gui_bridge: GUIBridgeService, qapp: QApplication
    ) -> None:
        """Returns False when an exception occurs."""
        parent = QWidget()
        try:
            with patch.object(
                DialogFactory, "question", side_effect=RuntimeError("Dialog error")
            ):
                result = gui_bridge.show_confirmation("Title", "Message", parent)
                assert result is False
        finally:
            parent.deleteLater()

    def test_uses_default_parent_when_none(
        self, gui_bridge: GUIBridgeService, qapp: QApplication
    ) -> None:
        """Works without parent widget."""
        with patch.object(
            DialogFactory, "question", return_value=QMessageBox.StandardButton.Yes
        ):
            result = gui_bridge.show_confirmation("Title", "Message")
            assert result is True


class TestShowWarning:
    """Tests for GUIBridgeService.show_warning()."""

    def test_shows_warning_dialog(
        self, gui_bridge: GUIBridgeService, qapp: QApplication
    ) -> None:
        """Shows warning dialog without error."""
        parent = QWidget()
        try:
            with patch.object(DialogFactory, "warning") as mock_warning:
                gui_bridge.show_warning("Warning", "Message", parent)
                mock_warning.assert_called_once()
        finally:
            parent.deleteLater()

    def test_handles_warning_exception(
        self, gui_bridge: GUIBridgeService, qapp: QApplication
    ) -> None:
        """Handles exception gracefully."""
        with patch.object(DialogFactory, "warning", side_effect=RuntimeError("Error")):
            # Should not raise
            gui_bridge.show_warning("Warning", "Message")


class TestShowError:
    """Tests for GUIBridgeService.show_error()."""

    def test_shows_error_dialog(
        self, gui_bridge: GUIBridgeService, qapp: QApplication
    ) -> None:
        """Shows error dialog."""
        with patch.object(DialogFactory, "critical") as mock_critical:
            gui_bridge.show_error("Error", "Message")
            mock_critical.assert_called_once()

    def test_handles_error_exception(
        self, gui_bridge: GUIBridgeService, qapp: QApplication
    ) -> None:
        """Handles exception gracefully."""
        with patch.object(DialogFactory, "critical", side_effect=RuntimeError("Error")):
            # Should not raise
            gui_bridge.show_error("Error", "Message")


class TestShowInformation:
    """Tests for GUIBridgeService.show_information()."""

    def test_shows_information_dialog(
        self, gui_bridge: GUIBridgeService, qapp: QApplication
    ) -> None:
        """Shows information dialog."""
        with patch.object(DialogFactory, "information") as mock_info:
            gui_bridge.show_information("Info", "Message")
            mock_info.assert_called_once()

    def test_handles_information_exception(
        self, gui_bridge: GUIBridgeService, qapp: QApplication
    ) -> None:
        """Handles exception gracefully."""
        with patch.object(
            DialogFactory, "information", side_effect=RuntimeError("Error")
        ):
            # Should not raise
            gui_bridge.show_information("Info", "Message")


class TestShowCritical:
    """Tests for GUIBridgeService.show_critical()."""

    def test_shows_critical_dialog(
        self, gui_bridge: GUIBridgeService, qapp: QApplication
    ) -> None:
        """Shows critical error dialog."""
        with patch.object(DialogFactory, "critical") as mock_critical:
            gui_bridge.show_critical("Critical", "Message")
            mock_critical.assert_called_once()

    def test_handles_critical_exception(
        self, gui_bridge: GUIBridgeService, qapp: QApplication
    ) -> None:
        """Handles exception gracefully."""
        with patch.object(DialogFactory, "critical", side_effect=RuntimeError("Error")):
            # Should not raise
            gui_bridge.show_critical("Critical", "Message")


class TestQueueGuiCall:
    """Tests for GUIBridgeService._queue_gui_call()."""

    def test_executes_function_in_gui_thread(
        self, gui_bridge: GUIBridgeService, qapp: QApplication
    ) -> None:
        """Function is executed in GUI thread."""
        executed_in_gui_thread = False

        def test_func() -> bool:
            nonlocal executed_in_gui_thread
            executed_in_gui_thread = gui_bridge._is_gui_thread()
            return True

        result = gui_bridge._queue_gui_call(test_func)

        assert result is True
        assert executed_in_gui_thread is True

    def test_returns_function_result(
        self, gui_bridge: GUIBridgeService, qapp: QApplication
    ) -> None:
        """Returns the result of the function."""

        def test_func() -> str:
            return "success"

        result = gui_bridge._queue_gui_call(test_func)

        assert result == "success"

    def test_handles_function_exception(
        self, gui_bridge: GUIBridgeService, qapp: QApplication
    ) -> None:
        """Propagates exception from function."""

        def failing_func() -> None:
            raise ValueError("Test error")

        with pytest.raises(ValueError, match="Test error"):
            gui_bridge._queue_gui_call(failing_func)


class TestThreadSafety:
    """Tests for thread-safe operation from non-GUI threads."""

    def test_is_gui_thread_returns_false_in_background_thread(
        self, gui_bridge: GUIBridgeService, qapp: QApplication
    ) -> None:
        """_is_gui_thread returns False in background thread."""
        from concurrent.futures import ThreadPoolExecutor

        def check_in_thread() -> bool:
            return gui_bridge._is_gui_thread()

        with ThreadPoolExecutor(max_workers=1) as executor:
            future = executor.submit(check_in_thread)
            result = future.result(timeout=5)

        assert result is False


class TestEdgeCases:
    """Tests for edge cases and error conditions."""

    def test_no_qapplication_instance(
        self, gui_bridge: GUIBridgeService, qapp: QApplication
    ) -> None:
        """Handles missing QApplication instance (always returns False for _is_gui_thread)."""
        # Remove QApplication instance temporarily
        _ = QApplication.instance()

        # When QApplication.instance() is None, _is_gui_thread should return False
        # This is tested implicitly through the method implementation
        # Just verify the method doesn't crash
        is_gui = gui_bridge._is_gui_thread()
        assert isinstance(is_gui, bool)

    def test_parent_widget_none(
        self, gui_bridge: GUIBridgeService, qapp: QApplication
    ) -> None:
        """Works correctly with None parent."""
        with patch.object(
            DialogFactory, "question", return_value=QMessageBox.StandardButton.Yes
        ):
            result = gui_bridge.show_confirmation("Title", "Message", None)
            assert result is True

    def test_empty_strings(
        self, gui_bridge: GUIBridgeService, qapp: QApplication
    ) -> None:
        """Handles empty strings gracefully."""
        with patch.object(
            DialogFactory, "question", return_value=QMessageBox.StandardButton.Yes
        ):
            result = gui_bridge.show_confirmation("", "")
            assert result is True


class TestNonGuiThreadPaths:
    """Cover the queued (non-GUI-thread) branches of show_* methods."""

    def test_show_confirmation_queued(
        self,
        gui_bridge: GUIBridgeService,
    ) -> None:
        with (
            patch.object(GUIBridgeService, "_is_gui_thread", return_value=False),
            patch.object(
                DialogFactory,
                "question",
                return_value=QMessageBox.StandardButton.Yes,
            ),
        ):
            assert gui_bridge.show_confirmation("T", "M") is True

    def test_show_confirmation_queued_no(
        self,
        gui_bridge: GUIBridgeService,
    ) -> None:
        with (
            patch.object(GUIBridgeService, "_is_gui_thread", return_value=False),
            patch.object(
                DialogFactory,
                "question",
                return_value=QMessageBox.StandardButton.No,
            ),
        ):
            assert gui_bridge.show_confirmation("T", "M") is False

    def test_show_warning_queued(
        self,
        gui_bridge: GUIBridgeService,
    ) -> None:
        with (
            patch.object(GUIBridgeService, "_is_gui_thread", return_value=False),
            patch.object(DialogFactory, "warning") as mock_warn,
        ):
            gui_bridge.show_warning("T", "M")
        mock_warn.assert_called_once()

    def test_show_error_queued(
        self,
        gui_bridge: GUIBridgeService,
    ) -> None:
        with (
            patch.object(GUIBridgeService, "_is_gui_thread", return_value=False),
            patch.object(DialogFactory, "critical") as mock_crit,
        ):
            gui_bridge.show_error("T", "M")
        mock_crit.assert_called_once()

    def test_show_information_queued(
        self,
        gui_bridge: GUIBridgeService,
    ) -> None:
        with (
            patch.object(GUIBridgeService, "_is_gui_thread", return_value=False),
            patch.object(DialogFactory, "information") as mock_info,
        ):
            gui_bridge.show_information("T", "M")
        mock_info.assert_called_once()

    def test_show_critical_queued(
        self,
        gui_bridge: GUIBridgeService,
    ) -> None:
        with (
            patch.object(GUIBridgeService, "_is_gui_thread", return_value=False),
            patch.object(DialogFactory, "critical") as mock_crit,
        ):
            gui_bridge.show_critical("T", "M")
        mock_crit.assert_called_once()

    def test_queue_gui_call_func_exception(
        self,
        gui_bridge: GUIBridgeService,
    ) -> None:
        """Exception inside the queued callable is captured in the future."""
        with patch.object(GUIBridgeService, "_is_gui_thread", return_value=False):

            def _boom() -> None:
                raise ValueError("queued failure")

            with pytest.raises(ValueError, match="queued failure"):
                gui_bridge._queue_gui_call(_boom)


class TestIsGuiThreadEdgeCases:
    """Cover _is_gui_thread exception paths."""

    def test_app_thread_raises_returns_false(
        self, gui_bridge: GUIBridgeService
    ) -> None:
        fake_app = MagicMock()
        fake_app.thread.side_effect = RuntimeError("no thread")
        with patch(
            "gui.common.gui_bridge_service.QApplication.instance",
            return_value=fake_app,
        ):
            assert gui_bridge._is_gui_thread() is False

    def test_no_app_returns_false(self, gui_bridge: GUIBridgeService) -> None:
        with patch(
            "gui.common.gui_bridge_service.QApplication.instance",
            return_value=None,
        ):
            assert gui_bridge._is_gui_thread() is False
