"""Steam Workshop batch response parser module.

Collaborator of :class:`WorkshopAPIClient` holding the Workshop batch
response parsing and result absorption logic. The parser validates the
Steam Web API envelope, enforces a response size limit, and stores absorbed
entries into the mod details mapping and optional cache.

Classes:
    WorkshopBatchParser: Parses batch responses and absorbs their results.

Note:
    The parser is pure async logic with injected dependencies — no Qt — so
    batch parsing and result absorption stay testable without a live API
    client or network request.

"""

import asyncio
from collections.abc import Callable
from typing import Any

from core.services.cache.mods_cache_service import ModsCacheService
from core.utils.safe_logging import get_safe_logger

logger = get_safe_logger(__name__)

__all__ = ["WorkshopBatchParser"]


class WorkshopBatchParser:
    """Parse Workshop batch responses and absorb their mod results.

    Attributes:
        None exposed; collaborators are injected at construction.

    """

    def __init__(
        self,
        *,
        cache_lock: asyncio.Lock,
        mods_cache_service: Callable[[], ModsCacheService | None],
        mod_details_cache_ttl: int | Callable[[], int],
        max_response_size: Callable[[], int],
    ) -> None:
        """Initialize the parser with its injected dependencies.

        Args:
            cache_lock: Lock guarding concurrent cache writes.
            mods_cache_service: Accessor returning the mod cache service, or
                ``None`` when caching is unavailable.
            mod_details_cache_ttl: Cache TTL in seconds for stored mod
                details, or an accessor returning it (resolved per use so
                later changes to the owning client's TTL are honoured).
            max_response_size: Accessor returning the maximum accepted JSON
                response size, in bytes.

        """
        self._cache_lock = cache_lock
        self._mods_cache_service = mods_cache_service
        self._mod_details_cache_ttl = mod_details_cache_ttl
        self._max_response_size = max_response_size

    def parse_response(
        self, response: Any, current_batch: int
    ) -> list[dict[str, Any]] | None:
        """Extract mod result entries from a batch response.

        Returns None (after logging) when the response is missing,
        too large, or malformed.

        Args:
            response: HTTP response returned by the Steam API.
            current_batch: One-based batch number used in log messages.

        Returns:
            The ``publishedfiledetails`` list, or None when the response is
            unusable.

        """
        if response is None or response.status_code != 200:
            logger.warning(
                f"\u26a0\ufe0f Skipping batch {current_batch} after retries."
            )
            return None
        _headers = getattr(response, "headers", {}) or {}
        try:
            content_length = int(_headers.get("Content-Length", 0))
        except (TypeError, ValueError):
            content_length = 0
        if content_length > self._max_response_size():
            logger.warning(
                f"\u26a0\ufe0f Response too large ({content_length} bytes) "
                f"for batch {current_batch}, skipping"
            )
            return None
        response_data = response.json
        if not isinstance(response_data, dict):
            logger.warning(
                f"\u26a0\ufe0f Unexpected response type for batch "
                f"{current_batch}: expected dict, got {type(response_data).__name__}"
            )
            return None
        response_inner = response_data.get("response")
        if not isinstance(response_inner, dict):
            logger.warning(
                f"\u26a0\ufe0f Missing or invalid 'response' key for batch "
                f"{current_batch}"
            )
            return None
        published_details = response_inner.get("publishedfiledetails")
        if not isinstance(published_details, list):
            logger.warning(
                f"\u26a0\ufe0f Missing or invalid 'publishedfiledetails' "
                f"for batch {current_batch}"
            )
            return None
        return published_details

    async def absorb_results(
        self,
        results: list[Any],
        mod_details: dict[str, Any],
        use_cache: bool,
        current_batch: int,
    ) -> None:
        """Store parsed API results into mod details and optionally the cache.

        Args:
            results: Parsed ``publishedfiledetails`` entries.
            mod_details: Mapping updated in place with the absorbed entries.
            use_cache: Whether absorbed entries are persisted to the cache.
            current_batch: One-based batch number used in log messages.

        """
        for result in results:
            if not isinstance(result, dict):
                logger.warning(
                    f"\u26a0\ufe0f Skipping non-dict entry in "
                    f"publishedfiledetails for batch {current_batch}"
                )
                continue
            mod_id = str(result.get("publishedfileid", ""))
            if mod_id:
                mod_details[mod_id] = result
                if use_cache:
                    async with self._cache_lock:
                        cache_service = self._mods_cache_service()
                        if cache_service:
                            cache_service.set_mod_data(
                                mod_id,
                                result,
                                ttl_seconds=(
                                    self._mod_details_cache_ttl()
                                    if callable(self._mod_details_cache_ttl)
                                    else self._mod_details_cache_ttl
                                ),
                            )
