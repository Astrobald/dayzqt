"""
Integration-style tests for get_battlemetrics_id_from_server_name (M-01).

These tests use a *real* ThreadPoolExecutor (the ``_io_executor`` attribute on
``ExternalLinkService``) instead of mocking ``submit()``, which makes them
quasi-integration tests:

  requests.get  →  exec in real thread  →  future.result(timeout=30)  →  return

The only thing mocks is ``requests.get`` (so we run offline); everything
between the executor and the return value is real.
"""

from __future__ import annotations

from typing import Any
from unittest.mock import MagicMock

import pytest
from pytest_mock import MockerFixture

from core.interfaces.steam_interfaces import ISteamExecutableFinder
from core.services.infra.external_link_service import ExternalLinkService

# Fixtures


@pytest.fixture()
def mock_finder() -> MagicMock:
    mock = MagicMock(spec=ISteamExecutableFinder)
    mock.find_steam_executable.return_value = "/usr/bin/steam"
    return mock


@pytest.fixture()
def service(mock_finder: MagicMock) -> ExternalLinkService:
    svc = ExternalLinkService(steam_executable_finder=mock_finder)
    # Ensure executor is never created before the test
    svc._io_executor = None
    return svc


# Response payloads


_HIT_PAYLOAD: dict[str, Any] = {
    "data": [
        {
            "id": "999999999",
            "type": "server",
            "attributes": {"name": "Test Server"},
        }
    ]
}

_EMPTY_PAYLOAD: dict[str, Any] = {"data": []}

_TIMEOUT_PAYLOAD: dict[str, Any] = {"data": []}  # same as empty for 404 path


# Helpers


def _patch_response(
    mocker: MockerFixture,
    status_code: int,
    payload: dict[str, Any],
    elapsed: float = 0.0,
) -> MagicMock:
    """Patch ``requests.get`` to return *status_code* with *payload* JSON."""
    mock_resp = MagicMock()
    mock_resp.status_code = status_code
    mock_resp.json.return_value = payload
    # Simulate a tiny but non-zero RTT so ``time.sleep(elapsed)`` is not needed
    if elapsed:
        mock_resp.elapsed.total_seconds.return_value = elapsed
    return mocker.patch("requests.get", return_value=mock_resp)


class TestBMExecutorLazyConstruction:
    """_io_executor must be None before the first call and a real
    ThreadPoolExecutor afterwards."""

    def test_executor_is_none_before_first_call(
        self, service: ExternalLinkService
    ) -> None:
        assert (
            service._io_executor is None
        ), "Executor must not exist before the first API call"

    def test_executor_is_built_after_successful_call(
        self,
        mocker: MockerFixture,
        service: ExternalLinkService,
        mock_finder: MagicMock,
    ) -> None:
        _patch_response(mocker, 200, _HIT_PAYLOAD)
        service.get_battlemetrics_id_from_server_name("test-server")
        assert (
            service._io_executor is not None
        ), "Executor must be built after the first call"
        from concurrent.futures import ThreadPoolExecutor

        assert isinstance(service._io_executor, ThreadPoolExecutor)

    def test_executor_is_built_after_failed_call(
        self,
        mocker: MockerFixture,
        service: ExternalLinkService,
    ) -> None:
        """Even an exception path must trigger executor construction."""
        _patch_response(mocker, 200, _EMPTY_PAYLOAD)
        service.get_battlemetrics_id_from_server_name("ghost-server")
        assert service._io_executor is not None


# M-01-02: End-to-end submit/result propagation with a real ThreadPoolExecutor


