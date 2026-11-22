"""Regression tests for the application frame (docs/19).

Covers the frameless-only window frame, the integrated status bar, and the
frameless/native distinction for the main window and the dialogs.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any
from unittest.mock import MagicMock, patch

import pytest
from PyQt6.QtCore import QMargins
from PyQt6.QtGui import QColor
from PyQt6.QtWidgets import (
    QApplication,
    QLabel,
    QMainWindow,
    QStatusBar,
    QVBoxLayout,
    QWidget,
)

from core.interfaces.infrastructure_interfaces import IConfigStore
from gui.common.constants import UIConstants

_COMMON_QSS_PATH = (
    Path(__file__).resolve().parents[3] / "gui" / "resources" / "styles" / "common.qss"
)
_FRAME_PIXEL = QColor(0x80, 0x80, 0x80)


class _ConfigStore(IConfigStore):
    """In-memory config store returning a fixed configuration."""

    def __init__(self, config: dict[str, Any]) -> None:
        self._config = dict(config)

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


def _preferences(custom_title_bar: bool) -> Any:
    """Build a preferences controller with the given title bar setting."""
    from core.controllers.preferences_controller import PreferencesController

    return PreferencesController(
        _ConfigStore({"USE_CUSTOM_TITLE_BAR": custom_title_bar})
    )


def _make_main_window(qapp: QApplication, use_custom_title_bar: bool) -> Any:
    """Build a real MainWindow with the given title bar mode enabled.

    The preferences controller is injected directly: create_application_context
    eagerly resolves the real one, and ApplicationContext caches instances, so
    re-registering the factory would not take effect.

    All server refresh paths are patched out to avoid async Steam API calls
    during tests.
    """
    from gui.composition_root import create_application_context
    from gui.main.main_window import MainWindow

    ctx = create_application_context()
    with (
        patch(
            "gui.server_browser.server_browser_tab.ServerBrowserTab"
            "._setup_auto_refresh",
            lambda *_: None,
        ),
        patch(
            "gui.server_browser.server_browser_controller.server_browser_controller"
            ".ServerBrowserController.refresh_servers",
            lambda *a, **kw: None,
        ),
    ):
        window = MainWindow(
            ctx=ctx,
            preferences_controller=_preferences(use_custom_title_bar),
        )
    return window


@pytest.mark.qt_test
class TestMainWindowFrame:
    """The window frame only exists in frameless (custom title bar) mode."""

    def test_frameless_uses_app_frame(self, qapp: QApplication) -> None:
        # close() is not called: MainWindow.closeEvent() runs the full
        # application shutdown (async runtime, caches), which would break
        # later tests in the same worker.
        window = _make_main_window(qapp, True)
        assert window._use_custom_title_bar is True
        central = window.centralWidget()
        assert central is not None
        assert central.objectName() == UIConstants.APP_FRAME_OBJECT_NAME
        layout = central.layout()
        assert layout is not None
        assert layout.contentsMargins() == QMargins(4, 4, 4, 4)
        # The status bar is integrated into the container.
        assert isinstance(window._status_bar, QStatusBar)
        assert window._status_bar.parentWidget() is central
        assert window._status_bar.isSizeGripEnabled() is False

    def test_native_has_no_internal_frame(self, qapp: QApplication) -> None:
        window = _make_main_window(qapp, False)
        assert window._use_custom_title_bar is False
        central = window.centralWidget()
        assert central is not None
        assert central.objectName() != UIConstants.APP_FRAME_OBJECT_NAME
        layout = central.layout()
        assert layout is not None
        assert layout.contentsMargins() == QMargins(0, 0, 0, 0)
        # The status bar is still integrated, without any frame styling.
        assert isinstance(window._status_bar, QStatusBar)
        assert window._status_bar.parentWidget() is central

    def test_tab_order_uses_integrated_status_bar(self, qapp: QApplication) -> None:
        """Tab order ends tabs → integrated status bar, not a QMainWindow dock."""
        window = _make_main_window(qapp, False)
        pairs: list[Any] = []
        with patch.object(
            QWidget, "setTabOrder", side_effect=lambda a, b: pairs.append((a, b))
        ):
            window._setup_tab_order()
        assert (window.tabs, window._status_bar) in pairs

    def test_degraded_title_bar_build_keeps_no_frame(self, qapp: QApplication) -> None:
        """A failed title bar build keeps the OS frame: no internal frame.

        The controller swallows build errors and skips FramelessWindowHint,
        so the app-frame outline must not be drawn either (no double frame).
        """
        with patch(
            "gui.common.custom_title_bar.CustomTitleBar",
            side_effect=RuntimeError("build failure"),
        ):
            window = _make_main_window(qapp, True)
        controller = window._title_bar_controller
        assert controller is not None
        assert controller.is_custom() is False
        assert controller.get_custom_title_bar() is None
        central = window.centralWidget()
        assert central is not None
        assert central.objectName() != UIConstants.APP_FRAME_OBJECT_NAME
        layout = central.layout()
        assert layout is not None
        assert layout.contentsMargins() == QMargins(0, 0, 0, 0)
        # The status bar stays integrated either way.
        assert isinstance(window._status_bar, QStatusBar)
        assert window._status_bar.parentWidget() is central


@pytest.mark.qt_test
def test_monobloc_frame_is_continuous_on_all_sides(qapp: QApplication) -> None:
    """The container frame encloses the integrated status bar on all sides."""
    win = QMainWindow()
    container = QWidget()
    container.setObjectName(UIConstants.APP_FRAME_OBJECT_NAME)
    layout = QVBoxLayout(container)
    layout.setContentsMargins(4, 4, 4, 4)
    layout.setSpacing(0)
    layout.addWidget(QLabel("content"))
    status_bar = QStatusBar()
    status_bar.setSizeGripEnabled(False)
    layout.addWidget(status_bar)
    win.setCentralWidget(container)
    win.setStyleSheet(
        f"QWidget#{UIConstants.APP_FRAME_OBJECT_NAME} "
        f"{{ border: 1px solid {_FRAME_PIXEL.name()}; }}"
    )
    win.resize(400, 300)
    win.show()
    qapp.processEvents()
    image = win.grab().toImage()
    width, height = image.width(), image.height()
    try:
        for x in range(width):
            assert image.pixelColor(x, 0) == _FRAME_PIXEL
            assert image.pixelColor(x, height - 1) == _FRAME_PIXEL
        for y in range(height):
            assert image.pixelColor(0, y) == _FRAME_PIXEL
            assert image.pixelColor(width - 1, y) == _FRAME_PIXEL
    finally:
        win.close()


@pytest.mark.qt_test
class TestCommonQssFrameRules:
    """The frame rules are scoped to the containers, no global QStatusBar rule."""

    def test_frame_rules_present_and_status_bar_scoped(self) -> None:
        qss = _COMMON_QSS_PATH.read_text(encoding="utf-8")
        assert "QWidget#app-frame" in qss
        assert "QWidget#dialog-frame" in qss
        for line in qss.splitlines():
            stripped = line.strip()
            assert not stripped.startswith(
                "QStatusBar"
            ), f"global QStatusBar rule found: {stripped!r}"


def _probe_dialog(qapp: QApplication, custom_title_bar: bool) -> Any:
    """Build a minimal BaseDialog subclass with the given title bar mode."""
    from gui.common.base_dialog import BaseDialog

    class ProbeDialog(BaseDialog):
        def _setup_content(self, main_layout: QVBoxLayout) -> None:
            main_layout.addWidget(QLabel("probe"))

    return ProbeDialog(
        MagicMock(),
        preferences_controller=_preferences(custom_title_bar),
        parent=None,
    )


@pytest.mark.qt_test
class TestBaseDialogFrameStyle:
    """The dialog frame is drawn only in frameless (custom title bar) mode."""

    def test_frameless_dialog_draws_frame(self, qapp: QApplication) -> None:
        dialog = _probe_dialog(qapp, True)
        try:
            frame = dialog._frame_container
            assert frame.objectName() == UIConstants.DIALOG_FRAME_OBJECT_NAME
            layout = frame.layout()
            assert layout is not None
            assert layout.contentsMargins() == QMargins(4, 4, 4, 4)
        finally:
            dialog.deleteLater()

    def test_native_dialog_has_no_internal_frame(self, qapp: QApplication) -> None:
        dialog = _probe_dialog(qapp, False)
        try:
            frame = dialog._frame_container
            assert frame.objectName() == ""
            layout = frame.layout()
            assert layout is not None
            assert layout.contentsMargins() == QMargins(0, 0, 0, 0)
        finally:
            dialog.deleteLater()

    def test_force_recreation_refreshes_frame_style(self, qapp: QApplication) -> None:
        dialog = _probe_dialog(qapp, False)
        try:
            assert dialog._frame_container.objectName() == ""
            dialog._force_custom_title_bar = True
            dialog.force_title_bar_recreation()
            assert dialog._title_bar_controller is not None
            assert (
                dialog._frame_container.objectName()
                == UIConstants.DIALOG_FRAME_OBJECT_NAME
            )
            layout = dialog._frame_container.layout()
            assert layout is not None
            assert layout.contentsMargins() == QMargins(4, 4, 4, 4)
        finally:
            dialog.deleteLater()

    def test_degraded_title_bar_build_keeps_no_frame(self, qapp: QApplication) -> None:
        """A failed title bar build keeps the OS frame: no internal frame."""
        with patch(
            "gui.common.custom_title_bar.CustomTitleBar",
            side_effect=RuntimeError("build failure"),
        ):
            dialog = _probe_dialog(qapp, True)
        try:
            controller = dialog._title_bar_controller
            assert controller is not None
            assert controller.is_custom() is False
            assert controller.get_custom_title_bar() is None
            assert dialog._frame_container.objectName() == ""
            layout = dialog._frame_container.layout()
            assert layout is not None
            assert layout.contentsMargins() == QMargins(0, 0, 0, 0)
        finally:
            dialog.deleteLater()
