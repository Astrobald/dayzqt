"""Tests for AsyncUDPClient and AsyncUDPProtocol."""

import asyncio
import contextlib
import errno
import socket
import struct
import time
from typing import Any, cast
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from core.services.network.async_udp_client import (
    HEADER_MULTI,
    HEADER_SIMPLE,
    AsyncUDPClient,
    AsyncUDPProtocol,
)


def _make_protocol() -> tuple[AsyncUDPProtocol, dict[str, Any], dict[str, Any]]:
    pending_requests: dict[str, Any] = {}
    pending_headers: dict[str, Any] = {}
    protocol = AsyncUDPProtocol(pending_requests, pending_headers, asyncio.Lock())
    return protocol, pending_requests, pending_headers


def _fragment_packet(
    packet_id: int,
    frag_id: int,
    frag_count: int,
    payload: bytes,
    compressed: bool = False,
) -> bytes:
    size_info = len(payload) | (0x80000000 if compressed else 0)
    return (
        HEADER_MULTI
        + struct.pack("<i", packet_id)
        + struct.pack("<I", size_info)
        + struct.pack("<BB", frag_id, frag_count)
        + payload
    )


class TestAddressFamily:
    def test_ipv4(self) -> None:
        assert AsyncUDPClient._get_address_family("127.0.0.1") == socket.AF_INET

    def test_ipv6(self) -> None:
        assert AsyncUDPClient._get_address_family("::1") == socket.AF_INET6

    def test_invalid_falls_back_to_ipv4(self) -> None:
        assert AsyncUDPClient._get_address_family("not-an-ip") == socket.AF_INET


class _EchoProtocol(asyncio.DatagramProtocol):
    """Echo server: replies with the received datagram unchanged."""

    def connection_made(self, transport: asyncio.BaseTransport) -> None:
        self.transport = transport

    def datagram_received(self, data: bytes, addr: Any) -> None:
        # Selector datagram transports only register as DatagramTransport
        # on Python 3.12+; cast keeps mypy happy on every supported version.
        transport = cast(asyncio.DatagramTransport, self.transport)
        transport.sendto(data, addr)


class _SinkProtocol(asyncio.DatagramProtocol):
    """Server that never replies."""

    def datagram_received(self, data: bytes, addr: Any) -> None:
        pass


async def _start_server(proto_cls: type) -> tuple[Any, int]:
    loop = asyncio.get_running_loop()
    transport, _ = await loop.create_datagram_endpoint(
        proto_cls, local_addr=("127.0.0.1", 0)
    )
    port = transport.get_extra_info("sockname")[1]
    return transport, port


