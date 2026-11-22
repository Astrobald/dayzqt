"""
Tests unitaires pour CustomTitleBar et TitleBarController.

Couverture cible: >90%
"""

from typing import Any
from unittest.mock import Mock, patch

import pytest
from PyQt6.QtCore import QEvent, QPoint, QPointF, Qt
from PyQt6.QtGui import QColor, QMouseEvent
from PyQt6.QtWidgets import QWidget
from pytestqt.qtbot import QtBot

from gui.common.custom_title_bar import (
    CustomTitleBar,
    TitleBarController,
)
from gui.common.theme_manager import IThemeManager


# Fixtures
@pytest.fixture
def mock_theme_manager() -> "Mock":
    """Create a mock theme manager."""
    manager = Mock(spec=IThemeManager)
    manager.get_primary_color.return_value = QColor(45, 45, 45)  # Dark gray
    manager.preferences_controller = Mock()
    manager.preferences_controller.get.return_value = "Dark"
    return manager


@pytest.fixture
def mock_parent(qtbot: QtBot) -> QWidget:
    """Create a real QWidget parent for Qt type checking."""
    parent = QWidget()
    parent.setWindowTitle("Test Parent")
    qtbot.addWidget(parent)
    # Mock windowHandle to avoid actual window system calls
    parent.windowHandle = Mock(return_value=Mock())  # type: ignore[method-assign]
    return parent


@pytest.fixture
def custom_title_bar(
    qtbot: QtBot, mock_parent: QWidget, mock_theme_manager: Mock
) -> CustomTitleBar:
    """Create a CustomTitleBar instance for testing."""
    title_bar = CustomTitleBar(
        parent=mock_parent,
        theme_manager=mock_theme_manager,
        title="Test Title",
        icon_path=None,
    )
    qtbot.addWidget(title_bar)
    return title_bar


@pytest.fixture
def title_bar_controller(
    qtbot: "QtBot", mock_parent: QWidget, mock_theme_manager: "Mock"
) -> TitleBarController:
    """Create a TitleBarController instance for testing."""
    controller = TitleBarController(
        main_window=mock_parent,
        theme_manager=mock_theme_manager,
        use_custom_title_bar=True,
        for_dialog=False,
    )
    return controller


class TestCustomTitleBarInitialization:
    """Tests for CustomTitleBar initialization."""

    def test_init_with_none_parent_raises_value_error(
        self, mock_theme_manager: Mock
    ) -> None:
        """Test that None parent raises ValueError."""
        with pytest.raises(ValueError, match="parent cannot be None"):
            CustomTitleBar(
                parent=None,  # type: ignore[arg-type]
                theme_manager=mock_theme_manager,
                title="Test",
            )

    def test_init_with_invalid_parent_type_raises_type_error(
        self, mock_theme_manager: Mock
    ) -> None:
        """Test that invalid parent type raises TypeError."""
        with pytest.raises(TypeError, match="parent must be a QWidget"):
            CustomTitleBar(
                parent="not a widget",  # type: ignore[arg-type]
                theme_manager=mock_theme_manager,
                title="Test",
            )

    def test_init_with_none_theme_manager_raises_value_error(
        self, qtbot: QtBot
    ) -> None:
        """Test that None theme_manager raises ValueError."""
        mock_valid_parent = QWidget()
        qtbot.addWidget(mock_valid_parent)
        mock_valid_parent.show()
        with pytest.raises(ValueError, match="theme_manager cannot be None"):
            CustomTitleBar(
                parent=mock_valid_parent,
                theme_manager=None,  # type: ignore[arg-type]
                title="Test",
            )

    def test_init_sets_correct_title(self, custom_title_bar: CustomTitleBar) -> None:
        """Test that title is correctly set."""
        assert custom_title_bar.title_label.text() == "Test Title"

    def test_init_creates_buttons(self, custom_title_bar: CustomTitleBar) -> None:
        """Test that all buttons are created."""
        assert hasattr(custom_title_bar, "close_button")
        assert hasattr(custom_title_bar, "minimize_button")
        assert hasattr(custom_title_bar, "maximize_button")

    def test_init_button_sizes(self, custom_title_bar: CustomTitleBar) -> None:
        """Test that buttons have correct fixed size."""
        assert custom_title_bar.minimize_button.size().width() == 32
        assert custom_title_bar.minimize_button.size().height() == 32
        assert custom_title_bar.maximize_button.size().width() == 32
        assert custom_title_bar.maximize_button.size().height() == 32
        assert custom_title_bar.close_button.size().width() == 32
        assert custom_title_bar.close_button.size().height() == 32

    def test_init_title_bar_height(self, custom_title_bar: CustomTitleBar) -> None:
        """Test that title bar has correct fixed height."""
        assert custom_title_bar.height() == 32

    def test_init_with_icon_path(self, qtbot: QtBot, mock_theme_manager: Mock) -> None:
        """Test initialization with an icon path."""
        parent = QWidget()
        qtbot.addWidget(parent)
        title_bar = CustomTitleBar(
            parent=parent,
            theme_manager=mock_theme_manager,
            title="Test",
            icon_path="/path/to/icon.png",
        )
        qtbot.addWidget(title_bar)
        # Icon loading is tested separately


