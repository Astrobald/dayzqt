"""Tests for the network_down fail-fast behavior in SteamAPIServerSource."""

import logging
import threading
import time
from unittest.mock import patch

import pytest
import requests
from requests.adapters import HTTPAdapter

from core.services.servers.steam_api_server_source import (
    _DNS_FAILURE_COOLDOWN_SECONDS,
    SteamAPIServerSource,
)
from core.utils.network_errors import is_dns_error as _is_dns_error


class TestNetworkDownFlag:
    """Tests for the network_down early-exit guards."""

    def test_fetch_with_filter_skips_http_when_network_down(
        self, steam_source: SteamAPIServerSource
    ) -> None:
        """No HTTP request is made while the DNS-failure cooldown is active."""
        steam_source._mark_network_down()
        with patch.object(steam_source._session, "get") as mock_get:
            result = steam_source._fetch_servers_with_filter(
                r"\map\namalsk\empty\1", "key"
            )
        assert not result
        mock_get.assert_not_called()

    def test_fetch_from_api_submits_no_requests_when_network_down(
        self, steam_source: SteamAPIServerSource
    ) -> None:
        """No HTTP request is submitted while the DNS-failure cooldown is active."""
        steam_source._mark_network_down()
        with patch.object(steam_source._session, "get") as mock_get:
            result = list(steam_source._fetch_from_api(None))
        assert not result
        mock_get.assert_not_called()

    def test_network_down_cooldown_expires_and_allows_retry(
        self, steam_source: SteamAPIServerSource
    ) -> None:
        """Once the cooldown elapses, the source retries the API again."""
        steam_source._mark_network_down()
        assert steam_source._is_network_down() is True
        steam_source._network_down_until = time.monotonic() - 1.0
        assert steam_source._is_network_down() is False
        with patch.object(steam_source._session, "get") as mock_get:
            mock_response = mock_get.return_value
            mock_response.raise_for_status.return_value = None
            mock_response.json.return_value = {"response": {"servers": []}}
            steam_source._fetch_servers_with_filter(r"\map\namalsk\empty\1", "key")
        mock_get.assert_called_once()

    def test_is_network_down_observes_concurrent_mark(
        self, steam_source: SteamAPIServerSource
    ) -> None:
        """A deadline refreshed while waiting on the lock must be observed."""
        steam_source._network_down_until = time.monotonic() - 1.0
        result: list[bool] = []
        worker = threading.Thread(
            target=lambda: result.append(steam_source._is_network_down())
        )
        with steam_source._network_down_lock:
            worker.start()
            time.sleep(0.05)  # worker is blocked acquiring the lock
            # Simulate another thread marking the network down meanwhile.
            steam_source._network_down_until = time.monotonic() + 60.0
        worker.join(timeout=5)
        assert result == [True]

    def test_network_down_refreshes_cooldown_deadline(
        self, steam_source: SteamAPIServerSource
    ) -> None:
        """A DNS failure while cooling down extends the deadline from now."""
        before_first = time.monotonic()
        steam_source._mark_network_down()
        first_deadline = steam_source._network_down_until
        assert first_deadline >= before_first + _DNS_FAILURE_COOLDOWN_SECONDS
        # Simulate a failure shortly before the deadline would expire.
        steam_source._network_down_until = time.monotonic() + 1.0
        before_second = time.monotonic()
        steam_source._mark_network_down()
        assert steam_source._network_down_until >= (
            before_second + _DNS_FAILURE_COOLDOWN_SECONDS
        )

    def test_network_down_cooldown_duration(
        self, steam_source: SteamAPIServerSource
    ) -> None:
        """The cooldown lasts roughly the configured duration."""
        before = time.monotonic()
        steam_source._mark_network_down()
        assert before + _DNS_FAILURE_COOLDOWN_SECONDS <= (
            steam_source._network_down_until + 0.5
        )
        assert steam_source._network_down_until <= (
            time.monotonic() + _DNS_FAILURE_COOLDOWN_SECONDS + 0.5
        )

    def test_dns_error_sets_network_down_and_logs_single_warning(
        self, steam_source: SteamAPIServerSource, caplog: pytest.LogCaptureFixture
    ) -> None:
        """A DNS failure sets network_down and logs exactly one network warning."""
        caplog.set_level(logging.WARNING)
        dns_error = requests.exceptions.ConnectionError(
            "HTTPSConnectionPool: NameResolutionError: getaddrinfo failed"
        )
        with patch.object(
            steam_source._session, "get", side_effect=dns_error
        ) as mock_get:
            result = steam_source._fetch_servers_with_filter(
                r"\map\namalsk\empty\1", "key"
            )
        assert not result
        assert steam_source._is_network_down() is True
        network_warnings = [
            record.getMessage()
            for record in caplog.records
            if "Network unavailable (DNS resolution failed)" in record.getMessage()
        ]
        assert network_warnings == [
            "Network unavailable (DNS resolution failed); skipping remaining API queries"
        ]
        assert not [
            record.getMessage()
            for record in caplog.records
            if "Failed to fetch with filter" in record.getMessage()
        ]
        assert mock_get.call_count == 1
        # The next call must not reach session.get.
        with patch.object(steam_source._session, "get") as mock_get2:
            result2 = steam_source._fetch_servers_with_filter(
                r"\map\namalsk\empty\1", "key"
            )
        assert not result2
        mock_get2.assert_not_called()

    def test_non_dns_request_exception_keeps_filter_error_log(
        self, steam_source: SteamAPIServerSource, caplog: pytest.LogCaptureFixture
    ) -> None:
        """Non-DNS request exceptions keep the per-filter error log."""
        caplog.set_level(logging.ERROR)
        timeout_error = requests.exceptions.ConnectionError("connection timed out")
        with patch.object(steam_source._session, "get", side_effect=timeout_error):
            result = steam_source._fetch_servers_with_filter(
                r"\map\namalsk\empty\1", "key"
            )
        assert not result
        assert steam_source._is_network_down() is False
        assert "Failed to fetch with filter" in caplog.text

    def test_retry_config_disables_connection_retries(
        self, steam_source: SteamAPIServerSource
    ) -> None:
        """The mounted adapter does not retry connection-phase (DNS) errors."""
        adapter = steam_source._session.get_adapter("https://")
        assert isinstance(adapter, HTTPAdapter)
        retries = adapter.max_retries
        assert retries.total == 3
        assert retries.connect == 0
        assert retries.read == 2
        assert retries.status == 3
        assert retries.status_forcelist == [429, 500, 502, 503, 504]


