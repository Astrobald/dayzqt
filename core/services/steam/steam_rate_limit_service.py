"""Steam Web API Rate Limit Service.

Centralised proactive rate limiting for all Steam Web API endpoints
(`api.steampowered.com`). Replaces the missing rate limiting in
:class:`~core.services.steam.steam_user_api_client.SteamUserAPIClient`,
:class:`~core.services.mods.workshop_api_client.WorkshopAPIClient`, and
:class:`~core.services.servers.steam_api_server_source.SteamAPIServerSource`.

Design
------
Token-bucket algorithm — same semantics as
:class:`core.services.network.async_http_client.RateLimiter`:

* 60 requests / min steady-state (≈ 1 req/s)
* Burst of 10 requests on cold-start
* Per-caller buckets: Workshop and User-API never share limits
* Optional per-endpoint isolation via the ``endpoint`` parameter
  (key = ``"{caller}:{endpoint}"``)

Thread / async safety
---------------------
Two independent registries, never mixed:

* **async** — ``dict[str, RateLimiter]``
  Event-loop callers (``steam_user_api_client``, ``workshop_api_client``).
* **sync** — ``dict[str, _SyncRateLimiter]``
  :class:`~concurrent.futures.ThreadPoolExecutor` workers and
  plain ``requests`` loops (``steam_api_server_source``).

Usage
-----
::

    # Async caller
    await SteamRateLimitService.acquire("user_api")

    # Sync caller
    SteamRateLimitService.acquire_sync("server_source")

    # Live stats snapshot
    print(SteamRateLimitService.get_stats())
"""

from __future__ import annotations

import asyncio
import threading
import time
from typing import Any, ClassVar


class _SyncRateLimiter:
    """Thread-safe sync token-bucket rate limiter.

    Used by :class:`SteamRateLimitService` for callers that run inside
    :class:`~concurrent.futures.ThreadPoolExecutor` or plain ``requests``
    loops.  Uses ``threading.Lock`` and ``time.monotonic`` — must **not**
    be called from the event-loop thread.

    Args:
        requests_per_minute: Maximum sustained request rate.
        burst:               Maximum burst size (tokens available at t=0).

    """

    def __init__(self, requests_per_minute: int = 60, burst: int = 10) -> None:
        """Initialize the _SyncRateLimiter."""
        if requests_per_minute <= 0:
            raise ValueError("requests_per_minute must be positive")
        if burst <= 0:
            raise ValueError("burst must be positive")
        self.requests_per_minute: int = requests_per_minute
        self.burst: int = burst
        self.tokens: float = float(burst)
        self.last_update: float = time.monotonic()
        self._lock = threading.Lock()

    def acquire(self) -> None:
        """Block until a token is available, then consume it."""
        with self._lock:
            now = time.monotonic()
            elapsed = now - self.last_update
            self.tokens = min(
                self.burst,
                self.tokens + elapsed * (self.requests_per_minute / 60.0),
            )
            self.last_update = now

            if self.tokens < 1.0:
                wait = (1.0 - self.tokens) / (self.requests_per_minute / 60.0)
                time.sleep(wait)
                # The wait refilled the bucket to exactly 1.0 token.
                self.tokens = 1.0
                self.last_update = time.monotonic()

            self.tokens -= 1.0


class RateLimiter:
    """Async token-bucket rate limiter.

    Mirrors :class:`core.services.network.async_http_client.RateLimiter`
    so behaviour is consistent across the codebase.

    Args:
        requests_per_minute: Maximum sustained request rate.
        burst:               Maximum burst size (tokens available at startup).

    """

    def __init__(self, requests_per_minute: int = 60, burst: int = 10) -> None:
        """Initialize the RateLimiter."""
        if requests_per_minute <= 0:
            raise ValueError("requests_per_minute must be positive")
        if burst <= 0:
            raise ValueError("burst must be positive")
        self.requests_per_minute: int = requests_per_minute
        self.burst: int = burst
        self.tokens: float = float(burst)
        self.last_update: float = time.monotonic()
        self._lock = asyncio.Lock()

    async def acquire(self) -> None:
        """Acquire permission to make a request (async token-bucket)."""
        async with self._lock:
            now = time.monotonic()
            elapsed = now - self.last_update
            self.tokens = float(
                min(
                    self.burst,
                    self.tokens + elapsed * (self.requests_per_minute / 60.0),
                )
            )
            self.last_update = now

            if self.tokens < 1.0:
                wait = (1.0 - self.tokens) / (self.requests_per_minute / 60.0)
                await asyncio.sleep(wait)
                # The wait refilled the bucket to exactly 1.0 token.
                self.tokens = 1.0
                self.last_update = time.monotonic()

            self.tokens -= 1.0


