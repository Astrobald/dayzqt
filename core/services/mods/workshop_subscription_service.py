"""Steam Workshop subscription service module.

Collaborator of :class:`WorkshopAPIClient` holding the Subscribe and
Unsubscribe calls to the Steam Web API. It validates the mod IDs, applies
the Workshop rate limit, posts one request per mod ID, and reports the
accepted, failed, and skipped mod IDs.

Classes:
    WorkshopSubscriptionService: Subscribes and unsubscribes Workshop mods.

Note:
    The service is pure async logic with injected dependencies - no Qt - so
    subscription updates stay testable without a live API client or network
    request.

"""

import asyncio
from collections.abc import Awaitable, Callable
from typing import Any

from core.services.network.async_http_client import RestClient
from core.utils.safe_logging import get_safe_logger

logger = get_safe_logger(__name__)

SUBSCRIPTION_DELAY = 0.1

__all__ = ["WorkshopSubscriptionService"]


class WorkshopSubscriptionService:
    """Subscribe and unsubscribe Workshop mods through the Steam Web API.

    Attributes:
        None exposed; collaborators are injected at construction.

    """

    def __init__(
        self,
        *,
        api_key: Callable[[], Any],
        app_id: str | Callable[[], str],
        steam_api: Callable[[], RestClient | None],
        api_semaphore: asyncio.Semaphore,
        acquire_rate_limit: Callable[[str], Awaitable[None]],
        is_valid_mod_id: Callable[[str], bool],
        sleep: Callable[[float], Awaitable[None]],
    ) -> None:
        """Initialize the service with its injected dependencies.

        Args:
            api_key: Accessor returning the configured Steam API key.
            app_id: Steam application ID sent with each request, or an
                accessor returning it (resolved per request so later
                changes are honoured).
            steam_api: Accessor returning the Steam REST client, or ``None``
                when the client is unavailable.
            api_semaphore: Semaphore limiting concurrent Workshop requests.
            acquire_rate_limit: Callable taking the action name and waiting
                for the Workshop rate limit slot.
            is_valid_mod_id: Predicate telling whether a mod ID is valid.
            sleep: Delay callable used between successive requests.

        """
        self._api_key = api_key
        self._app_id = app_id
        self._steam_api = steam_api
        self._api_semaphore = api_semaphore
        self._acquire_rate_limit = acquire_rate_limit
        self._is_valid_mod_id = is_valid_mod_id
        self._sleep = sleep

    async def subscribe_mods(
        self,
        mod_ids: list[str],
        progress_callback: Callable[[int, int], None] | None = None,
    ) -> dict[str, Any]:
        """Subscribe the user to Steam Workshop items.

        The Steam client only downloads workshop content the account is
        subscribed to; subscribing before triggering a download keeps
        reinstalls working after a previous unsubscription.

        Args:
            mod_ids: Workshop item IDs to subscribe to.
            progress_callback: Optional callback invoked as (done, total)
                after each attempted item.

        Returns:
            Report with keys:
                - "subscribed": mod IDs accepted by the Steam API.
                - "failed": mapping of mod ID to error message.
                - "skipped": mod IDs not attempted because the API key is
                  missing or the ID format is invalid.

        """
        return await self.update_subscriptions(
            mod_ids,
            endpoint="IPublishedFileService/Subscribe/v1/",
            action="Subscribe",
            action_lower="subscribe",
            success_message="Subscribed to mod {}",
            error_verb="subscribe to",
            report_key="subscribed",
            progress_callback=progress_callback,
        )

    async def unsubscribe_mods(
        self,
        mod_ids: list[str],
        progress_callback: Callable[[int, int], None] | None = None,
    ) -> dict[str, Any]:
        """Unsubscribe the user from Steam Workshop items.

        Removes the subscription on the Steam account itself, which is the
        only way to stop the Steam client from re-downloading workshop
        content during game file verification.

        Args:
            mod_ids: Workshop item IDs to unsubscribe from.
            progress_callback: Optional callback invoked as (done, total)
                after each attempted item.

        Returns:
            Report with keys:
                - "unsubscribed": mod IDs accepted by the Steam API.
                - "failed": mapping of mod ID to error message.
                - "skipped": mod IDs not attempted because the API key is
                  missing or the ID format is invalid.

        """
        return await self.update_subscriptions(
            mod_ids,
            endpoint="IPublishedFileService/Unsubscribe/v1/",
            action="Unsubscribe",
            action_lower="unsubscribe",
            success_message="Unsubscribed from mod {}",
            error_verb="unsubscribe from",
            report_key="unsubscribed",
            progress_callback=progress_callback,
        )

    async def update_subscriptions(
        self,
        mod_ids: list[str],
        *,
        endpoint: str,
        action: str,
        action_lower: str,
        success_message: str,
        error_verb: str,
        report_key: str,
        progress_callback: Callable[[int, int], None] | None,
    ) -> dict[str, Any]:
        """Call a Steam Workshop subscription endpoint for each mod ID.

        Args:
            mod_ids: Workshop item IDs to update.
            endpoint: Steam Web API endpoint path.
            action: Capitalized action name used in logs.
            action_lower: Lowercase action name used in log messages.
            success_message: Log template taking the mod ID.
            error_verb: Verb phrase used in the failure log message.
            report_key: Report key receiving the accepted mod IDs.
            progress_callback: Optional callback invoked as (done, total).

        Returns:
            Report with the success key, "failed" and "skipped" keys.

        """
        normalized = [str(mod_id) for mod_id in mod_ids]
        report: dict[str, Any] = {
            report_key: [],
            "failed": {},
            "skipped": [],
            "total": len(normalized),
        }

        api_key = self._api_key()
        if not api_key:
            logger.warning(
                f"Cannot {action_lower}: Steam API key not configured "
                f"({len(normalized)} mod(s) skipped)"
            )
            report["skipped"] = normalized
            return report

        valid_mod_ids = [
            mod_id for mod_id in normalized if self._is_valid_mod_id(mod_id)
        ]
        report["skipped"] = [
            mod_id for mod_id in normalized if mod_id not in valid_mod_ids
        ]

        for index, mod_id in enumerate(valid_mod_ids, start=1):
            await self._apply_subscription_change(
                mod_id,
                endpoint=endpoint,
                action=action,
                success_message=success_message,
                error_verb=error_verb,
                report_key=report_key,
                api_key=str(api_key),
                report=report,
            )

            if progress_callback:
                progress_callback(index, len(valid_mod_ids))

        logger.info(
            f"{action} report: {len(report[report_key])} ok, "
            f"{len(report['failed'])} failed, "
            f"{len(report['skipped'])} skipped"
        )
        return report

    async def _apply_subscription_change(
        self,
        mod_id: str,
        *,
        endpoint: str,
        action: str,
        success_message: str,
        error_verb: str,
        report_key: str,
        api_key: str,
        report: dict[str, Any],
    ) -> None:
        """Post the subscription change for one mod ID and update the report.

        Args:
            mod_id: Workshop item ID to update.
            endpoint: Steam Web API endpoint path.
            action: Capitalized action name used in logs.
            success_message: Log template taking the mod ID.
            error_verb: Verb phrase used in the failure log message.
            report_key: Report key receiving the accepted mod IDs.
            api_key: Steam API key sent with the request.
            report: Report updated in place with the outcome.

        """
        try:
            await self._acquire_rate_limit(action)

            async with self._api_semaphore:
                steam_api = self._steam_api()
                if steam_api is None:
                    raise RuntimeError("Steam API client not available")

                response = await steam_api.post(
                    endpoint,
                    data={
                        "key": api_key,
                        "publishedfileid": mod_id,
                        "appid": (
                            self._app_id() if callable(self._app_id) else self._app_id
                        ),
                    },
                )

            if response.status_code != 200:
                report["failed"][mod_id] = f"HTTP {response.status_code}"
                logger.warning(
                    f"{action} failed for mod {mod_id}: " f"HTTP {response.status_code}"
                )
            else:
                report[report_key].append(mod_id)
                logger.info(success_message.format(mod_id))
                await self._sleep(SUBSCRIPTION_DELAY)

        except (OSError, RuntimeError, ConnectionError) as e:
            report["failed"][mod_id] = str(e)
            logger.error(f"Failed to {error_verb} mod {mod_id}: {e}")