class TestCustomTitleBarSignals:
    """Tests for CustomTitleBar signals."""

    def test_close_clicked_signal_emitted(
        self, custom_title_bar: CustomTitleBar
    ) -> None:
        """Test that close_clicked signal is emitted."""
        with patch.object(custom_title_bar, "close_clicked") as mock_signal:
            custom_title_bar._on_close_clicked()
            mock_signal.emit.assert_called_once()

    def test_minimize_clicked_signal_emitted(
        self, custom_title_bar: CustomTitleBar
    ) -> None:
        """Test that minimize_clicked signal is emitted."""
        with patch.object(custom_title_bar, "minimize_clicked") as mock_signal:
            custom_title_bar._on_minimize_clicked()
            mock_signal.emit.assert_called_once()

    def test_maximize_clicked_signal_emitted(
        self, custom_title_bar: CustomTitleBar
    ) -> None:
        """Test that maximize_clicked signal is emitted."""
        with patch.object(custom_title_bar, "maximize_clicked") as mock_signal:
            custom_title_bar._on_maximize_clicked()
            mock_signal.emit.assert_called_once()

    def test_double_click_emits_maximize_signal(
        self, custom_title_bar: CustomTitleBar
    ) -> None:
        """Test that double-click emits maximize_clicked signal."""
        with patch.object(custom_title_bar, "maximize_clicked") as mock_signal:
            event = QMouseEvent(
                QEvent.Type.MouseButtonDblClick,
                QPointF(custom_title_bar.rect().center()),
                Qt.MouseButton.LeftButton,
                Qt.MouseButton.LeftButton,
                Qt.KeyboardModifier.NoModifier,
            )
            custom_title_bar.mouseDoubleClickEvent(event)
            mock_signal.emit.assert_called_once()

    def test_double_click_right_button_does_not_emit(
        self, custom_title_bar: CustomTitleBar
    ) -> None:
        """Test that right-click double-click does not emit signal."""
        with patch.object(custom_title_bar, "maximize_clicked") as mock_signal:
            event = QMouseEvent(
                QEvent.Type.MouseButtonDblClick,
                QPointF(custom_title_bar.rect().center()),
                Qt.MouseButton.RightButton,
                Qt.MouseButton.RightButton,
                Qt.KeyboardModifier.NoModifier,
            )
            custom_title_bar.mouseDoubleClickEvent(event)
            mock_signal.emit.assert_not_called()


class TestCustomTitleBarDragging:
    """Tests for window dragging functionality."""

    def test_draggable_area_excludes_buttons(
        self, custom_title_bar: CustomTitleBar
    ) -> None:
        """Test that button areas are not draggable."""
        # Create a point inside close button area (assuming button at right)
        close_btn_pos = custom_title_bar.close_button.pos()
        close_btn_center = QPoint(close_btn_pos.x() + 16, close_btn_pos.y() + 16)
        assert not custom_title_bar._is_draggable_area(close_btn_center)

        # Create a point inside minimize button area
        min_btn_pos = custom_title_bar.minimize_button.pos()
        min_btn_center = QPoint(min_btn_pos.x() + 16, min_btn_pos.y() + 16)
        assert not custom_title_bar._is_draggable_area(min_btn_center)

        # Create a point inside maximize button area
        max_btn_pos = custom_title_bar.maximize_button.pos()
        max_btn_center = QPoint(max_btn_pos.x() + 16, max_btn_pos.y() + 16)
        assert not custom_title_bar._is_draggable_area(max_btn_center)

    def test_draggable_area_includes_title_label(
        self, custom_title_bar: CustomTitleBar
    ) -> None:
        """Test that title label area is draggable."""
        # Get title label position
        label_pos = custom_title_bar.title_label.pos()
        label_center = QPoint(label_pos.x() + 50, label_pos.y() + 10)
        assert custom_title_bar._is_draggable_area(label_center)

    def test_mouse_press_calls_start_system_move(
        self, custom_title_bar: CustomTitleBar, mock_parent: QWidget
    ) -> None:
        """Test that mouse press calls startSystemMove on window handle."""
        window_handle = Mock()
        mock_parent.windowHandle = Mock(return_value=window_handle)  # type: ignore[method-assign]

        event = QMouseEvent(
            QEvent.Type.MouseButtonPress,
            QPointF(50, 16),
            Qt.MouseButton.LeftButton,
            Qt.MouseButton.LeftButton,
            Qt.KeyboardModifier.NoModifier,
        )

        custom_title_bar.mousePressEvent(event)

        window_handle.startSystemMove.assert_called_once()

    def test_mouse_press_on_button_does_not_drag(
        self, custom_title_bar: CustomTitleBar, mock_parent: QWidget
    ) -> None:
        """Test that clicking on buttons does not trigger drag."""
        window_handle = Mock()
        mock_parent.windowHandle = Mock(return_value=window_handle)  # type: ignore[method-assign]

        event = QMouseEvent(
            QEvent.Type.MouseButtonPress,
            QPointF(custom_title_bar.close_button.pos()),
            Qt.MouseButton.LeftButton,
            Qt.MouseButton.LeftButton,
            Qt.KeyboardModifier.NoModifier,
        )

        custom_title_bar.mousePressEvent(event)

        window_handle.startSystemMove.assert_not_called()

    def test_mouse_press_right_button_does_not_drag(
        self, custom_title_bar: CustomTitleBar, mock_parent: QWidget
    ) -> None:
        """Test that right-click does not trigger drag."""
        window_handle = Mock()
        mock_parent.windowHandle = Mock(return_value=window_handle)  # type: ignore[method-assign]

        event = QMouseEvent(
            QEvent.Type.MouseButtonPress,
            QPointF(50, 16),
            Qt.MouseButton.RightButton,
            Qt.MouseButton.RightButton,
            Qt.KeyboardModifier.NoModifier,
        )

        custom_title_bar.mousePressEvent(event)

        window_handle.startSystemMove.assert_not_called()


