"""Monitoring retry mixin for DownloadCoordinator.

Owns the post-trigger monitoring pass: watching the download monitor,
detecting the *silent-trigger* condition (Steam never created temporary
download folders for a mod) and re-issuing the trigger for stalled mods.
"""

from __future__ import annotations

import asyncio
import time
from collections.abc import Callable
from pathlib import Path
from typing import TYPE_CHECKING, Any

from core.config.app_config import TimeoutConfig
from core.i18n import _
from core.interfaces.download_interfaces import IDownloadMonitor
from core.interfaces.steam_interfaces import ISteamIntegrationService
from core.types.mod_progress import ModProgress
from core.utils.cancellation import CancellationToken, sleep_with_cancellation
from core.utils.safe_logging import get_safe_logger

if TYPE_CHECKING:
    from core.services.mods.download.validation_service import ValidationService

logger = get_safe_logger(__name__)


class DownloadMonitoringMixin:
    """Download monitoring with silent-trigger detection and retry."""

    _download_monitor: IDownloadMonitor
    _validator: ValidationService
    _steam_integration: ISteamIntegrationService | None
    _trigger_downloads: Callable[..., Any]

    async def _monitor_with_retry(
        self,
        mods_to_monitor: list[str],
        library_paths: list[Path],
        mod_sizes: dict[str, int],
        status_callback: Callable[[str], None] | None,
        mod_progress_callback: Callable[[ModProgress], None] | None,
        cancellation_token: CancellationToken | None,
        deadline: float | None = None,
        triggered_at: dict[str, float] | None = None,
    ) -> list[str]:
        """Monitor downloads, retrying the trigger for any incomplete mods.

        After the initial monitoring pass, any mods that did not complete are
        checked for the *silent-trigger* condition — i.e., Steam never created
        temporary download folders for them, meaning the ``steam://`` URL was
        not processed.  When this is detected, the trigger is re-issued for the
        stalled mods and monitoring resumes.

        This guards against the scenario where Steam had just started and was
        not yet ready to process protocol URLs, or where multiple simultaneous
        URLs caused some to be dropped.

        Args:
            mods_to_monitor: Mods whose download is monitored.
            library_paths: Steam library paths.
            mod_sizes: Expected sizes per mod ID.
            status_callback: General status callback.
            mod_progress_callback: Per-mod progress callback.
            cancellation_token: Optional cancellation token.
            deadline: Absolute timestamp after which the session must stop.
            triggered_at: Timestamp of the trigger of each monitored mod, used
                to apply the silent-trigger grace period.

        Returns:
            The mod IDs that completed during the session.

        """
        downloaded = await self._download_monitor.monitor_downloads(
            mods_to_monitor,
            library_paths,
            mod_sizes,
            status_callback,
            mod_progress_callback,
            cancellation_token,
            deadline,
        )

        incomplete_mods = [m for m in mods_to_monitor if m not in downloaded]
        if not incomplete_mods:
            return downloaded

        stalled_mods = list(incomplete_mods)
        if self._steam_integration is not None:
            logger.warning(
                "Download monitor detected %d/%d mods not completed. "
                "Checking for silent-trigger condition on: %s",
                len(incomplete_mods),
                len(mods_to_monitor),
                stalled_mods,
            )

            eligible_mods = self._filter_silent_trigger_candidates(
                stalled_mods, triggered_at
            )
            if not eligible_mods:
                logger.info(
                    "Mods %s were triggered less than %ss ago — "
                    "waiting before checking the silent-trigger condition.",
                    stalled_mods,
                    TimeoutConfig.SILENT_TRIGGER_GRACE_PERIOD,
                )
                return downloaded

            silent_mods = await self._detect_silent_trigger_mods(
                eligible_mods, library_paths
            )

            if not silent_mods:
                logger.info(
                    "Incomplete mods %s appear to be genuinely downloading, "
                    "no re-trigger needed.",
                    stalled_mods,
                )
            else:
                if status_callback:
                    status_callback(
                        _(
                            "Re-triggering {} mod(s) with no download activity: {}"
                        ).format(len(silent_mods), silent_mods)
                    )
                logger.warning(
                    "Silent-trigger detected for mods %s — "
                    "re-issuing download URLs.",
                    silent_mods,
                )
                await sleep_with_cancellation(
                    TimeoutConfig.STEAM_TRIGGER_RETRY_DELAY,
                    cancellation_token,
                )
                if cancellation_token and cancellation_token.is_cancelled:
                    return downloaded

                await self._trigger_downloads(
                    silent_mods, status_callback, cancellation_token
                )

                retry_downloaded = await self._download_monitor.monitor_downloads(
                    silent_mods,
                    library_paths,
                    mod_sizes,
                    status_callback,
                    mod_progress_callback,
                    cancellation_token,
                    deadline,
                )
                downloaded = list(dict.fromkeys(downloaded + retry_downloaded))
                logger.info(
                    "Retry completed for stalled mods: %d/%d completed "
                    "(total: %d/%d).",
                    len(retry_downloaded),
                    len(silent_mods),
                    len(downloaded),
                    len(mods_to_monitor),
                )

                still_stalled = [m for m in silent_mods if m not in retry_downloaded]
                if still_stalled:
                    guidance = _(
                        "\n\n\u26a0\ufe0e The following mods still have not "
                        "started downloading: {}.\n"
                        "This may indicate that Steam is displaying an "
                        "account selection screen. Please select your Steam "
                        "account in the Steam client window, then "
                        "re-trigger the download."
                    ).format(", ".join(still_stalled))
                    if status_callback:
                        status_callback(guidance)
                    logger.warning(
                        "Mods %s still not downloading after retry — "
                        "user may need to select Steam account.",
                        still_stalled,
                    )

        return downloaded

    @staticmethod
    def _filter_silent_trigger_candidates(
        stalled_mods: list[str],
        triggered_at: dict[str, float] | None,
    ) -> list[str]:
        """Keep the stalled mods that were triggered long enough ago.

        Steam may need several seconds to create the temporary download
        folders.  Concluding that a mod was silently triggered before that
        delay elapsed would re-issue a download URL that Steam is already
        processing.

        Args:
            stalled_mods: Mods that did not complete during the session.
            triggered_at: Timestamp of the trigger of each monitored mod.

        Returns:
            The mods that may be checked for the silent-trigger condition.

        """
        if not triggered_at:
            return list(stalled_mods)

        now = time.time()
        grace = TimeoutConfig.SILENT_TRIGGER_GRACE_PERIOD
        return [
            mod_id
            for mod_id in stalled_mods
            if now - triggered_at.get(mod_id, now) >= grace
        ]

    async def _detect_silent_trigger_mods(
        self,
        mod_ids: list[str],
        library_paths: list[Path],
    ) -> list[str]:
        """Detect mods stuck in the silent-trigger condition.

        A mod is considered *silently triggered* if, after the initial trigger
        and monitoring pass, no temporary download folders exist anywhere in
        the known Steam library paths.  This indicates the ``steam://`` URL
        was not processed by the Steam client.

        Args:
            mod_ids: Mods to check
            library_paths: Known Steam library paths

        Returns:
            List of mod IDs with no temp folders (silent-trigger condition)
        """
        silent_mods: list[str] = []
        for mod_id in mod_ids:
            temp_progress = await asyncio.to_thread(
                self._validator.get_download_progress_from_temp_folders,
                mod_id,
                library_paths,
                1,
                self._validator.app_id,
            )
            if temp_progress is None:
                silent_mods.append(mod_id)
                logger.debug(
                    "Mod %s: no temp folders — silent-trigger condition",
                    mod_id,
                )
            else:
                logger.debug(
                    "Mod %s: temp folder activity detected (%s), "
                    "not a silent trigger",
                    mod_id,
                    temp_progress,
                )
        return silent_mods
