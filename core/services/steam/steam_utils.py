"""Steam Utilities Module.

This module provides shared utility functions for Steam-related services.
It includes connectivity checking and other common functionality used across
different Steam executable finder implementations to avoid code duplication.

Functions:
    check_steam_connectivity: Check basic internet connectivity to Steam services.
    reset_connectivity_cache: Clear the connectivity cache and per-loop fetch locks.

Constants:
    STEAM_STORE_URL: URL for Steam store.
    DEFAULT_USER_AGENT: Default User-Agent string for requests.
    DEFAULT_TIMEOUT_SECONDS: Default timeout for connectivity checks.

Note:
    ``check_steam_connectivity`` is async to avoid blocking the UI during
    network operations. ``reset_connectivity_cache()`` is synchronous for
    testability.

"""

import asyncio
import time
from threading import Lock

import aiohttp

from core.services.steam.async_task_manager import AsyncTaskManager
from core.utils.safe_logging import get_safe_logger

logger = get_safe_logger(__name__)

# Constants
STEAM_STORE_URL = "https://store.steampowered.com/"
DEFAULT_USER_AGENT = "Mozilla/5.0 (compatible; DayZQt/1.0)"
DEFAULT_TIMEOUT_SECONDS = 5.0
CONNECTIVITY_CACHE_TTL_SECONDS = 120.0
# A failed check is cached for less time than a successful one: when the
# network comes back, the status indicator must not stay offline for the
# full success TTL.
CONNECTIVITY_FAILURE_CACHE_TTL_SECONDS = 30.0

# Module-level TTL cache: multiple services poll connectivity around the
# same moments (startup status bar, launch flow), and each check is a full
# HTTPS round-trip to the Steam store. Caching the result for a short TTL
# removes those redundant network round-trips.
_connectivity_cache_lock = Lock()
_connectivity_cache: tuple[float, bool] | None = None

# Last connectivity state reported in the logs. The "verified" debug message
# is only emitted on the first check or when the state flips, so a healthy
# connection does not spam the log at every poll.
_last_logged_connected: bool | None = None

# Module-level asyncio locks keyed by event-loop id. Each loop (main AsyncRuntime
# loop vs. launch-executor thread loop) gets its own lock, avoiding cross-loop
# binding errors when the launch flow runs in a different thread/loop than the
# status-bar ping. reset_connectivity_cache() clears all per-loop locks.
_connectivity_fetch_locks: dict[int, asyncio.Lock] = {}


def reset_connectivity_cache() -> None:
    """Clear the connectivity cache and per-loop fetch locks (mainly for tests)."""
    global _connectivity_cache, _last_logged_connected
    with _connectivity_cache_lock:
        _connectivity_cache = None
    _connectivity_fetch_locks.clear()
    _last_logged_connected = None


async def check_steam_connectivity(
    timeout_seconds: float | None = None,
    user_agent: str | None = None,
    task_manager: AsyncTaskManager | None = None,
    use_cache: bool = True,
) -> bool:
    """Check basic internet connectivity by testing access to Steam's store.

    This verifies that the Steam store is reachable, which indicates
    both internet connectivity and Steam service availability.

    Args:
        timeout_seconds: Request timeout in seconds (default: 5.0).
        user_agent: Custom User-Agent string (default: DayZQt/1.0).
        task_manager: Optional task manager for tracking (allows cancellation).
        use_cache: If True (default), return the cached result while it is
            fresher than its TTL (``CONNECTIVITY_CACHE_TTL_SECONDS`` for a
            successful check, ``CONNECTIVITY_FAILURE_CACHE_TTL_SECONDS`` for
            a failed one); the result of every real check is stored.

    Returns:
        bool: True if Steam store is reachable, False otherwise.

    Example:
        async def check():
            is_connected = await check_steam_connectivity()
            print(f"Steam reachable: {is_connected}")
        asyncio.run(check())

    """
    global _connectivity_cache

    loop_id = id(asyncio.get_running_loop())
    fetch_lock = _connectivity_fetch_locks.get(loop_id)
    if fetch_lock is None:
        fetch_lock = asyncio.Lock()
        _connectivity_fetch_locks[loop_id] = fetch_lock

    timeout_val = (
        timeout_seconds if timeout_seconds is not None else DEFAULT_TIMEOUT_SECONDS
    )
    ua = user_agent if user_agent is not None else DEFAULT_USER_AGENT

    async def _do_check() -> bool:
        global _last_logged_connected
        try:
            timeout = aiohttp.ClientTimeout(total=timeout_val)
            async with aiohttp.ClientSession(timeout=timeout) as session:
                headers = {"User-Agent": ua}
                async with session.get(STEAM_STORE_URL, headers=headers) as response:
                    if response.status == 200:
                        if _last_logged_connected is not True:
                            logger.debug(
                                "Internet connectivity to Steam services verified."
                            )
                        _last_logged_connected = True
                        return True
                    else:
                        logger.warning(
                            f"Steam services returned status {response.status} "
                            "(possible connectivity issue)"
                        )
                        _last_logged_connected = False
                        return False
        except aiohttp.ClientError as e:
            logger.warning(f"Cannot reach Steam services: {e}")
            _last_logged_connected = False
            return False
        except TimeoutError as e:
            logger.warning(f"Timeout connecting to Steam services: {e}")
            _last_logged_connected = False
            return False
        except (OSError, RuntimeError, ValueError) as e:
            logger.error(f"Unexpected error during connectivity check: {e}")
            _last_logged_connected = False
            return False

    async with fetch_lock:
        if use_cache:
            with _connectivity_cache_lock:
                if _connectivity_cache is not None:
                    cached_at, cached_result = _connectivity_cache
                    ttl = (
                        CONNECTIVITY_CACHE_TTL_SECONDS
                        if cached_result
                        else CONNECTIVITY_FAILURE_CACHE_TTL_SECONDS
                    )
                    if time.monotonic() - cached_at < ttl:
                        return cached_result

        result: bool
        if task_manager is not None:
            check_coro = _do_check()
            try:
                task = task_manager.create_task(
                    check_coro, name="steam_connectivity_check"
                )
            except RuntimeError:
                # Manager shutting down / no running loop: the coroutine
                # was never adopted, so close it instead of leaking it.
                check_coro.close()
                logger.warning(
                    "Steam connectivity check task refused by manager; "
                    "treating Steam as unreachable"
                )
                result = False
            else:
                try:
                    result = await task
                except asyncio.CancelledError:
                    current = asyncio.current_task()
                    if current is not None and current.cancelling() > 0:
                        raise
                    # The tracked task itself was cancelled (manager
                    # shutdown): report unreachable instead of aborting
                    # the caller, which never asked to cancel.
                    logger.warning(
                        "Steam connectivity check task cancelled; "
                        "treating Steam as unreachable"
                    )
                    result = False
        else:
            result = await _do_check()

        with _connectivity_cache_lock:
            _connectivity_cache = (time.monotonic(), result)
        return result
