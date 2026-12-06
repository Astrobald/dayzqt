"""Steam trigger mixin for DownloadCoordinator.

Owns the Steam-side of the download workflow: ensuring the Steam client
is running and connected before downloads are triggered, issuing the
``steam://`` URLs one mod at a time, and reporting mods that could not
be triggered.
"""

from __future__ import annotations

import asyncio
import sys
from collections.abc import Callable

from core.config.app_config import TimeoutConfig
from core.config.default_config import DefaultConfig
from core.i18n import _
from core.interfaces.download_interfaces import IDownloadTrigger
from core.interfaces.steam_interfaces import ISteamIntegrationService
from core.interfaces.steam_interfaces_async import IWorkshopAPIClientAsync
from core.utils.cancellation import CancellationToken, sleep_with_cancellation
from core.utils.safe_logging import get_safe_logger

logger = get_safe_logger(__name__)


class SteamTriggerMixin:
    """Steam readiness check and sequential download triggering."""

    _download_trigger: IDownloadTrigger
    _steam_integration: ISteamIntegrationService | None
    _workshop_api_client: IWorkshopAPIClientAsync | None
    _steam_ready: bool
    _steam_trigger_failures: set[str]

    async def _trigger_downloads(
        self,
        mod_ids: list[str],
        status_callback: Callable[[str], None] | None,
        cancellation_token: CancellationToken | None,
    ) -> None:
        """Trigger Steam downloads for all mods sequentially with per-mod delay.

        Each mod is triggered one at a time with a short delay between
        triggers to allow the Steam client to process each ``steam://`` URL
        before receiving the next one.  Triggering all URLs at once can
        overwhelm the client, especially just after it launches.
        """
        for index, mod_id in enumerate(mod_ids):
            if cancellation_token and cancellation_token.is_cancelled:
                break
            self._download_trigger.trigger_download(mod_id)
            if status_callback:
                status_callback(
                    _("\U0001f517 Triggered download for mod {}").format(mod_id)
                )
            if cancellation_token and cancellation_token.is_cancelled:
                break
            if index < len(mod_ids) - 1:
                await sleep_with_cancellation(
                    TimeoutConfig.STEAM_URL_TRIGGER_INTERVAL,
                    cancellation_token,
                )

    async def _ensure_steam_running_for_downloads(
        self,
        mod_ids: list[str],
        status_callback: Callable[[str], None] | None,
    ) -> None:
        """Ensure Steam is running and connected before triggering downloads.

        If Steam is not running, attempts to start it and waits for readiness.
        Sets ``self._steam_ready`` and ``self._steam_trigger_failures`` so that
        ``_get_trigger_failures`` reports all mods as failed when Steam cannot
        be launched or is not connected (no URLs would be delivered otherwise).
        """
        self._steam_ready = False
        self._steam_trigger_failures = set()

        if self._steam_integration is None:
            self._steam_ready = True
            return

        was_running = await self._steam_integration.is_steam_running()
        if was_running:
            if not await self._steam_integration.is_steam_connected():
                self._steam_trigger_failures = set(mod_ids)
                if status_callback:
                    status_callback(
                        _(
                            "\u26a0\ufe0f Steam is running but not connected — "
                            "{} mod downloads cannot be triggered. "
                            "Check your internet connection and Steam login "
                            "status."
                        ).format(len(mod_ids))
                    )
                logger.warning(
                    "Steam is running but not connected; %d mods marked as "
                    "trigger failures.",
                    len(mod_ids),
                )
            else:
                self._steam_ready = True
            return

        if status_callback:
            status_callback(
                _("Steam is not running, starting Steam to trigger downloads...")
            )
            logger.info(
                "Steam not running before download trigger — attempting to launch."
            )

        # Pass the download command at launch: a cold-started Steam client
        # silently drops a ``+workshop_download_item`` sent by a second
        # ``steam`` invocation before its IPC is initialised.  Queuing it as a
        # startup argument lets the client process it once ready.  The regular
        # per-mod trigger below still runs as a fallback.
        launch_commands = self._download_trigger.build_launch_commands(mod_ids)

        launched = await self._steam_integration.ensure_steam_running(
            timeout=TimeoutConfig.STEAM_ENSURE_RUNNING_TIMEOUT,
            launch_commands=launch_commands,
        )
        if launched:
            await asyncio.sleep(DefaultConfig.STEAM_LAUNCH_STABILIZATION_DELAY)
            if not await self._steam_integration.is_steam_connected():
                self._steam_trigger_failures = set(mod_ids)
                if status_callback:
                    status_callback(
                        _(
                            "\u26a0\ufe0e Steam was started but is not connected \u2014 "
                            "{} mod downloads cannot be triggered. "
                            "Check your internet connection and Steam login "
                            "status."
                        ).format(len(mod_ids))
                    )
                logger.warning(
                    "Steam started but not connected; %d mods marked as "
                    "trigger failures.",
                    len(mod_ids),
                )
            else:
                self._steam_ready = True
                logger.info("Steam started successfully, proceeding with downloads.")
        else:
            self._steam_trigger_failures = set(mod_ids)
            if status_callback:
                guidance = ""
                if sys.platform.startswith("linux"):
                    guidance = ""
                if sys.platform.startswith("linux"):
                    guidance = _(
                        " On Linux, ensure Steam is installed "
                        "(e.g., apt install steam or Flatpak) "
                        "or set 'steam_path' in settings."
                    )
                status_callback(
                    _(
                        "\u26a0\ufe0e Steam could not be started — "
                        "{} mod downloads cannot be triggered."
                    ).format(len(mod_ids))
                    + guidance
                )
            logger.warning(
                "Steam could not be started; %d mods marked as trigger failures.",
                len(mod_ids),
            )

    async def _ensure_mods_subscribed(
        self,
        mod_ids: list[str],
        subscribed: set[str],
    ) -> None:
        """Best-effort Steam Workshop subscription before triggering downloads.

        The Steam client ignores ``workshop_download_item`` for items the
        account is not subscribed to, so mods previously unsubscribed (e.g.
        by an ACF cleanup) would never start downloading.  Subscribing
        through the Web API first keeps reinstalls working; failures are
        logged and never block the download attempt.

        Args:
            mod_ids: Mods about to be triggered this attempt.
            subscribed: Mods already subscription-checked this session;
                updated in place so retries do not repeat the API calls.

        """
        client = self._workshop_api_client
        if client is None:
            return
        pending = [mod_id for mod_id in mod_ids if mod_id not in subscribed]
        if not pending:
            return

        try:
            report = await client.subscribe_mods(pending)
        except Exception as e:
            logger.warning("Failed to subscribe mods before download: %s", e)
            return

        subscribed.update(report.get("subscribed", []))
        subscribed.update(report.get("skipped", []))
        failed = report.get("failed") or {}
        if failed:
            logger.warning(
                "Could not subscribe %d mod(s) before download: %s",
                len(failed),
                sorted(failed),
            )
        skipped = report.get("skipped") or []
        if skipped:
            logger.warning(
                "%d subscription(s) skipped (missing Steam API key or "
                "invalid mod IDs); downloads may fail for unsubscribed mods",
                len(skipped),
            )

    def _get_trigger_failures(self) -> set[str]:
        """Return mods that could not be triggered.

        When Steam is not running and could not be launched, all mods scheduled
        for download are considered trigger failures because no ``steam://``
        URLs were delivered to the Steam client.
        """
        if not self._steam_ready:
            return self._steam_trigger_failures
        return set()
