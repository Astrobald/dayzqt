"""Asynchronous HTTP Client Module.

This module provides a centralized asynchronous HTTP client based on aiohttp
for DayZQt. It manages a reusable connection pool to optimize
performance and avoid UI freezes during network operations.

Classes:
    HttpResponse: Normalized HTTP response dataclass.
    AsyncHttpClient: Centralized asynchronous HTTP client based on aiohttp.
    RestClient: High-level REST client based on AsyncHttpClient.

Note:
    The client implements its own async lifecycle management and supports
    cancellation tokens for graceful operation cancellation.

"""

import asyncio
import json
import time
from dataclasses import dataclass
from typing import Any
from urllib.parse import urlparse

import aiohttp

from core.config.app_config import SecurityConfig
from core.utils.async_helpers import close_aiohttp_session
from core.utils.cancellation import CancellationToken
from core.utils.exceptions import EXPECTED_ERRORS
from core.utils.safe_logging import get_safe_logger

logger = get_safe_logger(__name__)


class RateLimiter:
    """Simple rate limiter per domain."""

    def __init__(self, requests_per_minute: int = 60, burst: int = 10):
        """Initialize the RateLimiter."""
        self.requests_per_minute = requests_per_minute
        self.burst = burst
        self.tokens: float = float(burst)
        self.last_update = time.time()
        self._lock = asyncio.Lock()

    async def acquire(self) -> None:
        """Acquire permission to make a request."""
        async with self._lock:
            now = time.time()
            elapsed = now - self.last_update
            # Add tokens based on elapsed time
            self.tokens = float(
                min(
                    self.burst,
                    self.tokens + elapsed * (self.requests_per_minute / 60.0),
                )
            )
            self.last_update = now

            if self.tokens < 1:
                # Calculate wait time needed for 1 token
                wait_time = (1 - self.tokens) / (self.requests_per_minute / 60.0)
                logger.debug(f"Rate limiting: waiting {wait_time:.2f}s")
                await asyncio.sleep(wait_time)
                # The wait refilled the bucket to exactly 1 token.
                self.tokens = 1
                self.last_update = time.time()

            self.tokens -= 1


@dataclass
class HttpResponse:
    """Normalized HTTP response.

    Provides a standardized interface for HTTP responses with convenient
    properties for JSON parsing and text content access.

    Attributes:
        status_code: HTTP status code.
        content: Response content as string.
        headers: Response headers as dictionary.
        url: Final URL after redirects.
        elapsed_ms: Request duration in milliseconds.

    """

    status_code: int
    content: str
    headers: dict[str, str]
    url: str
    elapsed_ms: int

    @property
    def json(self) -> Any:
        """Parses the JSON content."""
        try:
            return json.loads(self.content)
        except json.JSONDecodeError as e:
            logger.error(f"JSON decode error: {e}")
            return None

    @property
    def text(self) -> str:
        """Returns the text content."""
        return self.content