class TestBMSubmitResultPropagation:
    """M-01-02: Verify that ``_bm_query`` is executed in a real worker thread
    and that its return value is correctly propagated back to the caller."""

    def test_happy_path_id_returned(
        self, mocker: MockerFixture, service: ExternalLinkService
    ) -> None:
        """200 + found → the real BattleMetrics ID string is returned."""
        _patch_response(mocker, 200, _HIT_PAYLOAD)
        result = service.get_battlemetrics_id_from_server_name("test-server")
        assert result == "999999999"

    def test_happy_path_payload_passthrough(
        self,
        mocker: MockerFixture,
        service: ExternalLinkService,
    ) -> None:
        """Whatever string is in payload['data'][0]['id'] must reach the caller."""
        custom_id = "314159265"
        payload: dict[str, Any] = {
            "data": [{"id": custom_id, "type": "server", "attributes": {}}]
        }
        _patch_response(mocker, 200, payload)
        result = service.get_battlemetrics_id_from_server_name("custom-server")
        assert result == custom_id

    def test_empty_response_returns_none(
        self, mocker: MockerFixture, service: ExternalLinkService
    ) -> None:
        """200 but ``data`` is empty → None."""
        _patch_response(mocker, 200, _EMPTY_PAYLOAD)
        result = service.get_battlemetrics_id_from_server_name("ghost")
        assert result is None

    def test_non_200_status_returns_none(
        self, mocker: MockerFixture, service: ExternalLinkService
    ) -> None:
        """404 / 500 etc. → None, no crash."""
        _patch_response(mocker, 404, _EMPTY_PAYLOAD)
        result = service.get_battlemetrics_id_from_server_name("lost")
        assert result is None

    def test_request_exception_returns_none(
        self, mocker: MockerFixture, service: ExternalLinkService
    ) -> None:
        """``requests.get`` raises → None, no crash."""
        mock_get = mocker.patch("requests.get", side_effect=ConnectionError("offline"))
        result = service.get_battlemetrics_id_from_server_name("offline")
        assert result is None
        mock_get.assert_called_once()

    def test_future_timeout_returns_none(
        self,
        mocker: MockerFixture,
        service: ExternalLinkService,
    ) -> None:
        """``future.result(timeout=30)`` raises TimeoutError → None, no crash."""
        # We mock ``requests.get`` so it never hangs; instead we patch
        # _get_io_executor to return one whose submit() raises.
        mock_executor = MagicMock()
        mock_future = MagicMock()
        mock_future.result.side_effect = TimeoutError()
        mock_executor.submit.return_value = mock_future
        mocker.patch.object(service, "_get_io_executor", return_value=mock_executor)
        result = service.get_battlemetrics_id_from_server_name("slow-server")
        assert result is None


# M-01-03: Caching behaviour — cache is bypassed by executor, not replaced


class TestBMCachingWithExecutor:
    """M-01-03: Cache is checked before executor.  Second call with same
    server name must not hit the executor again."""

    def test_cache_hit_skips_executor(
        self,
        mocker: MockerFixture,
        service: ExternalLinkService,
    ) -> None:
        mock_executor = MagicMock()
        mocker.patch.object(service, "_get_io_executor", return_value=mock_executor)

        # Monkey-patch cache to simulate a prior hit
        service._battlemetrics_id_cache["name:known-server"] = "123456"
        result = service.get_battlemetrics_id_from_server_name("known-server")

        assert result == "123456"
        mock_executor.submit.assert_not_called()

    def test_cache_bypass_then_populates_cache(
        self, mocker: MockerFixture, service: ExternalLinkService
    ) -> None:
        _patch_response(mocker, 200, _HIT_PAYLOAD)
        r1 = service.get_battlemetrics_id_from_server_name("once-only-server")
        r2 = service.get_battlemetrics_id_from_server_name("once-only-server")

        assert r1 == r2 == "999999999"
        assert service._battlemetrics_id_cache["name:once-only-server"] == "999999999"


# M-01-04: Concurrent calls — real thread pool handles simultaneous requests


class TestBMConcurrentCalls:
    """M-01-04: Two simultaneous calls with different names must not confuse
    each other (shared executor serving both)."""

    def test_concurrent_different_names_both_return_correctly(
        self,
        mocker: MockerFixture,
        service: ExternalLinkService,
    ) -> None:
        payload_a: dict[str, Any] = {
            "data": [{"id": "111", "type": "server", "attributes": {}}]
        }
        payload_b: dict[str, Any] = {
            "data": [{"id": "222", "type": "server", "attributes": {}}]
        }

        # ``requests.get`` must return different payloads per call order
        mock_get = mocker.patch(
            "requests.get",
            side_effect=[
                MagicMock(status_code=200, json=lambda: payload_a),
                MagicMock(status_code=200, json=lambda: payload_b),
            ],
        )

        # Run both calls concurrently so the executor has to handle two jobs
        # in its pool at the same time.
        import concurrent.futures

        with concurrent.futures.ThreadPoolExecutor(max_workers=2) as runner:
            f1 = runner.submit(
                service.get_battlemetrics_id_from_server_name, "server-a"
            )
            f2 = runner.submit(
                service.get_battlemetrics_id_from_server_name, "server-b"
            )
            assert f1.result(timeout=10) == "111"
            assert f2.result(timeout=10) == "222"

        assert mock_get.call_count == 2


# M-01-05: Real-thread-pool shuts down cleanly (no hang at interpreter exit)