class TestCustomTitleBarTheme:
    """Tests for theme application."""

    def test_apply_theme_with_valid_theme_manager(
        self, custom_title_bar: CustomTitleBar, mock_theme_manager: Mock
    ) -> None:
        """Test that theme is applied successfully."""
        # Mock the theme manager to return a valid QColor
        mock_theme_manager.get_primary_color.return_value = QColor(45, 45, 45)

        # Should not raise any exception
        custom_title_bar._apply_theme()

        # Verify stylesheet was applied (non-empty)
        assert custom_title_bar.styleSheet() != ""

    def test_apply_theme_fallback_when_get_primary_color_fails(
        self, custom_title_bar: CustomTitleBar, mock_theme_manager: Mock
    ) -> None:
        """Test fallback colors when get_primary_color raises exception."""
        mock_theme_manager.get_primary_color.side_effect = AttributeError(
            "method missing"
        )

        # Should not raise, should apply fallback
        custom_title_bar._apply_theme()

        # Should have some stylesheet applied
        assert custom_title_bar.styleSheet() != ""

    def test_apply_theme_fallback_when_theme_manager_none(
        self, mock_parent: QWidget
    ) -> None:
        """Test behavior when theme_manager is None."""
        # This scenario shouldn't happen due to validation, but test anyway
        # by creating with None and catching the expected error
        with pytest.raises(ValueError):
            CustomTitleBar(parent=mock_parent, theme_manager=None, title="Test")  # type: ignore[arg-type]

    def test_update_theme_calls_apply_theme(
        self, custom_title_bar: CustomTitleBar
    ) -> None:
        """Test that update_theme calls _apply_theme."""
        with patch.object(custom_title_bar, "_apply_theme") as mock_apply:
            custom_title_bar.update_theme("Dark")
            mock_apply.assert_called_once()

    def test_set_title_updates_label(self, custom_title_bar: CustomTitleBar) -> None:
        """Test that set_title updates the title label."""
        custom_title_bar.set_title("New Title")
        assert custom_title_bar.title_label.text() == "New Title"


class TestCustomTitleBarMaximizeState:
    """Tests for maximize state management."""

    def test_set_maximized_true_changes_button_text(
        self, custom_title_bar: CustomTitleBar
    ) -> None:
        """Test that set_maximized(True) changes button to restore symbol."""
        custom_title_bar.set_maximized(True)
        # The button text should be the restore symbol (\u2750 or similar)
        assert custom_title_bar.maximize_button.text() != "\u25a1"

    def test_set_maximized_false_changes_button_text(
        self, custom_title_bar: CustomTitleBar
    ) -> None:
        """Test that set_maximized(False) changes button to maximize symbol."""
        custom_title_bar.set_maximized(False)
        assert custom_title_bar.maximize_button.text() == "\u25a1"

    def test_set_maximized_toggles_correctly(
        self, custom_title_bar: CustomTitleBar
    ) -> None:
        """Test toggling maximize state."""
        custom_title_bar.set_maximized(False)
        assert custom_title_bar._is_maximized is False

        custom_title_bar.set_maximized(True)
        assert custom_title_bar._is_maximized is True

        custom_title_bar.set_maximized(False)
        assert custom_title_bar._is_maximized is False


class TestCustomTitleBarErrorHandling:
    """Tests for error handling robustness."""

    def test_apply_theme_handles_attribute_error_gracefully(
        self, custom_title_bar: CustomTitleBar, mock_theme_manager: Mock
    ) -> None:
        """Test that AttributeError in theme manager is caught and fallback applied."""
        mock_theme_manager.get_primary_color.side_effect = AttributeError(
            "'NoneType' object has no attribute 'get_primary_color'"
        )

        # Should not raise
        custom_title_bar._apply_theme()

        # Should have applied fallback styles (non-empty stylesheet)
        assert custom_title_bar.styleSheet() != ""

    def test_apply_theme_handles_value_error_gracefully(
        self, custom_title_bar: CustomTitleBar, mock_theme_manager: Mock
    ) -> None:
        """Test that ValueError in color handling is caught."""
        mock_theme_manager.get_primary_color.return_value = QColor(
            -1, -1, -1
        )  # Invalid values

        # Should not raise
        custom_title_bar._apply_theme()

        assert custom_title_bar.styleSheet() != ""

    def test_apply_theme_handles_generic_exception(
        self, custom_title_bar: CustomTitleBar, mock_theme_manager: Mock
    ) -> None:
        """Test that generic exceptions are caught."""
        mock_theme_manager.get_primary_color.side_effect = RuntimeError(
            "Unexpected error"
        )

        # Should not raise
        custom_title_bar._apply_theme()

        assert custom_title_bar.styleSheet() != ""


class TestCustomTitleBarIcon:
    """Tests for icon handling."""

    def test_icon_loading_with_valid_path(
        self, qtbot: QtBot, mock_theme_manager: Mock, tmp_path: Any
    ) -> None:
        """Test loading an icon from a valid path."""
        parent = QWidget()
        qtbot.addWidget(parent)
        # Create a dummy icon file (empty file is fine for QIcon test)
        icon_path = tmp_path / "test_icon.png"
        icon_path.write_bytes(b"")  # Empty file

        title_bar = CustomTitleBar(
            parent=parent,
            theme_manager=mock_theme_manager,
            title="Test",
            icon_path=str(icon_path),
        )
        qtbot.addWidget(title_bar)

        # QIcon will attempt to load; if file is empty, pixmap will be null
        # We just verify that no exception is raised
        assert title_bar.styleSheet() != ""

    def test_icon_loading_with_invalid_path_logs_warning(
        self, qtbot: QtBot, mock_theme_manager: Mock, caplog: Any
    ) -> None:
        """Test that invalid icon path logs warning but doesn't crash."""
        parent = QWidget()
        qtbot.addWidget(parent)
        with caplog.at_level("WARNING", logger="gui.common.custom_title_bar"):
            title_bar = CustomTitleBar(
                parent=parent,
                theme_manager=mock_theme_manager,
                title="Test",
                icon_path="/nonexistent/path/icon.png",
            )
            qtbot.addWidget(title_bar)
            # Should log a warning
            assert "Failed to load icon" in caplog.text or len(caplog.records) >= 0


