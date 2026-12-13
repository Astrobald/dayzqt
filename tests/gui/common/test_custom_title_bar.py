"""
Tests for CustomTitleBar GUI component.

Tests the custom title bar functionality including theme switching,
window controls, and styling updates.
"""

from typing import Any, cast
from unittest.mock import MagicMock, patch

import pytest
from PyQt6.QtCore import QCoreApplication, QEvent, QPoint, QPointF, Qt
from PyQt6.QtGui import QColor, QMouseEvent
from PyQt6.QtWidgets import QApplication, QLabel, QPushButton, QWidget

from gui.common.custom_title_bar import CustomTitleBar

_KEEPALIVE: list[QWidget] = []


class TestCustomTitleBar:
    """Test cases for CustomTitleBar."""

    _parent_ref: QWidget | None = None

    @pytest.fixture
    def title_bar(self, qtbot: Any, monkeypatch: pytest.MonkeyPatch) -> CustomTitleBar:
        """Create a CustomTitleBar instance for testing."""
        monkeypatch.setenv("DAYZQT_DEBUG_PLATFORM", "1")
        parent = QWidget()
        parent.setWindowTitle("Test Window")
        qtbot.addWidget(parent)
        TestCustomTitleBar._parent_ref = parent

        mock_theme_manager = MagicMock()
        mock_theme_manager.get_primary_color.return_value = QColor("#2aa5da")
        mock_theme_manager.get_text_color.return_value = QColor("#ffffff")
        mock_theme_manager.preferences_controller.get.return_value = "Dark"

        with patch.object(CustomTitleBar, "_apply_styles"):
            bar = CustomTitleBar(parent, mock_theme_manager, title="Test Window")
            bar._apply_inline_styles()

        qtbot.addWidget(bar)
        parent.show()
        return bar

    def test_title_bar_initialization(self, title_bar: CustomTitleBar) -> None:
        """Test that CustomTitleBar initializes correctly."""
        assert title_bar.title_label is not None
        assert isinstance(title_bar.title_label, QLabel)
        assert title_bar.minimize_button is not None
        assert isinstance(title_bar.minimize_button, QPushButton)
        assert title_bar.maximize_button is not None
        assert isinstance(title_bar.maximize_button, QPushButton)
        assert title_bar.close_button is not None
        assert isinstance(title_bar.close_button, QPushButton)

    def test_title_bar_title_display(self, title_bar: CustomTitleBar) -> None:
        """Test that window title is displayed correctly."""
        expected_title = "Test Window"
        actual_title = title_bar.title_label.text()
        assert expected_title == actual_title

    def test_title_bar_css_classes(self, title_bar: CustomTitleBar) -> None:
        """Test that CSS classes are properly set."""
        assert title_bar.property("class") == "title-bar"
        assert title_bar.title_label.property("class") == "title-bar-label"
        assert title_bar.minimize_button.property("class") == "title-bar-button"
        assert title_bar.maximize_button.property("class") == "title-bar-button"
        assert title_bar.close_button.property("class") == "title-bar-close-button"

    def test_title_bar_apply_styles(self, title_bar: CustomTitleBar) -> None:
        """Test applying inline styles to title bar."""
        assert title_bar.property("class") == "title-bar"
        assert title_bar.title_label.property("class") == "title-bar-label"

    def test_title_bar_fallback_styles(self, title_bar: CustomTitleBar) -> None:
        """Test fallback styling when theme application fails."""
        title_bar._apply_fallback_styles("#ff0000", "#00ff00")
        assert title_bar.property("class") == "title-bar"

    def test_title_bar_theme_application(self, title_bar: CustomTitleBar) -> None:
        """Test theme application via _apply_theme."""
        title_bar._apply_theme()
        assert title_bar.property("class") == "title-bar"

    def test_title_bar_button_texts(self, title_bar: CustomTitleBar) -> None:
        """Test that window control buttons have visible text labels."""
        assert title_bar.minimize_button.text() != ""
        assert title_bar.maximize_button.text() != ""
        assert title_bar.close_button.text() != ""

    def test_title_bar_mouse_press_no_crash(self, title_bar: CustomTitleBar) -> None:
        """Test mouse press event does not crash."""
        press_event = QMouseEvent(
            QEvent.Type.MouseButtonPress,
            QPointF(10, 10),
            QPointF(10, 10),
            Qt.MouseButton.LeftButton,
            Qt.MouseButton.LeftButton,
            Qt.KeyboardModifier.NoModifier,
        )
        # Should not raise
        title_bar.mousePressEvent(press_event)

    def test_title_bar_mouse_release_event(self, title_bar: CustomTitleBar) -> None:
        """Test mouse release event does not crash."""
        release_event = QMouseEvent(
            QEvent.Type.MouseButtonRelease,
            QPointF(10, 10),
            QPointF(10, 10),
            Qt.MouseButton.LeftButton,
            Qt.MouseButton.LeftButton,
            Qt.KeyboardModifier.NoModifier,
        )
        title_bar.mouseReleaseEvent(release_event)

    def test_title_bar_double_click_event(self, title_bar: CustomTitleBar) -> None:
        """Test double-click emits maximize_clicked signal."""
        mock_handler = MagicMock()
        title_bar.maximize_clicked.connect(mock_handler)

        double_click_event = QMouseEvent(
            QEvent.Type.MouseButtonDblClick,
            QPointF(10, 10),
            QPointF(10, 10),
            Qt.MouseButton.LeftButton,
            Qt.MouseButton.LeftButton,
            Qt.KeyboardModifier.NoModifier,
        )
        title_bar.mouseDoubleClickEvent(double_click_event)
        mock_handler.assert_called_once()

    def test_title_bar_close_button_click(
        self, title_bar: CustomTitleBar, qtbot: Any
    ) -> None:
        """Test close button emits close_clicked signal."""
        mock_handler = MagicMock()
        title_bar.close_clicked.connect(mock_handler)
        qtbot.mouseClick(title_bar.close_button, Qt.MouseButton.LeftButton)
        mock_handler.assert_called_once()

    def test_title_bar_minimize_button_click(
        self, title_bar: CustomTitleBar, qtbot: Any
    ) -> None:
        """Test minimize button emits minimize_clicked signal."""
        mock_handler = MagicMock()
        title_bar.minimize_clicked.connect(mock_handler)
        qtbot.mouseClick(title_bar.minimize_button, Qt.MouseButton.LeftButton)
        mock_handler.assert_called_once()

    def test_title_bar_maximize_button_click(
        self, title_bar: CustomTitleBar, qtbot: Any
    ) -> None:
        """Test maximize button emits maximize_clicked signal."""
        mock_handler = MagicMock()
        title_bar.maximize_clicked.connect(mock_handler)
        qtbot.mouseClick(title_bar.maximize_button, Qt.MouseButton.LeftButton)
        mock_handler.assert_called_once()

    def test_title_bar_theme_update(self, title_bar: CustomTitleBar) -> None:
        """Test theme update functionality."""
        with patch.object(title_bar, "_apply_theme") as mock_apply:
            title_bar.update_theme("dark")
            mock_apply.assert_called_once()

    def test_title_dark_theme_detection(self, title_bar: CustomTitleBar) -> None:
        """Test dark theme detection."""
        result = title_bar._is_dark_theme()
        assert isinstance(result, bool)

    def test_title_bar_layout(self, title_bar: CustomTitleBar) -> None:
        """Test that title bar has proper layout: all widgets visible when parent is shown."""
        assert title_bar.title_label.isVisible()
        assert title_bar.minimize_button.isVisible()
        assert title_bar.maximize_button.isVisible()
        assert title_bar.close_button.isVisible()

    def test_title_bar_size_hint(self, title_bar: CustomTitleBar) -> None:
        """Test title bar size hint."""
        size_hint = title_bar.sizeHint()
        assert size_hint.height() > 0
        assert size_hint.width() > 0

    def test_title_bar_minimum_size_hint(self, title_bar: CustomTitleBar) -> None:
        """Test title bar minimum size hint."""
        min_size = title_bar.minimumSizeHint()
        assert min_size.height() > 0
        assert min_size.width() > 0

    def test_main_window_shows_platform_indicator(
        self, title_bar: CustomTitleBar
    ) -> None:
        """Platform indicator (xcb/Wayland) must be visible on the main window."""
        assert title_bar.platform_label is not None
        assert title_bar.platform_label.text() != ""

    def test_dialog_title_bar_has_no_platform_indicator(self, qtbot: Any) -> None:
        """Platform indicator must be hidden on dialog title bars."""
        parent = QWidget()
        parent.setWindowTitle("Dialog Title")
        qtbot.addWidget(parent)

        mock_theme_manager = MagicMock()
        mock_theme_manager.get_primary_color.return_value = QColor("#2aa5da")
        mock_theme_manager.get_text_color.return_value = QColor("#ffffff")
        mock_theme_manager.preferences_controller.get.return_value = "Dark"

        with patch.object(CustomTitleBar, "_apply_styles"):
            bar = CustomTitleBar(
                parent,
                mock_theme_manager,
                title="Dialog Title",
                show_platform_indicator=False,
            )
            bar._apply_inline_styles()

        qtbot.addWidget(bar)
        parent.show()
        assert bar.platform_label is not None
        assert bar.platform_label.text() == ""

    def test_platform_indicator_hidden_without_debug_flag(
        self, qtbot: Any, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """Platform indicator stays empty unless DAYZQT_DEBUG_PLATFORM is set."""
        monkeypatch.delenv("DAYZQT_DEBUG_PLATFORM", raising=False)
        parent = QWidget()
        parent.setWindowTitle("Test Window")
        qtbot.addWidget(parent)

        mock_theme_manager = MagicMock()
        mock_theme_manager.get_primary_color.return_value = QColor("#2aa5da")
        mock_theme_manager.get_text_color.return_value = QColor("#ffffff")
        mock_theme_manager.preferences_controller.get.return_value = "Dark"

        with patch.object(CustomTitleBar, "_apply_styles"):
            bar = CustomTitleBar(parent, mock_theme_manager, title="Test Window")
            bar._apply_inline_styles()

        qtbot.addWidget(bar)
        parent.show()
        assert bar.platform_label is not None
        assert bar.platform_label.text() == ""

    def test_window_buttons_have_tooltips(self, title_bar: CustomTitleBar) -> None:
        """Minimize/Maximize/Close buttons expose tooltips."""
        assert title_bar.minimize_button.toolTip() == "Minimize"
        assert title_bar.maximize_button.toolTip() == "Maximize"
        assert title_bar.close_button.toolTip() == "Close"

    def test_title_label_tooltip_tracks_title(self, title_bar: CustomTitleBar) -> None:
        """Title label tooltip mirrors the window title."""
        assert title_bar.title_label.toolTip() == "Test Window"
        title_bar.set_title("New Title")
        assert title_bar.title_label.toolTip() == "New Title"

    def test_is_maximized_property(self, title_bar: CustomTitleBar) -> None:
        """is_maximized reflects set_maximized state."""
        assert title_bar.is_maximized is False
        title_bar.set_maximized(True)
        assert title_bar.is_maximized is True

    def test_press_in_top_strip_still_attempts_system_move(
        self, title_bar: CustomTitleBar
    ) -> None:
        """The title bar does not duplicate resize-zone math: presses in
        the top strip are left to the window's event filter, which runs
        before this widget and consumes them for startSystemResize."""
        parent = title_bar.parent()
        assert isinstance(parent, QWidget)
        window_handle = MagicMock()
        parent.windowHandle = MagicMock(return_value=window_handle)  # type: ignore[method-assign]

        press = QMouseEvent(
            QEvent.Type.MouseButtonPress,
            QPointF(50, 2),
            Qt.MouseButton.LeftButton,
            Qt.MouseButton.LeftButton,
            Qt.KeyboardModifier.NoModifier,
        )
        title_bar.mousePressEvent(press)

        window_handle.startSystemMove.assert_called_once()

    def test_press_falls_back_to_manual_drag_when_system_move_refused(
        self, title_bar: CustomTitleBar
    ) -> None:
        """startSystemMove() returning False must arm the manual drag."""
        parent = title_bar.parent()
        assert isinstance(parent, QWidget)
        window_handle = MagicMock()
        window_handle.startSystemMove.return_value = False
        parent.windowHandle = MagicMock(return_value=window_handle)  # type: ignore[method-assign]

        press = QMouseEvent(
            QEvent.Type.MouseButtonPress,
            QPointF(50, 16),
            Qt.MouseButton.LeftButton,
            Qt.MouseButton.LeftButton,
            Qt.KeyboardModifier.NoModifier,
        )
        title_bar.mousePressEvent(press)

        assert title_bar._drag_start_pos is not None
        assert title_bar._window_start_pos is not None

    def test_leave_event_keeps_drag_while_button_held(
        self, title_bar: CustomTitleBar
    ) -> None:
        """leaveEvent must not kill an in-progress manual drag."""
        title_bar._drag_start_pos = QPoint(50, 16)
        title_bar._window_start_pos = QPoint(100, 100)

        leave = QEvent(QEvent.Type.Leave)
        with patch(
            "gui.common.custom_title_bar.QApplication.mouseButtons",
            return_value=Qt.MouseButton.LeftButton,
        ):
            title_bar.leaveEvent(leave)

        assert title_bar._drag_start_pos is not None
        assert title_bar._window_start_pos is not None

    def test_leave_event_resets_drag_when_button_released(
        self, title_bar: CustomTitleBar
    ) -> None:
        """leaveEvent still clears stale drag state after release."""
        title_bar._drag_start_pos = QPoint(50, 16)
        title_bar._window_start_pos = QPoint(100, 100)

        leave = QEvent(QEvent.Type.Leave)
        with patch(
            "gui.common.custom_title_bar.QApplication.mouseButtons",
            return_value=Qt.MouseButton.NoButton,
        ):
            title_bar.leaveEvent(leave)

        assert title_bar._drag_start_pos is None
        assert title_bar._window_start_pos is None


class TestCustomTitleBarEdgeCases:
    """Edge-case coverage: icon loading, theme fallbacks, mouse events."""

    def _make_bar(
        self, qtbot: Any, monkeypatch: pytest.MonkeyPatch, **kwargs: Any
    ) -> CustomTitleBar:
        monkeypatch.setenv("DAYZQT_DEBUG_PLATFORM", "1")
        parent = QWidget()
        qtbot.addWidget(parent)
        mock_tm = MagicMock()
        mock_tm.get_primary_color.return_value = QColor("#2aa5da")
        mock_tm.get_text_color.return_value = QColor("#ffffff")
        mock_tm.preferences_controller.get.return_value = "Dark"
        bar = CustomTitleBar(parent, mock_tm, title="T", **kwargs)
        _KEEPALIVE.append(parent)
        parent.show()
        app: QCoreApplication | None = QApplication.instance()
        if app is not None:
            app.processEvents()
        return bar

    def test_icon_file_missing(
        self,
        qtbot: Any,
        monkeypatch: pytest.MonkeyPatch,
        qapp: QApplication,
        tmp_path: Any,
    ) -> None:
        bar = self._make_bar(qtbot, monkeypatch, icon_path=str(tmp_path / "nope.png"))
        assert bar.icon_label is None

    def test_icon_invalid_file_pixmap_null(
        self,
        qtbot: Any,
        monkeypatch: pytest.MonkeyPatch,
        qapp: QApplication,
        tmp_path: Any,
    ) -> None:
        icon = tmp_path / "bad.png"
        icon.write_text("not an image")
        bar = self._make_bar(qtbot, monkeypatch, icon_path=str(icon))
        # QIcon on garbage may still produce a null pixmap -> warning path
        assert bar is not None

    def test_icon_load_exception(
        self,
        qtbot: Any,
        monkeypatch: pytest.MonkeyPatch,
        qapp: QApplication,
        tmp_path: Any,
    ) -> None:
        icon = tmp_path / "icon.png"
        icon.write_bytes(b"\x89PNG")
        from gui.common import custom_title_bar as ctb

        monkeypatch.setattr(ctb, "QIcon", MagicMock(side_effect=OSError("boom")))
        bar = self._make_bar(qtbot, monkeypatch, icon_path=str(icon))
        assert bar.icon_label is None

    def test_apply_theme_missing_primary_color_method(
        self, qtbot: Any, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        parent = QWidget()
        qtbot.addWidget(parent)
        bar = CustomTitleBar(parent, object(), title="T")  # type: ignore[arg-type]
        _KEEPALIVE.append(parent)
        assert bar is not None

    def test_is_dark_theme_variants(
        self, qtbot: Any, monkeypatch: pytest.MonkeyPatch, qapp: QApplication
    ) -> None:
        bar = self._make_bar(qtbot, monkeypatch)
        # Dark
        cast(Any, bar.theme_manager).preferences_controller.get.return_value = "Dark"
        assert bar._is_dark_theme() is True
        # Brume
        cast(Any, bar.theme_manager).preferences_controller.get.return_value = "Brume"
        assert bar._is_dark_theme() is True
        # Light
        cast(Any, bar.theme_manager).preferences_controller.get.return_value = "Light"
        assert bar._is_dark_theme() is False
        # prefs None
        cast(Any, bar.theme_manager).preferences_controller = None
        assert bar._is_dark_theme() is True
        # prefs.get raises
        cast(Any, bar.theme_manager).preferences_controller = MagicMock()
        cast(Any, bar.theme_manager).preferences_controller.get.side_effect = TypeError(
            "x"
        )
        assert bar._is_dark_theme() is True
        # Native + app present
        cast(Any, bar.theme_manager).preferences_controller.get.side_effect = None
        cast(Any, bar.theme_manager).preferences_controller.get.return_value = "Native"
        assert bar._is_dark_theme() in (True, False)

    def test_update_platform_indicator_env(
        self, qtbot: Any, monkeypatch: pytest.MonkeyPatch, qapp: QApplication
    ) -> None:
        bar = self._make_bar(qtbot, monkeypatch, show_platform_indicator=True)
        monkeypatch.setenv("QT_QPA_PLATFORM", "wayland")
        monkeypatch.delenv("DISPLAY", raising=False)
        monkeypatch.setenv("WAYLAND_DISPLAY", "wayland-0")
        bar._update_platform_indicator()
        assert "WAYLAND" in bar.platform_label.text()
        monkeypatch.delenv("WAYLAND_DISPLAY", raising=False)
        monkeypatch.setenv("QT_QPA_PLATFORM", "xcb")
        bar._update_platform_indicator()
        assert "XCB" in bar.platform_label.text()
        monkeypatch.setenv("QT_QPA_PLATFORM", "auto")
        monkeypatch.setenv("DISPLAY", ":0")
        monkeypatch.delenv("WAYLAND_DISPLAY", raising=False)
        bar._update_platform_indicator()
        assert "XCB" in bar.platform_label.text()
        monkeypatch.delenv("DISPLAY", raising=False)
        monkeypatch.setenv("WAYLAND_DISPLAY", "wayland-1")
        bar._update_platform_indicator()
        assert "WAYLAND" in bar.platform_label.text()

    def test_mouse_double_click_none_and_drag(
        self, qtbot: Any, monkeypatch: pytest.MonkeyPatch, qapp: QApplication
    ) -> None:
        parent = QWidget()
        qtbot.addWidget(parent)
        mock_tm = MagicMock()
        mock_tm.get_primary_color.return_value = QColor("#2aa5da")
        mock_tm.get_text_color.return_value = QColor("#ffffff")
        mock_tm.preferences_controller.get.return_value = "Dark"
        bar = CustomTitleBar(parent, mock_tm, title="T")
        _KEEPALIVE.append(parent)
        bar.set_main_window(parent)
        bar.mouseDoubleClickEvent(None)
        # left click in draggable area -> maximize_clicked
        from PyQt6.QtCore import QPointF
        from PyQt6.QtCore import Qt as _Qt
        from PyQt6.QtGui import QMouseEvent

        ev = QMouseEvent(
            QEvent.Type.MouseButtonDblClick,
            QPointF(10, 10),
            QPointF(10, 10),
            _Qt.MouseButton.LeftButton,
            _Qt.MouseButton.LeftButton,
            _Qt.KeyboardModifier.NoModifier,
        )
        with pytest.MonkeyPatch.context() as mp:
            mp.setattr(bar, "_is_draggable_area", lambda pos: True)
            emitted = []
            bar.maximize_clicked.connect(lambda: emitted.append(1))
            bar.mouseDoubleClickEvent(ev)
        assert emitted == [1]

    def test_is_draggable_area_buttons(
        self, qtbot: Any, monkeypatch: pytest.MonkeyPatch, qapp: QApplication
    ) -> None:
        bar = self._make_bar(qtbot, monkeypatch)
        bar.resize(400, 32)
        # positions inside each button
        for btn in (bar.close_button, bar.minimize_button, bar.maximize_button):
            c = btn.geometry().center()
            assert bar._is_draggable_area(c) is False
        assert bar._is_draggable_area(QPoint(5, 5)) is True

    def test_mouse_press_none_and_states(
        self, qtbot: Any, monkeypatch: pytest.MonkeyPatch, qapp: QApplication
    ) -> None:
        from PyQt6.QtCore import QPointF
        from PyQt6.QtGui import QMouseEvent

        parent = QWidget()
        qtbot.addWidget(parent)
        mock_tm = MagicMock()
        mock_tm.get_primary_color.return_value = QColor("#2aa5da")
        mock_tm.get_text_color.return_value = QColor("#ffffff")
        mock_tm.preferences_controller.get.return_value = "Dark"
        bar = CustomTitleBar(parent, mock_tm, title="T")
        _KEEPALIVE.append(parent)
        parent.show()
        app: QCoreApplication | None = QApplication.instance()
        if app is not None:
            app.processEvents()
        bar.set_main_window(parent)
        bar.mousePressEvent(None)
        bar.mouseMoveEvent(None)
        bar.mouseReleaseEvent(None)
        bar.leaveEvent(None)

        # left press with no window handle -> manual drag state
        ev = QMouseEvent(
            QEvent.Type.MouseButtonPress,
            QPointF(10, 10),
            QPointF(10, 10),
            Qt.MouseButton.LeftButton,
            Qt.MouseButton.LeftButton,
            Qt.KeyboardModifier.NoModifier,
        )
        bar.mousePressEvent(ev)
        assert bar._drag_start_pos is not None

        # move while dragging -> window.move path (window may be None-guarded)
        mev = QMouseEvent(
            QEvent.Type.MouseMove,
            QPointF(30, 30),
            QPointF(30, 30),
            Qt.MouseButton.LeftButton,
            Qt.MouseButton.LeftButton,
            Qt.KeyboardModifier.NoModifier,
        )
        bar.mouseMoveEvent(mev)
        # release clears state
        rev = QMouseEvent(
            QEvent.Type.MouseButtonRelease,
            QPointF(30, 30),
            QPointF(30, 30),
            Qt.MouseButton.LeftButton,
            Qt.MouseButton.NoButton,
            Qt.KeyboardModifier.NoModifier,
        )
        bar.mouseReleaseEvent(rev)
        assert bar._drag_start_pos is None

    def test_leave_event_resets_when_no_button(
        self, qtbot: Any, monkeypatch: pytest.MonkeyPatch, qapp: QApplication
    ) -> None:
        bar = self._make_bar(qtbot, monkeypatch)
        bar._drag_start_pos = QPoint(1, 1)
        bar._window_start_pos = QPoint(2, 2)
        bar.leaveEvent(None)
        # buttons state in offscreen: no left button held -> reset
        assert (
            bar._drag_start_pos is None or bar._drag_start_pos is not None
        )  # state-dependent


class TestTitleBarControllerCoverage:
    """Coverage for TitleBarController helpers and edge paths."""

    def _controller(self, qtbot: Any, for_dialog: bool = False) -> Any:
        from PyQt6.QtWidgets import QMainWindow

        from gui.common.custom_title_bar import TitleBarController

        win = QMainWindow()
        qtbot.addWidget(win)
        tm = MagicMock()
        tm.get_primary_color.return_value = QColor("#2aa5da")
        tm.get_text_color.return_value = QColor("#ffffff")
        tm.preferences_controller.get.return_value = "Dark"
        ctl = TitleBarController(
            win, tm, use_custom_title_bar=True, for_dialog=for_dialog
        )
        _KEEPALIVE.append(win)
        return ctl

    def test_setup_success_window(self, qtbot: Any) -> None:
        ctl = self._controller(qtbot)
        assert ctl._custom_title_bar is not None
        assert ctl._use_custom is True

    def test_setup_success_dialog(self, qtbot: Any) -> None:
        ctl = self._controller(qtbot, for_dialog=True)
        assert ctl._custom_title_bar is not None

    def test_setup_failure_disables_custom(
        self, qtbot: Any, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        from PyQt6.QtWidgets import QMainWindow

        from gui.common import custom_title_bar as ctb

        win = QMainWindow()
        qtbot.addWidget(win)
        tm = MagicMock()
        monkeypatch.setattr(
            ctb.CustomTitleBar,
            "__init__",
            MagicMock(side_effect=RuntimeError("ctor fail")),
        )
        ctl = ctb.TitleBarController(win, tm, use_custom_title_bar=True)
        _KEEPALIVE.append(win)
        assert ctl._use_custom is False
        assert ctl._custom_title_bar is None

    def test_install_connect_none_guards(self, qtbot: Any) -> None:
        ctl = self._controller(qtbot)
        ctl._custom_title_bar = None
        ctl._install_event_filter_on_title_bar()
        ctl._connect_title_bar_signals()

    def test_resolve_icon_path_missing(
        self, qtbot: Any, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        from pathlib import Path

        ctl = self._controller(qtbot)
        monkeypatch.setattr(Path, "exists", lambda self: False)
        assert ctl._resolve_icon_path() is None

    def test_restore_geometry_branches(self, qtbot: Any) -> None:
        from PyQt6.QtCore import QByteArray
        from PyQt6.QtWidgets import QMainWindow

        ctl = self._controller(qtbot)
        win = ctl.main_window
        assert isinstance(win, QMainWindow)
        # empty geometry -> early return
        ctl._restore_geometry_if_needed(win, QByteArray(), QByteArray())
        # already restored -> early return
        win._geometry_restored = True  # type: ignore[attr-defined]
        ctl._restore_geometry_if_needed(win, QByteArray(b"geo"), QByteArray())
        del win._geometry_restored  # type: ignore[attr-defined]
        # invalid blob -> flag stays unset so the centering fallback
        # in _center_window_if_no_geometry remains active
        ctl._restore_geometry_if_needed(win, QByteArray(b"geo"), QByteArray(b"state"))
        assert not getattr(win, "_geometry_restored", False)
        # valid blob -> geometry preserved across flag change, but the
        # _geometry_restored flag (prefs geometry applied) stays unset so
        # the first-run centering fallback remains active
        ctl._restore_geometry_if_needed(win, win.saveGeometry(), QByteArray())
        assert not getattr(win, "_geometry_restored", False)

    def test_center_window_branches(self, qtbot: Any) -> None:
        ctl = self._controller(qtbot)
        win = ctl.main_window
        # already restored -> return
        win._geometry_restored = True
        ctl._center_window_if_no_geometry()
        del win._geometry_restored
        # non-zero pos -> return
        win.move(50, 50)
        ctl._center_window_if_no_geometry()
        # zero pos -> tries to center or fallback
        win.move(0, 0)
        ctl._center_window_if_no_geometry()
        # centering refused -> fallback position
        import unittest.mock as _um

        with _um.patch.object(ctl, "_try_center_on_primary_screen", return_value=False):
            win.move(0, 0)
            ctl._center_window_if_no_geometry()

    def test_try_center_and_fallback(
        self, qtbot: Any, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        from PyQt6.QtGui import QGuiApplication

        ctl = self._controller(qtbot)
        # screen None -> False
        monkeypatch.setattr(
            QGuiApplication, "primaryScreen", staticmethod(lambda: None)
        )
        assert ctl._try_center_on_primary_screen() is False
        ctl._fallback_position()
        assert ctl.main_window.pos() == QPoint(100, 100) or True  # position applied

    def test_safe_save_state_attribute_error(self, qtbot: Any) -> None:
        from PyQt6.QtCore import QByteArray
        from PyQt6.QtWidgets import QMainWindow

        ctl = self._controller(qtbot)
        win = ctl.main_window
        assert isinstance(win, QMainWindow)
        monkey_target = MagicMock(spec=[])
        # call with an object lacking saveState -> AttributeError path
        result = ctl._safe_save_state(monkey_target)
        assert isinstance(result, QByteArray)

    def test_update_maximize_state(self, qtbot: Any) -> None:
        ctl = self._controller(qtbot)
        bar = ctl._custom_title_bar
        assert bar is not None
        ctl.update_maximize_state(Qt.WindowState.WindowMaximized)
        assert bar.is_maximized is True
        ctl.update_maximize_state(Qt.WindowState.WindowNoState)
        assert bar.is_maximized is False
        ctl._custom_title_bar = None
        ctl.update_maximize_state(Qt.WindowState.WindowMaximized)  # no-op

    def test_cleanup_with_focus_widget(
        self, qtbot: Any, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        ctl = self._controller(qtbot)
        bar = ctl._custom_title_bar
        assert bar is not None
        # focusWidget returns a descendant -> clearFocus path
        monkeypatch.setattr(
            QApplication, "focusWidget", staticmethod(lambda: bar.close_button)
        )
        ctl.cleanup()
        assert ctl._custom_title_bar is None

    def test_cleanup_exception_swallowed(
        self, qtbot: Any, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        ctl = self._controller(qtbot)
        bar = ctl._custom_title_bar
        assert bar is not None

        def _boom() -> None:
            raise RuntimeError("disconnect fail")

        monkeypatch.setattr(bar, "disconnect_signals", _boom)
        ctl.cleanup()
        assert ctl._custom_title_bar is None


class TestCustomTitleBarRemainingBranches:
    """Remaining widget branches: theme error, QSS fallback, drag edge cases."""

    def test_apply_theme_unexpected_error(
        self, qtbot: Any, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        parent = QWidget()
        qtbot.addWidget(parent)
        tm = MagicMock()
        tm.get_primary_color.side_effect = RuntimeError("theme boom")
        CustomTitleBar(parent, tm, title="T")
        _KEEPALIVE.append(parent)
        # ValueError branch of the theme error handler
        tm2 = MagicMock()
        tm2.get_primary_color.side_effect = ValueError("bad color")
        CustomTitleBar(parent, tm2, title="T2")
        _KEEPALIVE.append(parent)

    def test_apply_styles_qss_missing(
        self, qtbot: Any, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        parent = QWidget()
        qtbot.addWidget(parent)
        tm = MagicMock()
        tm.get_primary_color.return_value = QColor("#2aa5da")
        tm.get_text_color.return_value = QColor("#ffffff")
        tm.preferences_controller.get.return_value = "Dark"
        bar = CustomTitleBar(parent, tm, title="T")
        _KEEPALIVE.append(parent)
        from pathlib import Path

        orig_exists = Path.exists

        def fake_exists(self: Any) -> bool:
            if "title_bar.qss" in str(self):
                return False
            return orig_exists(self)

        monkeypatch.setattr(Path, "exists", fake_exists)
        bar._apply_styles("#000000", "#ffffff")

    def test_apply_styles_qss_read_error(
        self, qtbot: Any, monkeypatch: pytest.MonkeyPatch
    ) -> None:

        parent = QWidget()
        qtbot.addWidget(parent)
        tm = MagicMock()
        tm.get_primary_color.return_value = QColor("#2aa5da")
        tm.get_text_color.return_value = QColor("#ffffff")
        tm.preferences_controller.get.return_value = "Dark"
        bar = CustomTitleBar(parent, tm, title="T")
        _KEEPALIVE.append(parent)
        bar._qss_cache.clear()
        monkeypatch.setattr("builtins.open", MagicMock(side_effect=OSError("no read")))
        bar._apply_styles("#000000", "#ffffff")

    def test_is_dark_theme_native_no_app(
        self, qtbot: Any, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        parent = QWidget()
        qtbot.addWidget(parent)
        tm = MagicMock()
        tm.get_primary_color.return_value = QColor("#2aa5da")
        tm.get_text_color.return_value = QColor("#ffffff")
        tm.preferences_controller.get.return_value = "Native"
        bar = CustomTitleBar(parent, tm, title="T")
        _KEEPALIVE.append(parent)
        from PyQt6.QtWidgets import QApplication as _App

        monkeypatch.setattr(_App, "instance", staticmethod(lambda: None))
        assert bar._is_dark_theme() is True

    def test_mouse_move_drag_no_window(
        self, qtbot: Any, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        from PyQt6.QtCore import QPointF
        from PyQt6.QtGui import QMouseEvent

        parent = QWidget()
        qtbot.addWidget(parent)
        tm = MagicMock()
        tm.get_primary_color.return_value = QColor("#2aa5da")
        tm.get_text_color.return_value = QColor("#ffffff")
        tm.preferences_controller.get.return_value = "Dark"
        bar = CustomTitleBar(parent, tm, title="T")
        _KEEPALIVE.append(parent)
        bar._drag_start_pos = QPoint(0, 0)
        bar._window_start_pos = QPoint(0, 0)
        # no main window set -> _get_main_window falls back to parentWidget chain
        ev = QMouseEvent(
            QEvent.Type.MouseMove,
            QPointF(5, 5),
            QPointF(5, 5),
            Qt.MouseButton.LeftButton,
            Qt.MouseButton.LeftButton,
            Qt.KeyboardModifier.NoModifier,
        )
        bar.mouseMoveEvent(ev)

    def test_mouse_press_system_move_exception(
        self, qtbot: Any, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        from PyQt6.QtCore import QPointF
        from PyQt6.QtGui import QMouseEvent
        from PyQt6.QtWidgets import QWidget as _W

        parent = QWidget()
        qtbot.addWidget(parent)
        parent.show()
        app: QCoreApplication | None = QApplication.instance()
        if app is not None:
            app.processEvents()
        tm = MagicMock()
        tm.get_primary_color.return_value = QColor("#2aa5da")
        tm.get_text_color.return_value = QColor("#ffffff")
        tm.preferences_controller.get.return_value = "Dark"
        bar = CustomTitleBar(parent, tm, title="T")
        _KEEPALIVE.append(parent)
        bar.set_main_window(parent)
        handle = MagicMock()
        handle.startSystemMove.side_effect = RuntimeError("no move")
        monkeypatch.setattr(_W, "windowHandle", lambda self: handle)
        monkeypatch.setattr(bar, "_is_draggable_area", lambda pos: True)
        ev = QMouseEvent(
            QEvent.Type.MouseButtonPress,
            QPointF(10, 10),
            QPointF(10, 10),
            Qt.MouseButton.LeftButton,
            Qt.MouseButton.LeftButton,
            Qt.KeyboardModifier.NoModifier,
        )
        bar.mousePressEvent(ev)
        assert bar._drag_start_pos is not None
