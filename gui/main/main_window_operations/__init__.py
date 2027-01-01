"""MainWindow operations handlers package."""

from gui.common.background_tasks import schedule_and_track
from gui.common.dialog_factory import DialogFactory
from gui.common.text_input_dialog import TextInputDialog
from gui.main.main_window_operations.acf_management_handler import AcfManagementHandler
from gui.main.main_window_operations.acf_repair_handler import AcfRepairHandler
from gui.main.main_window_operations.cleanup_fetch_state import CleanupFetchState
from gui.main.main_window_operations.connectivity_handler import ConnectivityHandler
from gui.main.main_window_operations.game_verification_handler import (
    GameVerificationHandler,
)
from gui.main.main_window_operations.keyboard_shortcut_handler import (
    KeyboardShortcutHandler,
)
from gui.main.main_window_operations.mod_operations_handler import ModOperationsHandler
from gui.main.main_window_operations.process_management_handler import (
    ProcessManagementHandler,
)
from gui.main.main_window_operations.server_source_handler import ServerSourceHandler
from gui.main.main_window_operations.settings_applier import SettingsApplier
from gui.main.main_window_operations.shutdown_handler import ShutdownHandler
from gui.main.settings_window import SettingsWindow

__all__ = [
    "AcfManagementHandler",
    "AcfRepairHandler",
    "CleanupFetchState",
    "ConnectivityHandler",
    "DialogFactory",
    "GameVerificationHandler",
    "KeyboardShortcutHandler",
    "ModOperationsHandler",
    "ProcessManagementHandler",
    "ServerSourceHandler",
    "SettingsApplier",
    "SettingsWindow",
    "ShutdownHandler",
    "TextInputDialog",
    "schedule_and_track",
]