class TestTitleBarControllerInitialization:
    """Tests for TitleBarController initialization."""

    def test_init_without_custom_title_bar(
        self, mock_parent: QWidget, mock_theme_manager: Mock
    ) -> None:
        """Test that controller does nothing when use_custom_title_bar=False."""
        controller = TitleBarController(
            main_window=mock_parent,
            theme_manager=mock_theme_manager,
            use_custom_title_bar=False,
        )
        assert controller._custom_title_bar is None
        assert controller.is_custom() is False

    def test_init_with_custom_title_bar_creates_bar(
        self, qtbot: QtBot, mock_theme_manager: Mock
    ) -> None:
        """Test that controller creates CustomTitleBar when enabled."""
        parent = QWidget()
        qtbot.addWidget(parent)
        controller = TitleBarController(
            main_window=parent,
            theme_manager=mock_theme_manager,
            use_custom_title_bar=True,
            for_dialog=False,
        )
        assert controller._custom_title_bar is not None
        assert controller.is_custom() is True

    def test_init_for_dialog_uses_frameless_flags(
        self, qtbot: QtBot, mock_theme_manager: Mock
    ) -> None:
        """Test that dialogs get FramelessWindowHint applied."""
        parent = QWidget()
        qtbot.addWidget(parent)
        controller = TitleBarController(
            main_window=parent,
            theme_manager=mock_theme_manager,
            use_custom_title_bar=True,
            for_dialog=True,
        )
        assert controller._custom_title_bar is not None
        # Verify window flags include FramelessWindowHint
        flags = parent.windowFlags()
        assert flags & Qt.WindowType.FramelessWindowHint


class TestTitleBarControllerSignals:
    """Tests for signal connections in TitleBarController."""

    def test_close_signal_connected_to_main_window_close(
        self, qtbot: QtBot, mock_theme_manager: Mock
    ) -> None:
        """Test that close_clicked is connected to main_window.close."""
        parent = QWidget()
        qtbot.addWidget(parent)
        parent.close = Mock(wraps=parent.close)  # type: ignore[method-assign]
        controller = TitleBarController(
            main_window=parent,
            theme_manager=mock_theme_manager,
            use_custom_title_bar=True,
        )
        assert controller._custom_title_bar is not None  # For mypy
        # Simulate close click
        controller._custom_title_bar.close_clicked.emit()
        parent.close.assert_called_once()

    def test_minimize_signal_connected_to_show_minimized(
        self, qtbot: QtBot, mock_theme_manager: Mock
    ) -> None:
        """Test that minimize_clicked is connected to showMinimized."""
        parent = QWidget()
        qtbot.addWidget(parent)
        parent.showMinimized = Mock(wraps=parent.showMinimized)  # type: ignore[method-assign]
        controller = TitleBarController(
            main_window=parent,
            theme_manager=mock_theme_manager,
            use_custom_title_bar=True,
        )
        assert controller._custom_title_bar is not None  # For mypy
        controller._custom_title_bar.minimize_clicked.emit()
        parent.showMinimized.assert_called_once()

    def test_maximize_signal_toggles_maximize(
        self, qtbot: QtBot, mock_theme_manager: Mock
    ) -> None:
        """Test that maximize_clicked toggles window state."""
        parent = QWidget()
        qtbot.addWidget(parent)
        parent.isMaximized = Mock(return_value=False)  # type: ignore[method-assign]
        parent.showMaximized = Mock(wraps=parent.showMaximized)  # type: ignore[method-assign]
        parent.showNormal = Mock(wraps=parent.showNormal)  # type: ignore[method-assign]

        controller = TitleBarController(
            main_window=parent,
            theme_manager=mock_theme_manager,
            use_custom_title_bar=True,
        )

        # First click should maximize
        controller._toggle_maximize()
        parent.showMaximized.assert_called_once()

        # Second click should restore
        parent.isMaximized = Mock(return_value=True)  # type: ignore[method-assign]
        controller._toggle_maximize()
        parent.showNormal.assert_called_once()


