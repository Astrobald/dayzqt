"""A2S Query Fallback Strategy Module.

Collaborator of :class:`A2SQueryOrchestrator` owning the mod-query API
fallback (BattleMetrics first, DZSA as last resort) and the retry wrapper
that keeps the persistent status/progress callbacks installed across a
retried operation.

Classes:
    FallbackApiService: Protocol of the mod list API service used as fallback.
    RetryRunner: Protocol of the retry loop provided by the async service.
    QueryFallbackStrategy: API fallback and callback-preserving retry wrapper.

Note:
    The strategy is pure logic with injected dependencies — no Qt — so the
    fallback chain and the callback restoration stay testable without a
    network query or a live orchestrator.

"""

import asyncio
from collections.abc import Callable, Coroutine
from typing import Any, Protocol, TypeVar

from core.types.a2s_data_classes import DayzMod
from core.utils.safe_logging import get_safe_logger

logger = get_safe_logger(__name__)

T = TypeVar("T")

StatusCallback = Callable[[str], None]
ProgressCallback = Callable[[str, int], None]
CallbackPair = tuple[StatusCallback | None, ProgressCallback | None]

__all__ = [
    "CallbackPair",
    "FallbackApiService",
    "ProgressCallback",
    "QueryFallbackStrategy",
    "RetryRunner",
    "StatusCallback",
]


class FallbackApiService(Protocol):
    """Mod list API service consumed by the fallback.

    Attributes:
        battlemetrics_enabled: Whether the BattleMetrics API is enabled.
        dzsa_enabled: Whether the DZSA API is enabled.

    """

    @property
    def battlemetrics_enabled(self) -> bool:
        """Whether the BattleMetrics API fallback is enabled."""
        ...

    @property
    def dzsa_enabled(self) -> bool:
        """Whether the DZSA API fallback is enabled."""
        ...

    def query_battlemetrics(
        self,
        ip: str,
        port: int,
        server_name: str | None = None,
        battlemetrics_id: str | None = None,
    ) -> list[str] | None:
        """Return the BattleMetrics mod ids of a server, or None."""
        ...

    def query_dzsa(self, ip: str, port: int) -> list[str] | None:
        """Return the DZSA mod ids of a server, or None."""
        ...


class RetryRunner(Protocol):
    """Retry loop exposed by the async service running the query."""

    async def run_with_retry(
        self,
        coro_factory: Callable[[], Coroutine[Any, Any, T]],
        timeout: float | None = None,
        max_retries: int | None = None,
        jitter: bool = True,
        quiet: bool = False,
    ) -> T:
        """Run ``coro_factory`` under the service retry policy."""
        ...


class QueryFallbackStrategy:
    """Resolve mod lists through the APIs and guard the persistent callbacks.

    Attributes:
        None exposed; collaborators are injected at construction.

    """

    def __init__(
        self,
        api_service: Callable[[], FallbackApiService | None],
        retry_runner: RetryRunner,
        get_callbacks: Callable[[], CallbackPair],
        restore_callbacks: Callable[
            [StatusCallback | None, ProgressCallback | None], None
        ],
    ) -> None:
        """Initialize the strategy with its injected dependencies.

        Args:
            api_service: Accessor returning the mod list API service used by
                the fallback; ``None`` when no API fallback is configured.
            retry_runner: Object exposing the service retry loop.
            get_callbacks: Accessor returning the current (status, progress)
                callback pair of the owning service.
            restore_callbacks: Installer called with the callback pair to
                restore after a retried operation.

        """
        self._api_service = api_service
        self._retry_runner = retry_runner
        self._get_callbacks = get_callbacks
        self._restore_callbacks = restore_callbacks

    async def run_with_retry_preserving_callbacks(
        self,
        coro_factory: Callable[[], Coroutine[Any, Any, T]],
        timeout: float,
        max_retries: int,
        quiet: bool = False,
    ) -> T:
        """Run the retry loop without losing the persistent callbacks.

        ``run_with_timeout`` clears the service callbacks in its ``finally``
        block; the owning service installs its callbacks once for its whole
        lifetime, so they are restored after each retried operation, even
        when the retry raises.
        """
        status_cb, progress_cb = self._get_callbacks()
        try:
            return await self._retry_runner.run_with_retry(
                coro_factory,
                timeout=timeout,
                max_retries=max_retries,
                quiet=quiet,
            )
        finally:
            self._restore_callbacks(status_cb, progress_cb)

    async def try_api_fallback(
        self,
        ip: str,
        game_port: int,
        query_port: int,
        server_name: str | None = None,
        battlemetrics_id: str | None = None,
    ) -> list[DayzMod] | None:
        """Query the mod list APIs when the A2S mod query cannot answer.

        BattleMetrics is tried first, then DZSA when no mod list was found
        or the BattleMetrics call failed.

        Args:
            ip: Server IP address.
            game_port: Server game port.
            query_port: Server query port, used in logs only.
            server_name: Optional server name forwarded to BattleMetrics.
            battlemetrics_id: Optional BattleMetrics server id.

        Returns:
            Mods resolved by an API, or None when no API service is
            configured, both APIs are disabled, or no API returned mods.

        """
        api_service = self._api_service()
        if not api_service:
            logger.debug(
                "ModListApiService not available, skipping BattleMetrics fallback"
            )
            return None

        if not (api_service.battlemetrics_enabled or api_service.dzsa_enabled):
            logger.warning(
                "Both API fallbacks (BattleMetrics, DZSA) are disabled: "
                "A2S is the only mod source for %s:%d, no fallback available",
                ip,
                query_port,
            )
            return None

        logger.info("Attempting BattleMetrics API fallback for mod query...")
        try:
            # query_battlemetrics blocks on a future scheduled on this very
            # event loop: calling it inline would deadlock until its timeout.
            mod_ids = await asyncio.to_thread(
                api_service.query_battlemetrics,
                ip,
                game_port,
                server_name=server_name,
                battlemetrics_id=battlemetrics_id,
            )
            if mod_ids:
                logger.info(
                    "BattleMetrics fallback found %d mods for %s:%d",
                    len(mod_ids),
                    ip,
                    query_port,
                )
                return [
                    DayzMod(
                        hash=0,
                        workshop_id_len=0,
                        workshop_id=int(mod_id),
                        name="",
                    )
                    for mod_id in mod_ids
                    if str(mod_id).isdigit()
                ]
        except (
            AttributeError,
            RuntimeError,
            OSError,
            ValueError,
            TypeError,
        ) as e:  # pylint: disable=broad-exception-caught
            logger.warning(
                "BattleMetrics fallback failed for %s:%d: %s", ip, query_port, e
            )

        # Last resort: DZSA API provides full mod lists without an API key
        logger.info("Attempting DZSA API fallback for mod query...")
        try:
            # Same deadlock guard as above: run the sync wrapper off-loop.
            mod_ids = await asyncio.to_thread(api_service.query_dzsa, ip, game_port)
            if mod_ids:
                logger.info(
                    "DZSA fallback found %d mods for %s:%d",
                    len(mod_ids),
                    ip,
                    query_port,
                )
                return [
                    DayzMod(
                        hash=0,
                        workshop_id_len=0,
                        workshop_id=int(mod_id),
                        name="",
                    )
                    for mod_id in mod_ids
                    if str(mod_id).isdigit()
                ]
        except (
            AttributeError,
            RuntimeError,
            OSError,
            ValueError,
            TypeError,
        ) as e:  # pylint: disable=broad-exception-caught
            logger.warning("DZSA fallback failed for %s:%d: %s", ip, query_port, e)

        return None
