"""Launch Components - Helper functions and utilities for game launching.

This module contains pure helper functions, static validators, and utility
classes that support the main GameLaunchService without coupling to it.
"""

import os
import tempfile
from pathlib import Path
from typing import Any

from core.utils.safe_logging import get_safe_logger

logger = get_safe_logger(__name__)


# Mod Validation Functions
def is_mod_content_valid(mod_dir: Path) -> bool:
    """Check if mod directory contains valid content.

    A mod is valid if it contains meta.cpp, a non-empty addons folder,
    or at least one file in its root. Same logic as WorkshopModDisplayService.
    """
    if not mod_dir.is_dir():
        return False

    try:
        for item in mod_dir.iterdir():
            if item.is_file() and item.name.lower() == "meta.cpp":
                return True
    except OSError:
        pass

    addons_dir = mod_dir / "addons"
    if addons_dir.exists() and addons_dir.is_dir():
        try:
            if any(addons_dir.iterdir()):
                return True
        except OSError:
            pass

    try:
        return any(f.is_file() for f in mod_dir.iterdir())
    except OSError:
        return False


# Mod String Building Utilities
def build_mod_parameter(
    mod_list: str,
    mod_count: int,
    logger: Any,
    threshold: int = 999,
) -> tuple[str, str | None]:
    """Wrap an encoded mod list into the ``-mod=`` launch parameter.

    Args:
        mod_list: Semicolon-separated ``@<hash>`` mod names as produced by
            ``IModFileSystem.build_mod_string``. The names must match the
            symlink names created by ``create_mod_symlinks``.
        mod_count: Number of requested mods; decides the file fallback.
        logger: Logger used by the mods-file fallback.
        threshold: Mod count above which a temporary mods file is used.

    Returns:
        Tuple of (mod_parameter, mods_file_path). The path is None when
        the inline parameter is used.

    """
    if mod_count > threshold:
        mods_file_path = create_mods_file(mod_list, logger)
        if mods_file_path is not None:
            return f"-mod={mods_file_path}", mods_file_path

    return f"-mod={mod_list}", None


def create_mods_file(mod_string: str, logger: Any) -> str | None:
    """Create temporary mods.txt file for large mod lists.

    Returns the file path, or None when the file cannot be created so the
    caller can fall back to the inline ``-mod`` parameter.
    """
    mods_file = None
    try:
        fd, mods_file = tempfile.mkstemp(prefix="dayzqt_mods_", suffix=".txt")
        os.close(fd)

        with open(mods_file, "w", encoding="utf-8") as f:
            f.write(mod_string)

        logger.debug("Created mods file: %s", mods_file)
        return mods_file

    except OSError as e:
        logger.error("Failed to create mods file: %s", e)
        if mods_file:
            try:
                os.remove(mods_file)
                logger.debug("Cleaned up mods file after error: %s", mods_file)
            except OSError:
                pass
        return None