class TestBMExecutorShutdown:
    """M-01-05: The executor on the service must be able to shut down."""

    def test_concurrent_futures_can_terminate(
        self, service: ExternalLinkService
    ) -> None:
        """Creating and shutting down the real executor must not hang."""

        ex = service._get_io_executor()
        assert ex is not None
        ex.shutdown(wait=True, cancel_futures=False)

    def test_concurrent_futures_cancel_futures(
        self, service: ExternalLinkService
    ) -> None:
        """shutdown(cancel_futures=True) must not raise."""

        ex = service._get_io_executor()
        ex.shutdown(wait=True, cancel_futures=True)


# get_battlemetrics_id_for_server: IP + port disambiguation


def _server_entry(
    server_id: str, ip: str, port: int, port_query: int
) -> dict[str, Any]:
    return {
        "id": server_id,
        "type": "server",
        "attributes": {
            "name": "Shared Name",
            "ip": ip,
            "port": port,
            "portQuery": port_query,
        },
    }


class TestBMResolveByAddress:
    """``get_battlemetrics_id_for_server`` must select the entry matching the
    server's IP and port, not blindly return the first search result."""

    def test_matches_correct_server_by_ip_and_port(
        self, mocker: MockerFixture, service: ExternalLinkService
    ) -> None:
        """Two servers share a name/IP; the right port must win."""
        payload: dict[str, Any] = {
            "data": [
                _server_entry("111", "37.187.250.89", 2402, 27017),
                _server_entry("38541816", "37.187.250.89", 2302, 27016),
            ]
        }
        _patch_response(mocker, 200, payload)

        result = service.get_battlemetrics_id_for_server(
            "Shared Name",
            ip="37.187.250.89",
            game_port=2302,
            query_port=27016,
        )
        assert result == "38541816"

    def test_matches_on_query_port(
        self, mocker: MockerFixture, service: ExternalLinkService
    ) -> None:
        """A match on the query port alone is sufficient."""
        payload: dict[str, Any] = {
            "data": [_server_entry("38541816", "37.187.250.89", 2302, 27016)]
        }
        _patch_response(mocker, 200, payload)

        result = service.get_battlemetrics_id_for_server(
            "Shared Name", ip="37.187.250.89", query_port=27016
        )
        assert result == "38541816"

    def test_falls_back_to_first_result_when_no_ip_match(
        self, mocker: MockerFixture, service: ExternalLinkService
    ) -> None:
        """No IP match → best-effort first result."""
        payload: dict[str, Any] = {
            "data": [_server_entry("111", "1.1.1.1", 2302, 27016)]
        }
        _patch_response(mocker, 200, payload)

        result = service.get_battlemetrics_id_for_server(
            "Shared Name", ip="37.187.250.89", game_port=2302, query_port=27016
        )
        assert result == "111"

    def test_empty_result_returns_none(
        self, mocker: MockerFixture, service: ExternalLinkService
    ) -> None:
        _patch_response(mocker, 200, _EMPTY_PAYLOAD)
        result = service.get_battlemetrics_id_for_server(
            "Ghost", ip="37.187.250.89", query_port=27016
        )
        assert result is None

    def test_non_200_returns_none(
        self, mocker: MockerFixture, service: ExternalLinkService
    ) -> None:
        _patch_response(mocker, 500, _EMPTY_PAYLOAD)
        result = service.get_battlemetrics_id_for_server(
            "Shared Name", ip="37.187.250.89", query_port=27016
        )
        assert result is None

    def test_result_is_cached_by_address(
        self, mocker: MockerFixture, service: ExternalLinkService
    ) -> None:
        payload: dict[str, Any] = {
            "data": [_server_entry("38541816", "37.187.250.89", 2302, 27016)]
        }
        mock_get = _patch_response(mocker, 200, payload)

        first = service.get_battlemetrics_id_for_server(
            "Shared Name", ip="37.187.250.89", query_port=27016
        )
        second = service.get_battlemetrics_id_for_server(
            "Shared Name", ip="37.187.250.89", query_port=27016
        )

        assert first == second == "38541816"
        assert mock_get.call_count == 1
        assert service._battlemetrics_id_cache["addr:37.187.250.89:27016"] == "38541816"


def test_close_shuts_down_io_executor(mock_finder: MagicMock) -> None:
    """close() shuts down the lazily created I/O executor."""
    svc = ExternalLinkService(steam_executable_finder=mock_finder)
    executor = MagicMock()
    svc._io_executor = executor
    svc.close()
    executor.shutdown.assert_called_once_with(wait=False, cancel_futures=True)
    assert svc._io_executor is None


def test_close_without_io_executor(mock_finder: MagicMock) -> None:
    """close() is a no-op when the I/O executor was never created."""
    svc = ExternalLinkService(steam_executable_finder=mock_finder)
    svc.close()
    assert svc._io_executor is None
