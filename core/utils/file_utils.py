"""File operation utilities for DayZQt.

This module provides atomic file writing utilities to ensure data
integrity during file operations.

Functions:
    atomic_write: Atomically write data to a file using temporary files.
"""

import json
import logging
import shutil
import tempfile
from pathlib import Path
from typing import Any


def atomic_write(target_path: Path, data: Any, default_serializer: Any = str) -> None:
    """Atomically write data to a file by first writing to a temporary file.

    in the same directory and then moving it to the final destination.

    This ensures that the target file is never left in a partially written
    or corrupted state.

    Args:
        target_path: The final path of the file.
        data: The data to be serialized into JSON and written.
        default_serializer: A function to handle non-serializable types.

    """
    target_path.parent.mkdir(parents=True, exist_ok=True)
    temp_path = None
    try:
        # Create a temporary file in the same directory to ensure atomic move
        with tempfile.NamedTemporaryFile(
            mode="w",
            dir=target_path.parent,
            suffix=".tmp",
            delete=False,
            encoding="utf-8",
        ) as temp_file:
            temp_path = Path(temp_file.name)
            json.dump(
                data,
                temp_file,
                indent=2,
                ensure_ascii=False,
                default=default_serializer,
            )

        # Atomically replace the original file with the new one
        shutil.move(str(temp_path), str(target_path))
    except OSError as e:
        if temp_path and temp_path.exists():
            try:
                temp_path.unlink(missing_ok=True)
            except OSError as unlink_e:
                logging.error(
                    "Failed to remove temporary file %s: %s",
                    temp_path,
                    unlink_e,
                )
        logging.error("Failed to atomically write to %s: %s", target_path, e)
        raise
    except (RuntimeError, TypeError, ValueError) as e:
        logging.critical(
            "An unexpected error occurred during atomic write to %s: %s",
            target_path,
            e,
        )
        # Attempt to clean up temp file in case of non-IO errors
        if temp_path and temp_path.exists():
            try:
                temp_path.unlink(missing_ok=True)
            except OSError as unlink_e:
                logging.error(
                    "Failed to remove temporary file %s after unexpected error: %s",
                    temp_path,
                    unlink_e,
                )
        raise
