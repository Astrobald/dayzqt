"""Tests for gui.common.toast_notification."""

from __future__ import annotations

import pytest
from PyQt6.QtWidgets import QApplication, QPushButton, QWidget

from gui.common.toast_notification import (
    ToastLevel,
    ToastManager,
    _readable_foreground,
    show_toast,
)
from gui.theme.colors import current_palette


@pytest.fixture
def fresh_manager() -> ToastManager:
    """Reset the singleton between tests."""
    ToastManager.reset()
    mgr = ToastManager.instance()
    return mgr


@pytest.mark.qt_test
def test_show_creates_widget(fresh_manager: ToastManager, qapp: object) -> None:
    toast = fresh_manager.show("Hello", ToastLevel.INFO)
    assert toast is not None
    # The widget was added to the manager stack
    assert toast in fresh_manager._stack


@pytest.mark.qt_test
def test_default_level_is_info(fresh_manager: ToastManager, qapp: object) -> None:
    toast = fresh_manager.show("Default")
    # Just ensure the widget was created without raising
    assert toast is not None


@pytest.mark.qt_test
def test_each_level_uses_palette_background(
    fresh_manager: ToastManager, qapp: object
) -> None:
    palette = current_palette()
    expected = {
        ToastLevel.INFO: palette.BASE,
        ToastLevel.SUCCESS: palette.TEXT_COLOR_GREEN,
        ToastLevel.WARNING: palette.TEXT_COLOR_ORANGE,
        ToastLevel.ERROR: palette.TEXT_COLOR_RED,
    }
    for level in ToastLevel:
        toast = fresh_manager.show(f"msg-{level.name}", level)
        assert toast is not None
        assert expected[level] in toast.styleSheet()
        assert f"color: {_readable_foreground(expected[level])};" in toast.styleSheet()


@pytest.mark.qt_test
def test_stack_contains_multiple_toasts(
    fresh_manager: ToastManager, qapp: object
) -> None:
    fresh_manager.show("a")
    fresh_manager.show("b")
    fresh_manager.show("c")
    assert len(fresh_manager._stack) == 3


@pytest.mark.qt_test
def test_toast_removed_when_destroyed(
    fresh_manager: ToastManager, qapp: object
) -> None:
    toast = fresh_manager.show("transient")
    assert toast in fresh_manager._stack
    toast.stop()  # triggers close, eventually destroyed
    # Force the manager's destroyed callback to run
    fresh_manager._on_destroyed(toast)
    assert toast not in fresh_manager._stack


@pytest.mark.qt_test
def test_show_toast_convenience(fresh_manager: ToastManager, qapp: object) -> None:
    toast = show_toast("Quick", ToastLevel.SUCCESS)
    assert toast is not None
    assert toast in fresh_manager._stack


@pytest.mark.qt_test
def test_show_off_gui_thread_marshals(
    fresh_manager: ToastManager, qapp: QApplication
) -> None:
    """A worker-thread show() marshals to the GUI thread instead of crashing.

    Creating the widget off the GUI thread would abort the process; the
    call returns None immediately and the toast appears once the GUI
    thread processes the marshalled invocation.
    """
    import threading

    parent = QWidget()
    parent.resize(400, 300)
    parent.show()
    qapp.processEvents()
    results: list[object] = []

    def _call() -> None:
        results.append(
            fresh_manager.show("from worker", ToastLevel.INFO, parent=parent)
        )

    thread = threading.Thread(target=_call)
    thread.start()
    thread.join(timeout=10)
    assert results == [None]
    qapp.processEvents()
    assert len(fresh_manager._stack) == 1


@pytest.mark.qt_test
def test_position_uses_parent_geometry(
    fresh_manager: ToastManager, qapp: QApplication
) -> None:
    parent = QWidget()
    parent.resize(800, 600)
    parent.move(0, 0)
    parent.show()
    qapp.processEvents()
    toast = fresh_manager.show("positioned", parent=parent)
    assert toast is not None
    qapp.processEvents()
    # The toast is a top-level window anchored to the parent's *window*: it must
    # land inside the parent window's frame, not over an inner child widget.
    window = parent.window()
    assert window is not None
    window_frame = window.frameGeometry()
    assert toast.x() < window_frame.right()
    assert toast.y() < window_frame.bottom()
    # The width adapts to the message and stays bounded so it can never
    # become a huge block: short messages are narrow, long ones wrap.
    assert toast.minimumWidth() == toast.maximumWidth()
    assert 140 <= toast.width() <= 320
    parent.close()


@pytest.mark.qt_test
def test_toast_anchors_to_parent_window_not_child(
    fresh_manager: ToastManager, qapp: QApplication
) -> None:
    """A toast must be anchored to the top-level window, not to a child widget.

    Parenting a Tool window to an inner widget pins an opaque block over that
    widget's own area (the green block reported at the bottom of the mods
    panel), so the anchor has to be the real window.
    """
    window = QWidget()
    window.resize(800, 600)
    child = QWidget(window)
    child.setGeometry(10, 400, 780, 100)
    window.show()
    qapp.processEvents()
    toast = fresh_manager.show("anchored", parent=child)
    assert toast is not None
    qapp.processEvents()
    assert toast.window() is not child
    # The toast sits below the child, inside the window's bottom area.
    assert toast.y() + toast.height() <= window.frameGeometry().bottom()
    window.close()


@pytest.mark.qt_test
def test_falls_back_to_screen_when_no_parent(
    fresh_manager: ToastManager, qapp: object
) -> None:
    toast = fresh_manager.show("no parent")
    # The toast must still be created and visible
    assert toast is not None
    # The widget was added to the manager stack
    assert toast in fresh_manager._stack


@pytest.mark.qt_test
def test_action_button_invokes_callback_and_dismisses(
    fresh_manager: ToastManager, qapp: QApplication
) -> None:
    """An action toast shows a button that runs the callback and dismisses."""
    calls: list[int] = []
    toast = fresh_manager.show(
        "Retry?",
        ToastLevel.WARNING,
        action_text="Retry",
        action_callback=lambda: calls.append(1),
    )
    assert toast is not None
    buttons = toast.findChildren(QPushButton)
    assert len(buttons) == 1
    assert buttons[0].text() == "Retry"
    buttons[0].click()
    qapp.processEvents()
    assert calls == [1]
    assert toast._timer.isActive() is False


@pytest.mark.qt_test
def test_no_action_button_without_callback(
    fresh_manager: ToastManager, qapp: object
) -> None:
    """Without a callback, no action button is rendered."""
    toast = fresh_manager.show("plain", ToastLevel.INFO, action_text="Retry")
    assert toast is not None
    assert toast.findChildren(QPushButton) == []


@pytest.mark.qt_test
def test_show_toast_forwards_action(fresh_manager: ToastManager, qapp: object) -> None:
    """show_toast forwards the action parameters to the manager."""
    calls: list[int] = []
    toast = show_toast(
        "action",
        ToastLevel.WARNING,
        action_text="Retry",
        action_callback=lambda: calls.append(1),
    )
    assert toast is not None
    buttons = toast.findChildren(QPushButton)
    assert len(buttons) == 1
    buttons[0].click()
    assert calls == [1]