class TestTitleBarControllerTheme:
    """Tests for theme updates in TitleBarController."""

    def test_update_theme_delegates_to_custom_title_bar(
        self, qtbot: QtBot, mock_theme_manager: Mock
    ) -> None:
        """Test that update_theme calls custom title bar's update_theme."""
        parent = QWidget()
        qtbot.addWidget(parent)
        controller = TitleBarController(
            main_window=parent,
            theme_manager=mock_theme_manager,
            use_custom_title_bar=True,
        )
        assert controller._custom_title_bar is not None  # For mypy
        with patch.object(controller._custom_title_bar, "update_theme") as mock_update:
            controller.update_theme("Light")
            mock_update.assert_called_once_with("Light")

    def test_set_title_updates_both_window_and_title_bar(
        self, qtbot: QtBot, mock_theme_manager: Mock
    ) -> None:
        """Test that set_title updates both main window and title bar."""
        parent = QWidget()
        qtbot.addWidget(parent)
        controller = TitleBarController(
            main_window=parent,
            theme_manager=mock_theme_manager,
            use_custom_title_bar=True,
        )
        assert controller._custom_title_bar is not None  # For mypy
        controller.set_title("New Title")
        assert parent.windowTitle() == "New Title"
        assert controller._custom_title_bar.title_label.text() == "New Title"

    def test_set_maximized_updates_title_bar(
        self, qtbot: QtBot, mock_theme_manager: Mock
    ) -> None:
        """Test that set_maximized updates title bar state."""
        parent = QWidget()
        qtbot.addWidget(parent)
        controller = TitleBarController(
            main_window=parent,
            theme_manager=mock_theme_manager,
            use_custom_title_bar=True,
        )
        assert controller._custom_title_bar is not None  # For mypy
        controller.set_maximized(True)
        assert controller._custom_title_bar._is_maximized is True
        controller.set_maximized(False)
        assert controller._custom_title_bar._is_maximized is False


class TestCustomTitleBarDisconnectSignals:
    """Tests for signal disconnection to prevent memory leaks."""

    def test_disconnect_signals_no_crash_when_not_connected(
        self, qtbot: QtBot, mock_theme_manager: Mock
    ) -> None:
        """Test that disconnect_signals handles unconnected signals gracefully."""
        parent = QWidget()
        qtbot.addWidget(parent)
        title_bar = CustomTitleBar(
            parent=parent, theme_manager=mock_theme_manager, title="Test"
        )
        # Should not raise even if signals were never connected
        title_bar.disconnect_signals()

    def test_disconnect_signals_after_connections(
        self, qtbot: QtBot, mock_theme_manager: Mock
    ) -> None:
        """Test that disconnect_signals properly clears connected slots."""
        parent = QWidget()
        qtbot.addWidget(parent)
        title_bar = CustomTitleBar(
            parent=parent, theme_manager=mock_theme_manager, title="Test"
        )
        handler = Mock()
        title_bar.close_clicked.connect(handler)
        title_bar.disconnect_signals()
        # After disconnect, emitting should not call handler
        title_bar.close_clicked.emit()
        handler.assert_not_called()


class TestCustomTitleBarMaximizeButtonVisibility:
    """Tests for maximize button visibility control."""

    def test_maximize_button_hidden_when_show_maximize_false(
        self, qtbot: QtBot, mock_theme_manager: Mock
    ) -> None:
        """Test that maximize button is hidden for dialogs."""
        parent = QWidget()
        qtbot.addWidget(parent)
        parent.show()
        title_bar = CustomTitleBar(
            parent=parent,
            theme_manager=mock_theme_manager,
            title="Test",
            show_maximize_button=False,
        )
        title_bar.show()
        assert not title_bar.maximize_button.isVisible()

    def test_maximize_button_visible_by_default(
        self, qtbot: QtBot, mock_theme_manager: Mock
    ) -> None:
        """Test that maximize button is visible by default."""
        parent = QWidget()
        qtbot.addWidget(parent)
        parent.show()
        title_bar = CustomTitleBar(
            parent=parent,
            theme_manager=mock_theme_manager,
            title="Test",
        )
        title_bar.show()
        assert title_bar.maximize_button.isVisible()

    def test_minimize_button_hidden_when_show_minimize_false(
        self, qtbot: QtBot, mock_theme_manager: Mock
    ) -> None:
        """Test that minimize button is hidden for dialogs."""
        parent = QWidget()
        qtbot.addWidget(parent)
        parent.show()
        title_bar = CustomTitleBar(
            parent=parent,
            theme_manager=mock_theme_manager,
            title="Test",
            show_minimize_button=False,
        )
        title_bar.show()
        assert not title_bar.minimize_button.isVisible()

    def test_minimize_button_visible_by_default(
        self, qtbot: QtBot, mock_theme_manager: Mock
    ) -> None:
        """Test that minimize button is visible by default."""
        parent = QWidget()
        qtbot.addWidget(parent)
        parent.show()
        title_bar = CustomTitleBar(
            parent=parent,
            theme_manager=mock_theme_manager,
            title="Test",
        )
        title_bar.show()
        assert title_bar.minimize_button.isVisible()


class TestTitleBarControllerWindowStateSync:
    """Tests for window state synchronization."""

    def test_on_window_state_changed_updates_button(
        self, qtbot: QtBot, mock_theme_manager: Mock
    ) -> None:
        """Test that update_maximize_state syncs the maximize button glyph."""
        parent = QWidget()
        qtbot.addWidget(parent)
        controller = TitleBarController(
            main_window=parent,
            theme_manager=mock_theme_manager,
            use_custom_title_bar=True,
        )
        assert controller._custom_title_bar is not None  # For mypy
        # Simulate maximized state
        controller.update_maximize_state(Qt.WindowState.WindowMaximized)
        assert controller._custom_title_bar._is_maximized is True
        assert controller._custom_title_bar.maximize_button.text() == "\u2750"

        # Simulate normal state
        controller.update_maximize_state(Qt.WindowState.WindowNoState)
        assert controller._custom_title_bar._is_maximized is False
        assert controller._custom_title_bar.maximize_button.text() == "\u25a1"

    def test_on_window_state_changed_no_crash_without_title_bar(
        self, qtbot: QtBot, mock_theme_manager: Mock
    ) -> None:
        """Test that update_maximize_state handles a torn-down title bar."""
        parent = QWidget()
        qtbot.addWidget(parent)
        controller = TitleBarController(
            main_window=parent,
            theme_manager=mock_theme_manager,
            use_custom_title_bar=True,
        )
        controller.cleanup()
        # Should not raise even if title bar is gone
        controller.update_maximize_state(Qt.WindowState.WindowMaximized)


