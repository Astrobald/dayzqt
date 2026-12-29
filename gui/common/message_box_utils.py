"""Message box utilities for consistent UI dialog management."""

from PyQt6.QtCore import QCoreApplication
from PyQt6.QtWidgets import QApplication, QMessageBox, QWidget

from gui.theming.theme_manager import IThemeManager


def get_active_parent() -> QWidget | None:
    """Get the currently active window or a suitable parent for message boxes.

    Returns the active window if available, otherwise None.
    """
    app: QCoreApplication | None = QApplication.instance()
    if isinstance(app, QApplication):
        active_window = app.activeWindow()
        if active_window:
            return active_window

        top_level_widgets = app.topLevelWidgets()
        for widget in top_level_widgets:
            if widget.isWindow() and widget.isVisible():
                return widget

    return None


def show_critical(
    title: str,
    message: str,
    parent: QWidget | None = None,
    preferences_controller: object | None = None,
    theme_manager: IThemeManager | None = None,
) -> None:
    """Show a critical message box with appropriate parent."""
    from gui.common.dialog_factory import DialogFactory

    if parent is None:
        parent = get_active_parent()
    if DialogFactory.should_use_custom_dialogs(preferences_controller):
        DialogFactory.critical(
            parent,
            theme_manager,
            preferences_controller,
            title,
            message,
        )
        return
    QMessageBox.critical(parent, title, message)


def show_warning(
    title: str,
    message: str,
    parent: QWidget | None = None,
    preferences_controller: object | None = None,
    theme_manager: IThemeManager | None = None,
) -> None:
    """Show a warning message box with appropriate parent."""
    from gui.common.dialog_factory import DialogFactory

    if parent is None:
        parent = get_active_parent()
    if DialogFactory.should_use_custom_dialogs(preferences_controller):
        DialogFactory.warning(
            parent,
            theme_manager,
            preferences_controller,
            title,
            message,
        )
        return
    QMessageBox.warning(parent, title, message)


def show_information(
    title: str,
    message: str,
    parent: QWidget | None = None,
    preferences_controller: object | None = None,
    theme_manager: IThemeManager | None = None,
) -> None:
    """Show an information message box with appropriate parent."""
    from gui.common.dialog_factory import DialogFactory

    if parent is None:
        parent = get_active_parent()
    if DialogFactory.should_use_custom_dialogs(preferences_controller):
        DialogFactory.information(
            parent,
            theme_manager,
            preferences_controller,
            title,
            message,
        )
        return
    QMessageBox.information(parent, title, message)


def show_question(
    title: str,
    message: str,
    parent: QWidget | None = None,
    preferences_controller: object | None = None,
    theme_manager: IThemeManager | None = None,
) -> QMessageBox.StandardButton:
    """Show a question message box with appropriate parent."""
    from gui.common.dialog_factory import DialogFactory

    if parent is None:
        parent = get_active_parent()
    if DialogFactory.should_use_custom_dialogs(preferences_controller):
        return QMessageBox.StandardButton(
            DialogFactory.question(
                parent,
                theme_manager,
                preferences_controller,
                title,
                message,
            )
        )
    return QMessageBox.question(
        parent,
        title,
        message,
        QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
        QMessageBox.StandardButton.No,
    )
