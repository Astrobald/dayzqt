"""Tests for WindowGeometryManager."""

from typing import Any
from unittest.mock import MagicMock, patch

from PyQt6.QtWidgets import QMainWindow

from core.interfaces.infrastructure_interfaces import IPreferencesController
from gui.main.window_geometry_manager import WindowGeometryManager


class FakePrefs(IPreferencesController):
    """In-memory IPreferencesController stub."""

    def __init__(self, overrides: dict[str, Any] | None = None) -> None:
        self._overrides: dict[str, Any] = overrides or {}
        self.save_config_called: bool = False

    @property
    def config_saved(self) -> Any:
        return None

    def get(self, key: str, default: Any = None) -> Any:
        if key in self._overrides:
            return self._overrides[key]
        return default

    def set(self, key: str, value: Any) -> None:
        self._overrides[key] = value

    def save_config(self) -> bool:
        self.save_config_called = True

        return True

    def get_config(self) -> dict[str, Any]:
        return dict(self._overrides)

    def is_first_run(self) -> bool:
        return False

    def mark_first_run_shown(self) -> None:
        pass


class TestWindowGeometryManagerSave:
    """Tests for WindowGeometryManager.save()."""

    def test_save_skipped_when_disabled(self) -> None:
        """save() returns early when save_window_geometry is False (line 45)."""
        prefs = FakePrefs({"save_window_geometry": False})
        manager = WindowGeometryManager(prefs)
        window = MagicMock(spec=QMainWindow)
        manager.save(window)
        window.saveGeometry.assert_not_called()

    def test_save_with_geometry(self, qtbot: Any) -> None:
        """Test save persists geometry, state, and screen index."""
        prefs = FakePrefs({"save_window_geometry": True})
        manager = WindowGeometryManager(prefs)
        window = QMainWindow()
        qtbot.addWidget(window)

        with (
            patch(
                "PyQt6.QtGui.QGuiApplication.screenAt",
                return_value=None,
            ),
            patch(
                "PyQt6.QtGui.QGuiApplication.screens",
                return_value=[],
            ),
        ):
            manager.save(window)

        assert prefs.get(manager.GEOMETRY_KEY) is not None
        assert prefs.get(manager.STATE_KEY) is not None
        assert prefs.get(manager.SCREEN_INDEX_KEY) == -1

    def test_save_skips_config_when_disabled(self) -> None:
        """When disabled, no preferences are saved."""
        prefs = FakePrefs({"save_window_geometry": False})
        manager = WindowGeometryManager(prefs)
        window = MagicMock(spec=QMainWindow)
        manager.save(window)
        assert prefs.save_config_called is False

    def test_save_exception_caught(self) -> None:
        """save() catches AttributeError/RuntimeError/OSError (line 59)."""
        prefs = FakePrefs({"save_window_geometry": True})
        manager = WindowGeometryManager(prefs)
        window = MagicMock(spec=QMainWindow)
        window.saveGeometry.side_effect = AttributeError("fail")

        with patch(
            "PyQt6.QtGui.QGuiApplication.screenAt",
            return_value=None,
        ):
            manager.save(window)


class TestWindowGeometryManagerRestore:
    """Tests for WindowGeometryManager.restore()."""

    def test_restore_skipped_when_disabled(self) -> None:
        """restore() returns early when save_window_geometry is False (line 68)."""
        prefs = FakePrefs({"save_window_geometry": False})
        manager = WindowGeometryManager(prefs)
        window = MagicMock(spec=QMainWindow)
        manager.restore(window)
        window.restoreGeometry.assert_not_called()

    def test_restore_with_geometry_and_state(self, qtbot: Any) -> None:
        """Test restore loads geometry and state (lines 73-79)."""
        window = QMainWindow()
        qtbot.addWidget(window)
        geom = window.saveGeometry()
        state = window.saveState()

        prefs = FakePrefs(
            {
                "save_window_geometry": True,
                WindowGeometryManager.GEOMETRY_KEY: geom.data().hex(),
                WindowGeometryManager.STATE_KEY: state.data().hex(),
            }
        )
        manager = WindowGeometryManager(prefs)
        manager.restore(window)
        assert hasattr(window, "_geometry_restored")
        assert getattr(window, "_geometry_restored", False) is True

    def test_restore_with_bytes_geometry(self, qtbot: Any) -> None:
        """Test restore handles bytes geometry (not str)."""
        window = QMainWindow()
        qtbot.addWidget(window)
        geom = window.saveGeometry()

        prefs = FakePrefs(
            {
                "save_window_geometry": True,
                WindowGeometryManager.GEOMETRY_KEY: geom,
                WindowGeometryManager.STATE_KEY: None,
            }
        )
        manager = WindowGeometryManager(prefs)
        manager.restore(window)
        assert getattr(window, "_geometry_restored", False) is True

    def test_restore_exception_caught(self) -> None:
        """restore() catches ValueError (line 84)."""
        prefs = FakePrefs(
            {
                "save_window_geometry": True,
                WindowGeometryManager.GEOMETRY_KEY: "not_valid_hex_!!!",
                WindowGeometryManager.STATE_KEY: None,
            }
        )
        manager = WindowGeometryManager(prefs)
        window = MagicMock(spec=QMainWindow)
        with patch("gui.main.window_geometry_manager.logger.warning"):
            manager.restore(window)