class TestIsDnsError:
    """Unit tests for the _is_dns_error helper."""

    def test_detects_name_resolution_error_in_message(self) -> None:
        """A message containing NameResolutionError is a DNS error."""
        exc = requests.exceptions.ConnectionError("... NameResolutionError ...")
        assert _is_dns_error(exc) is True

    def test_detects_getaddrinfo(self) -> None:
        """A message containing getaddrinfo is a DNS error."""
        exc = requests.exceptions.ConnectionError("getaddrinfo failed")
        assert _is_dns_error(exc) is True

    def test_detects_gaierror(self) -> None:
        """A message containing gaierror is a DNS error."""
        exc = requests.exceptions.ConnectionError("gaierror: ...")
        assert _is_dns_error(exc) is True

    def test_detects_temporary_failure_message(self) -> None:
        """A message containing the temporary failure text is a DNS error."""
        exc = requests.exceptions.ConnectionError(
            "Temporary failure in name resolution"
        )
        assert _is_dns_error(exc) is True

    def test_returns_false_for_other_errors(self) -> None:
        """A non-DNS message is not a DNS error."""
        exc = requests.exceptions.ConnectionError("connection timed out")
        assert _is_dns_error(exc) is False

    def test_inspects_exception_chain(self) -> None:
        """Markers in the exception cause are also detected."""
        inner = ValueError("getaddrinfo failed")
        outer = RuntimeError("outer")
        outer.__cause__ = inner
        assert _is_dns_error(outer) is True