@pytest.mark.asyncio
class TestAsyncUDPClientNetwork:
    async def test_send_and_recv_roundtrip(self) -> None:
        server_transport, port = await _start_server(_EchoProtocol)
        client = AsyncUDPClient()
        try:
            response = await client.send_and_recv(
                ("127.0.0.1", port), b"ping", timeout=2.0
            )
            assert response == b"ping"
        finally:
            await client.close()
            server_transport.close()

    async def test_send_and_recv_with_expected_headers(self) -> None:
        server_transport, port = await _start_server(_EchoProtocol)
        client = AsyncUDPClient()
        try:
            response = await client.send_and_recv(
                ("127.0.0.1", port),
                b"ping",
                timeout=2.0,
                expected_headers=(ord("p"),),
            )
            assert response == b"ping"
        finally:
            await client.close()
            server_transport.close()

    async def test_send_and_recv_timeout(self) -> None:
        server_transport, port = await _start_server(_SinkProtocol)
        client = AsyncUDPClient()
        try:
            with pytest.raises(TimeoutError):
                await client.send_and_recv(("127.0.0.1", port), b"ping", timeout=0.3)
        finally:
            await client.close()
            server_transport.close()

    async def test_payload_too_large_rejected(self) -> None:
        client = AsyncUDPClient()
        try:
            with pytest.raises(ValueError, match="too large"):
                await client.send_and_recv(
                    ("127.0.0.1", 1), b"x" * (AsyncUDPClient.MAX_PAYLOAD_SIZE + 1)
                )
        finally:
            await client.close()

    async def test_ensure_connection_reuses_transport(self) -> None:
        client = AsyncUDPClient()
        try:
            await client._ensure_connection(("127.0.0.1", 9999))
            first = client._transport
            await client._ensure_connection(("127.0.0.1", 9999))
            assert client._transport is first
        finally:
            await client.close()

    async def test_loop_change_recreates_transport_and_locks(self) -> None:
        """A stale-loop transport must not be reused after loop change."""
        client = AsyncUDPClient()
        transports = []
        for _ in range(2):
            t = MagicMock()
            t.is_closing.return_value = False
            transports.append(t)

        def _mock_loop(name: str) -> MagicMock:
            mock = MagicMock()
            mock.create_datagram_endpoint = AsyncMock(
                side_effect=(
                    [(transports[0], MagicMock())]
                    if name == "a"
                    else [(transports[1], MagicMock())]
                )
            )
            return mock

        loop_a, loop_b = _mock_loop("a"), _mock_loop("b")
        try:
            with patch("asyncio.get_running_loop", return_value=loop_a):
                await client._ensure_connection(("127.0.0.1", 9999))
            old_lock = client._pending_lock

            with patch("asyncio.get_running_loop", return_value=loop_b):
                await client._ensure_connection(("127.0.0.1", 9999))

            assert client._transport is transports[1]
            transports[0].close.assert_called_once()
            assert client._pending_lock is not old_lock
        finally:
            await client.close()

    async def test_failed_creation_on_dead_loop_recovers_next_loop(self) -> None:
        """Failed endpoint creation leaves _loop set; next loop must swap."""
        client = AsyncUDPClient()
        transport_b = MagicMock()
        transport_b.is_closing.return_value = False
        loop_a = MagicMock()
        loop_a.create_datagram_endpoint = AsyncMock(side_effect=OSError("cannot bind"))
        loop_b = MagicMock()
        loop_b.create_datagram_endpoint = AsyncMock(
            return_value=(transport_b, MagicMock())
        )
        try:
            with (
                patch("asyncio.get_running_loop", return_value=loop_a),
                pytest.raises(OSError, match="cannot bind"),
            ):
                await client._ensure_connection(("127.0.0.1", 9999))
            assert client._transport is None
            old_lock = client._pending_lock

            with patch("asyncio.get_running_loop", return_value=loop_b):
                await client._ensure_connection(("127.0.0.1", 9999))

            assert client._transport is transport_b
            assert client._pending_lock is not old_lock
        finally:
            await client.close()

    async def test_close_is_idempotent(self) -> None:
        client = AsyncUDPClient()
        await client._ensure_connection(("127.0.0.1", 9999))
        await client.close()
        await client.close()  # must not raise


@pytest.mark.asyncio
class TestAddressFamilyRecreation:
    """A query to the other IP family must replace the UDP endpoint."""

    async def test_family_change_recreates_transport(self) -> None:
        client = AsyncUDPClient()
        transports = []
        for _ in range(2):
            t = MagicMock()
            t.is_closing.return_value = False
            transports.append(t)
        loop = MagicMock()
        loop.create_datagram_endpoint = AsyncMock(
            side_effect=[(transports[0], MagicMock()), (transports[1], MagicMock())]
        )
        try:
            with patch("asyncio.get_running_loop", return_value=loop):
                await client._ensure_connection(("1.2.3.4", 27015))
                assert client._family == socket.AF_INET

                await client._ensure_connection(("::1", 27015))
                assert client._family == socket.AF_INET6
                assert client._transport is transports[1]

                families = [
                    c.kwargs["family"]
                    for c in loop.create_datagram_endpoint.call_args_list
                ]
                assert families == [socket.AF_INET, socket.AF_INET6]
        finally:
            await client.close()

    async def test_same_family_reuses_transport(self) -> None:
        client = AsyncUDPClient()
        fake_transport = MagicMock()
        fake_transport.is_closing.return_value = False
        fake_protocol = MagicMock()
        loop = MagicMock()
        loop.create_datagram_endpoint = AsyncMock(
            return_value=(fake_transport, fake_protocol)
        )
        try:
            with patch("asyncio.get_running_loop", return_value=loop):
                await client._ensure_connection(("1.2.3.4", 27015))
                await client._ensure_connection(("5.6.7.8", 27015))
                assert loop.create_datagram_endpoint.call_count == 1
        finally:
            await client.close()


