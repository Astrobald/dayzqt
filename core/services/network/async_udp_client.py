"""Asynchronous UDP Client Module.

This module provides an asynchronous UDP client for A2S (Source Engine)
queries used by DayZQt for game server information. It manages
non-blocking UDP communications with support for multi-packet responses
and fragment reassembly.

Classes:
    A2SFragment: Dataclass for multi-packet packet fragments.
    AsyncUDPClient: Asynchronous UDP client for A2S queries.
    AsyncUDPProtocol: Asynchronous UDP protocol for handling responses.

Note:
    The client supports both IPv4 and IPv6, handles multi-packet responses
    with automatic fragment reassembly, and includes periodic cleanup of
    stale fragment buffers.

"""

import asyncio
import errno
import socket
import struct
import sys
import time
import uuid
from dataclasses import dataclass
from typing import Any

from core.utils.exceptions import EXPECTED_ERRORS
from core.utils.safe_logging import get_safe_logger

logger = get_safe_logger(__name__)

# Constants from original A2S service
HEADER_SIMPLE = b"\xff\xff\xff\xff"
HEADER_MULTI = b"\xfe\xff\xff\xff"
A2S_CHALLENGE_RESPONSE = 0x41
A2S_RULES_RESPONSE = 0x45
A2S_INFO_REQUEST = b"\x54Source Engine Query\x00"
A2S_INFO_RESPONSE = 0x49
A2S_INFO_RESPONSE_LEGACY = 0x6D  # GoldSrc format

# Errno values meaning "no network route at all". UDP errors of this kind
# are delivered asynchronously via error_received while send_and_recv keeps
# waiting for a response that can never arrive — pending requests must be
# failed immediately instead of waiting for the full receive timeout.
FATAL_NETWORK_ERRNOS = frozenset(
    code
    for code in (
        getattr(errno, "ENETUNREACH", None),
        getattr(errno, "ENETDOWN", None),
        getattr(errno, "EHOSTUNREACH", None),
    )
    if code is not None
)


@dataclass
class A2SFragment:
    """Multi-packet packet fragment.

    Represents a single fragment of a multi-packet A2S response that needs
    to be reassembled with other fragments to form the complete response.

    Attributes:
        fragment_count: Total number of fragments in the packet.
        fragment_id: Index of this fragment (0-based).
        payload: Fragment data payload.

    """

    fragment_count: int
    fragment_id: int
    payload: bytes


