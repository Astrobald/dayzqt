"""Mod Validation Service Module.

This service handles mod integrity validation (SHA-256 checksums), directory
structure validation, and temporary folder cleanup. It ensures downloaded
mods are complete, uncorrupted, and properly structured before completion.

Classes:
    ValidationService: Main validator combining integrity, structure, and cleanup.

Note:
    Validation is performed asynchronously to avoid blocking the event loop
    during large file hash computations. Callbacks provide progress updates.

"""

import asyncio
import functools
import hashlib
import shutil
import stat
import time
from pathlib import Path
from typing import Any, ClassVar

from core.config.default_config import DefaultConfig
from core.utils.cancellation import CancellationToken
from core.utils.safe_logging import get_safe_logger

logger = get_safe_logger(__name__)


class ValidationService:
    """Service for validating mod integrity, structure, and cleanup.

    Combines multiple validation concerns:
    - Integrity: SHA-256 hash + size verification (async)
    - Structure: Check for required files, suspicious binaries
    - Cleanup: Remove Steam temporary folders after successful download
    """

    # Files counted as download activity must have been modified recently:
    # stale patch files or staging leftovers from an interrupted download
    # must not be mistaken for an ongoing transfer.
    _TEMP_PROBE_MAX_AGE_SECONDS: ClassVar[float] = 3600.0

    _no_temp_log_times: ClassVar[dict[str, float]] = {}

    def __init__(
        self,
        app_id: int = int(DefaultConfig.GAME_APP_ID),
        size_tolerance: float = 0.05,
        hash_chunk_size: int = 65536,
    ):
        """Initialize the validation service.

        Args:
            app_id: Steam app ID for mod content (default from DefaultConfig.GAME_APP_ID)
            size_tolerance: Allowed size mismatch ratio (default 5%)
            hash_chunk_size: Bytes per chunk for SHA-256 streaming (default 64KB)

        """
        self.app_id = app_id
        self.size_tolerance = size_tolerance
        self.hash_chunk_size = hash_chunk_size

    async def validate_integrity_async(
        self,
        mod_path: Path,
        expected_size: int,
        cancellation_token: CancellationToken | None = None,
    ) -> tuple[bool, str, str | None]:
        """Validate mod integrity using SHA-256 and size verification.

        Args:
            mod_path: Path to the mod directory
            expected_size: Expected total size in bytes
            cancellation_token: Optional token for cancellation

        Returns:
            Tuple of (is_valid, message, sha256_hash_or_None)

        """
        if not mod_path or not mod_path.exists():
            return False, "Mod path does not exist", None

        try:
            total_size = 0
            sha256_hash = hashlib.sha256()

            # Directory traversal and file hashing are blocking I/O: run them
            # on worker threads so large mods cannot stall the event loop.
            entries = await asyncio.to_thread(lambda: list(mod_path.glob("**/*")))

            file_count = 0
            for file_path in entries:
                if cancellation_token and cancellation_token.is_cancelled:
                    logger.info(f"Integrity validation cancelled for {mod_path.name}")
                    return False, "Cancelled", None

                if file_path.is_file():
                    file_count += 1
                    file_size = file_path.stat().st_size
                    total_size += file_size

                    # Stream file content for hash (memory efficient)
                    try:
                        await asyncio.to_thread(
                            self._hash_file_content, file_path, sha256_hash
                        )
                    except OSError as e:
                        return False, f"Failed to read {file_path}: {e}", None

                    # Yield control every 10 files to prevent UI blocking
                    if not file_count % 10:
                        await asyncio.sleep(0)

            # Validate size with tolerance
            if expected_size > 0:
                min_expected = expected_size * (1 - self.size_tolerance)
                if total_size < min_expected:
                    msg = (
                        f"Download incomplete: expected {expected_size}, got {total_size} "
                        f"({total_size / expected_size * 100:.1f}%)"
                    )
                    return False, msg, sha256_hash.hexdigest()

                max_expected = expected_size * (1 + self.size_tolerance)
                if total_size > max_expected:
                    msg = f"Size mismatch: expected {expected_size}, got {total_size}"
                    return False, msg, sha256_hash.hexdigest()

            logger.debug(
                f"\u2705 Integrity validated: {total_size} bytes, "
                f"SHA-256: {sha256_hash.hexdigest()[:16]}..."
            )
            return True, f"Valid: {total_size} bytes", sha256_hash.hexdigest()

        except OSError as e:
            error_str = str(e).lower()
            if "permission denied" in error_str:
                logger.error(f"\u274c Permission denied during validation: {e}")
                return False, f"Permission error: {e}", None
            elif "no space left" in error_str or "disk full" in error_str:
                logger.error(f"\u274c Disk full during validation: {e}")
                return False, f"Disk full error: {e}", None
            else:
                logger.warning(
                    f"\u26a0\ufe0f System error during validation (may retry): {e}"
                )
                return False, f"System error (retryable): {e}", None
        except (ValueError, TypeError) as e:
            logger.error(f"\u274c Data corruption during validation: {e}")
            return False, f"Data corruption: {e}", None

    def _hash_file_content(self, file_path: Path, hasher: Any) -> None:
        """Stream a file into ``hasher`` in fixed-size chunks.

        Runs on a worker thread via ``asyncio.to_thread`` so hashing large
        files does not block the event loop. ``hasher`` is only touched by
        one thread at a time because callers await each invocation.

        Args:
            file_path: File to read.
            hasher: Hash object updated in place (e.g. ``hashlib.sha256()``).

        Raises:
            OSError: If the file cannot be opened or read.

        """
        with open(file_path, "rb") as f:
            for chunk in iter(functools.partial(f.read, self.hash_chunk_size), b""):
                hasher.update(chunk)

    def validate_structure(self, mod_path: Path) -> tuple[bool, list[str]]:
        """Validate mod directory structure for security and completeness.

        Checks for:
        - Essential addons/ directory with .pbo files
        - Suspicious files (.exe, .dll, etc.)
        - Empty directories

        Args:
            mod_path: Path to the mod directory

        Returns:
            Tuple of (is_valid, list_of_issues)

        """
        if not mod_path or not mod_path.exists():
            return False, ["Mod path does not exist"]

        try:
            issues: list[str] = []
            has_addons = False
            has_entries = False
            suspicious_files = []

            for file_path in mod_path.glob("**/*"):
                has_entries = True
                if file_path.is_file():
                    file_name = file_path.name.lower()

                    if file_name.endswith(".pbo") and "addons" in {
                        part.lower() for part in file_path.parent.parts
                    }:
                        has_addons = True
                    elif file_name == "config.cpp":
                        pass

                    if file_name.endswith(
                        (".exe", ".bat", ".cmd", ".scr", ".dll", ".so", ".dylib")
                    ):
                        suspicious_files.append(str(file_path))

            if not has_addons:
                issues.append("Missing addons/ directory with .pbo files")

            if suspicious_files:
                issues.append(f"Suspicious files found: {suspicious_files[:3]}")

            if not has_entries:
                issues.append("Mod directory is empty")

            is_valid = not issues
            if is_valid:
                logger.debug(f"\u2705 Structure validated for {mod_path.name}")
            else:
                logger.warning(f"\u26a0\ufe0f  Structure issues: {issues}")

            return is_valid, issues

        except OSError as e:
            logger.error(f"\u274c Structure validation failed: {e}")
            return False, [f"Structure error: {e}"]

    @classmethod
    def cleanup_throttle_state(cls, mod_id: str) -> None:
        """Remove throttling state for a completed or removed mod.

        Args:
            mod_id: Mod ID whose state should be removed.

        """
        cls._no_temp_log_times.pop(mod_id, None)

    @staticmethod
    def get_download_progress_from_temp_folders(
        mod_id: str, library_paths: list[Path], expected_size: int, app_id: int
    ) -> tuple[int, int, int] | None:
        """Calculate download progress from Steam's temporary download folders.

        Steam stages workshop downloads in several places depending on the
        phase: per-mod folders under ``workshop/downloads/{app_id}/{mod_id}``,
        per-item ``state_*_{mod_id}.patch`` files while depot chunks are
        fetched, and the per-app staging folder ``workshop/downloads/{app_id}``
        itself.  All of them are probed so the download is reported while it
        actually runs instead of only once the files are moved into the
        content folder.

        Args:
            mod_id: Mod being downloaded.
            library_paths: Steam library paths to probe.
            expected_size: Expected download size in bytes; when unknown
                (<= 0) the probe still reports activity with a 0 % progress.
            app_id: Steam AppID of the game.

        Returns:
            Tuple of (downloaded bytes, total bytes, progress percent
            clamped to 0-100), or None when no temporary location holds
            fresh data.  100 % means every expected byte was transferred;
            the mod is only reported completed after file validation.

        """
        temp_patterns = [
            f"steamapps/workshop/downloads/{app_id}/{{mod_id}}",
            f"steamapps/workshop/content/{app_id}/temp_{{mod_id}}",
            "steamapps/downloading/{mod_id}",
        ]

        failed_paths = 0
        total_checked = 0
        existing_paths: list[Path] = []

        for lib_path in library_paths:
            for pattern in temp_patterns:
                temp_path = lib_path / pattern.format(mod_id=mod_id)
                total_checked += 1
                if not temp_path.exists():
                    continue
                existing_paths.append(temp_path)

        cutoff = time.time() - ValidationService._TEMP_PROBE_MAX_AGE_SECONDS
        current_size = 0
        for temp_path in existing_paths:
            try:
                size = ValidationService._fresh_tree_size(temp_path, cutoff)
                logger.debug(f"\U0001f4c1 Temp folder {temp_path}: size={size}")
                current_size = max(current_size, size)
            except OSError as e:
                failed_paths += 1
                logger.debug(f"\u26a0\ufe0f Error reading temp path {temp_path}: {e}")
                continue

        # Per-item patch files hold the depot chunks while they are fetched,
        # before the content is materialized into the staging folder.
        patch_size = ValidationService._probe_patch_file_sizes(mod_id, library_paths)
        current_size = max(current_size, patch_size)

        # Fallback for staging layouts the per-mod patterns do not cover.
        if current_size <= 0:
            current_size = ValidationService._probe_app_staging_size(
                library_paths, app_id
            )

        if current_size <= 0:
            # Throttle the "no temp folder" message using a class-level dict
            # (this is a static method, so instance state is unavailable).
            now = time.time()
            last_log = ValidationService._no_temp_log_times.get(mod_id, 0.0)
            if now - last_log >= 10.0:
                logger.debug(
                    f"\U0001f6ab No temp folder for mod {mod_id} "
                    f"({total_checked} paths checked) - waiting for Steam"
                )
                ValidationService._no_temp_log_times[mod_id] = now
            return None

        progress = (
            min(int((current_size / expected_size) * 100), 100)
            if expected_size > 0
            else 0
        )
        # The app-level staging fallback aggregates every fresh file under
        # workshop/downloads/{app_id}, which over-counts when several mods
        # download in parallel: never report more bytes than expected.
        reported_size = (
            min(current_size, expected_size) if expected_size > 0 else current_size
        )
        # The progression is reported by the caller (it owns the
        # throttling that avoids repeating an unchanged value).
        return (reported_size, max(expected_size, 0), progress)

    @staticmethod
    def _fresh_tree_size(root: Path, cutoff: float) -> int:
        """Sum the size of files under ``root`` modified after ``cutoff``.

        Args:
            root: Directory to walk.
            cutoff: Only files with ``st_mtime >= cutoff`` are counted.

        Returns:
            Total size in bytes of the fresh files.

        """
        total = 0
        for entry in root.rglob("*"):
            try:
                file_stat = entry.stat()
            except OSError:
                continue
            if stat.S_ISREG(file_stat.st_mode) and file_stat.st_mtime >= cutoff:
                total += file_stat.st_size
        return total

    @staticmethod
    def _probe_patch_file_sizes(mod_id: str, library_paths: list[Path]) -> int:
        """Sum the sizes of fresh ``state_*_{mod_id}.patch`` files.

        Steam writes one patch file per workshop item directly under
        ``steamapps/workshop/downloads/`` while the depot chunks are being
        downloaded.  Only files modified within
        ``_TEMP_PROBE_MAX_AGE_SECONDS`` count, so leftovers from an
        interrupted download are ignored.

        Args:
            mod_id: Mod being downloaded.
            library_paths: Steam library paths to probe.

        Returns:
            Total size in bytes of the matching fresh patch files.

        """
        cutoff = time.time() - ValidationService._TEMP_PROBE_MAX_AGE_SECONDS
        total = 0
        for lib_path in library_paths:
            downloads_dir = lib_path / "steamapps" / "workshop" / "downloads"
            try:
                candidates = downloads_dir.glob(f"state_*_{mod_id}.patch")
                for patch_file in candidates:
                    try:
                        file_stat = patch_file.stat()
                    except OSError:
                        continue
                    if (
                        stat.S_ISREG(file_stat.st_mode)
                        and file_stat.st_mtime >= cutoff
                        and file_stat.st_size > 0
                    ):
                        total += file_stat.st_size
            except OSError:
                continue
        return total

    @staticmethod
    def _probe_app_staging_size(library_paths: list[Path], app_id: int) -> int:
        """Measure fresh data in the per-app workshop staging folder.

        ``steamapps/workshop/downloads/{app_id}`` receives the staged files
        before they are committed into ``workshop/content/{app_id}``.  It is
        only used as a fallback when the per-mod locations hold nothing, so
        in the sequential download flow its content belongs to the mod
        currently being monitored.  Files older than
        ``_TEMP_PROBE_MAX_AGE_SECONDS`` are ignored.

        Args:
            library_paths: Steam library paths to probe.
            app_id: Steam AppID of the game.

        Returns:
            Total size in bytes of fresh files in the staging folders.

        """
        cutoff = time.time() - ValidationService._TEMP_PROBE_MAX_AGE_SECONDS
        total = 0
        for lib_path in library_paths:
            staging_dir = (
                lib_path / "steamapps" / "workshop" / "downloads" / str(app_id)
            )
            if not staging_dir.is_dir():
                continue
            try:
                total += ValidationService._fresh_tree_size(staging_dir, cutoff)
            except OSError:
                continue
        return total

    @staticmethod
    def cleanup_temporary_folders(
        mod_id: str, library_paths: list[Path], app_id: int
    ) -> None:
        """Clean up Steam temporary folders for a completed mod download.

        Args:
            mod_id: The mod identifier
            library_paths: List of Steam library paths
            app_id: Steam AppID

        """
        # mod_id is interpolated into filesystem paths that are then passed
        # to shutil.rmtree: reject anything that is not a plain numeric
        # workshop ID so a malformed value cannot escape the library root.
        if not mod_id or not str(mod_id).isdigit():
            logger.error("Refusing temp cleanup for unsafe mod ID: %r", mod_id)
            return

        temp_patterns = [
            f"steamapps/workshop/downloads/{app_id}/{{mod_id}}",
            f"steamapps/workshop/content/{app_id}/temp_{{mod_id}}",
        ]
        max_retries = 3

        for lib_path in library_paths:
            for pattern in temp_patterns:
                temp_path = lib_path / pattern.format(mod_id=mod_id)
                if not temp_path.exists() or not temp_path.is_dir():
                    continue

                for attempt in range(max_retries):
                    try:
                        shutil.rmtree(temp_path, ignore_errors=False)
                        logger.debug(
                            f"\U0001f5d1\ufe0f Cleaned temp folder for {mod_id}: {temp_path}"
                        )
                        break
                    except OSError as e:
                        if attempt < max_retries - 1:
                            logger.warning(
                                f"\u26a0\ufe0f Failed to clean {temp_path} (attempt {attempt + 1}/"
                                f"{max_retries}): {e}, retrying..."
                            )
                            time.sleep(0.5)
                        else:
                            logger.error(
                                f"\u274c Failed to clean temp folder after {max_retries} "
                                f"attempts: {temp_path} - {e}"
                            )
                            try:
                                shutil.rmtree(temp_path, ignore_errors=True)
                                if temp_path.exists():
                                    logger.error(
                                        f"\u274c CRITICAL: Cannot delete folder even with "
                                        f"ignore_errors=True: {temp_path}"
                                    )
                                else:
                                    logger.warning(
                                        f"\u26a0\ufe0f Temp folder deleted with ignore_errors=True: {temp_path}"
                                    )
                            except OSError as e2:
                                logger.error(
                                    f"\u274c Force cleanup raised exception for {temp_path}: {e2}"
                                )
