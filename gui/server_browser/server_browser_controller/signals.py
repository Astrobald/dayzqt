"""Controller signals for the server browser controller."""

from __future__ import annotations

from PyQt6.QtCore import QObject, pyqtSignal

__all__ = ["ControllerSignals"]


class ControllerSignals(QObject):
    """Qt signals for server browser controller events."""

    geolocation_updated = pyqtSignal(str, str)

    # Server data signals
    servers_updated = pyqtSignal(list)  # List[Dict[str, Any]]
    server_info_updated = pyqtSignal(dict)  # Single server dict after A2S_INFO probe
    page_info_updated = pyqtSignal(str)
    status_updated = pyqtSignal(str)

    # Refresh signals
    refresh_started = pyqtSignal()
    refresh_finished = pyqtSignal()
    refresh_progress = pyqtSignal(int)

    # BattleMetrics API rejected the key (paid subscription required)
    battlemetrics_subscription_blocked = pyqtSignal()

    # Error occurred during server loading/refreshing
    error_occurred = pyqtSignal(str)
