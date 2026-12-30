"""Download Coordinator Service Module.

This service orchestrates the mod download workflow: validation, triggering,
monitoring, and retry logic. It coordinates specialized services (trigger,
monitor, validator, timeout manager) to provide a clean, testable interface.

Classes:
    DownloadCoordinator: Main orchestrator implementing IModDownloader.

Note:
    All heavy lifting is delegated to specialized services so this module
    remains a thin coordination layer. Feature groups live in sibling mixin
    modules: coordinator_preparation, coordinator_steam_trigger,
    coordinator_monitoring and coordinator_freshness.

"""

import asyncio
import inspect
import time
from collections.abc import Callable
from pathlib import Path
from typing import TYPE_CHECKING, Any, cast

from core.config.app_config import TimeoutConfig
from core.i18n import _
from core.interfaces.download_interfaces import (
    IDownloadMonitor,
    IDownloadTrigger,
    IModExistenceChecker,
    IPathResolver,
)
from core.interfaces.mod_interfaces import (
    IACFManager,
    IModDownloader,
    IModMetadataProvider,
)
from core.interfaces.steam_interfaces import ISteamIntegrationService
from core.interfaces.steam_interfaces_async import IWorkshopAPIClientAsync
from core.services.mods.download.coordinator_freshness import (
    DownloadFreshnessMixin,
)
from core.services.mods.download.coordinator_monitoring import (
    DownloadMonitoringMixin,
)
from core.services.mods.download.coordinator_preparation import (
    DownloadPreparationMixin,
)
from core.services.mods.download.coordinator_steam_trigger import (
    SteamTriggerMixin,
)
from core.services.mods.download.validation_service import ValidationService
from core.types.mod_download_status import ModDownloadStatus
from core.types.mod_progress import ModDownloadPhase, ModProgress
from core.utils.cancellation import CancellationToken, sleep_with_cancellation
from core.utils.safe_logging import get_safe_logger

if TYPE_CHECKING:
    from core.services.mods.download.steam_logs import SteamLogSnapshot

logger = get_safe_logger(__name__)