class AsyncHttpClient:
    """Centralized asynchronous HTTP client based on aiohttp.

    Manages a reusable connection pool to optimize performance and avoid
    UI freezes during network operations. Uses consistent async patterns
    and supports cancellation tokens.

    Attributes:
        runtime: AsyncRuntime instance for execution.
        timeout: aiohttp ClientTimeout configuration.
        max_connections: Maximum number of simultaneous connections.
        max_connections_per_host: Max number of connections per host.
        _session: aiohttp ClientSession instance.
        _session_lock: Lock for session creation.
        _bound_loop: Event loop reference for session binding.
        _stats: Dictionary tracking request statistics.
        _rate_limiters: Dictionary of RateLimiter per domain.

    """

    def __init__(
        self,
        runtime: Any,
        timeout: float = 30.0,
        max_connections: int = 100,
        max_connections_per_host: int = 10,
    ):
        """Initialize the asynchronous HTTP client.

        Args:
            runtime: AsyncRuntime instance for execution.
            timeout: Default timeout in seconds.
            max_connections: Maximum number of simultaneous connections.
            max_connections_per_host: Max number of connections per host.

        """
        self.logger = get_safe_logger(self.__class__.__name__)
        self.default_timeout = timeout
        self.runtime = runtime
        self.timeout = aiohttp.ClientTimeout(total=timeout)
        self.max_connections = max_connections
        self.max_connections_per_host = max_connections_per_host

        self._session: aiohttp.ClientSession | None = None
        self._session_lock: asyncio.Lock | None = None
        self._session_lock_loop: asyncio.AbstractEventLoop | None = None
        self._bound_loop: asyncio.AbstractEventLoop | None = None

        # Statistics
        self._stats = {
            "requests_count": 0,
            "total_time_ms": 0,
            "errors_count": 0,
        }

        # Rate limiters per domain
        self._rate_limiters: dict[str, RateLimiter] = {}

        logger.info(f"AsyncHttpClient initialized (max_connections={max_connections})")

    def _get_rate_limiter(self, url: str) -> RateLimiter:
        """Get or create rate limiter for the domain."""
        domain = urlparse(url).netloc
        if domain not in self._rate_limiters:
            self._rate_limiters[domain] = RateLimiter(
                requests_per_minute=SecurityConfig.DEFAULT_RATE_LIMIT_PER_MINUTE,
                burst=SecurityConfig.RATE_LIMIT_BURST,
            )
        return self._rate_limiters[domain]

    async def _get_session(self) -> aiohttp.ClientSession:
        """Create or retrieves the aiohttp session, closed on error."""
        current_loop = asyncio.get_running_loop()

        # \U0001f534 CRITICAL CHECK:
        # AsyncIO primitives (Lock, ClientSession) are BOUND TO THEIR CREATION LOOP
        # If the loop was closed and replaced, EVERYTHING is dead, even if `closed` is False
        if self._bound_loop is not None and self._bound_loop is not current_loop:
            logger.debug("\U0001f504 Event loop changed, recreating session and lock")
            # Swap the loop-bound state synchronously, before any await:
            # a concurrent coroutine on the new loop then sees the fresh
            # lock instead of racing the reset (double session creation,
            # orphaned first session) while the old close is in flight.
            old_session = self._session
            self._session = None
            self._session_lock = asyncio.Lock()
            self._session_lock_loop = current_loop
            self._bound_loop = None
            self._rate_limiters.clear()
            if old_session is not None and not old_session.closed:
                # Best-effort, as the previous self.close() call was: the
                # owner loop may be dead precisely in this scenario, and
                # a failed stale-session close must not fail the request
                # that triggered the loop change.
                try:
                    await close_aiohttp_session(old_session)
                except EXPECTED_ERRORS as e:
                    logger.warning(f"Error closing stale HTTP session: {e}")

        # A lock left behind by a failed creation on a now-dead loop is
        # stale even though _bound_loop is None (it is only set after a
        # session exists): replace it synchronously on loop change.
        if (
            self._session_lock is not None
            and self._session_lock_loop is not None
            and self._session_lock_loop is not current_loop
            and self._bound_loop is None
        ):
            self._session_lock = asyncio.Lock()
            self._session_lock_loop = current_loop

        # Create lock lazily - NEVER create asyncio primitives in __init__ !
        if self._session_lock is None:
            self._session_lock = asyncio.Lock()
            self._session_lock_loop = current_loop

        # Protect session creation with lock to prevent race condition
        async with self._session_lock:
            if self._session is None or self._session.closed:
                connector = aiohttp.TCPConnector(
                    limit=self.max_connections,
                    limit_per_host=self.max_connections_per_host,
                    ttl_dns_cache=300,
                    use_dns_cache=True,
                    enable_cleanup_closed=True,
                    force_close=True,  # Force close connections to prevent warnings
                )

                session_to_close = None
                try:
                    session_to_close = aiohttp.ClientSession(
                        connector=connector,
                        timeout=self.timeout,
                        headers={
                            "User-Agent": "DayZQt/1.0 (AsyncHttpClient)",
                            "Accept": "application/json,text/plain,*/*",
                            "Accept-Encoding": "gzip,deflate",
                            "Connection": "keep-alive",
                        },
                    )
                    self._session = session_to_close
                    # \u2705 Save the EXACT reference of the loop we are attached to
                    self._bound_loop = current_loop
                    logger.debug(
                        f"\u2705 Created new HTTP session attached to loop {id(current_loop)}"
                    )
                except EXPECTED_ERRORS:
                    # Close session on error to prevent connection leaks
                    if session_to_close and not session_to_close.closed:
                        await session_to_close.close()
                    raise

        return self._session

    async def close(self) -> None:
        """Gracefully closes the HTTP session."""
        if self._session and not self._session.closed:
            try:
                await close_aiohttp_session(self._session)
                logger.debug("AsyncHttpClient session closed")
            except EXPECTED_ERRORS as e:
                logger.error(f"Error closing HTTP session: {e}")

    async def _make_request(
        self,
        method: str,
        url: str,
        cancellation_token: CancellationToken | None = None,
        **kwargs: Any,
    ) -> HttpResponse:
        """Make an HTTP request.

        Args:
            method: HTTP method (GET, POST, etc.)
            url: Request URL.
            cancellation_token: Optional cancellation token.
            **kwargs: Additional arguments for aiohttp.

        Returns:
            Normalized HttpResponse.

        """
        # Check cancellation before starting
        if cancellation_token and cancellation_token.is_cancelled:
            raise asyncio.CancelledError("Request cancelled before start")

        start_time = time.time()
        # Resolve the session first: it detects event-loop changes and resets
        # loop-bound state (including rate limiters) before they are used.
        session = await self._get_session()

        # Apply rate limiting per domain
        rate_limiter = self._get_rate_limiter(url)
        await rate_limiter.acquire()

        try:
            if cancellation_token:
                # Create a task for the request context manager
                # Note: This is tricky because session.request returns a context manager, not a coroutine directly awaited for the response body
                # Correct way with aiohttp:
                async with session.request(method, url, **kwargs) as response:
                    # Check cancellation again
                    if cancellation_token.is_cancelled:
                        raise asyncio.CancelledError("Request cancelled during headers")

                    # Read content with cancellation support (token.create_task for propagation)
                    content_task = cancellation_token.create_task(response.text())
                    cancel_task = cancellation_token.create_task(
                        cancellation_token.wait()
                    )

                    done, pending = await asyncio.wait(
                        [content_task, cancel_task],
                        return_when=asyncio.FIRST_COMPLETED,
                    )

                    # Cancel the loser so no task stays pending on
                    # token.wait() (or on response.text()) after the race.
                    for pending_task in pending:
                        pending_task.cancel()

                    if cancel_task in done:
                        content_task.cancel()
                        raise asyncio.CancelledError(
                            "Request cancelled during body download"
                        )

                    content = content_task.result()

                    elapsed_ms = int((time.time() - start_time) * 1000)

                    # Update statistics
                    self._stats["requests_count"] += 1
                    self._stats["total_time_ms"] += elapsed_ms

                    if response.status >= 400:
                        self._stats["errors_count"] += 1
                        logger.warning(f"HTTP {response.status} for {url}")

                    return HttpResponse(
                        status_code=response.status,
                        content=content,
                        headers=dict(response.headers),
                        url=str(response.url),
                        elapsed_ms=elapsed_ms,
                    )
            else:
                # Standard path without manual cancellation handling (faster)
                async with session.request(method, url, **kwargs) as response:
                    content = await response.text()
                    elapsed_ms = int((time.time() - start_time) * 1000)

                    # Update statistics
                    self._stats["requests_count"] += 1
                    self._stats["total_time_ms"] += elapsed_ms

                    if response.status >= 400:
                        self._stats["errors_count"] += 1
                        logger.warning(f"HTTP {response.status} for {url}")

                    return HttpResponse(
                        status_code=response.status,
                        content=content,
                        headers=dict(response.headers),
                        url=str(response.url),
                        elapsed_ms=elapsed_ms,
                    )

        except TimeoutError:
            self._stats["errors_count"] += 1
            logger.error(f"Timeout for {url}")
            raise
        except asyncio.CancelledError:
            logger.info(f"Request cancelled: {url}")
            raise
        except aiohttp.ClientError as e:
            # aiohttp.ClientError is not an OSError: without translation it
            # bypasses every upstream handler (EXPECTED_ERRORS, retry loops)
            # and defeats the stale-cache fallback on plain connectivity
            # loss. ConnectionError is an OSError, so it is handled like any
            # other network failure.
            self._stats["errors_count"] += 1
            logger.error(f"HTTP client error for {url}: {e}")
            raise ConnectionError(f"HTTP request failed for {url}: {e}") from e
        except (OSError, RuntimeError, ConnectionError) as e:
            self._stats["errors_count"] += 1
            logger.error(f"HTTP request error for {url}: {e}")
            raise

    async def get(
        self,
        url: str,
        params: dict[str, Any] | None = None,
        headers: dict[str, str] | None = None,
        cancellation_token: CancellationToken | None = None,
    ) -> HttpResponse:
        """Perform an asynchronous GET request.

        Args:
            url: Request URL.
            params: Query parameters.
            headers: Additional headers.
            cancellation_token: Cancellation token.

        Returns:
            HttpResponse.

        """
        return await self._make_request(
            "GET",
            url,
            params=params,
            headers=headers,
            cancellation_token=cancellation_token,
        )

    async def post(
        self,
        url: str,
        data: dict[str, Any] | str | None = None,
        json_data: dict[str, Any] | None = None,
        headers: dict[str, str] | None = None,
        cancellation_token: CancellationToken | None = None,
    ) -> HttpResponse:
        """Perform an asynchronous POST request.

        Args:
            url: Request URL.
            data: Data to send (form-encoded).
            json_data: JSON data to send.
            headers: Additional headers.
            cancellation_token: Cancellation token.

        Returns:
            HttpResponse.

        """
        kwargs = {}
        if data is not None:
            kwargs["data"] = data
        if json_data is not None:
            kwargs["json"] = json_data
        if headers is not None:
            kwargs["headers"] = headers

        return await self._make_request(
            "POST", url, cancellation_token=cancellation_token, **kwargs
        )

    async def put(
        self,
        url: str,
        data: dict[str, Any] | str | None = None,
        json_data: dict[str, Any] | None = None,
        headers: dict[str, str] | None = None,
        cancellation_token: CancellationToken | None = None,
    ) -> HttpResponse:
        """Perform an asynchronous PUT request."""
        kwargs = {}
        if data is not None:
            kwargs["data"] = data
        if json_data is not None:
            kwargs["json"] = json_data
        if headers is not None:
            kwargs["headers"] = headers

        return await self._make_request(
            "PUT", url, cancellation_token=cancellation_token, **kwargs
        )

    async def delete(
        self,
        url: str,
        headers: dict[str, str] | None = None,
        cancellation_token: CancellationToken | None = None,
    ) -> HttpResponse:
        """Perform an asynchronous DELETE request."""
        return await self._make_request(
            "DELETE", url, headers=headers, cancellation_token=cancellation_token
        )

    def get_stats(self) -> dict[str, Any]:
        """Return usage statistics."""
        stats = self._stats.copy()
        if stats["requests_count"] > 0:
            stats["avg_time_ms"] = stats["total_time_ms"] // stats["requests_count"]
        else:
            stats["avg_time_ms"] = 0
        return stats

    def reset_stats(self) -> None:
        """Reset statistics to zero."""
        self._stats = {
            "requests_count": 0,
            "total_time_ms": 0,
            "errors_count": 0,
        }