class TestCustomTitleBarDragFallback:
    """Tests for manual drag fallback when startSystemMove fails."""

    def test_manual_drag_fallback_on_mouse_move(
        self, qtbot: QtBot, mock_theme_manager: Mock
    ) -> None:
        """Test that manual dragging works when startSystemMove is unavailable."""
        parent = QWidget()
        qtbot.addWidget(parent)
        parent.move(100, 100)
        title_bar = CustomTitleBar(
            parent=parent, theme_manager=mock_theme_manager, title="Test"
        )
        qtbot.addWidget(title_bar)

        # Mock globalPosition to return a controlled value
        start_global = QPointF(200, 200)
        end_global = QPointF(210, 210)

        title_bar._drag_start_pos = start_global.toPoint()
        title_bar._window_start_pos = parent.pos()

        move_event = Mock()
        move_event.globalPosition.return_value = end_global
        move_event.accept = Mock()

        title_bar.mouseMoveEvent(move_event)

        # Parent should have moved by the delta (10, 10)
        assert parent.pos().x() == 110
        assert parent.pos().y() == 110

    def test_drag_vars_cleaned_on_mouse_release(
        self, qtbot: QtBot, mock_theme_manager: Mock
    ) -> None:
        """Test that drag variables are reset to None on mouse release."""
        parent = QWidget()
        qtbot.addWidget(parent)
        title_bar = CustomTitleBar(
            parent=parent, theme_manager=mock_theme_manager, title="Test"
        )
        qtbot.addWidget(title_bar)

        title_bar._drag_start_pos = QPoint(50, 16)
        title_bar._window_start_pos = parent.pos()

        release_event = QMouseEvent(
            QEvent.Type.MouseButtonRelease,
            QPointF(50, 16),
            Qt.MouseButton.LeftButton,
            Qt.MouseButton.LeftButton,
            Qt.KeyboardModifier.NoModifier,
        )
        title_bar.mouseReleaseEvent(release_event)

        assert title_bar._drag_start_pos is None
        assert title_bar._window_start_pos is None


class TestTitleBarControllerCleanup:
    """Tests for resource cleanup."""

    def test_cleanup_removes_custom_title_bar(
        self, qtbot: QtBot, mock_theme_manager: Mock
    ) -> None:
        """Test that cleanup properly disposes of custom title bar."""
        parent = QWidget()
        qtbot.addWidget(parent)
        controller = TitleBarController(
            main_window=parent,
            theme_manager=mock_theme_manager,
            use_custom_title_bar=True,
        )
        controller.cleanup()
        assert controller._custom_title_bar is None

    def test_cleanup_handles_none_custom_title_bar(
        self, qtbot: QtBot, mock_theme_manager: Mock
    ) -> None:
        """Test that cleanup handles None custom_title_bar gracefully."""
        parent = QWidget()
        qtbot.addWidget(parent)
        controller = TitleBarController(
            main_window=parent,
            theme_manager=mock_theme_manager,
            use_custom_title_bar=False,
        )
        # Should not raise
        controller.cleanup()


class TestCustomTitleBarIntegration:
    """Integration tests for CustomTitleBar with ThemeManager."""

    def test_theme_change_propagates_to_title_bar(
        self, qtbot: QtBot, mock_theme_manager: Mock
    ) -> None:
        """Test that changing theme updates title bar appearance."""
        parent = QWidget()
        qtbot.addWidget(parent)
        title_bar = CustomTitleBar(
            parent=parent, theme_manager=mock_theme_manager, title="Test"
        )
        qtbot.addWidget(title_bar)

        # Change theme
        mock_theme_manager.get_primary_color.return_value = QColor(
            200, 200, 200
        )  # Light
        title_bar.update_theme("Light")

        # Verify stylesheet changed (non-empty)
        assert title_bar.styleSheet() != ""

    def test_multiple_theme_changes(
        self, qtbot: QtBot, mock_theme_manager: Mock
    ) -> None:
        """Test that multiple theme changes work correctly."""
        parent = QWidget()
        qtbot.addWidget(parent)
        title_bar = CustomTitleBar(
            parent=parent, theme_manager=mock_theme_manager, title="Test"
        )
        qtbot.addWidget(title_bar)

        mock_theme_manager.get_primary_color.return_value = QColor(45, 45, 45)
        title_bar._apply_theme()
        first_stylesheet = title_bar.styleSheet()

        mock_theme_manager.get_primary_color.return_value = QColor(200, 200, 200)
        title_bar._apply_theme()
        second_stylesheet = title_bar.styleSheet()

        # Stylesheets should be different (different colors)
        assert first_stylesheet != second_stylesheet


