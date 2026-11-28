"""MainWindow operations handlers - extracted from MainWindow for better organization.

This module contains the handler classes that manage specific operations
in the main window, reducing its complexity and improving maintainability.

Classes:
    ModOperationsHandler: Handles mod-related menu actions (force update, clean unused)
    AcfManagementHandler: Handles ACF file management operations
    SettingsApplier: Applies settings changes in real-time
    ServerSourceHandler: Handles server source configuration changes
"""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

from PyQt6.QtCore import pyqtSlot as Slot

from core.i18n import _
from core.utils.safe_logging import get_safe_logger

logger = get_safe_logger(__name__)


class GameVerificationHandler:
    """Handles game file verification operations.

    Args:
        append_log: Callback to append log messages.
        dayzqt: DayZQt service used to trigger Steam file verification.

    """

    def __init__(
        self,
        append_log: Callable[[str], None],
        dayzqt: Any,
    ) -> None:
        """Initialize the GameVerificationHandler."""
        self._append_log = append_log
        self._dayzqt = dayzqt

    @Slot()
    def on_verify_files_clicked(self, parent: Any) -> None:
        """Handle the verify game files menu action."""
        try:
            self._dayzqt.validate_game_files()
            logger.info("Steam file verification initiated for DayZ")
            self._append_log(_("\U0001f50d Steam file verification started for DayZ"))
        except (KeyError, AttributeError, RuntimeError) as e:
            logger.error("Failed to start Steam file verification: %s", e)
            self._append_log(
                _("\u274c Failed to start Steam file verification: {}").format(e)
            )
