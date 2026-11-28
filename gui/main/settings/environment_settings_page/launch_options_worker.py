"""Background worker for importing Steam Launch Options.

This module owns the thread that reads and parses Steam's Launch Options
off the GUI thread.
"""

from __future__ import annotations

from pathlib import Path

from PyQt6.QtCore import QThread, pyqtSignal

from core.interfaces.infrastructure_interfaces import IPathAutoDetector
from core.interfaces.steam_interfaces import ISteamLaunchOptionsService
from core.utils.launch_options import parse_launch_options
from core.utils.safe_logging import get_safe_logger

logger = get_safe_logger(__name__)


class LaunchOptionsImportWorker(QThread):
    """Thread reading and parsing Steam's Launch Options off the GUI thread.

    Implemented as a ``QThread`` subclass (no event loop): the thread ends
    when :meth:`run` returns, so it terminates cleanly regardless of whether a
    GUI event loop is pumping the result slots.

    Attributes:
        imported: Emitted with ``(env_vars, wrapper)`` on success.
        failed: Emitted when Steam or localconfig.vdf cannot be read.

    """

    imported = pyqtSignal(object, str)
    failed = pyqtSignal()

    def __init__(
        self,
        configured_steam_path: str,
        launch_options_service: ISteamLaunchOptionsService | None = None,
        path_auto_detector: IPathAutoDetector | None = None,
    ) -> None:
        """Initialize the worker.

        Args:
            configured_steam_path: The ``steam_path`` preference (may be empty);
                auto-detection is used as a fallback.
            launch_options_service: Optional service reading Launch Options;
                the import fails when omitted.
            path_auto_detector: Optional detector resolving the Steam path;
                the import fails when omitted.

        """
        super().__init__()
        self._configured_steam_path = configured_steam_path
        self._launch_options_service = launch_options_service
        self._path_auto_detector = path_auto_detector

    def run(self) -> None:
        """Resolve Steam, read and parse the Launch Options, then emit."""
        try:
            steam_path = self._resolve_steam_path()
            if steam_path is None:
                self.failed.emit()
                return
            service = self._launch_options_service
            if service is None:
                self.failed.emit()
                return
            current = service.read_launch_options(steam_path)
            if current is None:
                self.failed.emit()
                return
            env_vars, wrapper = parse_launch_options(current)
            self.imported.emit(env_vars, wrapper)
        except (OSError, TypeError, ValueError) as e:
            logger.debug("Could not import Steam Launch Options: %s", e)
            self.failed.emit()

    def _resolve_steam_path(self) -> Path | None:
        """Resolve the Steam path (configured pref, else auto-detected)."""
        detector = self._path_auto_detector
        if detector is None:
            return None
        return detector.resolve_steam_path(self._configured_steam_path)