class SteamRateLimitService:
    """Singleton centralised rate limiter for all Steam Web API callers.

    Two independent registries are maintained:

    * **async** (``dict[str, RateLimiter]``) — for callers inside the event
      loop
      (:class:`~core.services.steam.steam_user_api_client.SteamUserAPIClient`,
      :class:`~core.services.mods.workshop_api_client.WorkshopAPIClient`).
    * **sync** (``dict[str, _SyncRateLimiter]``) — for callers running in
      :class:`~concurrent.futures.ThreadPoolExecutor` / plain ``requests``
      loops
      (:class:`~core.services.servers.steam_api_server_source.SteamAPIServerSource`).

    Callers identify themselves by a short string key so that unrelated
    callers never share a token bucket.  Defaults (60 RPM, burst 10) match
    :class:`~core.services.network.async_http_client.RateLimiter`.

    Examples::

        # Async caller
        await SteamRateLimitService.acquire("user_api")

        # Sync caller
        SteamRateLimitService.acquire_sync("server_source")

        # State snapshot
        print(SteamRateLimitService.get_stats())
    """

    _instance: ClassVar[SteamRateLimitService | None] = None
    _async_limiter: dict[str, RateLimiter]
    _sync_limiter: dict[str, _SyncRateLimiter]
    _global_limiter: _SyncRateLimiter

    def __new__(cls) -> SteamRateLimitService:
        """Return the shared singleton instance of the rate limit service."""
        if cls._instance is None:
            instance = super().__new__(cls)
            instance._async_limiter = {}
            instance._sync_limiter = {}
            # Global bucket shared across ALL callers (async + sync) to
            # enforce the Steam-wide 60 req/min limit.
            instance._global_limiter = _SyncRateLimiter(burst=100)
            cls._instance = instance
        return cls._instance

    def __init__(self) -> None:
        """Construct; singleton state is initialised in ``__new__``."""

    @staticmethod
    def _rate_key(caller: str, endpoint: str = "") -> str:
        """Return a deterministic map key for a *(caller, endpoint)* pair."""
        return f"{caller}:{endpoint}" if endpoint else caller

    def _async_limiter_for(self, key: str) -> RateLimiter:
        """Return the async rate limiter for a key, creating it if needed."""
        if key not in self._async_limiter:
            self._async_limiter[key] = RateLimiter()
        return self._async_limiter[key]

    def _sync_limiter_for(self, key: str) -> _SyncRateLimiter:
        """Return the sync rate limiter for a key, creating it if needed."""
        if key not in self._sync_limiter:
            self._sync_limiter[key] = _SyncRateLimiter()
        return self._sync_limiter[key]

    # Async API

    @classmethod
    async def acquire(cls, caller: str, endpoint: str = "") -> None:
        """Async rate-limit gate for a Steam Web API call.

        Called **before** each async HTTP request.  Tokens are refilled
        continuously so the steady-state rate is 60 req / min regardless
        of when ``acquire`` is called.

        Args:
            caller:   Short caller identifier (e.g. ``"user_api"``).
            endpoint: Optional sub-endpoint to further isolate bursts
                      (e.g. ``"GetOwnedGames"``).

        """
        key = cls()._rate_key(caller, endpoint)
        # Consume from the caller's per-key bucket
        await cls()._async_limiter_for(key).acquire()
        # Consume from the global bucket (cross-caller coordination)
        await asyncio.to_thread(cls()._global_limiter.acquire)

    # Sync API

    @classmethod
    def acquire_sync(cls, caller: str, endpoint: str = "") -> None:
        """Blocking rate-limit gate for a Steam Web API call.

        Safe in
        :class:`~concurrent.futures.ThreadPoolExecutor` workers and plain
        ``requests`` loops.  Uses ``threading.Lock`` + ``time.monotonic``
        — **must not** be called from the event-loop thread.

        Args:
            caller:   Short caller identifier.
            endpoint: Optional sub-endpoint string.

        """
        key = cls()._rate_key(caller, endpoint)
        # Consume from the caller's per-key bucket
        cls()._sync_limiter_for(key).acquire()
        # Consume from the global bucket (cross-caller coordination)
        cls()._global_limiter.acquire()

    # Introspection

    @classmethod
    def get_stats(cls) -> dict[str, Any]:
        """Return a snapshot of all active per-key limiter state.

        Returns:
            Example::

                {
                    "async_limiters": {
                        "user_api": {
                            "caller": "user_api",
                            "tokens_remaining": <float>,
                            "requests_per_minute": 60,
                            "burst": 10,
                        },
                        ...
                    },
                    "sync_limiters": { ... },
                }

        """
        srv = cls()

        def _snapshot(
            limiters: dict[str, Any],
        ) -> dict[str, Any]:
            snap: dict[str, Any] = {}
            for key, lim in limiters.items():
                snap[key] = {
                    "caller": key,
                    "tokens_remaining": round(lim.tokens, 4),
                    "requests_per_minute": lim.requests_per_minute,
                    "burst": lim.burst,
                }
            return snap

        return {
            "async_limiters": _snapshot(srv._async_limiter),
            "sync_limiters": _snapshot(srv._sync_limiter),
            "global_limiter": {
                "tokens_remaining": round(srv._global_limiter.tokens, 4),
                "requests_per_minute": srv._global_limiter.requests_per_minute,
                "burst": srv._global_limiter.burst,
            },
        }

    @classmethod
    def reset(cls) -> None:
        """Drop all limiter state.

        For use in tests and teardown.  The next ``acquire`` /
        ``acquire_sync`` call rebuilds fresh buckets with defaults.
        """
        cls._instance = None  # recreated on next access
