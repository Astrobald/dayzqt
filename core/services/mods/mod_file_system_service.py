"""Mod file system service module for filesystem operations.

This module provides a service responsible for mod filesystem operations,
including symbolic link creation, ACF file management, and mod string
construction for DayZ launch parameters.

Classes:
    ModFileSystemService: Service responsible for mod filesystem operations.

Functions:
    validate_mod_filename: Validate mod filename for dangerous characters
    check_for_dangerous_symlinks: Check if path contains dangerous symlinks

Note:
    This service follows the Single Responsibility Principle by focusing
    only on filesystem operations. It validates symlink integrity and
    handles case-insensitive file names for Linux compatibility.

"""

import hashlib
import logging
import os
import re
import shutil
from collections.abc import Callable
from pathlib import Path
from typing import Any

from core.config.app_config import SecurityConfig
from core.interfaces.mod_interfaces import IACFManager, IModFileSystem
from core.utils.error_handler import handle_mod_errors
from core.utils.safe_logging import get_safe_logger

logger = get_safe_logger(__name__)


def validate_mod_filename(filename: str) -> tuple[bool, str | None]:
    """Validate mod filename for dangerous characters.

    Validates filenames against path traversal, shell expansion, and other
    dangerous patterns that could be exploited in filesystem operations.

    Args:
        filename: The filename to validate

    Returns:
        Tuple of (is_valid, error_message) where error_message is None if valid

    """
    if not filename:
        return False, "Filename cannot be empty"

    if len(filename) > SecurityConfig.MAX_FILENAME_LENGTH:
        return (
            False,
            f"Filename too long ({len(filename)} > {SecurityConfig.MAX_FILENAME_LENGTH})",
        )

    if ".." in filename:
        return False, "Path traversal detected (..)"

    if "/" in filename or "\\" in filename:
        return False, "Directory separators not allowed"

    if "\0" in filename:
        return False, "Null bytes not allowed"

    if "~" in filename or "$" in filename:
        return False, "Shell expansion characters not allowed"

    return True, None


def check_for_dangerous_symlinks(path: Path) -> tuple[bool, str | None]:
    """Check if path contains dangerous symlinks.

    Checks for symlinks that point outside expected directories or contain
    external references that could be exploited.

    Args:
        path: The path to check

    Returns:
        Tuple of (is_safe, error_message) where error_message is None if safe

    """
    if not path.exists():
        return True, None

    if path.is_symlink():
        try:
            target = path.resolve()
            from core.config.app_config import AppConfig

            safe_roots = [
                Path.home(),
                AppConfig.get_user_data_dir(),
            ]
            if not any(target.is_relative_to(root) for root in safe_roots):
                return False, f"Symlink points outside safe directories: {target}"
        except OSError:
            return False, "Cannot resolve symlink target"

    if path.is_dir():
        try:
            for item in path.iterdir():
                if item.is_symlink():
                    try:
                        target = item.resolve()
                        if not target.is_relative_to(path.resolve()):
                            return False, f"External symlink detected: {item.name}"
                    except OSError:
                        return False, f"Cannot resolve symlink: {item.name}"
        except OSError:
            pass

    return True, None