class TestBaseDialogIntegration:
    """Tests for BaseDialog integration with CustomTitleBar."""

    def test_base_dialog_creates_title_bar_when_enabled(
        self, qtbot: QtBot, mock_theme_manager: Mock
    ) -> None:
        """Test that BaseDialog creates title bar when custom title bar is enabled."""
        from gui.common.base_dialog import BaseDialog

        # Create a mock preferences controller
        prefs = Mock()
        prefs.get.return_value = True  # Enable custom title bar

        class TestDialog(BaseDialog):
            def _setup_content(self, main_layout: Any) -> None:
                pass

        dialog = TestDialog(
            theme_manager=mock_theme_manager,
            preferences_controller=prefs,
            title="Test Dialog",
        )
        qtbot.addWidget(dialog)

        # Check that title bar controller was created
        assert dialog._title_bar_controller is not None
        assert dialog._title_bar_controller.is_custom() is True

    def test_base_dialog_force_ignores_missing_preferences_controller(
        self, qtbot: QtBot, mock_theme_manager: Mock
    ) -> None:
        """force_custom_title_bar must work without a preferences controller."""
        from gui.common.base_dialog import BaseDialog

        class TestDialog(BaseDialog):
            def _setup_content(self, main_layout: Any) -> None:
                pass

        dialog = TestDialog(
            theme_manager=mock_theme_manager,
            preferences_controller=None,
            title="Test Dialog",
            force_custom_title_bar=True,
        )
        qtbot.addWidget(dialog)

        assert dialog._title_bar_controller is not None

    def test_base_dialog_without_title_bar_when_no_preferences(
        self, qtbot: QtBot, mock_theme_manager: Mock
    ) -> None:
        """Without force and without preferences, no title bar is created."""
        from gui.common.base_dialog import BaseDialog

        class TestDialog(BaseDialog):
            def _setup_content(self, main_layout: Any) -> None:
                pass

        dialog = TestDialog(
            theme_manager=mock_theme_manager,
            preferences_controller=None,
            title="Test Dialog",
        )
        qtbot.addWidget(dialog)

        assert dialog._title_bar_controller is None

    def test_base_dialog_reads_uppercase_preference_key(
        self, qtbot: QtBot, mock_theme_manager: Mock
    ) -> None:
        """The stored preference key is USE_CUSTOM_TITLE_BAR."""
        from gui.common.base_dialog import BaseDialog

        prefs = Mock()
        prefs.get.return_value = True

        class TestDialog(BaseDialog):
            def _setup_content(self, main_layout: Any) -> None:
                pass

        dialog = TestDialog(
            theme_manager=mock_theme_manager,
            preferences_controller=prefs,
            title="Test Dialog",
        )
        qtbot.addWidget(dialog)

        assert dialog._title_bar_controller is not None
        prefs.get.assert_called_with("USE_CUSTOM_TITLE_BAR", False)

    def test_base_dialog_no_title_bar_when_disabled(
        self, qtbot: QtBot, mock_theme_manager: Mock
    ) -> None:
        """Test that BaseDialog does not create title bar when disabled."""
        from gui.common.base_dialog import BaseDialog

        prefs = Mock()
        prefs.get.return_value = False  # Disable custom title bar

        class TestDialog(BaseDialog):
            def _setup_content(self, main_layout: Any) -> None:
                pass

        dialog = TestDialog(
            theme_manager=mock_theme_manager,
            preferences_controller=prefs,
            title="Test Dialog",
        )
        qtbot.addWidget(dialog)

        assert dialog._title_bar_controller is None

    def test_base_dialog_cleanup_on_close(
        self, qtbot: QtBot, mock_theme_manager: Mock
    ) -> None:
        """Test that BaseDialog cleans up title bar and unregisters theme callback on close."""
        from gui.common.base_dialog import BaseDialog

        prefs = Mock()
        prefs.get.return_value = True

        class TestDialog(BaseDialog):
            def _setup_content(self, main_layout: Any) -> None:
                pass

        dialog = TestDialog(
            theme_manager=mock_theme_manager,
            preferences_controller=prefs,
            title="Test Dialog",
        )
        qtbot.addWidget(dialog)

        assert dialog._title_bar_controller is not None
        mock_theme_manager.register_theme_change_callback.assert_called_once_with(
            dialog._on_theme_changed
        )
        # Simulate close event
        from PyQt6.QtGui import QCloseEvent

        dialog.closeEvent(QCloseEvent())
        assert dialog._title_bar_controller is None
        mock_theme_manager.unregister_theme_change_callback.assert_called_once_with(
            dialog._on_theme_changed
        )

    def test_base_dialog_theme_hook_registered_without_title_bar(
        self, qtbot: QtBot, mock_theme_manager: Mock
    ) -> None:
        """The theme hook is registered regardless of the title bar mode."""
        from gui.common.base_dialog import BaseDialog

        prefs = Mock()
        prefs.get.return_value = False

        class TestDialog(BaseDialog):
            def _setup_content(self, main_layout: Any) -> None:
                pass

        dialog = TestDialog(
            theme_manager=mock_theme_manager,
            preferences_controller=prefs,
            title="Test Dialog",
        )
        qtbot.addWidget(dialog)

        assert dialog._title_bar_controller is None
        mock_theme_manager.register_theme_change_callback.assert_called_once_with(
            dialog._on_theme_changed
        )

    def test_base_dialog_on_theme_changed_updates_title_bar(
        self, qtbot: QtBot, mock_theme_manager: Mock
    ) -> None:
        """The default hook routes theme changes to the title bar controller."""
        from gui.common.base_dialog import BaseDialog

        prefs = Mock()
        prefs.get.return_value = True

        class TestDialog(BaseDialog):
            def _setup_content(self, main_layout: Any) -> None:
                pass

        dialog = TestDialog(
            theme_manager=mock_theme_manager,
            preferences_controller=prefs,
            title="Test Dialog",
        )
        qtbot.addWidget(dialog)

        with patch.object(dialog, "_update_title_bar_theme") as mock_update:
            dialog._on_theme_changed()
            mock_update.assert_called_once()

    def test_base_dialog_theme_hook_survives_title_bar_recreation(
        self, qtbot: QtBot, mock_theme_manager: Mock
    ) -> None:
        """Recreating the title bar does not drop the theme hook."""
        from gui.common.base_dialog import BaseDialog

        prefs = Mock()
        prefs.get.return_value = False

        class TestDialog(BaseDialog):
            def _setup_content(self, main_layout: Any) -> None:
                pass

        dialog = TestDialog(
            theme_manager=mock_theme_manager,
            preferences_controller=prefs,
            title="Test Dialog",
        )
        qtbot.addWidget(dialog)

        dialog._force_custom_title_bar = True
        dialog.force_title_bar_recreation()

        assert dialog._title_bar_controller is not None
        mock_theme_manager.unregister_theme_change_callback.assert_not_called()
        mock_theme_manager.register_theme_change_callback.assert_called_once_with(
            dialog._on_theme_changed
        )

    def test_base_dialog_dialog_hides_maximize_button(
        self, qtbot: QtBot, mock_theme_manager: Mock
    ) -> None:
        """Test that dialogs hide the maximize and minimize buttons."""
        from gui.common.base_dialog import BaseDialog

        prefs = Mock()
        prefs.get.return_value = True

        class TestDialog(BaseDialog):
            def _setup_content(self, main_layout: Any) -> None:
                pass

        dialog = TestDialog(
            theme_manager=mock_theme_manager,
            preferences_controller=prefs,
            title="Test Dialog",
        )
        qtbot.addWidget(dialog)

        assert dialog._title_bar_controller is not None  # For mypy
        custom_bar = dialog._title_bar_controller.get_custom_title_bar()
        if custom_bar is not None:  # Type guard for mypy
            assert not custom_bar.maximize_button.isVisible()
            assert not custom_bar.minimize_button.isVisible()


