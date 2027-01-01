"""Tests for core.services.infra.connectivity_diagnostics."""

import email.message
import http.client
import socket
import urllib.error
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from core.services.infra.connectivity_diagnostics import (
    ConnectivityDiagnostics,
    ConnectivityIssueType,
    ConnectivityOrigin,
)


@pytest.fixture
def diagnostics() -> ConnectivityDiagnostics:
    return ConnectivityDiagnostics()


class TestSteamConnectivity:
    """Steam store reachability classification."""

    @pytest.mark.asyncio
    async def test_http_200_means_reachable(
        self, diagnostics: ConnectivityDiagnostics
    ) -> None:
        with patch.object(
            diagnostics, "_http_get", AsyncMock(return_value=200)
        ) as mock_get:
            result = await diagnostics.check_steam_connectivity()
        mock_get.assert_awaited_once()
        assert result.issue_type is ConnectivityIssueType.OK
        assert result.origin is ConnectivityOrigin.STEAM
        assert result.is_retryable is False
        assert result.retry_action is None

    @pytest.mark.asyncio
    async def test_http_error_status_is_not_reachable(
        self, diagnostics: ConnectivityDiagnostics
    ) -> None:
        """A non-200 answer means the store check failed, like the flip probe."""
        with patch.object(diagnostics, "_http_get", AsyncMock(return_value=403)):
            result = await diagnostics.check_steam_connectivity()
        assert result.issue_type is ConnectivityIssueType.GENERIC_NETWORK
        assert "403" in result.technical_details
        assert result.origin is ConnectivityOrigin.STEAM

    @pytest.mark.asyncio
    async def test_dns_failure_is_classified_as_dns(
        self, diagnostics: ConnectivityDiagnostics
    ) -> None:
        error = urllib.error.URLError(socket.gaierror("Name or service not known"))
        with patch.object(diagnostics, "_http_get", AsyncMock(side_effect=error)):
            result = await diagnostics.check_steam_connectivity()
        assert result.issue_type is ConnectivityIssueType.DNS_FAILURE
        assert result.origin is ConnectivityOrigin.STEAM
        assert result.host == "store.steampowered.com"
        assert result.port is None

    @pytest.mark.asyncio
    async def test_timeout_is_classified_as_steam_offline(
        self, diagnostics: ConnectivityDiagnostics
    ) -> None:
        error = urllib.error.URLError(TimeoutError("timed out"))
        with patch.object(diagnostics, "_http_get", AsyncMock(side_effect=error)):
            result = await diagnostics.check_steam_connectivity()
        assert result.issue_type is ConnectivityIssueType.STEAM_OFFLINE
        assert result.is_retryable is True

    @pytest.mark.asyncio
    async def test_permission_error_is_classified_as_firewall(
        self, diagnostics: ConnectivityDiagnostics
    ) -> None:
        with patch.object(
            diagnostics, "_http_get", AsyncMock(side_effect=PermissionError("denied"))
        ):
            result = await diagnostics.check_steam_connectivity()
        assert result.issue_type is ConnectivityIssueType.FIREWALL_BLOCK

    @pytest.mark.asyncio
    async def test_generic_os_error(self, diagnostics: ConnectivityDiagnostics) -> None:
        with patch.object(
            diagnostics, "_http_get", AsyncMock(side_effect=OSError("unreachable"))
        ):
            result = await diagnostics.check_steam_connectivity()
        assert result.issue_type is ConnectivityIssueType.GENERIC_NETWORK
        assert result.retry_action is not None


class TestWorkshopConnectivity:
    """Workshop API status and transport classification."""

    @pytest.mark.asyncio
    async def test_ok_status_is_reachable(
        self, diagnostics: ConnectivityDiagnostics
    ) -> None:
        with patch.object(diagnostics, "_http_get", AsyncMock(return_value=200)):
            result = await diagnostics.check_workshop_connectivity()
        assert result.issue_type is ConnectivityIssueType.OK
        assert result.origin is ConnectivityOrigin.WORKSHOP
        assert result.is_retryable is False

    @pytest.mark.asyncio
    async def test_http_429_is_rate_limited(
        self, diagnostics: ConnectivityDiagnostics
    ) -> None:
        with patch.object(diagnostics, "_http_get", AsyncMock(return_value=429)):
            result = await diagnostics.check_workshop_connectivity()
        assert result.issue_type is ConnectivityIssueType.WORKSHOP_RATE_LIMIT
        assert result.retry_action is not None

    @pytest.mark.asyncio
    async def test_http_5xx_is_unavailable(
        self, diagnostics: ConnectivityDiagnostics
    ) -> None:
        with patch.object(diagnostics, "_http_get", AsyncMock(return_value=503)):
            result = await diagnostics.check_workshop_connectivity()
        assert result.issue_type is ConnectivityIssueType.WORKSHOP_UNAVAILABLE
        assert "503" in result.technical_details

    @pytest.mark.asyncio
    async def test_dns_failure_is_not_generic(
        self, diagnostics: ConnectivityDiagnostics
    ) -> None:
        error = urllib.error.URLError(socket.gaierror("Name or service not known"))
        with patch.object(diagnostics, "_http_get", AsyncMock(side_effect=error)):
            result = await diagnostics.check_workshop_connectivity()
        assert result.issue_type is ConnectivityIssueType.DNS_FAILURE
        assert result.origin is ConnectivityOrigin.WORKSHOP
        assert result.port is None

    @pytest.mark.asyncio
    async def test_timeout_is_workshop_unavailable(
        self, diagnostics: ConnectivityDiagnostics
    ) -> None:
        with patch.object(
            diagnostics, "_http_get", AsyncMock(side_effect=TimeoutError("timed out"))
        ):
            result = await diagnostics.check_workshop_connectivity()
        assert result.issue_type is ConnectivityIssueType.WORKSHOP_UNAVAILABLE
        assert "Timeout" in result.technical_details


class TestHttpGetSync:
    """Low-level urllib handling."""

    def test_http_error_status_is_returned(self) -> None:
        error = urllib.error.HTTPError(
            "http://x", 429, "Too Many", email.message.Message(), None
        )
        with patch(
            "core.services.infra.connectivity_diagnostics.urllib.request.urlopen",
            side_effect=error,
        ):
            assert ConnectivityDiagnostics._http_get_sync("http://x", 1.0) == 429

    def test_success_returns_status(self) -> None:
        response = MagicMock()
        response.__enter__.return_value = response
        response.status = 204
        with patch(
            "core.services.infra.connectivity_diagnostics.urllib.request.urlopen",
            return_value=response,
        ):
            assert ConnectivityDiagnostics._http_get_sync("http://x", 1.0) == 204

    def test_truncated_body_does_not_change_status(self) -> None:
        """A body read failure must not mask an otherwise usable status."""
        response = MagicMock()
        response.__enter__.return_value = response
        response.status = 200
        response.read.side_effect = http.client.IncompleteRead(b"partial")
        with patch(
            "core.services.infra.connectivity_diagnostics.urllib.request.urlopen",
            return_value=response,
        ):
            assert ConnectivityDiagnostics._http_get_sync("http://x", 1.0) == 200
