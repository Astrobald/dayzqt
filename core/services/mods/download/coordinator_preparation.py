"""Preparation mixin for DownloadCoordinator.

Owns the pre-download filtering: deciding which mods still need to be
downloaded, removing outdated or interrupted copies, checking the
on-disk structure of already-present mods, and verifying disk space.
"""

from __future__ import annotations

import asyncio
import shutil
from collections.abc import Callable
from pathlib import Path
from typing import TYPE_CHECKING

from core.i18n import _
from core.interfaces.download_interfaces import (
    IModExistenceChecker,
    IPathResolver,
)
from core.interfaces.mod_interfaces import IACFManager
from core.utils.safe_logging import get_safe_logger

if TYPE_CHECKING:
    from core.services.mods.download.validation_service import ValidationService

logger = get_safe_logger(__name__)

# Steam stores the downloaded files in a temporary folder before moving them
# to the content folder, and the installed size exceeds the advertised
# download size: the check keeps a margin for both effects.
DISK_SPACE_SAFETY_MARGIN = 1.2


class DownloadPreparationMixin:
    """Mod filtering, disk-space and on-disk checks for downloads."""

    _existence_checker: IModExistenceChecker
    _path_resolver: IPathResolver
    _validator: ValidationService
    _acf_manager: IACFManager | None

    async def _filter_mods_to_download(
        self,
        remaining_mods: list[str],
        outdated_mods: list[str] | None,
        library_paths: list[Path],
        structure_issue_callback: Callable[[str, list[str]], None] | None = None,
    ) -> tuple[list[str], list[str]]:
        """Filter mods: force download if outdated, else check existence."""
        force_download: set[str] = set(outdated_mods or [])

        mods_to_download: list[str] = []
        already_present: list[str] = []
        for mod_id in remaining_mods:
            if mod_id in force_download:
                mods_to_download.append(mod_id)
                continue
            if not await self._existence_checker.check_mod_exists(
                mod_id, library_paths
            ):
                mods_to_download.append(mod_id)
                continue

            # Detect an interrupted download: leftover temporary files or
            # folders under the mod directory mean the content is partial.
            # Remove the partial directory so the mod is re-downloaded instead
            # of being reported as already present.
            mod_path = await self._existence_checker.resolve_existing_mod_path(
                mod_id, library_paths
            )
            if (
                mod_path is not None
                and await asyncio.to_thread(
                    self._has_interrupted_download_residue, mod_path
                )
                and not await asyncio.to_thread(self._has_addons_pbo, mod_path)
            ):
                logger.warning(
                    "Interrupted download residue detected for mod %s; "
                    "removing partial directory for re-download",
                    mod_id,
                )
                await asyncio.to_thread(shutil.rmtree, mod_path, ignore_errors=True)
                mods_to_download.append(mod_id)
                continue

            already_present.append(mod_id)

        await self._check_present_mod_structures(
            already_present, library_paths, structure_issue_callback
        )
        return mods_to_download, already_present

    async def _remove_outdated_mod(
        self, mod_id: str, library_paths: list[Path]
    ) -> None:
        """Delete the on-disk copy of a mod that must be re-downloaded.

        Outdated mods keep their previous version on disk; removing it
        before triggering the Steam download prevents the monitor from
        validating stale files against the new expected size and
        reporting a spurious integrity failure.

        Args:
            mod_id: Mod forced to download.
            library_paths: Steam library paths to search.

        """
        mod_path = await self._existence_checker.resolve_existing_mod_path(
            mod_id, library_paths
        )
        if mod_path is None:
            return
        try:
            await asyncio.to_thread(shutil.rmtree, mod_path)
        except OSError as e:
            logger.error(
                f"\u274c Failed to remove outdated mod directory {mod_path}: {e}"
            )
            return
        logger.info(
            f"\U0001f5d1\ufe0f Removed outdated directory of mod {mod_id} " "for update"
        )
        if self._acf_manager is not None:
            for _attempt in range(3):
                try:
                    await asyncio.to_thread(
                        self._acf_manager.remove_mods_from_acf_only,
                        [mod_id],
                        library_paths,
                    )
                    break
                except (OSError, RuntimeError, TypeError, ValueError) as e:
                    logger.warning(
                        "ACF cleanup attempt %d/3 failed for mod %s: %s",
                        _attempt + 1,
                        mod_id,
                        e,
                    )
                    if _attempt < 2:
                        await asyncio.sleep(0.5)
                    else:
                        logger.error(
                            "Could not remove mod %s from the ACF file after 3 attempts",
                            mod_id,
                        )

    @staticmethod
    def _has_interrupted_download_residue(mod_path: Path) -> bool:
        """Tell whether a mod directory holds leftovers of an interrupted download.

        Only unambiguous download artifacts are matched: generic names such
        as ``.tmp`` or ``temp`` may legitimately appear inside a mod, while
        ``.part``/``.crdownload``/``downloading``/``partial`` are produced by
        download clients and never shipped by a workshop mod.

        Args:
            mod_path: Directory of the mod on disk.

        Returns:
            True when a download artifact is found.

        """
        temp_suffixes = {".part", ".crdownload", ".download"}
        temp_dir_names = {"downloading", "partial"}
        try:
            for entry in mod_path.rglob("*"):
                if entry.is_file() and entry.suffix.lower() in temp_suffixes:
                    return True
                if entry.is_dir() and entry.name.lower() in temp_dir_names:
                    return True
        except (OSError, TypeError):
            return False
        return False

    @staticmethod
    def _has_addons_pbo(mod_path: Path) -> bool:
        """Tell whether the mod directory contains at least one addons PBO.

        A completed DayZ mod ships ``.pbo`` files under an ``addons``
        directory; an interrupted download usually leaves the payload
        incomplete. Used as a guard so download artifacts found inside an
        otherwise valid mod do not trigger a re-download loop.

        Args:
            mod_path: Directory of the mod on disk.

        Returns:
            True when an ``addons/*.pbo`` file exists.

        """
        try:
            for pbo_path in mod_path.rglob("*.pbo"):
                if pbo_path.is_file() and any(
                    part.lower() == "addons" for part in pbo_path.parent.parts
                ):
                    return True
        except OSError:
            return False
        return False

    async def _check_present_mod_structures(
        self,
        mod_ids: list[str],
        library_paths: list[Path],
        on_issues: Callable[[str, list[str]], None] | None,
    ) -> None:
        """Warn about already-installed mods whose on-disk structure looks wrong.

        The check is advisory only: a mod with structure issues is still
        reported as present, mirroring the post-download behaviour where
        structure problems produce a warning rather than a failure.

        Args:
            mod_ids: Mods classified as already present.
            library_paths: Steam library paths.
            on_issues: Optional callback receiving ``(mod_id, issues)``.

        """
        for mod_id in mod_ids:
            try:
                mod_path = await self._existence_checker.resolve_existing_mod_path(
                    mod_id, library_paths
                )
                if mod_path is None:
                    continue
                is_valid, issues = await asyncio.to_thread(
                    self._validator.validate_structure, mod_path
                )
            except (OSError, RuntimeError, ValueError, TypeError) as e:
                logger.debug(
                    "Structure check skipped for present mod %s: %s", mod_id, e
                )
                continue
            if not is_valid and issues and on_issues is not None:
                on_issues(mod_id, issues)

    async def _check_disk_space_for_download(
        self,
        mod_ids: list[str],
        mod_sizes: dict[str, int],
        status_callback: Callable[[str], None] | None,
    ) -> bool:
        """Check sufficient disk space before triggering downloads."""
        required_space = int(sum(mod_sizes.values()) * DISK_SPACE_SAFETY_MARGIN)
        if required_space <= 0:
            return True

        library_paths = await self._path_resolver.get_library_paths()
        if not library_paths:
            logger.warning("No library paths found for disk space check")
            return True

        # Steam writes workshop content into the library hosting the game;
        # probe each library on its steamapps filesystem and keep the one the
        # game is installed in, or the roomiest candidate as fallback.
        probe_paths: list[Path] = []
        for lib_path in library_paths:
            workshop_path = lib_path / "steamapps" / "workshop"
            probe = workshop_path if workshop_path.exists() else lib_path / "steamapps"
            if probe.exists():
                probe_paths.append(probe)

        if not probe_paths:
            logger.warning("Workshop path not found for disk space check")
            return True

        game_library = next(
            (
                lib_path
                for lib_path in library_paths
                if (lib_path / "steamapps" / "common" / "DayZ").exists()
            ),
            None,
        )
        if game_library is not None:
            game_probe = game_library / "steamapps"
            if game_probe.exists():
                probe_paths = [game_probe]
        else:
            try:
                probe_paths = [
                    max(probe_paths, key=lambda p: shutil.disk_usage(p).free)
                ]
            except OSError:
                probe_paths = probe_paths[:1]

        try:
            usage = shutil.disk_usage(probe_paths[0])
        except OSError as e:
            logger.warning("Could not check disk space: %s", e)
            return True

        if usage.free < required_space:
            if status_callback:
                status_callback(
                    _(
                        "\u26a0\ufe0f Insufficient disk space: "
                        "{:.1f} GB required, {:.1f} GB free"
                    ).format(required_space / (1024**3), usage.free / (1024**3))
                )
            return False

        return True
