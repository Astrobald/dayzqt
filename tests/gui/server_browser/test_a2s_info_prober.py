"""Tests for the A2S INFO batch prober."""

from __future__ import annotations

import time
from typing import Any
from unittest.mock import AsyncMock, MagicMock

import pytest

from core.services.servers.a2s_data_classes import ServerInfo
from gui.server_browser.components.a2s_info_prober import A2SInfoProber


def _make_server(**overrides: Any) -> dict[str, Any]:
    server: dict[str, Any] = {
        "id": "steam_1.2.3.4_2302",
        "name": "Test Server",
        "ip": "1.2.3.4",
        "port": 2302,
        "portQuery": 27016,
        "players": 10,
        "maxPlayers": 60,
        "status": "online",
    }
    server.update(overrides)
    return server


def _make_info(**overrides: Any) -> ServerInfo:
    defaults: dict[str, Any] = {
        "protocol": 17,
        "name": "A2S Name",
        "map_name": "Chernarus",
        "players": 42,
        "max_players": 100,
        "visibility": 1,
        "vac": 1,
        "version": "1.30.164289",
        "ping": 55.0,
        "keywords": "battleye,no3rd,mod",
        "environment": "l",
    }
    defaults.update(overrides)
    return ServerInfo(**defaults)


def _make_service() -> MagicMock:
    service = MagicMock()
    service.info_cache_ttl = 300
    service.is_server_cached_offline.return_value = False
    service.get_cached_server_info.return_value = None
    service.get_server_info_async = AsyncMock(return_value=None)
    return service


@pytest.fixture
def service(qapp: Any) -> MagicMock:
    return _make_service()


@pytest.fixture
def prober(service: MagicMock) -> A2SInfoProber:
    return A2SInfoProber(service)


class TestApplyInfo:
    """Tests for _apply_info field merging."""

    def test_merges_all_fields(self, prober: A2SInfoProber) -> None:
        server = _make_server(status="offline")
        A2SInfoProber._apply_info(server, _make_info())
        assert server["name"] == "A2S Name"
        assert server["map"] == "Chernarus"
        assert server["players"] == 42
        assert server["maxPlayers"] == 100
        assert server["password"] is True
        assert server["vac"] == 1
        assert server["version"] == "1.30.164289"
        assert server["ping"] == 55.0
        assert server["keywords"] == "battleye,no3rd,mod"
        assert server["status"] == "online"
        assert server["_a2s_info_ts"] > 0

    def test_keeps_existing_name_when_empty(self, prober: A2SInfoProber) -> None:
        server = _make_server()
        A2SInfoProber._apply_info(server, _make_info(name=""))
        assert server["name"] == "Test Server"


class TestApplyOffline:
    def test_marks_offline(self, prober: A2SInfoProber) -> None:
        server = _make_server(players=33)
        A2SInfoProber._apply_offline(server)
        assert server["status"] == "offline"
        assert server["ping"] == 9999
        assert server["players"] == 33  # players preserved