class AsyncUDPClient:
    """Asynchronous UDP client for A2S queries.

    Manages non-blocking UDP communications for game server queries using
    the Source Engine A2S protocol. Supports both IPv4 and IPv6 addresses
    and handles unique request IDs for reliable response matching.

    Attributes:
        runtime: Optional AsyncRuntime instance.
        _loop: Event loop for UDP operations.
        _transport: Datagram transport for sending/receiving.
        _protocol: Datagram protocol for handling responses.
        _pending_requests: Dictionary of pending requests keyed by request ID.
        _pending_headers: Dictionary of expected response headers keyed by request ID.
        _max_payload_size: Maximum UDP payload size.

    """

    # Maximum UDP payload size (A2S protocol limit)
    MAX_PAYLOAD_SIZE = 1400  # bytes (safe for most networks, avoids fragmentation)

    def __init__(self, runtime: Any | None = None):
        """Initialize the asynchronous UDP client.

        Args:
            runtime: Optional AsyncRuntime instance. If None, uses the current
                    asyncio event loop (qasync in GUI context).

        """
        self.runtime = runtime
        self._loop: asyncio.AbstractEventLoop | None = None
        self._transport: asyncio.DatagramTransport | None = None
        self._protocol: asyncio.DatagramProtocol | None = None
        self._pending_requests: dict[str, asyncio.Future[bytes]] = {}
        # New: Track expected headers for each request to avoid race conditions
        self._pending_headers: dict[str, tuple[int, ...]] = {}
        # Lock for thread-safe access to _pending_requests dict
        self._pending_lock = asyncio.Lock()
        # New: Lock for connection initialization to avoid creating multiple endpoints
        self._init_lock = asyncio.Lock()
        # Address family of the current endpoint; a query to the other family
        # requires a new socket (an AF_INET socket cannot reach IPv6 peers).
        self._family: int | None = None
        # Track all protocols to ensure cleanup tasks are cancelled
        self._all_protocols: list[asyncio.DatagramProtocol] = []
        logger.debug("AsyncUDPClient initialized")

    @staticmethod
    def _get_address_family(ip: str) -> int:
        """Determine socket address family from IP address."""
        try:
            socket.inet_pton(socket.AF_INET6, ip)
            return socket.AF_INET6
        except OSError:
            return socket.AF_INET

    async def _ensure_connection(self, address: tuple[str, int] | None = None) -> None:
        """Ensure an active UDP connection for the target address family."""
        family = self._get_address_family(address[0]) if address else socket.AF_INET

        # A transport (and the asyncio locks) from a previous loop is dead
        # even when not closing: after a runtime restart the old loop may
        # be closed while is_closing() still reports False. Swap the
        # loop-bound state synchronously, before any await, then fall
        # through to recreation below.
        current_loop = asyncio.get_running_loop()
        # Keyed on _loop alone: a failed create_datagram_endpoint leaves
        # _transport None but _loop (and the locks) bound to the old loop.
        if self._loop is not None and self._loop is not current_loop:
            logger.debug("UDP event loop changed, recreating endpoint and locks")
            old_transport = self._transport
            self._transport = None
            self._protocol = None
            self._loop = None
            self._family = None
            self._pending_requests = {}
            self._pending_headers = {}
            self._pending_lock = asyncio.Lock()
            self._init_lock = asyncio.Lock()
            self._all_protocols.clear()
            if old_transport is not None:
                try:
                    old_transport.close()
                except EXPECTED_ERRORS as e:
                    logger.debug(f"Error closing stale UDP transport: {e}")

        if (
            self._transport is not None
            and not self._transport.is_closing()
            and self._family == family
        ):
            return

        async with self._init_lock:
            # Re-check inside lock
            if (
                self._transport is not None
                and not self._transport.is_closing()
                and self._family == family
            ):
                return

            if self._transport is not None and not self._transport.is_closing():
                # The target family changed (e.g. first query was IPv4, now
                # IPv6): the existing socket cannot reach the new peer, so it
                # must be replaced.
                logger.debug(
                    f"UDP address family changed to {family}, recreating endpoint"
                )
                # Drop the stale protocol from the cleanup list: the socket
                # it belonged to is gone, and re-querying at close() would
                # only keep references alive.
                if self._protocol is not None and self._protocol in self._all_protocols:
                    self._all_protocols.remove(self._protocol)
                self._transport.close()
                self._transport = None
                self._protocol = None

            # Always use the current running loop (this coroutine runs on that loop)
            try:
                self._loop = asyncio.get_running_loop()
            except RuntimeError:
                raise RuntimeError(
                    "No running event loop. AsyncUDPClient must be used within an async context "
                    "or after AsyncRuntime.start()"
                ) from None

            logger.debug(f"Creating UDP endpoint (family={family})...")
            # Pass the pending lock and headers to the protocol
            self._transport, self._protocol = await self._loop.create_datagram_endpoint(
                lambda: AsyncUDPProtocol(
                    self._pending_requests, self._pending_headers, self._pending_lock
                ),
                family=family,
                # SO_REUSEPORT does not exist on Windows: passing
                # reuse_port=True makes create_datagram_endpoint raise
                # ValueError and breaks every A2S query there.
                reuse_port=sys.platform != "win32",
            )
            self._family = family
            # Track this protocol for cleanup
            self._all_protocols.append(self._protocol)
            logger.debug(f"UDP connection established (family={family})")

    async def send_and_recv(
        self,
        address: tuple[str, int],
        payload: bytes,
        timeout: float = 3.0,
        expected_headers: tuple[int, ...] | None = None,
    ) -> bytes:
        """Send a UDP request and wait for the response.

        Args:
            address: Address (ip, port)
            payload: Data to send
            timeout: Timeout in seconds
            expected_headers: Optional tuple of allowed first bytes in the response payload.
                            Used to disambiguate parallel queries to the same address.

        Returns:
            Response received

        Raises:
            ValueError: If payload exceeds maximum size.

        """
        # Validate payload size
        if len(payload) > self.MAX_PAYLOAD_SIZE:
            raise ValueError(
                f"UDP payload too large: {len(payload)} bytes (max {self.MAX_PAYLOAD_SIZE})"
            )

        await self._ensure_connection(address)

        # Use unique ID instead of timestamp for better reliability
        request_id = f"{address[0]}:{address[1]}:{uuid.uuid4().hex[:8]}"
        future: asyncio.Future[bytes] = asyncio.Future()

        # Protect pending_requests dict access with lock
        async with self._pending_lock:
            self._pending_requests[request_id] = future
            if expected_headers:
                self._pending_headers[request_id] = expected_headers

        try:
            packet = HEADER_SIMPLE + payload
            if self._transport is not None:
                self._transport.sendto(packet, address)
            else:
                raise RuntimeError("Transport not available")

            # Wait for the response with timeout
            response = await asyncio.wait_for(future, timeout=timeout)
            return response

        except TimeoutError:
            logger.warning(f"UDP timeout for {address}")
            raise
        except (OSError, RuntimeError, ConnectionError) as e:
            logger.error(f"UDP error for {address}: {e}")
            raise
        finally:
            # Protect pending_requests dict access with lock
            async with self._pending_lock:
                if request_id in self._pending_requests:
                    del self._pending_requests[request_id]
                if request_id in self._pending_headers:
                    del self._pending_headers[request_id]

    async def close(self) -> None:
        """Close the UDP connection and cancel all cleanup tasks."""
        # Cancel cleanup tasks for all protocols
        for protocol in self._all_protocols:
            try:
                if isinstance(protocol, AsyncUDPProtocol) and protocol._cleanup_task:
                    cleanup_task = protocol._cleanup_task
                    if not cleanup_task.done():
                        cleanup_task.cancel()
                        try:
                            await asyncio.wait_for(cleanup_task, timeout=1.0)
                        except asyncio.CancelledError:
                            logger.debug("Fragment cleanup task cancelled")
                        except TimeoutError:
                            logger.debug("Fragment cleanup task cancellation timeout")
            except EXPECTED_ERRORS as e:
                logger.debug(f"Error during protocol cleanup: {e}")

        if self._transport and not self._transport.is_closing():
            self._transport.close()
            logger.debug("UDP connection closed")

        # Clear protocol list
        self._all_protocols.clear()

    def __del__(self) -> None:
        """Cleanup on destruction (safe check)."""
        # Safe check - only close if transport exists and not already closing
        if self._transport is not None and not self._transport.is_closing():
            try:
                self._transport.close()
            except EXPECTED_ERRORS as e:
                # Ignore errors during cleanup in __del__
                logger.debug(f"Error closing transport in __del__: {e}")


