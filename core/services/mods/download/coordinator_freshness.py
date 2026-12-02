"""Freshness and timestamp mixin for DownloadCoordinator.

Owns the post-download verification: checking that the Steam ACF recorded
the downloaded workshop version before local timestamps are updated, and
recording those timestamps through the workshop display service.
"""

from __future__ import annotations

import asyncio
import time
from typing import TYPE_CHECKING, Any

from core.interfaces.mod_interfaces import IACFManager
from core.utils.safe_logging import get_safe_logger

if TYPE_CHECKING:
    from core.services.mods.workshop_mod_display_service import (
        WorkshopModDisplayService,
    )

logger = get_safe_logger(__name__)

# Grace period during which the Steam ACF ``timeupdated`` field is polled
# after a download completes: Steam can validate the files on disk a few
# seconds before it records the new workshop version in the ACF.
ACF_FRESHNESS_TIMEOUT = 20.0
ACF_FRESHNESS_POLL_INTERVAL = 5.0


class DownloadFreshnessMixin:
    """ACF freshness verification and timestamp recording."""

    _acf_manager: IACFManager | None
    _workshop_display_service: WorkshopModDisplayService | None

    async def _get_acf_timeupdated(self, mod_id: str) -> int | None:
        """Return the workshop version timestamp recorded by Steam in the ACF.

        Args:
            mod_id: Mod ID to look up.

        Returns:
            The ``timeupdated`` value as an integer, or ``None`` when the
            ACF manager is unavailable, the mod is absent from the ACF, or
            the value cannot be parsed. ``None`` means the freshness of the
            mod cannot be verified and the download is trusted.

        """
        if self._acf_manager is None:
            return None
        try:
            status = await self._acf_manager.get_mod_download_progress(mod_id)
        except (OSError, RuntimeError, ValueError, TypeError, KeyError) as e:
            logger.debug("ACF freshness check failed for mod %s: %s", mod_id, e)
            return None
        if not status:
            return None
        try:
            return int(str(status.get("timeupdated", "0")))
        except (TypeError, ValueError):
            return None

    async def _filter_fresh_downloads(
        self, downloaded: list[str], mod_details: dict[str, Any]
    ) -> list[str]:
        """Keep only the downloads whose Steam ACF reflects the remote version.

        File validation proves the mod directory is intact but cannot tell
        whether Steam applied the *latest* workshop version: when the files
        were already on disk (e.g. updated by Steam beforehand), the monitor
        completes in a fraction of a second without any write. The ACF
        ``timeupdated`` field records the version Steam installed, so a
        value older than the remote ``time_updated`` means the content is
        stale and the local timestamp must not be recorded.

        Args:
            downloaded: Mod IDs reported as completed by the monitor.
            mod_details: Remote mod details accumulated during the session.

        Returns:
            The subset of ``downloaded`` verified as fresh, in order. Mods
            whose ACF entry is missing or unreadable are kept: freshness
            cannot be disproved for them.

        """
        if self._acf_manager is None or not downloaded:
            return downloaded

        def _remote_ts(mod_id: str) -> int:
            details = mod_details.get(mod_id)
            if not isinstance(details, dict):
                return 0
            try:
                return int(details.get("time_updated") or 0)
            except (TypeError, ValueError):
                return 0

        pending = [m for m in downloaded if _remote_ts(m) > 0]
        if not pending:
            return downloaded

        deadline = time.time() + ACF_FRESHNESS_TIMEOUT
        while pending and time.time() < deadline:
            still_pending: list[str] = []
            for mod_id in pending:
                acf_ts = await self._get_acf_timeupdated(mod_id)
                if acf_ts is None or acf_ts >= _remote_ts(mod_id):
                    continue
                still_pending.append(mod_id)
            pending = still_pending
            if pending:
                await asyncio.sleep(ACF_FRESHNESS_POLL_INTERVAL)

        stale = set(pending)
        if stale:
            for mod_id in sorted(stale):
                logger.warning(
                    "Mod %s files are valid but the Steam ACF still reports "
                    "version %s (remote: %s); local timestamp not recorded",
                    mod_id,
                    await self._get_acf_timeupdated(mod_id),
                    _remote_ts(mod_id),
                )
        return [m for m in downloaded if m not in stale]

    def _update_timestamps(
        self,
        successfully_downloaded: list[str],
        mod_details: dict[str, Any],
    ) -> None:
        """Update local timestamps for successfully downloaded mods."""
        if successfully_downloaded and mod_details:
            logger.info(
                f"Recording timestamps for {len(successfully_downloaded)} successfully downloaded mods"
            )
            try:
                if self._workshop_display_service:
                    # update_local_timestamps also invalidates the installed
                    # mods cache (including the Steam integration scan cache).
                    self._workshop_display_service.update_local_timestamps(
                        successfully_downloaded, mod_details
                    )
                    logger.info(
                        f"Successfully recorded timestamps for {len(successfully_downloaded)} mods"
                    )
                else:
                    logger.warning(
                        "WorkshopModDisplayService not provided, skipping timestamp update"
                    )
            except (OSError, ValueError, TypeError) as e:
                logger.error(f"Failed to update local timestamps: {e}")