@pytest.mark.asyncio
class TestProtocolLifecycle:
    async def test_connection_made_starts_cleanup_task(self) -> None:
        protocol, _, _ = _make_protocol()
        protocol.connection_made(MagicMock())
        assert protocol._cleanup_task is not None
        protocol._cleanup_task.cancel()

    async def test_connection_lost_cancels_cleanup(self) -> None:
        protocol, _, _ = _make_protocol()
        protocol.connection_made(MagicMock())
        task = protocol._cleanup_task
        protocol.connection_lost(None)
        assert task is not None
        await asyncio.sleep(0)
        assert task.done()

    async def test_periodic_cleanup_task_runs(self) -> None:
        protocol, _, _ = _make_protocol()
        protocol.FRAGMENT_CLEANUP_INTERVAL = 0.01
        protocol.connection_made(MagicMock())
        task = protocol._cleanup_task
        assert task is not None
        await asyncio.sleep(0.05)
        task.cancel()
        with contextlib.suppress(asyncio.CancelledError):
            await task


class TestCompleteRequest:
    @pytest.mark.asyncio
    async def test_empty_payload_ignored(self) -> None:
        protocol, pending, _ = _make_protocol()
        protocol._complete_request("1.2.3.4:80", b"")
        await asyncio.sleep(0)
        assert pending == {}

    @pytest.mark.asyncio
    async def test_exact_header_match(self) -> None:
        protocol, pending, headers = _make_protocol()
        fut: asyncio.Future[bytes] = asyncio.get_running_loop().create_future()
        pending["1.2.3.4:80:abc"] = fut
        headers["1.2.3.4:80:abc"] = (0x6D,)
        protocol._complete_request("1.2.3.4:80", b"\x6ddata")
        await asyncio.sleep(0)
        assert fut.result() == b"\x6ddata"

    @pytest.mark.asyncio
    async def test_fallback_no_expected_headers(self) -> None:
        protocol, pending, _ = _make_protocol()
        fut = asyncio.get_running_loop().create_future()
        pending["1.2.3.4:80:abc"] = fut
        protocol._complete_request("1.2.3.4:80", b"\x6ddata")
        await asyncio.sleep(0)
        assert fut.done()

    @pytest.mark.asyncio
    async def test_final_fallback_mismatched_header(self) -> None:
        protocol, pending, headers = _make_protocol()
        fut = asyncio.get_running_loop().create_future()
        pending["1.2.3.4:80:abc"] = fut
        headers["1.2.3.4:80:abc"] = (0xFF,)  # expects different header
        protocol._complete_request("1.2.3.4:80", b"\x6ddata")
        await asyncio.sleep(0)
        assert fut.done()

    @pytest.mark.asyncio
    async def test_no_matching_request_discards(self) -> None:
        protocol, pending, _ = _make_protocol()
        fut = asyncio.get_running_loop().create_future()
        pending["9.9.9.9:1:zzz"] = fut
        protocol._complete_request("1.2.3.4:80", b"\x6ddata")
        await asyncio.sleep(0)
        assert not fut.done()

    @pytest.mark.asyncio
    async def test_datagram_received_simple_packet(self) -> None:
        protocol, pending, _ = _make_protocol()
        fut = asyncio.get_running_loop().create_future()
        pending["127.0.0.1:9999:abc"] = fut
        protocol.datagram_received(HEADER_SIMPLE + b"payload", ("127.0.0.1", 9999))
        await asyncio.sleep(0)
        assert fut.result() == b"payload"

    @pytest.mark.asyncio
    async def test_datagram_received_unknown_header_ignored(self) -> None:
        protocol, pending, _ = _make_protocol()
        fut = asyncio.get_running_loop().create_future()
        pending["127.0.0.1:9999:abc"] = fut
        protocol.datagram_received(b"\x00\x01garbage", ("127.0.0.1", 9999))
        await asyncio.sleep(0)
        assert not fut.done()