class DownloadCoordinator(
    DownloadPreparationMixin,
    SteamTriggerMixin,
    DownloadMonitoringMixin,
    DownloadFreshnessMixin,
    IModDownloader,
):
    """Orchestrates mod downloads using specialized services.

    Responsibilities:
    - Validate input parameters and disk space
    - Trigger downloads via IDownloadTrigger
    - Monitor progress via DownloadMonitorService
    - Handle retry logic with exponential backoff
    - Coordinate timeout management and validation
    - Update timestamps via optional WorkshopModDisplayService

    Designed to be a thin coordination layer; all heavy operations are
    delegated to injected services.
    """

    def __init__(
        self,
        existence_checker: IModExistenceChecker,
        download_trigger: IDownloadTrigger,
        download_monitor: IDownloadMonitor,
        path_resolver: IPathResolver,
        mod_metadata_provider: IModMetadataProvider,
        workshop_display_service: Any | None = None,
        steam_integration: ISteamIntegrationService | None = None,
        acf_manager: IACFManager | None = None,
        validator: ValidationService | None = None,
        workshop_api_client: IWorkshopAPIClientAsync | None = None,
    ):
        """Initialize the download coordinator.

        Args:
            existence_checker: Service that checks mod existence on disk
            download_trigger: Service that triggers Steam downloads
            download_monitor: Service that monitors download progress
            path_resolver: Service that resolves mod paths
            mod_metadata_provider: Service that fetches mod metadata
            workshop_display_service: Optional service for UI cache updates
            steam_integration: Optional Steam integration service for ensuring
                the Steam client is running before triggering downloads
            acf_manager: Optional ACF manager used to verify that Steam
                recorded the downloaded workshop version before local
                timestamps are updated
            validator: Optional validation service; a default instance is
                created when omitted
            workshop_api_client: Optional Steam Workshop API client used to
                subscribe mods before their download is triggered; the
                Steam client ignores download requests for unsubscribed
                items

        """
        self._existence_checker = existence_checker
        self._download_trigger = download_trigger
        self._download_monitor = download_monitor
        self._path_resolver = path_resolver
        self.mod_metadata_provider = mod_metadata_provider
        self._workshop_display_service = workshop_display_service
        self._steam_integration = steam_integration
        self._acf_manager = acf_manager
        self._workshop_api_client = workshop_api_client
        self._steam_ready: bool = False
        self._steam_trigger_failures: set[str] = set()
        self._validator = validator if validator is not None else ValidationService()

    @property
    def existence_checker(self) -> IModExistenceChecker:
        """Expose existence checker for direct access."""
        return self._existence_checker

    @property
    def download_trigger(self) -> IDownloadTrigger:
        """Expose download trigger for direct access."""
        return self._download_trigger

    @property
    def download_monitor(self) -> IDownloadMonitor:
        """Expose download monitor for direct access."""
        return self._download_monitor

    @property
    def path_resolver(self) -> IPathResolver:
        """Expose path resolver for direct access."""
        return self._path_resolver

    async def download_mods(
        self,
        mod_ids: list[str],
        status_callback: Callable[[str], None] | None = None,
        mod_progress_callback: Callable[[ModProgress], None] | None = None,
        cancellation_token: CancellationToken | None = None,
        outdated_mods: list[str] | None = None,
        timeout: int | None = None,
        max_retries: int = 3,
    ) -> list[str]:
        """Inner download workflow with retry loop."""
        self._validate_download_params(mod_ids, timeout, max_retries)

        if cancellation_token and cancellation_token.is_cancelled:
            return []

        logger.info(
            "download_session start mods=%s count=%d retries=%d timeout=%s",
            mod_ids,
            len(mod_ids),
            max_retries,
            timeout,
        )

        library_paths = await self._path_resolver.get_library_paths()
        if not library_paths:
            logger.error("No Steam library paths found.")
            return []

        successfully_downloaded: list[str] = []
        actually_downloaded: list[str] = []
        remaining_mods: list[str] = list(dict.fromkeys(mod_ids))
        mod_details: dict[str, Any] = {}

        # Track mods that already received an error status from the monitor so
        # the final failure propagation doesn't emit a duplicate failure status.
        reported_failures: set[str] = set()

        # Mods already subscription-checked this session, so retries do not
        # repeat the Steam Web API calls.
        subscribed_mods: set[str] = set()

        def _tracking_callback(progress: ModProgress) -> None:
            if mod_progress_callback is not None:
                mod_progress_callback(progress)
            if progress.percent < 0 or ModDownloadStatus.is_failure(progress.status):
                reported_failures.add(progress.mod_id)

        def _structure_issue_callback(mod_id: str, issues: list[str]) -> None:
            message = f"{ModDownloadStatus.STRUCTURE_WARNING}: {'; '.join(issues)}"
            logger.warning("Mod %s is present but %s", mod_id, message)
            if monitored_progress_callback is not None:
                monitored_progress_callback(
                    ModProgress(
                        mod_id=mod_id,
                        phase=ModDownloadPhase.COMPLETED,
                        percent=100,
                        message=f"\u26a0\ufe0f {message[:120]}",
                    )
                )

        monitored_progress_callback = (
            _tracking_callback if mod_progress_callback is not None else None
        )

        global_timeout = (
            timeout if timeout is not None else TimeoutConfig.MOD_DOWNLOAD_MAXIMUM
        )
        global_start_time = time.time()
        size_based_timeout_applied = False

        for attempt in range(max_retries):
            attempt_start = time.time()
            deadline = global_start_time + global_timeout

            if time.time() >= deadline:
                logger.error(
                    f"\u23f0 Global timeout reached after {time.time() - global_start_time:.1f}s, "
                    f"stopping. Failed: {remaining_mods}"
                )
                break

            if cancellation_token and (
                cancellation_token.is_cancelled or cancellation_token.is_soft_cancelled
            ):
                break

            mods_to_download, already_present, mod_sizes = await self._prepare_attempt(
                remaining_mods,
                outdated_mods,
                library_paths,
                mod_details,
                _structure_issue_callback,
            )
            remaining_mods = [
                m for m in remaining_mods if m not in set(already_present)
            ]
            successfully_downloaded.extend(already_present)

            if not mods_to_download:
                break  # All present

            logger.info(
                f"\U0001f504 Attempt {attempt + 1}/{max_retries}: downloading {len(mods_to_download)} mods"
            )
            if attempt > 0:
                retry_delay = min(2**attempt, 30)
                logger.info(f"\u23f3 Waiting {retry_delay}s before retry...")
                await sleep_with_cancellation(retry_delay, cancellation_token)

            if not size_based_timeout_applied and timeout is None:
                total_size = sum(mod_sizes.values())
                global_timeout = TimeoutConfig.calculate_timeout_from_total_size(
                    total_size
                )
                size_based_timeout_applied = True
                deadline = global_start_time + global_timeout
                logger.info(
                    f"Size-based download timeout set to {global_timeout}s "
                    f"(total: {total_size / (1024 ** 2):.1f} MB)"
                )

            if not await self._check_disk_space_for_download(
                mods_to_download, mod_sizes, status_callback
            ):
                break

            await self._ensure_steam_running_for_downloads(
                mods_to_download, status_callback
            )

            mods_to_trigger = [
                m for m in mods_to_download if m not in self._get_trigger_failures()
            ]

            if not mods_to_trigger and mods_to_download:
                if status_callback:
                    status_callback(
                        _(
                            "\u26a0\ufe0f All {} mod(s) blocked from triggering "
                            "— Steam not available"
                        ).format(len(mods_to_download))
                    )
                if attempt < max_retries - 1:
                    logger.warning(
                        "Steam unavailable — waiting %ss before the next attempt.",
                        TimeoutConfig.STEAM_TRIGGER_RETRY_DELAY,
                    )
                    await sleep_with_cancellation(
                        TimeoutConfig.STEAM_TRIGGER_RETRY_DELAY, cancellation_token
                    )
                    continue
                break

            await self._ensure_mods_subscribed(mods_to_trigger, subscribed_mods)

            # Announce the whole batch upfront: mods download one at a
            # time, so without these events the UI only ever sees the mod
            # currently in flight and cannot aggregate batch progress.
            self._emit_batch_pending(
                mods_to_trigger, mod_sizes, monitored_progress_callback
            )

            downloaded = await self._download_mods_sequentially(
                mods_to_trigger,
                library_paths,
                mod_sizes,
                status_callback,
                monitored_progress_callback,
                cancellation_token,
                deadline,
                set(outdated_mods or []),
            )
            actually_downloaded.extend(downloaded)
            successfully_downloaded.extend(downloaded)

            remaining_mods = [
                m for m in mods_to_download if m not in set(successfully_downloaded)
            ]

            if not remaining_mods:
                break

            logger.info(
                f"Attempt {attempt + 1}/{max_retries} finished in "
                f"{time.time() - attempt_start:.1f}s"
            )

        self._propagate_failures(
            mod_ids,
            successfully_downloaded,
            reported_failures,
            mod_progress_callback,
            cancellation_token,
        )
        verified_downloaded = await self._filter_fresh_downloads(
            actually_downloaded, mod_details
        )
        if status_callback and len(verified_downloaded) != len(actually_downloaded):
            unverified = [
                m for m in actually_downloaded if m not in set(verified_downloaded)
            ]
            status_callback(
                _(
                    "\u26a0\ufe0f {} mod(s) completed on disk but Steam has not "
                    "recorded the latest workshop version yet; local timestamps "
                    "were not updated"
                ).format(len(unverified))
            )
            logger.warning(
                "Skipping timestamp update for mods not yet recorded by Steam: %s",
                unverified,
            )
        await asyncio.to_thread(
            self._update_timestamps, verified_downloaded, mod_details
        )
        logger.info(
            "download_session finished downloaded=%d/%d elapsed=%.1fs",
            len(successfully_downloaded),
            len(mod_ids),
            time.time() - global_start_time,
        )
        return successfully_downloaded

    @staticmethod
    def _emit_batch_pending(
        mod_ids: list[str],
        mod_sizes: dict[str, int],
        callback: Callable[[ModProgress], None] | None,
    ) -> None:
        """Report every mod of the batch as pending before downloads start.

        Mods are downloaded one at a time, so the monitor only reports the
        mod in flight; these events are the only way consumers learn the
        whole batch and can aggregate its progress.
        """
        if callback is None:
            return
        for mod_id in mod_ids:
            callback(
                ModProgress(
                    mod_id=mod_id,
                    phase=ModDownloadPhase.PENDING,
                    percent=0,
                    total=mod_sizes.get(mod_id, 0),
                )
            )

    async def _prepare_attempt(
        self,
        remaining_mods: list[str],
        outdated_mods: list[str] | None,
        library_paths: list[Path],
        mod_details: dict[str, Any],
        structure_issue_callback: Callable[[str, list[str]], None] | None = None,
    ) -> tuple[list[str], list[str], dict[str, int]]:
        """Select the mods to download and fetch their remote metadata.

        Args:
            remaining_mods: Mods still pending, in the order they were requested.
            outdated_mods: Mods forced to download even when present on disk.
            library_paths: Steam library paths.
            mod_details: Accumulator of the remote details of every mod seen.
            structure_issue_callback: Optional callback receiving the structure
                issues of mods already present on disk.

        Returns:
            Tuple of (mods to download, mods already present, expected sizes).

        """
        mods_to_download, already_present = await self._filter_mods_to_download(
            remaining_mods,
            outdated_mods,
            library_paths,
            structure_issue_callback,
        )
        fetched_details, mod_sizes = await self._fetch_mod_sizes(mods_to_download)
        self._validate_mod_sizes(mod_sizes)
        mod_details.update(fetched_details)
        return mods_to_download, already_present, mod_sizes

    async def _download_mods_sequentially(
        self,
        mod_ids: list[str],
        library_paths: list[Path],
        mod_sizes: dict[str, int],
        status_callback: Callable[[str], None] | None,
        mod_progress_callback: Callable[[ModProgress], None] | None,
        cancellation_token: CancellationToken | None,
        deadline: float,
        outdated_mods: set[str] | None = None,
    ) -> list[str]:
        """Trigger and monitor each mod one after the other.

        The next mod is only triggered once the current one completed and was
        validated, which is required by the Steam client.

        Args:
            mod_ids: Mods to download, in order.
            library_paths: Steam library paths.
            mod_sizes: Expected sizes per mod ID.
            status_callback: General status callback.
            mod_progress_callback: Per-mod progress callback.
            cancellation_token: Optional cancellation token.
            deadline: Absolute timestamp after which no new mod is triggered.
            outdated_mods: Mod IDs whose stale on-disk copy must be removed
                right before their download is triggered.

        Returns:
            The mod IDs that completed during this pass.

        """
        downloaded: list[str] = []
        for index, mod_id in enumerate(mod_ids):
            if cancellation_token and (
                cancellation_token.is_cancelled or cancellation_token.is_soft_cancelled
            ):
                break

            now = time.time()
            if now >= deadline:
                logger.warning(
                    "Global timeout reached — skipping remaining mod(s): %s",
                    mod_ids[index:],
                )
                break

            mod_deadline = self._reserve_budget_for_remaining_mods(
                deadline, now, len(mod_ids) - index - 1
            )

            if status_callback:
                status_callback(
                    _(
                        "\U0001f517 Triggering download for mod {} (sequential mode)"
                    ).format(mod_id)
                )

            if outdated_mods and mod_id in outdated_mods:
                await self._remove_outdated_mod(mod_id, library_paths)

            triggered_at = time.time()
            if await self._steam_job_already_active(mod_id, library_paths, mod_sizes):
                logger.info(
                    "Mod %s: Steam download already in progress — "
                    "skipping re-trigger",
                    mod_id,
                )
            else:
                await self._trigger_downloads(
                    [mod_id], status_callback, cancellation_token
                )

            if cancellation_token and cancellation_token.is_cancelled:
                break

            mod_start = time.time()
            mod_success = await self._monitor_with_retry(
                [mod_id],
                library_paths,
                mod_sizes,
                status_callback,
                mod_progress_callback,
                cancellation_token,
                mod_deadline,
                {mod_id: triggered_at},
            )

            if mod_id in mod_success:
                downloaded.append(mod_id)
                if status_callback:
                    status_callback(
                        _("\u2705 Mod {} downloaded and validated").format(mod_id)
                    )
            else:
                if status_callback:
                    status_callback(
                        _("\u26a0\ufe0f Mod {} did not complete — will retry").format(
                            mod_id
                        )
                    )
            logger.info(
                f"Mod {mod_id} handled in {time.time() - mod_start:.1f}s "
                f"({'completed' if mod_id in mod_success else 'incomplete'})"
            )
        return downloaded

    async def _steam_job_already_active(
        self,
        mod_id: str,
        library_paths: list[Path],
        mod_sizes: dict[str, int],
    ) -> bool:
        """Return True when Steam already has an active job for this mod.

        Re-issuing ``workshop_download_item`` while Steam is still
        verifying/downloading from a previous trigger resets its
        verification pass, so a mod Steam already acknowledged (or a
        started job with staged temp data) must not be re-triggered.
        The monitor still watches it to completion either way.
        """
        snapshot_fn = getattr(self._download_monitor, "current_steam_snapshot", None)
        if not callable(snapshot_fn):
            return False
        snapshot_result = snapshot_fn()
        snapshot = cast(
            "SteamLogSnapshot | None",
            (
                await snapshot_result
                if inspect.isawaitable(snapshot_result)
                else snapshot_result
            ),
        )
        if snapshot is None:
            return False
        if mod_id in snapshot.failed_mods:
            # Steam already reported this job failed; a fresh trigger gets
            # a new job instead of monitoring the dead one.
            return False
        if mod_id in snapshot.acked_mods:
            return True
        if not snapshot.job_started:
            return False
        temp_progress = await asyncio.to_thread(
            self._validator.get_download_progress_from_temp_folders,
            mod_id,
            library_paths,
            mod_sizes.get(mod_id, 0),
            self._validator.app_id,
        )
        return temp_progress is not None

    @staticmethod
    def _reserve_budget_for_remaining_mods(
        deadline: float, now: float, remaining_mods: int
    ) -> float:
        """Compute the deadline of the current mod, keeping a budget for the others.

        Without this reservation, a slow mod can consume the whole batch budget
        and the remaining mods are then started with no time left, failing
        immediately.  The reservation is bounded both by a minimum budget per
        remaining mod and by a maximum share of the remaining budget, so a
        legitimate download is never cut for the benefit of the others.

        Args:
            deadline: Absolute deadline of the whole batch.
            now: Current timestamp.
            remaining_mods: Number of mods still to download after the current one.

        Returns:
            The deadline the current mod may use.

        """
        if remaining_mods <= 0:
            return deadline
        remaining_budget = max(0.0, deadline - now)
        reserve = min(
            TimeoutConfig.PER_MOD_MINIMUM_BUDGET * remaining_mods,
            remaining_budget * TimeoutConfig.PER_MOD_BUDGET_RESERVE_FRACTION,
        )
        return max(now + 1.0, deadline - reserve)

    @staticmethod
    def _propagate_failures(
        mod_ids: list[str],
        successfully_downloaded: list[str],
        reported_failures: set[str],
        mod_progress_callback: Callable[[ModProgress], None] | None,
        cancellation_token: CancellationToken | None,
    ) -> None:
        """Report the mods that did not complete to the caller.

        Args:
            mod_ids: Every mod requested by the caller.
            successfully_downloaded: Mods that completed.
            reported_failures: Mods that already received an error status.
            mod_progress_callback: Optional per-mod progress callback.
            cancellation_token: Optional token; cancelled sessions stay silent.

        """
        if mod_progress_callback is None:
            return
        if cancellation_token and cancellation_token.is_cancelled:
            return
        for mod_id in mod_ids:
            if mod_id in successfully_downloaded or mod_id in reported_failures:
                continue
            try:
                mod_progress_callback(
                    ModProgress(
                        mod_id=mod_id,
                        phase=ModDownloadPhase.FAILED,
                        percent=-1,
                    )
                )
            except (RuntimeError, TypeError, ValueError) as e:
                logger.debug(f"mod_progress_callback failed for {mod_id}: {e}")

    @staticmethod
    def _validate_download_params(
        mod_ids: list[str], timeout: int | None, max_retries: int
    ) -> None:
        """Validate input parameters."""
        if mod_ids:
            for mod_id in mod_ids:
                if not mod_id.isdigit():
                    raise ValueError(f"Invalid mod_id: {mod_id} (must be numeric)")
        if timeout is not None and timeout <= 0:
            raise ValueError(f"timeout must be positive or None, got {timeout}")
        if max_retries < 1 or max_retries > 10:
            raise ValueError(f"max_retries must be between 1 and 10, got {max_retries}")

    @staticmethod
    def _validate_mod_sizes(mod_sizes: dict[str, int]) -> None:
        """Validate mod sizes are non-negative."""
        for mod_id, size in mod_sizes.items():
            if size < 0:
                raise ValueError(
                    f"Invalid size for mod {mod_id}: {size} (must be non-negative)"
                )

    async def _fetch_mod_sizes(
        self, mod_ids: list[str]
    ) -> tuple[dict[str, Any], dict[str, int]]:
        """Fetch mod metadata and extract sizes."""
        mod_details = await self.mod_metadata_provider.get_workshop_mod_details(mod_ids)
        mod_sizes: dict[str, int] = {}
        for mod_id, details in mod_details.items():
            if not isinstance(details, dict):
                mod_sizes[mod_id] = 0
                continue
            try:
                mod_sizes[mod_id] = int(details.get("file_size") or 0)
            except (TypeError, ValueError):
                mod_sizes[mod_id] = 0
        return mod_details, mod_sizes