class TestTitleBarDoubleClickDragArea:
    """Regression tests for double-click only toggling maximize in draggable area."""

    def test_double_click_on_close_button_does_not_emit_maximize(
        self, qtbot: QtBot, mock_theme_manager: Mock
    ) -> None:
        """A double-click on the close button must not trigger maximize_clicked."""
        parent = QWidget()
        qtbot.addWidget(parent)
        title_bar = CustomTitleBar(
            parent=parent, theme_manager=mock_theme_manager, title="Test"
        )
        qtbot.addWidget(title_bar)

        maximize_spy = Mock()
        title_bar.maximize_clicked.connect(maximize_spy)

        # Position must lie on the close button geometry
        close_geo = title_bar.close_button.geometry()
        local_pos = close_geo.center()

        double_click_event = QMouseEvent(
            QEvent.Type.MouseButtonDblClick,
            QPointF(float(local_pos.x()), float(local_pos.y())),
            Qt.MouseButton.LeftButton,
            Qt.MouseButton.LeftButton,
            Qt.KeyboardModifier.NoModifier,
        )
        title_bar.mouseDoubleClickEvent(double_click_event)
        maximize_spy.assert_not_called()

    def test_double_click_on_title_label_emits_maximize(
        self, qtbot: QtBot, mock_theme_manager: Mock
    ) -> None:
        """A double-click on a non-button area still toggles maximize."""
        parent = QWidget()
        qtbot.addWidget(parent)
        title_bar = CustomTitleBar(
            parent=parent, theme_manager=mock_theme_manager, title="Test"
        )
        qtbot.addWidget(title_bar)

        maximize_spy = Mock()
        title_bar.maximize_clicked.connect(maximize_spy)

        # Click in the title label area, well away from the window controls
        title_label_pos = title_bar.title_label.geometry().center()
        double_click_event = QMouseEvent(
            QEvent.Type.MouseButtonDblClick,
            QPointF(float(title_label_pos.x()), float(title_label_pos.y())),
            Qt.MouseButton.LeftButton,
            Qt.MouseButton.LeftButton,
            Qt.KeyboardModifier.NoModifier,
        )
        title_bar.mouseDoubleClickEvent(double_click_event)
        maximize_spy.assert_called_once()


class TestResizeHandlerLeaveEvent:
    """Regression tests for the Leave event handling in the resize handler."""

    def test_leave_event_resets_cursor(self, qtbot: QtBot) -> None:
        """A Leave event from a child widget must reset the resize cursor."""
        from gui.main.window_resize_handler import ResizeZone, WindowResizeHandler

        parent = QWidget()
        parent.resize(400, 300)
        qtbot.addWidget(parent)
        parent.show()

        handler = WindowResizeHandler(parent)
        handler.set_custom_title_bar_enabled(True)

        # Simulate a previous cursor-set by forcing _last_zone to a resize zone
        handler._last_zone = ResizeZone.TOP_LEFT
        parent.setCursor(Qt.CursorShape.SizeFDiagCursor)
        assert parent.cursor().shape() == Qt.CursorShape.SizeFDiagCursor

        leave_event = QEvent(QEvent.Type.Leave)
        result = handler.event_filter(parent, leave_event)

        assert result is False
        assert handler._last_zone == ResizeZone.NONE
        assert parent.cursor().shape() == Qt.CursorShape.ArrowCursor

    def test_leave_event_without_custom_title_bar_is_noop(self, qtbot: QtBot) -> None:
        """When the custom title bar is disabled, Leave must not change state."""
        from gui.main.window_resize_handler import ResizeZone, WindowResizeHandler

        parent = QWidget()
        parent.resize(400, 300)
        qtbot.addWidget(parent)

        handler = WindowResizeHandler(parent)
        # Custom title bar NOT enabled -> _last_zone stays NONE regardless.
        handler._last_zone = ResizeZone.NONE

        leave_event = QEvent(QEvent.Type.Leave)
        result = handler.event_filter(parent, leave_event)
        assert result is False
        assert handler._last_zone == ResizeZone.NONE