class AsyncUDPProtocol(asyncio.DatagramProtocol):
    """Asynchronous UDP protocol for handling responses.

    Handles incoming UDP datagrams, processes both simple and multi-packet
    responses, and manages fragment reassembly. Includes periodic cleanup
    of stale fragment buffers to prevent memory leaks.

    Attributes:
        pending_requests: Dictionary of pending requests to complete.
        pending_headers: Dictionary of expected response headers.
        _fragments: Dictionary storing fragments by (address, packet ID).
        _fragment_timestamps: Dictionary tracking fragment creation times.
        _recently_cleaned: Dictionary tracking keys cleaned up recently, for
            detecting late-arriving fragments after cleanup.
        _cleanup_task: Task for periodic fragment cleanup.
        _pending_lock: Lock for thread-safe access to shared data.

    Class Attributes:
        FRAGMENT_CLEANUP_INTERVAL: Cleanup interval in seconds (30.0).

    """

    # Cleanup interval for stale fragments (seconds)
    FRAGMENT_CLEANUP_INTERVAL = 10.0
    # Bounds on reassembly state: a hostile or spoofed peer could otherwise
    # grow _fragments within the cleanup window by sending multi-packet
    # headers with huge fragment counts or many distinct packet IDs.
    MAX_FRAGMENT_COUNT = 64
    MAX_FRAGMENT_SETS = 512

    def __init__(
        self,
        pending_requests: dict[str, asyncio.Future[bytes]],
        pending_headers: dict[str, tuple[int, ...]],
        pending_lock: asyncio.Lock,
    ):
        """Initialize the protocol.

        Args:
            pending_requests: Dictionary of pending requests
            pending_headers: Dictionary of expected response headers
            pending_lock: Lock for thread-safe access to shared data

        """
        self.pending_requests = pending_requests
        self.pending_headers = pending_headers
        self._pending_lock = pending_lock
        # Store fragments by (address, packet_id) for proper reassembly
        self._fragments: dict[tuple[tuple[str, int], int], dict[int, A2SFragment]] = {}
        self._fragment_timestamps: dict[tuple[tuple[str, int], int], float] = {}
        self._recently_cleaned: dict[tuple[tuple[str, int], int], float] = {}
        self._cleanup_task: asyncio.Task[None] | None = None

    def connection_made(self, transport: asyncio.BaseTransport) -> None:
        """Handle when connection is established."""
        # Start periodic cleanup of stale fragments
        from core.utils.async_helpers import safe_create_task

        self._cleanup_task = safe_create_task(self._periodic_fragment_cleanup())

    async def _periodic_fragment_cleanup(self) -> None:
        """Periodically clean up stale fragment buffers."""
        from core.utils.async_helpers import wait_on_loop_timer

        try:
            while True:
                await wait_on_loop_timer(self.FRAGMENT_CLEANUP_INTERVAL)
                try:
                    self.cleanup_stale_fragments()
                except (
                    AttributeError,
                    RuntimeError,
                    OSError,
                    ValueError,
                    TypeError,
                ) as e:
                    logger.error(f"Error in fragment cleanup: {e}")
        except asyncio.CancelledError:
            logger.debug("Fragment cleanup task cancelled")

    def connection_lost(self, exc: Exception | None) -> None:
        """Handle connection loss (ensure cleanup task is cancelled)."""
        # Cancel cleanup task to prevent orphaned tasks
        if self._cleanup_task and not self._cleanup_task.done():
            self._cleanup_task.cancel()
            logger.debug("Cleanup task cancelled in connection_lost")
        if exc:
            logger.error(f"UDP connection lost: {exc}")
        else:
            logger.debug("UDP connection closed")

    def datagram_received(self, data: bytes, addr: tuple[str, int]) -> None:
        """Handle datagram reception.

        Args:
            data: Received data
            addr: Sender address

        """
        try:
            # Process simple and multi-packet packets
            if data.startswith(HEADER_SIMPLE):
                # Simple packet
                payload = data[4:]  # Remove header
                addr_key = f"{addr[0]}:{addr[1]}"
                self._complete_request(addr_key, payload)

            elif data.startswith(HEADER_MULTI):
                # Multi-packet packet
                self._handle_fragment(data, addr)

        except (OSError, RuntimeError, ValueError, struct.error) as e:
            logger.error(f"Error processing UDP packet from {addr}: {e}")

    def _handle_fragment(self, data: bytes, addr: tuple[str, int]) -> None:
        """Handle a multi-packet packet fragment.

        Optimized to process fragments synchronously into buffers
        to reduce task overhead.
        """
        try:
            # Parse multi-packet header
            if len(data) < 14:
                logger.warning(f"Fragment too short from {addr}: {len(data)} bytes")
                return

            # Format: 0xFE 0xFF 0xFF 0xFF + packet_id (4) + size_info (4) + frag_id (1) + frag_count (1)
            packet_id = struct.unpack("<i", data[4:8])[0]
            size_info = struct.unpack("<I", data[8:12])[0]
            is_compressed = bool(size_info & 0x80000000)

            fragment_id = data[12]
            fragment_count = data[13]
            payload = data[14:]

            if is_compressed:
                # Still log once per packet if compressed
                logger.warning(
                    f"Received compressed multi-packet from {addr} (ID: {packet_id}) - "
                    "LZSS decompression not implemented"
                )

            # Validate fragment parameters
            if (
                not fragment_count
                or fragment_count > self.MAX_FRAGMENT_COUNT
                or fragment_id >= fragment_count
            ):
                logger.warning(
                    f"Invalid fragment index {fragment_id}/{fragment_count} "
                    f"for packet {packet_id} from {addr}"
                )
                return

            # Bound the number of concurrent reassembly buffers.
            key = (addr, packet_id)
            if key not in self._fragments and (
                len(self._fragments) >= self.MAX_FRAGMENT_SETS
            ):
                logger.warning(
                    f"Fragment buffer limit reached ({self.MAX_FRAGMENT_SETS}); "
                    f"dropping packet {packet_id} from {addr}"
                )
                return

            # Store fragment synchronously (since we are on the loop)
            # Use unique key (addr, packet_id) to avoid cross-server collisions
            if key not in self._fragments:
                # Check if this fragment arrived after its buffer was cleaned up
                if key in self._recently_cleaned:
                    logger.warning(
                        f"Late fragment {fragment_id}/{fragment_count} for "
                        f"packet {packet_id} from {addr} arrived after "
                        "cleanup — starting new reassembly"
                    )
                    del self._recently_cleaned[key]
                self._fragments[key] = {}
                self._fragment_timestamps[key] = time.time()
                logger.debug(
                    f"Started reassembling packet {packet_id} from {addr} "
                    f"({fragment_count} fragments expected)"
                )

            self._fragments[key][fragment_id] = A2SFragment(
                fragment_count=fragment_count,
                fragment_id=fragment_id,
                payload=payload,
            )

            # Check if reassembly is complete
            fragments = self._fragments[key]
            if len(fragments) == fragment_count:
                # Reassemble directly
                complete_payload = b"".join(
                    fragments[i].payload for i in range(fragment_count)
                )

                # Clean up fragment storage
                del self._fragments[key]
                del self._fragment_timestamps[key]

                # Complete the request
                addr_key = f"{addr[0]}:{addr[1]}"
                self._complete_request(addr_key, complete_payload)
                logger.debug(
                    f"Successfully reassembled packet {packet_id} from {addr} "
                    f"({len(complete_payload)} bytes)"
                )

        except (OSError, RuntimeError, ValueError, struct.error) as e:
            logger.error(f"Error handling fragment from {addr}: {e}")

    def cleanup_stale_fragments(self, max_age_seconds: float = 10.0) -> None:
        """Clean up stale fragment buffers that never completed.

        Args:
            max_age_seconds: Maximum age of fragments before cleanup

        """
        current_time = time.time()
        stale_keys = [
            key
            for key, timestamp in self._fragment_timestamps.items()
            if current_time - timestamp > max_age_seconds
        ]

        for key in stale_keys:
            addr, packet_id = key
            del self._fragments[key]
            del self._fragment_timestamps[key]
            self._recently_cleaned[key] = current_time
            logger.debug(
                f"Cleaned up stale fragments for packet {packet_id} from {addr}"
            )

        if stale_keys:
            logger.info(f"Cleaned up {len(stale_keys)} stale fragment buffers")

        # Expire entries in _recently_cleaned older than max_age_seconds*2
        cutoff = current_time - max_age_seconds * 2
        expired = [k for k, t in self._recently_cleaned.items() if t < cutoff]
        for key in expired:
            del self._recently_cleaned[key]

    def _complete_request(self, addr_key: str, payload: bytes) -> None:
        """Complete a pending request with response disambiguation.

        Args:
            addr_key: Address key (ip:port)
            payload: Complete payload

        """
        if not payload:
            return

        header = payload[0]

        # Protect access to pending_requests with lock
        # Note: Future.set_result must be called from the loop thread.
        # We are already on the loop thread in datagram_received.
        async def _complete() -> None:
            async with self._pending_lock:
                # 1. Try to find an exact match: address AND expected header byte
                # This is the primary disambiguation for parallel INFO/RULES queries.
                # The trailing ":" prevents prefix collisions between ports
                # (e.g. :80 vs :8000 on the same IP).
                addr_prefix = addr_key + ":"
                for request_id, future in self.pending_requests.items():
                    if request_id.startswith(addr_prefix) and not future.done():
                        expected = self.pending_headers.get(request_id)
                        if expected and header in expected:
                            future.set_result(payload)
                            return

                # 2. Fallback: match first request for this address that has NO expected headers
                # (for generic UDP use)
                for request_id, future in self.pending_requests.items():
                    if (
                        request_id.startswith(addr_prefix)
                        and not future.done()
                        and request_id not in self.pending_headers
                    ):
                        future.set_result(payload)
                        return

                # 3. Final fallback: match the first available request for this address
                # This ensures we don't drop responses if expectations were slightly off
                # or if the server responded with an unexpected but valid type (like INFO for RULES).
                for request_id, future in self.pending_requests.items():
                    if request_id.startswith(addr_prefix) and not future.done():
                        future.set_result(payload)
                        return

                # If no match found at all
                logger.debug(
                    f"Discarded UDP packet from {addr_key} (header 0x{header:02x}): "
                    "no pending request matched address or header"
                )

        # Use safe_create_task to handle qasync edge cases.
        # If we were on a single-threaded loop and using a regular dict without
        # cross-coroutine iteration risks, we could avoid this.
        from core.utils.async_helpers import safe_create_task

        safe_create_task(_complete())

    def error_received(self, exc: Exception) -> None:
        """Handle receive errors."""
        if isinstance(exc, OSError) and exc.errno in FATAL_NETWORK_ERRNOS:
            logger.error(
                "UDP network unreachable (%s): failing %d pending request(s)",
                exc,
                len(self.pending_requests),
            )
            from core.utils.async_helpers import safe_create_task

            safe_create_task(self._fail_all_pending(exc))
            return
        logger.error(f"UDP protocol error: {exc}")

    async def _fail_all_pending(self, exc: OSError) -> None:
        """Fail all pending requests with a fatal network error."""
        async with self._pending_lock:
            pending = list(self.pending_requests.items())
            self.pending_requests.clear()
            self.pending_headers.clear()
        for _request_id, future in pending:
            if not future.done():
                future.set_exception(exc)
        logger.debug("Failed %d pending UDP request(s): %s", len(pending), exc)