class TestProbeServer:
    """Tests for _probe_server branching logic."""

    @pytest.mark.asyncio
    async def test_skips_fresh_server(
        self, prober: A2SInfoProber, service: MagicMock
    ) -> None:
        server = _make_server(_a2s_info_ts=time.time())
        await prober._probe_server(server, 300)
        service.get_server_info_async.assert_not_called()

    @pytest.mark.asyncio
    async def test_skips_server_without_ip(
        self, prober: A2SInfoProber, service: MagicMock
    ) -> None:
        server = _make_server(ip="")
        await prober._probe_server(server, 300)
        service.get_server_info_async.assert_not_called()

    @pytest.mark.asyncio
    async def test_offline_cache_marks_offline(
        self, prober: A2SInfoProber, service: MagicMock
    ) -> None:
        service.is_server_cached_offline.return_value = True
        emitted: list[dict[str, Any]] = []
        prober.server_info_updated.connect(emitted.append)
        server = _make_server()
        await prober._probe_server(server, 300)
        assert server["status"] == "offline"
        assert emitted == [server]
        service.get_server_info_async.assert_not_called()

    @pytest.mark.asyncio
    async def test_info_cache_hit_applies_without_query(
        self, prober: A2SInfoProber, service: MagicMock
    ) -> None:
        service.get_cached_server_info.return_value = _make_info()
        server = _make_server()
        await prober._probe_server(server, 300)
        assert server["password"] is True
        assert server["players"] == 42
        service.get_server_info_async.assert_not_called()
        service.cache_server_info.assert_not_called()

    @pytest.mark.asyncio
    async def test_network_success_caches_and_applies(
        self, prober: A2SInfoProber, service: MagicMock
    ) -> None:
        info = _make_info()
        service.get_server_info_async.return_value = info
        emitted: list[dict[str, Any]] = []
        prober.server_info_updated.connect(emitted.append)
        server = _make_server()
        await prober._probe_server(server, 300)
        service.get_server_info_async.assert_awaited_once_with(
            "1.2.3.4", 27016, 3.0, quiet=True
        )
        service.cache_server_info.assert_called_once_with("1.2.3.4:27016", info)
        assert server["password"] is True
        assert emitted == [server]

    @pytest.mark.asyncio
    async def test_network_failure_marks_offline(
        self, prober: A2SInfoProber, service: MagicMock
    ) -> None:
        service.get_server_info_async.return_value = None
        server = _make_server()
        await prober._probe_server(server, 300)
        service.cache_server_offline.assert_called_once_with("1.2.3.4:27016")
        assert server["status"] == "offline"
        assert server["ping"] == 9999

    @pytest.mark.asyncio
    async def test_query_port_falls_back_to_game_port(
        self, prober: A2SInfoProber, service: MagicMock
    ) -> None:
        service.get_server_info_async.return_value = _make_info()
        server = _make_server(portQuery=None)
        await prober._probe_server(server, 300)
        service.get_server_info_async.assert_awaited_once_with(
            "1.2.3.4", 2302, 3.0, quiet=True
        )


