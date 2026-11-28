r"""DayZ client log cleanup utility.

Provides helpers to locate and delete DayZ client log files
(``*.rpt``, ``*.mdmp``, ``*.log``) written to the user-local DayZ folder
(``AppData\Local\DayZ`` on Windows, or the Proton prefix equivalent on Linux).
"""

import asyncio
import os
from pathlib import Path
from typing import Any

from core.config.default_config import DefaultConfig
from core.utils.game_app_id import get_game_app_id
from core.utils.safe_logging import get_safe_logger

logger = get_safe_logger(__name__)

# Suffixes of the files DayZ writes into its local logs folder.
_DAYZ_LOG_SUFFIXES: set[str] = {".rpt", ".mdmp", ".log"}


# Path components from a Steam library root to the Proton-prefixed logs dir,
# relative to the compatdata/<app_id> folder.
_PROTON_LOGS_TAIL = (
    "pfx",
    "drive_c",
    "users",
    "steamuser",
    "AppData",
    "Local",
    "DayZ",
)


def find_dayz_logs_directories(
    library_paths: list[Path], app_id: str = DefaultConfig.GAME_APP_ID
) -> list[Path]:
    r"""Return existing DayZ logs directories for the given Steam libraries.

    On Linux/Proton the logs live inside the game's Proton prefix at
    ``<library>/steamapps/compatdata/<app_id>/pfx/drive_c/users/steamuser/
    AppData/Local/DayZ``.
    On native Windows they live in ``%LOCALAPPDATA%\DayZ``.

    Args:
        library_paths: Steam library root paths (each containing ``steamapps``).
        app_id: Steam AppID used in the compatdata folder name.

    Returns:
        List of existing DayZ logs directories.

    """
    candidates: list[Path] = []

    for library in library_paths:
        proton_logs = Path(library).joinpath(
            "steamapps", "compatdata", app_id, *_PROTON_LOGS_TAIL
        )
        candidates.append(proton_logs)

    # Native Windows location (only relevant when running on Windows).
    if os.name == "nt":
        local_appdata = os.environ.get("LOCALAPPDATA")
        if local_appdata:
            candidates.append(Path(local_appdata) / "DayZ")

    return [path for path in candidates if path.is_dir()]


def delete_dayz_log_files(logs_dir: Path) -> int:
    """Delete DayZ log files inside a single logs directory.

    Args:
        logs_dir: Path to the DayZ logs directory.

    Returns:
        Number of files deleted.

    """
    deleted = 0
    try:
        entries = list(logs_dir.iterdir())
    except OSError:
        logger.warning("Could not read DayZ logs directory: %s", logs_dir)
        return 0

    for file_path in entries:
        if not file_path.is_file():
            continue
        # DayZ sometimes tags log files (e.g. "DayZ_x64_....RPT:enf_25"),
        # so the real extension is the part before any ":" separator.
        effective_suffix = file_path.suffix.lower().split(":")[0]
        if effective_suffix in _DAYZ_LOG_SUFFIXES:
            try:
                file_path.unlink()
                deleted += 1
            except OSError:
                logger.warning("Failed to delete DayZ log file: %s", file_path)
    return deleted


async def clean_dayz_logs_on_launch(steam_service: Any, preferences: Any) -> int:
    """Clean DayZ log files before launching the game, if the option is enabled.

    Args:
        steam_service: Steam integration service providing library paths.
        preferences: Preferences controller providing the toggle setting.

    Returns:
        Total number of files deleted (0 if disabled or no directory found).

    """
    enabled = bool(
        preferences.get(
            "CLEAN_DAYZ_LOGS_ON_LAUNCH",
            DefaultConfig.CLEAN_DAYZ_LOGS_ON_LAUNCH,
        )
    )
    if not enabled:
        return 0

    try:
        library_paths = await steam_service.get_steam_library_paths()
    except (AttributeError, RuntimeError, OSError, ValueError, TypeError):
        logger.warning(
            "Could not resolve Steam library paths; skipping DayZ log cleanup"
        )
        return 0

    app_id = get_game_app_id(preferences)
    logs_dirs = find_dayz_logs_directories(library_paths, app_id=app_id)
    if not logs_dirs:
        logger.info("No DayZ logs directory found; nothing to clean")
        return 0

    total = 0
    for logs_dir in logs_dirs:
        count = await asyncio.to_thread(delete_dayz_log_files, logs_dir)
        total += count
        if count:
            logger.info("Deleted %d DayZ log file(s) in %s", count, logs_dir)
    return total
