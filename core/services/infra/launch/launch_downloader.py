"""Game Launch Downloader - Mod download management.

This module handles mod downloading for game launch:
- Download missing and outdated mods
- Progress tracking and timeout management
- Error handling and retry logic
"""

import asyncio
from collections.abc import Callable
from typing import Any, cast

from core.config.app_config import TimeoutConfig
from core.i18n import _
from core.services.infra.launch.game_launch_models import GameLaunchResult
from core.types.mod_progress import ModDownloadPhase, ModProgress
from core.utils.safe_logging import get_safe_logger

logger = get_safe_logger(__name__)


class LaunchDownloader:
    """Handle mod downloading for game launch."""

    def __init__(
        self,
        steam_service: Any,
        workshop_mod_downloader: Any,
    ):
        """Initialize the LaunchDownloader."""
        self.steam_service = steam_service
        self.workshop_mod_downloader = workshop_mod_downloader

    async def download_mods(
        self,
        mod_ids: list[str],
        mod_progress_callback: Callable[[ModProgress], None] | None = None,
        outdated_mods: list[str] | None = None,
        cancellation_token: Any | None = None,
    ) -> GameLaunchResult:
        """Download mods using WorkshopModDownloader."""
        total = len(mod_ids)
        completed = 0
        failed = 0
        downloaded_mods: list[str] = []
        downloaded_size: int = 0
        counted_size_ids: set[str] = set()

        if not mod_ids:
            return GameLaunchResult(True, _("No mods required"))

        if not self.workshop_mod_downloader:
            logger.error("WorkshopModDownloader not available")
            return GameLaunchResult(False, _("Mod downloader not available"))

        if not self.steam_service:
            logger.error("Steam service not available")
            return GameLaunchResult(False, _("Steam service not available"))

        try:
            steam_library_paths = await self.steam_service.get_steam_library_paths()
            workshop_base_path = await self.steam_service.find_workshop_base_path(
                steam_library_paths
            )
        except (OSError, RuntimeError, TimeoutError, ValueError) as e:
            logger.error(f"Error resolving Steam workshop path: {e}")
            return GameLaunchResult(False, _("Workshop path not available"))
        if not workshop_base_path:
            logger.error("Could not find workshop directory")
            return GameLaunchResult(False, _("Workshop path not available"))

        def progress_wrapper(progress: ModProgress) -> None:
            nonlocal completed, failed, downloaded_size
            if mod_progress_callback:
                mod_progress_callback(progress)
            if progress.phase == ModDownloadPhase.COMPLETED:
                completed += 1
                if progress.mod_id not in downloaded_mods:
                    downloaded_mods.append(progress.mod_id)
                # The coordinator may emit COMPLETED more than once per
                # mod; count its size only on the first completion.
                if progress.mod_id not in counted_size_ids:
                    counted_size_ids.add(progress.mod_id)
                    downloaded_size += progress.total if progress.total > 0 else 0
            elif progress.phase in (
                ModDownloadPhase.FAILED,
                ModDownloadPhase.INTEGRITY_ERROR,
            ):
                failed += 1

        # The coordinator applies its own size-based budget
        # (TimeoutConfig.calculate_timeout_from_total_size) and returns the
        # mods it managed to download.  This outer guard must not preempt that
        # budget, otherwise a single large mod is aborted after 5 minutes
        # while its computed budget is far longer.
        timeout_value = TimeoutConfig.MOD_DOWNLOAD_MAXIMUM

        try:
            logger.info(
                f"Starting download of {total} mods with safety net timeout "
                f"{timeout_value:.1f}s ({timeout_value / 60:.1f} min)..."
            )

            async def download_task() -> list[str]:
                """Async download task that runs in thread pool."""
                if self.workshop_mod_downloader:
                    result = await self.workshop_mod_downloader.download_mods(
                        mod_ids=mod_ids,
                        mod_progress_callback=progress_wrapper,
                        cancellation_token=cancellation_token,
                        outdated_mods=outdated_mods,
                    )
                    return cast(list[str], result)
                return []

            try:
                downloaded = await asyncio.wait_for(
                    download_task(), timeout=timeout_value
                )
            except TimeoutError:
                logger.error(f"Download timeout after {timeout_value}s")
                return GameLaunchResult(
                    False,
                    _(
                        "Download timeout after {:.1f} minutes - Try launching again"
                    ).format(timeout_value / 60),
                )

            if downloaded and set(downloaded) >= set(mod_ids):
                logger.info(f"Successfully downloaded {len(downloaded)} mods")
                return GameLaunchResult(
                    True,
                    _("Downloaded {} mods").format(len(downloaded)),
                    downloaded_mods=downloaded,
                    downloaded_size=downloaded_size,
                )
            else:
                failed_mods = sorted(set(mod_ids) - set(downloaded))
                logger.error(
                    f"Partial download failure: {len(failed_mods)} of {total} "
                    f"mods not available: {failed_mods}"
                )
                return GameLaunchResult(
                    False,
                    _("Only {}/{} mods downloaded. Missing: {}").format(
                        len(downloaded), total, failed_mods
                    ),
                    downloaded_mods=downloaded,
                    downloaded_size=downloaded_size,
                )

        except (
            OSError,
            RuntimeError,
            TimeoutError,
            ValueError,
            KeyError,
            TypeError,
            AttributeError,
        ) as e:
            logger.error(f"Error during mod download: {e}")
            if "timed out" in str(e).lower():
                return GameLaunchResult(
                    False,
                    _(
                        "Download timeout after {:.1f} minutes - Try launching again"
                    ).format(timeout_value / 60),
                )
            return GameLaunchResult(False, _("Download failed: {}").format(e))