class TestProbeServersScheduling:
    """Tests for single-flight scheduling."""

    def test_probe_servers_coalesces_when_running(
        self, prober: A2SInfoProber, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        submitted: list[Any] = []
        monkeypatch.setattr(
            "gui.server_browser.components.a2s_info_prober.async_runtime",
            MagicMock(submit_fire_and_forget=lambda coro: submitted.append(coro)),
        )
        servers = [_make_server()]
        prober.probe_servers(servers)
        assert prober._probe_running is True
        assert submitted
        # Second call while running only stores pending servers
        other = [_make_server(id="other")]
        prober.probe_servers(other)
        assert prober._probe_again is True
        assert prober._pending_servers == other
        prober._probe_running = False  # cleanup for fixture teardown


class TestProbeBatchAndRun:
    """_probe_batch concurrency and _run_probe loop."""

    @pytest.mark.asyncio
    async def test_probe_batch_probes_all_servers(
        self, prober: A2SInfoProber, service: MagicMock
    ) -> None:
        """_probe_batch gathers outcomes and logs the summary."""
        service.get_server_info_async = AsyncMock(return_value=_make_info())
        servers = [_make_server(id=f"s{i}") for i in range(3)]
        emitted: list[dict[str, Any]] = []
        prober.server_info_updated.connect(emitted.append)
        await prober._probe_batch(servers)
        assert len(emitted) == 3
        assert service.get_server_info_async.await_count == 3

    @pytest.mark.asyncio
    async def test_probe_batch_mixed_outcomes(
        self, prober: A2SInfoProber, service: MagicMock
    ) -> None:
        """fresh/cached/ok/unreachable outcomes are all exercised."""
        import time as _time

        service.get_server_info_async = AsyncMock(return_value=_make_info())
        fresh = _make_server(id="fresh", _a2s_info_ts=_time.time())
        cached_srv = _make_server(id="cached")
        ok_srv = _make_server(id="ok")
        bad_srv = _make_server(id="bad", ip=None)
        service.get_cached_server_info.side_effect = lambda key: (
            _make_info() if "cached" in key else None
        )
        # cached server needs a distinct ip:port key
        cached_srv["ip"] = "9.9.9.9"
        cached_srv["portQuery"] = 1111
        service.is_server_cached_offline.side_effect = lambda key: "10.0.0.1" in key
        offline_srv = _make_server(id="off", ip="10.0.0.1", portQuery=2222)
        await prober._probe_batch([fresh, cached_srv, ok_srv, bad_srv, offline_srv])

    @pytest.mark.asyncio
    async def test_run_probe_loops_until_no_again(self, prober: A2SInfoProber) -> None:
        """_run_probe repeats while _probe_again is set, then clears state."""
        calls = 0

        async def fake_batch(servers: list[dict[str, Any]]) -> None:
            nonlocal calls
            calls += 1
            if calls == 1:
                prober._probe_again = True

        prober._probe_batch = fake_batch  # type: ignore[method-assign]
        prober._pending_servers = [_make_server()]
        prober._probe_running = True
        await prober._run_probe()
        assert calls == 2
        assert prober._probe_running is False
        assert prober._probe_again is False

    @pytest.mark.asyncio
    async def test_run_probe_does_not_clobber_newer_owner(
        self, prober: A2SInfoProber
    ) -> None:
        """A superseded pass must not clear _probe_running of the new owner.

        Regression: probe_servers() can submit a new _run_probe between the
        in-loop ``_probe_running = False`` and the finally block; the old
        pass's finally then reset the flag while the new pass was active,
        allowing a third concurrent pass. The finally guard is exercised
        here through the exception path (same code as the race window).
        """
        prober._probe_batch = AsyncMock(side_effect=RuntimeError("boom"))  # type: ignore[method-assign]
        prober._pending_servers = [_make_server()]
        stale_owner = object()
        prober._probe_owner = object()  # a newer pass owns the flag now
        prober._probe_running = True
        with pytest.raises(RuntimeError):
            await prober._run_probe(stale_owner)
        assert prober._probe_running is True
        assert prober._probe_owner is not None

    @pytest.mark.asyncio
    async def test_run_probe_matching_owner_clears_state(
        self, prober: A2SInfoProber
    ) -> None:
        """The owning pass clears _probe_running and _probe_owner on exit."""
        prober._probe_batch = AsyncMock(side_effect=RuntimeError("boom"))  # type: ignore[method-assign]
        prober._pending_servers = [_make_server()]
        owner = object()
        prober._probe_owner = owner
        prober._probe_running = True
        with pytest.raises(RuntimeError):
            await prober._run_probe(owner)
        assert prober._probe_running is False
        assert prober._probe_owner is None


class TestProbeServerRemainingBranches:
    """Remaining _probe_server early-return and exception paths."""

    @pytest.mark.asyncio
    async def test_invalid_ports_return_fresh(
        self, prober: A2SInfoProber, service: MagicMock
    ) -> None:
        server = _make_server(port="not-a-port")
        outcome = await prober._probe_server(server, 300)
        assert outcome == "fresh"

    @pytest.mark.asyncio
    async def test_invalid_query_port_falls_back(
        self, prober: A2SInfoProber, service: MagicMock
    ) -> None:
        service.get_server_info_async = AsyncMock(return_value=_make_info())
        server = _make_server(portQuery="bad")
        outcome = await prober._probe_server(server, 300)
        assert outcome == "ok"
        service.get_server_info_async.assert_awaited_once_with(
            "1.2.3.4", 2302, 3.0, quiet=True
        )

    @pytest.mark.asyncio
    async def test_fresh_timestamp_skips_probe(
        self, prober: A2SInfoProber, service: MagicMock
    ) -> None:
        import time as _time

        server = _make_server(_a2s_info_ts=_time.time())
        outcome = await prober._probe_server(server, 300)
        assert outcome == "fresh"
        service.get_server_info_async.assert_not_called()

    @pytest.mark.asyncio
    async def test_query_exception_marks_unreachable(
        self, prober: A2SInfoProber, service: MagicMock
    ) -> None:
        service.get_server_info_async = AsyncMock(side_effect=OSError("network down"))
        emitted: list[dict[str, Any]] = []
        prober.server_info_updated.connect(emitted.append)
        server = _make_server()
        outcome = await prober._probe_server(server, 300)
        assert outcome == "unreachable"
        service.cache_server_offline.assert_called_once_with("1.2.3.4:27016")
        assert emitted == [server]

    def test_probe_servers_runtime_unavailable(
        self, prober: A2SInfoProber, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """RuntimeError from submit resets the running flag."""
        monkeypatch.setattr(
            "gui.server_browser.components.a2s_info_prober.async_runtime",
            MagicMock(
                submit_fire_and_forget=MagicMock(side_effect=RuntimeError("no loop"))
            ),
        )
        prober.probe_servers([_make_server()])
        assert prober._probe_running is False

    @pytest.mark.asyncio
    async def test_zero_query_port_falls_back_to_game_port(
        self, prober: A2SInfoProber, service: MagicMock
    ) -> None:
        service.get_server_info_async = AsyncMock(return_value=_make_info())
        server = _make_server(portQuery="0")
        outcome = await prober._probe_server(server, 300)
        assert outcome == "ok"
        service.get_server_info_async.assert_awaited_once_with(
            "1.2.3.4", 2302, 3.0, quiet=True
        )