class TestFragmentHandling:
    def test_fragment_too_short(self) -> None:
        protocol, _, _ = _make_protocol()
        protocol._handle_fragment(b"\xfe\xff\xff\xffshort", ("1.2.3.4", 80))
        assert not protocol._fragments

    def test_invalid_fragment_index_rejected(self) -> None:
        protocol, _, _ = _make_protocol()
        data = _fragment_packet(1, 3, 2, b"x")  # frag_id >= frag_count
        protocol._handle_fragment(data, ("1.2.3.4", 80))
        assert not protocol._fragments

    def test_zero_fragment_count_rejected(self) -> None:
        protocol, _, _ = _make_protocol()
        data = _fragment_packet(1, 0, 0, b"x")
        protocol._handle_fragment(data, ("1.2.3.4", 80))
        assert not protocol._fragments

    @pytest.mark.asyncio
    async def test_single_fragment_completes_request(self) -> None:
        protocol, pending, _ = _make_protocol()
        fut = asyncio.get_running_loop().create_future()
        pending["1.2.3.4:80:abc"] = fut
        data = _fragment_packet(42, 0, 1, b"hello")
        protocol._handle_fragment(data, ("1.2.3.4", 80))
        await asyncio.sleep(0)
        assert fut.result() == b"hello"
        assert not protocol._fragments

    @pytest.mark.asyncio
    async def test_two_fragments_reassemble(self) -> None:
        protocol, pending, _ = _make_protocol()
        fut = asyncio.get_running_loop().create_future()
        pending["1.2.3.4:80:abc"] = fut
        protocol._handle_fragment(_fragment_packet(7, 0, 2, b"hel"), ("1.2.3.4", 80))
        assert (("1.2.3.4", 80), 7) in protocol._fragments
        assert not fut.done()
        protocol._handle_fragment(_fragment_packet(7, 1, 2, b"lo"), ("1.2.3.4", 80))
        await asyncio.sleep(0)
        assert fut.result() == b"hello"

    def test_compressed_fragment_logged_and_processed(self) -> None:
        protocol, _, _ = _make_protocol()
        data = _fragment_packet(9, 0, 2, b"x", compressed=True)
        protocol._handle_fragment(data, ("1.2.3.4", 80))
        assert protocol._fragments

    @pytest.mark.asyncio
    async def test_late_fragment_after_cleanup_restarts(self) -> None:
        protocol, _, _ = _make_protocol()
        key = (("1.2.3.4", 80), 5)
        protocol._recently_cleaned[key] = time.time()
        data = _fragment_packet(5, 0, 2, b"ab")
        protocol._handle_fragment(data, ("1.2.3.4", 80))
        assert key not in protocol._recently_cleaned
        assert protocol._fragments

    def test_cleanup_stale_fragments(self) -> None:
        protocol, _, _ = _make_protocol()
        key = (("1.2.3.4", 80), 11)
        protocol._fragments[key] = {}
        protocol._fragment_timestamps[key] = time.time() - 100
        protocol._recently_cleaned[(("9.9.9.9", 1), 1)] = time.time() - 1000
        protocol.cleanup_stale_fragments(max_age_seconds=10.0)
        assert key not in protocol._fragments
        assert key in protocol._recently_cleaned
        assert not protocol._recently_cleaned.get((("9.9.9.9", 1), 1))

    @pytest.mark.asyncio
    async def test_datagram_received_multipart_routes_to_fragment(self) -> None:
        protocol, pending, _ = _make_protocol()
        fut = asyncio.get_running_loop().create_future()
        pending["1.2.3.4:80:abc"] = fut
        data = _fragment_packet(3, 0, 1, b"multi")
        protocol.datagram_received(data, ("1.2.3.4", 80))
        await asyncio.sleep(0)
        assert fut.result() == b"multi"


class TestErrorHandling:
    @pytest.mark.asyncio
    async def test_fatal_network_error_fails_pending(self) -> None:
        protocol, pending, headers = _make_protocol()
        fut = asyncio.get_running_loop().create_future()
        pending["1.2.3.4:80:abc"] = fut
        headers["1.2.3.4:80:abc"] = (0x6D,)
        exc = OSError(errno.ENETUNREACH, "no route")
        protocol.error_received(exc)
        await asyncio.sleep(0)
        assert pending == {}
        assert headers == {}
        with pytest.raises(OSError):
            fut.result()

    def test_nonfatal_error_only_logged(self) -> None:
        protocol, pending, _ = _make_protocol()
        protocol.error_received(OSError(errno.EINVAL, "bad"))
        assert pending == {}
