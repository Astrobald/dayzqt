"""Window geometry persistence manager.

Handles saving and restoring window geometry, state, and screen index
from the preferences controller.
"""

from PyQt6.QtWidgets import QMainWindow

from core.interfaces.infrastructure_interfaces import IPreferencesController
from core.utils.safe_logging import get_safe_logger

logger = get_safe_logger(__name__)


class WindowGeometryManager:
    """Manages window geometry persistence (position, size, state).

    Handles saving and restoring window geometry, state, and screen index
    from the preferences controller.

    Args:
        preferences_controller: Controller for application preferences.

    """

    GEOMETRY_KEY = "window_geometry"
    STATE_KEY = "window_state"
    SCREEN_INDEX_KEY = "window_screen_index"

    def __init__(self, preferences_controller: IPreferencesController) -> None:
        """Initialize the window geometry manager.

        Args:
            preferences_controller: Controller for application preferences.

        """
        self._prefs = preferences_controller

    def save(self, window: QMainWindow) -> None:
        """Save window geometry, state, and screen index.

        Args:
            window: The main window to save geometry for.

        """
        if not self._prefs.get("save_window_geometry", True):
            return
        try:
            from PyQt6.QtGui import QGuiApplication

            screen = QGuiApplication.screenAt(window.pos())
            screen_idx = -1
            if screen:
                screens = QGuiApplication.screens()
                screen_idx = screens.index(screen) if screen in screens else -1
            self._prefs.set(self.GEOMETRY_KEY, window.saveGeometry().data().hex())
            self._prefs.set(self.STATE_KEY, window.saveState().data().hex())
            self._prefs.set(self.SCREEN_INDEX_KEY, screen_idx)
            self._prefs.save_config()
        except (AttributeError, RuntimeError, OSError) as e:
            logger.warning("Failed to save window geometry: %s", e)

    def restore(self, window: QMainWindow) -> None:
        """Restore window geometry, state, and screen index.

        Args:
            window: The main window to restore geometry for.

        """
        if not self._prefs.get("save_window_geometry", True):
            return
        try:
            geometry = self._prefs.get(self.GEOMETRY_KEY)
            state = self._prefs.get(self.STATE_KEY)
            if geometry:
                geom_bytes = (
                    bytes.fromhex(geometry) if isinstance(geometry, str) else geometry
                )
                # Only flag the restore when a geometry blob was actually
                # applied: without it the centering fallback in
                # TitleBarController must stay active (first run, cleared
                # preferences, corrupt blob).
                if window.restoreGeometry(geom_bytes):
                    self._move_to_saved_screen(window)
                    # Signal a successful restore so the centering fallback in
                    # TitleBarController._setup_custom_title_bar can be skipped.
                    # Attribute is mounted on the QMainWindow at runtime.
                    window._geometry_restored = True  # type: ignore[attr-defined]
            if state:
                state_bytes = bytes.fromhex(state) if isinstance(state, str) else state
                window.restoreState(state_bytes)
        except (AttributeError, RuntimeError, OSError, ValueError) as e:
            logger.warning("Failed to restore window geometry: %s", e)

    def _move_to_saved_screen(self, window: QMainWindow) -> None:
        """Move the window onto the screen index saved by :meth:`save`.

        Qt's ``restoreGeometry`` only restores the geometry blob; when the
        saved screen index is still valid, the window is translated by the
        delta between the screens so it lands at the same relative position
        on the monitor it was closed on. No-op when the index is missing,
        stale (screens removed), or already matches.

        Args:
            window: The main window to reposition.

        """
        from PyQt6.QtGui import QGuiApplication

        screen_index = self._prefs.get(self.SCREEN_INDEX_KEY)
        screens = QGuiApplication.screens()
        if (
            not isinstance(screen_index, int)
            or isinstance(screen_index, bool)
            or not 0 <= screen_index < len(screens)
        ):
            return
        target = screens[screen_index]
        current = QGuiApplication.screenAt(window.geometry().center())
        if current is target:
            return
        if current is None:
            available = target.availableGeometry()
            window.move(available.center() - window.rect().center())
            return
        delta = target.geometry().topLeft() - current.geometry().topLeft()
        window.move(window.pos() + delta)