class ModFileSystemService(IModFileSystem):
    """Service responsible for mod filesystem operations.

    Handles symbolic link creation, ACF file management, and mod string
    construction for DayZ launch parameters. Validates symlink integrity
    and handles case-insensitive file names for Linux compatibility.

    Args:
        acf_manager: Manager for ACF file operations

    """

    def __init__(self, acf_manager: IACFManager | None) -> None:
        """Initialize the mod file system service.

        Args:
            acf_manager: Manager for ACF file operations

        """
        self.acf_manager = acf_manager

    @staticmethod
    def _get_mod_published_id(mod_path: Path) -> str:
        """Extract the 'publishedid' from a mod's meta.cpp file.

        If it fails, falls back to using the mod's directory name.
        Handles case-insensitive file names for Linux compatibility.

        Args:
            mod_path: Path to the mod directory

        Returns:
            The published ID as a string

        """
        mod_id_fallback = mod_path.name
        meta_file = None

        try:
            if mod_path.exists() and mod_path.is_dir():
                for item in mod_path.iterdir():
                    if item.is_file() and item.name.lower() == "meta.cpp":
                        meta_file = item
                        break
        except OSError as e:
            logger.warning(f"Error accessing mod directory {mod_path}: {e}")

        if not meta_file:
            logger.debug(
                f"meta.cpp not found for mod {mod_id_fallback}. "
                f"Falling back to directory name for published ID."
            )
            return mod_id_fallback

        try:
            with open(meta_file, encoding="utf-8", errors="ignore") as f:
                content = f.read()

            match = re.search(r"publishedid\s*=\s*(\d+)", content, re.IGNORECASE)
            if match and int(match.group(1)) > 0:
                return match.group(1)
        except (OSError, ValueError, TypeError) as e:
            logger.error(f"Error reading meta.cpp for {mod_path}: {e}")

        logger.debug(
            f"Could not parse publishedid from meta.cpp for mod {mod_id_fallback}. "
            f"Falling back to directory name."
        )
        return mod_id_fallback

    def _collect_required_symlinks(
        self,
        mod_ids_to_link: list[str],
        content_dir: Path,
    ) -> tuple[dict[str, Path], list[str], list[str]]:
        """Resolve which mod IDs have a usable source folder.

        Returns the required symlinks (symlink name to source path),
        the IDs that failed validation, and the IDs whose source
        folder does not exist.
        """
        required_symlinks: dict[str, Path] = {}
        failed_symlinks: list[str] = []
        missing_mods: list[str] = []

        from core.services.mods.workshop_api_client import WorkshopAPIClient

        for mod_id in mod_ids_to_link:
            is_valid, error_msg = WorkshopAPIClient.validate_mod_id_format(mod_id)
            if not is_valid:
                logger.error(
                    "Invalid mod ID format for symlinking: %s - %s", mod_id, error_msg
                )
                failed_symlinks.append(mod_id)
                continue

            mod_source_path = (content_dir / mod_id).resolve()

            if not mod_source_path.is_relative_to(content_dir):
                logger.error(
                    "Security Alert: Blocked path traversal attempt for mod ID %s",
                    mod_id,
                )
                failed_symlinks.append(mod_id)
                continue

            if not mod_source_path.exists():
                logger.warning(
                    f"\u26a0\ufe0f Warning: Mod source {mod_id} not found for symlinking. Skipping."
                )
                missing_mods.append(mod_id)
                continue

            symlink_check = check_for_dangerous_symlinks(mod_source_path)
            if not symlink_check[0]:
                error_str = symlink_check[1] or "unknown security issue"
                logger.error(
                    f"\u274c Security alert: Mod {mod_id} contains dangerous symlinks: {error_str}. "
                    f"Skipping this mod for safety."
                )
                failed_symlinks.append(mod_id)
                continue

            published_id = self._get_mod_published_id(mod_source_path)
            encoded_id = hashlib.md5(published_id.encode()).hexdigest()[:8]
            symlink_name = f"@{encoded_id}"

            filename_check = validate_mod_filename(symlink_name)
            if not filename_check[0]:
                error_str = filename_check[1] or "invalid filename"
                logger.error(
                    f"\u274c Invalid symlink name for mod {mod_id}: '{symlink_name}' - {error_str}. "
                    f"Skipping this mod to prevent security issues."
                )
                continue

            if not (
                symlink_name.startswith("@")
                and all(c in "0123456789abcdef" for c in symlink_name[1:])
            ):
                logger.error(
                    f"\u274c Invalid symlink name generated for mod {mod_id}: '{symlink_name}'. "
                    f"Skipping this mod to prevent symlink issues."
                )
                continue

            required_symlinks[symlink_name] = mod_source_path

        return required_symlinks, failed_symlinks, missing_mods

    def _reconcile_game_dir_items(
        self,
        dayz_game_path: Path,
        required_symlinks: dict[str, Path],
        protected_mod_ids: set[str] | None,
    ) -> int:
        """Remove obsolete or conflicting items in the game directory.

        Returns the number of symlinks that already pointed to the
        required targets.
        """
        correct_count = 0
        for item in dayz_game_path.iterdir():
            if item.name.startswith("@"):
                symlink_name = item.name
                expected_target = required_symlinks.get(symlink_name)

                if expected_target:
                    if item.is_symlink():
                        try:
                            current_target = item.resolve()
                            if current_target == expected_target.resolve():
                                correct_count += 1
                                continue
                        except OSError:
                            pass

                    logger.info(
                        f"   Updating incorrect/conflicting item: {symlink_name}"
                    )
                    try:
                        if item.is_symlink() or item.is_file():
                            item.unlink()
                        else:
                            shutil.rmtree(item)
                    except OSError as e:
                        logger.warning(
                            f"\u26a0\ufe0f Warning: Could not remove conflicting item {symlink_name}: {e}"
                        )
                else:
                    if item.is_symlink():
                        target = item.resolve()
                        mod_id = target.name
                        if protected_mod_ids and mod_id in protected_mod_ids:
                            logger.debug(
                                f"   Preserving protected symlink: {symlink_name}"
                            )
                        else:
                            logger.info(f"   Removing unused symlink: {symlink_name}")
                            try:
                                item.unlink()
                            except OSError as e:
                                logger.warning(
                                    f"\u26a0\ufe0f Warning: Could not remove unused symlink {symlink_name}: {e}"
                                )
                    else:
                        logger.debug(
                            f"   Ignoring non-symlink item starting with '@' not in required mods: {symlink_name}"
                        )

        return correct_count

    @handle_mod_errors(
        default_return={"success": False, "created": [], "failed": [], "verified": []}
    )
    def create_mod_symlinks(
        self,
        dayz_game_path: Path,
        workshop_base_path: Path,
        mod_ids_to_link: list[str],
        protected_mod_ids: set[str] | None = None,
    ) -> dict[str, Any]:
        """Create symbolic links for specified mods.

        Creates symbolic links for mods in the DayZ game directory,
        updating existing links and removing obsolete ones.

        Args:
            dayz_game_path: Path to the DayZ game directory
            workshop_base_path: Base path to Steam Workshop mods
            mod_ids_to_link: List of mod IDs to create symlinks for
            protected_mod_ids: Set of mod IDs to preserve during cleanup

        Returns:
            Dictionary with status information:
            - 'success': bool - True if all symlinks created successfully
            - 'created': List[str] - List of successfully created symlinks
            - 'failed': List[str] - List of symlinks that failed to create
            - 'verified': List[str] - List of symlinks that were verified valid
            - 'missing': List[str] - Mod IDs whose source folder does not
              exist (skipped, not counted as failures)

        """
        workshop_base_path = workshop_base_path.resolve()
        if self.acf_manager is None:
            logger.error("ACF manager not available for symlink creation")
            return {"success": False, "created": [], "failed": [], "verified": []}
        app_id = self.acf_manager.app_id
        content_dir = (workshop_base_path / "content" / app_id).resolve()

        logger.info("Creating/updating mod symlinks...")

        # Track creation status for race condition prevention
        created_symlinks: list[str] = []
        failed_symlinks: list[str] = []
        verified_symlinks: list[str] = []
        # Counters for summary (reduce log spam)
        correct_count: int = 0
        verified_count: int = 0
        created_count: int = 0

        required_symlinks, failed_symlinks, missing_mods = (
            self._collect_required_symlinks(mod_ids_to_link, content_dir)
        )
        correct_count = self._reconcile_game_dir_items(
            dayz_game_path, required_symlinks, protected_mod_ids
        )
        for symlink_name, mod_source_path in required_symlinks.items():
            symlink_path = dayz_game_path / symlink_name
            if not symlink_path.exists():
                try:
                    os.symlink(mod_source_path, symlink_path)
                    if symlink_path.exists() and symlink_path.is_symlink():
                        try:
                            resolved = symlink_path.resolve()
                            if resolved.exists():
                                created_symlinks.append(symlink_name)
                                created_count += 1
                                if created_count <= 3:
                                    logger.info(
                                        f"   \u2705 Created and verified symlink: {symlink_name} -> {mod_source_path.name}"
                                    )
                                elif created_count == 4:
                                    logger.debug(
                                        "   ... (more symlinks created, see summary)"
                                    )
                            else:
                                failed_symlinks.append(symlink_name)
                                logger.error(
                                    f"\u274c Symlink created but target invalid: {symlink_name}"
                                )
                        except OSError as e:
                            failed_symlinks.append(symlink_name)
                            logger.error(
                                f"\u274c Symlink created but verification failed for {symlink_name}: {e}"
                            )
                    else:
                        failed_symlinks.append(symlink_name)
                        logger.error(f"\u274c Symlink not created: {symlink_name}")
                except OSError as e:
                    failed_symlinks.append(symlink_name)
                    logger.error(
                        f"\u274c Error creating symlink for {symlink_name}: {e}"
                    )
            else:
                if symlink_path.is_symlink():
                    try:
                        resolved = symlink_path.resolve()
                        if resolved.exists():
                            verified_symlinks.append(symlink_name)
                            verified_count += 1
                            continue
                        else:
                            logger.warning(
                                f"\u26a0\ufe0f Existing symlink broken: {symlink_name}"
                            )
                    except OSError:
                        logger.warning(
                            f"\u26a0\ufe0f Existing symlink verification failed: {symlink_name}"
                        )

        # Summary of symlink operations
        total_success = len(created_symlinks) + len(verified_symlinks)
        total_required = len(required_symlinks)

        if failed_symlinks:
            logger.error(
                f"\u274c Symlink creation failed for {len(failed_symlinks)} mods: {failed_symlinks}"
            )

        # Detailed summary with counts
        if correct_count > 0 or verified_count > 0 or created_count > 0:
            logger.info(
                f"\u2705 Mod symlinks: {correct_count} correct, {created_count} created, "
                f"{verified_count} verified, {len(failed_symlinks)} failed "
                f"(total: {total_success}/{total_required})"
            )

        # Return status for caller to check before launching game
        return {
            "success": not failed_symlinks,
            "created": created_symlinks,
            "failed": failed_symlinks,
            "verified": verified_symlinks,
            "missing": missing_mods,
        }

    @handle_mod_errors(default_return="")
    def build_mod_string(
        self, mod_ids: list[str], dayz_game_path: Path, workshop_base_path: Path
    ) -> str:
        """Construct the DayZ launch parameter mod string with validation.

        Args:
            mod_ids: List of mod IDs to include in the string
            dayz_game_path: Path to the DayZ game directory
            workshop_base_path: Base path to Steam Workshop mods

        Returns:
            Semicolon-separated string of encoded mod symlinks

        """
        mod_parts = []

        workshop_base_path = workshop_base_path.resolve()
        if self.acf_manager is None:
            logger.error("ACF manager not available")
            return ""
        app_id = self.acf_manager.app_id
        content_dir = (workshop_base_path / "content" / app_id).resolve()

        from core.services.mods.workshop_api_client import WorkshopAPIClient

        for mod_index, mod_id in enumerate(mod_ids):
            is_valid, error_msg = WorkshopAPIClient.validate_mod_id_format(mod_id)
            if not is_valid:
                logger.error(
                    "Invalid mod ID format for mod string: %s - %s", mod_id, error_msg
                )
                continue

            mod_source_path = (content_dir / mod_id).resolve()

            if not mod_source_path.is_relative_to(content_dir):
                logger.error(
                    "Security Alert: Blocked path traversal attempt for mod ID %s",
                    mod_id,
                )
                continue

            if not mod_source_path.exists():
                logger.warning(
                    f"\u26a0\ufe0f Warning: Mod {mod_id} source not found for mod string. Skipping."
                )
                continue

            published_id = self._get_mod_published_id(mod_source_path)
            encoded_id = hashlib.md5(published_id.encode()).hexdigest()[:8]
            mod_part = f"@{encoded_id}"

            if logger.isEnabledFor(logging.DEBUG) and mod_index < 3:
                logger.debug(
                    f"Mod {mod_id}: published_id='{published_id}', encoded_id='{encoded_id}', mod_part='{mod_part}'"
                )

            if not (
                mod_part.startswith("@")
                and all(c in "0123456789abcdef" for c in mod_part[1:])
            ):
                logger.error(
                    f"\u274c Invalid mod part generated for mod {mod_id}: '{mod_part}'. "
                    f"Skipping this mod to prevent launch issues."
                )
                continue

            mod_parts.append(mod_part)

        return ";".join(mod_parts)

    @handle_mod_errors()
    def clean_acf_file(self) -> None:
        """Clean ACF files by removing entries for mods that are no longer present.

        Delegates to the ACF manager.
        """
        if self.acf_manager is None:
            logger.warning("ACF manager not available")
            return
        self.acf_manager.clean_acf_file()

    @handle_mod_errors()
    def unsubscribe_from_mods(
        self,
        mod_ids: list[str],
        progress_callback: Callable[[int, int, str], None] | None = None,
    ) -> None:
        """Unsubscribe from mods by updating ACF files and removing folders.

        Delegates to the ACF manager.

        Args:
            mod_ids: List of mod IDs to unsubscribe from
            progress_callback: Optional callback for progress updates (current, total, message)

        """
        if self.acf_manager is None:
            logger.warning("ACF manager not available")
            return
        self.acf_manager.unsubscribe_from_mods(mod_ids, progress_callback)

    @handle_mod_errors()
    def sync_acf_with_disk(self) -> None:
        """Synchronize ACF files with mods present on disk.

        Delegates to the ACF manager.
        """
        if self.acf_manager is None:
            logger.warning("ACF manager not available")
            return
        self.acf_manager.sync_acf_with_disk()

    @staticmethod
    def encode_mod_id(mod_id: str) -> str:
        """Encode mod ID using MD5 hash for symlink naming.

        Consistent with WorkshopModDisplayService implementation.

        Args:
            mod_id: The mod ID to encode

        Returns:
            8-character hexadecimal string from MD5 hash

        """
        return hashlib.md5(mod_id.encode()).hexdigest()[:8]