# Specialized Client for REST APIs
class RestClient:
    """High-level REST client based on AsyncHttpClient.

    Provides a convenient interface for REST API interactions with automatic
    URL building and endpoint-based methods.

    Attributes:
        base_url: Base URL of the API.
        http_client: AsyncHttpClient instance for requests.

    """

    def __init__(self, base_url: str, http_client: AsyncHttpClient):
        """Initialize the REST client.

        Args:
            base_url: Base URL of the API.
            http_client: AsyncHttpClient instance.

        """
        self.base_url = base_url.rstrip("/")
        self.http_client = http_client
        logger.info(f"RestClient initialized for {base_url}")

    def _build_url(self, endpoint: str) -> str:
        """Build the full URL for an endpoint."""
        base = self.base_url.rstrip("/")
        path = endpoint.lstrip("/")
        return f"{base}/{path}"

    async def get(
        self,
        endpoint: str,
        params: dict[str, Any] | None = None,
        headers: dict[str, str] | None = None,
        cancellation_token: CancellationToken | None = None,
    ) -> HttpResponse:
        """Perform a GET on the endpoint."""
        url = self._build_url(endpoint)
        return await self.http_client.get(url, params, headers, cancellation_token)

    async def post(
        self,
        endpoint: str,
        data: dict[str, Any] | str | None = None,
        json_data: dict[str, Any] | None = None,
        headers: dict[str, str] | None = None,
        cancellation_token: CancellationToken | None = None,
    ) -> HttpResponse:
        """Perform a POST on the endpoint."""
        url = self._build_url(endpoint)
        return await self.http_client.post(
            url, data, json_data, headers, cancellation_token
        )

    async def put(
        self,
        endpoint: str,
        data: dict[str, Any] | str | None = None,
        json_data: dict[str, Any] | None = None,
        headers: dict[str, str] | None = None,
        cancellation_token: CancellationToken | None = None,
    ) -> HttpResponse:
        """Perform a PUT on the endpoint."""
        url = self._build_url(endpoint)
        return await self.http_client.put(
            url, data, json_data, headers, cancellation_token
        )

    async def delete(
        self,
        endpoint: str,
        headers: dict[str, str] | None = None,
        cancellation_token: CancellationToken | None = None,
    ) -> HttpResponse:
        """Perform a DELETE on the endpoint."""
        url = self._build_url(endpoint)
        return await self.http_client.delete(url, headers, cancellation_token)
