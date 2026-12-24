"""Cleanup section for ModBusinessLogicService.

This module owns mod folder cleanup, orphan folder removal, and the
high-level unused-mods cleanup workflow.
"""

from __future__ import annotations

import asyncio
import inspect
import os
import shutil
import time
from collections.abc import Callable
from pathlib import Path
from typing import TYPE_CHECKING, Any

from core.utils.mod_id_rules import is_ascii_digit_mod_id
from core.utils.safe_logging import get_safe_logger

if TYPE_CHECKING:
    from core.services.mods.mod_business_logic_service.main import (
        ModBusinessLogicService,
    )

logger = get_safe_logger(__name__)


def _list_mod_dirs(content_dir: Path) -> list[tuple[str, Path]]:
    """List ``(name, path)`` pairs for real directories under ``content_dir``.

    Runs on a worker thread via ``asyncio.to_thread``.
    """
    with os.scandir(content_dir) as it:
        return [
            (entry.name, Path(entry.path))
            for entry in it
            if entry.is_dir(follow_symlinks=False)
        ]


class CleanupSection:
    """Mod folder cleanup and orphan removal logic."""

    def __init__(self, parent: ModBusinessLogicService) -> None:
        """Initialize the cleanup section.

        Args:
            parent: The owning ModBusinessLogicService.

        """
        self.parent = parent

    async def _is_steam_running(self) -> bool:
        """Report whether the Steam client is currently running.

        Returns:
            True when the Steam process is detected, False when it is not
            running or when the check is unavailable.
        """
        parent = self.parent
        steam_integration = getattr(parent, "steam_integration", None)
        if steam_integration is None:
            return False
        try:
            result = steam_integration.is_steam_running()
            if inspect.isawaitable(result):
                result = await result
            return bool(result)
        except (AttributeError, RuntimeError, OSError, ValueError) as e:
            logger.warning("Could not check whether Steam is running: %s", e)
            return False

    async def _unsubscribe_from_steam(
        self,
        mod_ids: set[str],
        results: dict[str, Any],
        progress_callback: Callable[[int, int], None] | None = None,
    ) -> None:
        """Remove unused mods from the Steam account itself.

        Without this server-side unsubscription the Steam client keeps the
        items subscribed and re-downloads them during game file
        verification.

        Args:
            mod_ids: Unused mod IDs to unsubscribe from.
            results: Cleanup results dict updated in place with the
                "unsubscribed" and "unsubscribe_failed" keys.
            progress_callback: Optional callback invoked as (done, total).

        """
        parent = self.parent
        workshop_client = getattr(parent, "_workshop_api_client", None)
        if workshop_client is None:
            logger.info(
                "No workshop API client: skipping Steam-side unsubscription "
                f"for {len(mod_ids)} mod(s)"
            )
            return

        try:
            report = await workshop_client.unsubscribe_mods(
                list(mod_ids), progress_callback
            )
        except (OSError, RuntimeError, ConnectionError) as e:
            logger.error(f"Steam-side unsubscription failed: {e}")
            return

        unsubscribed = report.get("unsubscribed", [])
        failed = report.get("failed", {})
        results["unsubscribed"] = unsubscribed
        results["unsubscribe_failed"] = failed
        logger.info(
            "Steam-side unsubscription: "
            f"{len(unsubscribed)} ok, {len(failed)} failed, "
            f"{len(report.get('skipped', []))} skipped"
        )

    async def cleanup_mod_folders(
        self,
        mod_ids: set[str],
        acf_manager: Any,
        results: dict[str, Any],
    ) -> dict[str, Any]:
        """Clean up mod folders from disk.

        Args:
            mod_ids: Set of mod IDs to clean up
            acf_manager: ACFManager instance for cleanup operations
            results: Dictionary to store cleanup results

        Returns:
            Updated results dictionary with cleanup information

        """
        parent = self.parent
        steam_library_paths = await parent.steam_integration.get_steam_library_paths()
        steam_library_paths_list = (
            list(steam_library_paths) if steam_library_paths else []
        )

        for mod_id in mod_ids:
            if not is_ascii_digit_mod_id(mod_id):
                logger.warning(
                    "Skipping mod with unsafe ID for folder cleanup: %r", mod_id
                )
        mod_ids = {mod_id for mod_id in mod_ids if is_ascii_digit_mod_id(mod_id)}

        mod_sizes: dict[str, int] = {}
        for mod_id in mod_ids:
            for library_path in steam_library_paths:
                mod_path = (
                    library_path
                    / "steamapps"
                    / "workshop"
                    / "content"
                    / parent._game_app_id
                    / mod_id
                )
                if mod_path.exists() and mod_path.is_dir():
                    mod_sizes[mod_id] = await asyncio.to_thread(
                        parent._calculate_folder_size, mod_path
                    )
                    break

        removal_ok = await asyncio.to_thread(
            acf_manager.remove_mods_from_acf_only,
            list(mod_ids),
            steam_library_paths_list,
        )

        for mod_id in mod_ids:
            for library_path in steam_library_paths:
                mod_path = (
                    library_path
                    / "steamapps"
                    / "workshop"
                    / "content"
                    / parent._game_app_id
                    / mod_id
                )
                if mod_path.exists() and mod_path.is_dir():
                    logger.debug(
                        "Deleting leftover mod folder for %s (was not removed by unsubscribe)",
                        mod_id,
                    )
                    try:
                        deleted = await asyncio.to_thread(
                            acf_manager.delete_mod_folder_with_retry, mod_path, mod_id
                        )
                        if not deleted:
                            logger.warning(
                                "Leftover folder for %s could not be deleted: %s",
                                mod_id,
                                mod_path,
                            )
                    except (
                        AttributeError,
                        RuntimeError,
                        OSError,
                        ValueError,
                        TypeError,
                    ) as e:
                        logger.warning(
                            "Failed to delete leftover folder for %s: %s", mod_id, e
                        )

        if removal_ok:
            results["cleaned_mods"] = list(mod_ids)
        else:
            results["failed_deletions"] = list(mod_ids)
            logger.error(
                f"Failed to remove {len(mod_ids)} mods from ACF (queue timeout or validation failed)"
            )

        results["total_cleaned"] = len(results.get("cleaned_mods", []))
        results["bytes_freed"] = sum(mod_sizes.values())
        results["mod_details"] = [
            {"mod_id": mod_id, "size": mod_sizes.get(mod_id, 0)}
            for mod_id in results.get("cleaned_mods", [])
        ]

        logger.info(f"\u2705 Cleaned up {results['total_cleaned']} unused mods")
        return results

    async def cleanup_orphan_folders(
        self, installed_mod_ids: set[str]
    ) -> dict[str, Any]:
        """Clean up orphan mod folders not tracked in ACF or dependencies.

        Args:
            installed_mod_ids: Set of mod IDs detected as installed from ACF

        Returns:
            Dict with cleanup results:
                'orphan_cleaned': number of orphan folders removed
                'orphan_freed': bytes freed
                'orphan_mods': list of orphan mod IDs removed

        """
        parent = self.parent
        orphan_results: dict[str, Any] = {
            "orphan_cleaned": 0,
            "orphan_freed": 0,
            "orphan_mods": [],
        }

        try:
            # Scan every Steam library, not only the primary install:
            # orphan folders can live in any library's workshop content dir.
            library_paths: list[Path] = []
            steam_library_paths = (
                await parent.steam_integration.get_steam_library_paths()
            )
            if steam_library_paths:
                library_paths = list(steam_library_paths)
            steam_path = await parent.steam_integration.find_steam_path()
            if steam_path and steam_path not in library_paths:
                library_paths.append(steam_path)

            if not library_paths:
                return orphan_results

            required_report = await parent.get_required_mods_report()
            if not required_report.is_complete:
                logger.error(
                    "Required mods report is incomplete "
                    f"(unresolved favorite servers: {required_report.unresolved_servers}); "
                    "skipping orphan folder cleanup to avoid deleting required mods"
                )
                return orphan_results
            required_mod_ids = required_report.mod_ids

            for library_path in library_paths:
                content_dir = (
                    library_path
                    / "steamapps"
                    / "workshop"
                    / "content"
                    / parent._game_app_id
                )
                if not content_dir.exists():
                    continue

                # Scandir, size measurement and rmtree are blocking I/O: keep
                # them off the event loop so large mods cannot stall other tasks.
                entries = await asyncio.to_thread(_list_mod_dirs, content_dir)

                for mod_id, mod_path in entries:
                    if mod_id in installed_mod_ids or mod_id in required_mod_ids:
                        continue

                    size = await asyncio.to_thread(
                        parent._calculate_folder_size, mod_path
                    )
                    try:
                        await asyncio.to_thread(shutil.rmtree, mod_path)
                        orphan_results["orphan_cleaned"] += 1
                        orphan_results["orphan_freed"] += size
                        if mod_id not in orphan_results["orphan_mods"]:
                            orphan_results["orphan_mods"].append(mod_id)
                        logger.debug(
                            "Removed orphan mod folder: %s (%s)", mod_id, mod_path
                        )
                    except OSError as e:
                        logger.warning(
                            "Failed to remove orphan mod folder %s: %s", mod_id, e
                        )

            if orphan_results["orphan_cleaned"] > 0:
                logger.info(
                    "\U0001f9f9 Removed %d orphan mod folders, freed %.1f MB",
                    orphan_results["orphan_cleaned"],
                    orphan_results["orphan_freed"] / 1024 / 1024,
                )

        except (OSError, RuntimeError) as e:
            logger.error(f"Error during orphan folder cleanup: {e}")

        return orphan_results

    def calculate_folder_size(self, folder_path: Path) -> int:
        """Calculate the total size of a folder in bytes.

        Args:
            folder_path: Path to the folder

        Returns:
            Total size in bytes

        """
        total_size = 0
        try:
            for entry in os.scandir(folder_path):
                if entry.is_file(follow_symlinks=False):
                    total_size += entry.stat().st_size
                elif entry.is_dir(follow_symlinks=False):
                    total_size += self.calculate_folder_size(Path(entry.path))
        except (OSError, PermissionError):
            pass
        return total_size

    async def _cold_path_mods_to_clean(
        self,
        required_mod_ids: set[str],
        unused_mod_ids: set[str],
    ) -> set[str]:
        """Resolve which unused mods must be cleaned.

        Mods present in the required dependencies are preserved; every
        other unused mod is scheduled for cleanup.
        """
        try:
            dep_resolver = self.parent._mod_dependency_resolver
            if dep_resolver is None:
                logger.debug(
                    "mod_dependency_resolver not injected, "
                    "proceeding without dependency filtering"
                )
                return set(unused_mod_ids)
            required_deps = await dep_resolver.get_mod_dependencies_async(
                list(required_mod_ids)
            )
            return {mod_id for mod_id in unused_mod_ids if mod_id not in required_deps}
        except (
            AttributeError,
            RuntimeError,
            OSError,
            ValueError,
            TypeError,
        ) as e:
            logger.debug(
                f"Dependency check failed, proceeding with all unused mods: {e}"
            )
            return set(unused_mod_ids)

    async def cleanup_unused_mods(
        self,
        acf_manager: Any | None = None,
        unused_mod_ids: set[str] | None = None,
        progress_callback: Callable[[int, int], None] | None = None,
    ) -> dict[str, Any]:
        """Automatically clean up unused mods (mods not required by favorites).

        Args:
            acf_manager: Optional ACFManager instance for cleanup operations.
            unused_mod_ids: Optional pre-computed set of unused mod IDs. When
                provided, the installed/required mods are NOT re-fetched and
                dependency resolution is skipped — the caller (typically the
                GUI dialog) has already done this work and we trust its set.
                This avoids a duplicate ``get_required_mod_ids`` + dependency
                resolution that previously ran for every "Clean Unused Mods"
                confirmation.
            progress_callback: Optional callback invoked as (done, total)
                while mods are unsubscribed from Steam.

        Returns:
            Dict with cleanup results.

        """
        parent = self.parent
        start_time = time.time()
        results: dict[str, Any] = {
            "cleaned_mods": [],
            "failed_deletions": [],
            "total_cleaned": 0,
            "bytes_freed": 0,
        }
        installed_mod_ids: set[str] = set()

        try:
            if acf_manager is None:
                acf_manager = parent._acf_manager
            if acf_manager is None:
                logger.debug(
                    "acf_manager not injected, cleanup will not remove ACF entries"
                )

            if unused_mod_ids is None:
                # Cold path: caller didn't pre-compute, do the full pipeline.
                installed_mod_ids = await parent.get_installed_mod_ids()
                if not installed_mod_ids:
                    logger.info("No installed mods found. No cleanup needed.")
                    return results

                required_report = await parent.get_required_mods_report()
                if not required_report.is_complete:
                    logger.error(
                        "Required mods report is incomplete "
                        "(unresolved favorite servers: "
                        f"{required_report.unresolved_servers}); "
                        "aborting unused-mod cleanup to avoid deleting "
                        "required mods"
                    )
                    return results
                required_mod_ids = required_report.mod_ids

                logger.info(
                    f"Cleanup check: {len(installed_mod_ids)} installed, "
                    f"{len(required_mod_ids)} required"
                )

                unused_mod_ids = await parent.get_unused_mod_ids(
                    installed_mod_ids, required_mod_ids
                )

                logger.info(
                    f"Found {len(unused_mod_ids)} unused mods: {unused_mod_ids}"
                )

                if not unused_mod_ids:
                    logger.info("No unused mods found. No cleanup needed.")
                    return results

                mods_to_clean = await self._cold_path_mods_to_clean(
                    required_mod_ids, unused_mod_ids
                )
                preserved_as_dependencies = unused_mod_ids - mods_to_clean

                if preserved_as_dependencies:
                    logger.info(
                        f"Preserved {len(preserved_as_dependencies)} mods as dependencies: "
                        f"{sorted([str(m) for m in preserved_as_dependencies])}"
                    )

                if not mods_to_clean:
                    logger.info(
                        "No unused mods to clean (all are dependencies or not on Workshop)."
                    )
                    return results

                mods_to_clean_for_cleanup = mods_to_clean
            else:
                # Hot path: caller already computed the unused set and ran the
                # dependency check. Trust the input and skip the second
                # ``get_installed_mod_ids`` + ``get_required_mod_ids`` round.
                installed_mod_ids = await parent.get_installed_mod_ids()
                logger.info(
                    f"Cleanup using pre-computed set: {len(unused_mod_ids)} mods"
                )
                mods_to_clean_for_cleanup = set(unused_mod_ids)

            if not mods_to_clean_for_cleanup:
                logger.info("No unused mods to clean (caller-provided set was empty).")
                return results

            logger.info(
                f"Will clean up {len(mods_to_clean_for_cleanup)} unused mods: "
                f"{sorted([str(mod_id) for mod_id in mods_to_clean_for_cleanup])}"
            )

            await self._unsubscribe_from_steam(
                mods_to_clean_for_cleanup, results, progress_callback
            )

            if await self._is_steam_running():
                results["steam_running"] = True
                logger.warning(
                    "Steam client is running: it keeps the workshop subscription "
                    "files in memory and would overwrite local edits, so the "
                    "local cleanup was skipped. "
                    "Close Steam and run the cleanup again to finish."
                )
            elif acf_manager:
                results = await parent._cleanup_mod_folders(
                    mods_to_clean_for_cleanup, acf_manager, results
                )
                total_bytes_freed = sum(
                    mod_info.get("size", 0)
                    for mod_info in results.get("mod_details", [])
                )
                results["bytes_freed"] = total_bytes_freed

                if results["total_cleaned"] > 0:
                    size_mb = total_bytes_freed / 1024 / 1024
                    logger.info(
                        f"\U0001f9f9 Freed {size_mb:.1f} MB from {results['total_cleaned']} unused mods"
                    )
            else:
                logger.warning(
                    "ACFManager not provided. Unused mods identified but not cleaned up."
                )

        except (OSError, RuntimeError, ValueError) as e:
            logger.error(f"Error during unused mod cleanup: {e}")

        duration = time.time() - start_time
        unsubscribed = len(results.get("unsubscribed", []))
        unsubscribe_failed = len(results.get("unsubscribe_failed", {}))
        steam_running = results.get("steam_running", False)

        summary = (
            f"Steam unsubscription: {unsubscribed} ok"
            + (f", {unsubscribe_failed} failed" if unsubscribe_failed else "")
            + f" | local cleanup: {results['total_cleaned']} mods"
            + (" (skipped, Steam was running)" if steam_running else "")
        )

        if duration > 1.0:
            logger.warning(
                f"\u26a0\ufe0f Slow unused mod cleanup: {duration:.2f}s | {summary}"
            )
        else:
            logger.debug(
                f"\u2705 Unused mod cleanup completed in {duration:.2f}s | {summary}"
            )

        if steam_running:
            # Orphan folders live in the same workshop content dir: deleting
            # them while Steam runs carries the same overwrite risk that
            # skipped the local cleanup above.
            orphan_results: dict[str, Any] = {
                "orphan_cleaned": 0,
                "orphan_freed": 0,
                "orphan_mods": [],
            }
        else:
            orphan_results = await parent._cleanup_orphan_folders(installed_mod_ids)
        results["orphan_cleaned"] = orphan_results["orphan_cleaned"]
        results["orphan_freed"] = orphan_results["orphan_freed"]
        if orphan_results["orphan_cleaned"] > 0:
            results["bytes_freed"] += orphan_results["orphan_freed"]
            results["total_cleaned"] += orphan_results["orphan_cleaned"]
            results["cleaned_mods"].extend(orphan_results["orphan_mods"])

        if results["total_cleaned"] > 0:
            from core.utils.cache_events import CacheEvents

            CacheEvents.unused_mods_cleaned.emit_sync()
            logger.info(
                f"\u2705 Cleaned up {results['total_cleaned']} unused mods total"
            )

        return results
