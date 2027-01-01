"""Connectivity diagnostics for Steam and Workshop services."""

from __future__ import annotations

import asyncio
import urllib.error
import urllib.request
from dataclasses import dataclass
from enum import Enum

from core.i18n import _
from core.services.steam.steam_utils import STEAM_STORE_URL
from core.utils.network_errors import (
    is_dns_error,
    is_timeout_error,
    iter_exception_chain,
)
from core.utils.safe_logging import get_safe_logger

logger = get_safe_logger(__name__)

_USER_AGENT = "DayZQt-ConnectivityCheck"


class ConnectivityIssueType(Enum):
    """Type of connectivity issue detected."""

    STEAM_OFFLINE = "steam_offline"
    WORKSHOP_RATE_LIMIT = "workshop_rate_limit"
    WORKSHOP_UNAVAILABLE = "workshop_unavailable"
    DNS_FAILURE = "dns_failure"
    FIREWALL_BLOCK = "firewall_block"
    GENERIC_NETWORK = "generic_network"
    OK = "ok"


class ConnectivityOrigin(Enum):
    """Service targeted by a connectivity check."""

    STEAM = "steam"
    WORKSHOP = "workshop"


@dataclass(frozen=True)
class ConnectivityDiagnosis:
    """Result of a connectivity check."""

    issue_type: ConnectivityIssueType
    message: str
    technical_details: str
    origin: ConnectivityOrigin = ConnectivityOrigin.STEAM
    retry_action: str | None = None
    is_retryable: bool = True
    host: str | None = None
    port: int | None = None


def _is_permission_error(exc: BaseException) -> bool:
    """Return True if the exception chain contains a PermissionError."""
    for item in iter_exception_chain(exc):
        if isinstance(item, PermissionError):
            return True
        if isinstance(getattr(item, "reason", None), PermissionError):
            return True
    return False


class ConnectivityDiagnostics:
    """Diagnose connectivity issues with Steam and Workshop services."""

    WORKSHOP_ENDPOINT = "https://api.steampowered.com/ISteamRemoteStorage"
    DEFAULT_TIMEOUT = 5.0

    def _transport_diagnosis(
        self,
        exc: BaseException,
        *,
        origin: ConnectivityOrigin,
        host: str,
        port: int | None,
        timeout_issue: ConnectivityIssueType,
        timeout_message: str,
        generic_issue: ConnectivityIssueType,
        generic_message: str,
    ) -> ConnectivityDiagnosis:
        """Map a transport exception to a user-facing diagnosis."""
        if is_dns_error(exc):
            return ConnectivityDiagnosis(
                issue_type=ConnectivityIssueType.DNS_FAILURE,
                message=_("Unable to resolve {host}").format(host=host),
                technical_details=f"DNS resolution failed for {host}",
                origin=origin,
                retry_action=(
                    _("Check address") if port is not None else _("Check connection")
                ),
                host=host,
                port=port,
            )
        if _is_permission_error(exc):
            return ConnectivityDiagnosis(
                issue_type=ConnectivityIssueType.FIREWALL_BLOCK,
                message=_("Connection blocked (firewall / proxy)"),
                technical_details=f"Permission denied connecting to {host}",
                origin=origin,
                retry_action=_("Configure firewall"),
                host=host,
                port=port,
            )
        if is_timeout_error(exc):
            return ConnectivityDiagnosis(
                issue_type=timeout_issue,
                message=timeout_message,
                technical_details=f"Timeout connecting to {host}",
                origin=origin,
                retry_action=_("Retry"),
                host=host,
                port=port,
            )
        return ConnectivityDiagnosis(
            issue_type=generic_issue,
            message=generic_message,
            technical_details=str(exc),
            origin=origin,
            retry_action=_("Retry"),
            host=host,
            port=port,
        )

    async def check_steam_connectivity(self) -> ConnectivityDiagnosis:
        """Check if Steam services are reachable.

        Probes the same URL and success criterion as
        ``steam_utils.check_steam_connectivity`` — the check whose result
        drives the services-availability flip — so the diagnosis explains
        the state the user actually saw.
        """
        host = "store.steampowered.com"
        try:
            status = await self._http_get(STEAM_STORE_URL, timeout=self.DEFAULT_TIMEOUT)
        except OSError as exc:
            return self._transport_diagnosis(
                exc,
                origin=ConnectivityOrigin.STEAM,
                host=host,
                port=None,
                timeout_issue=ConnectivityIssueType.STEAM_OFFLINE,
                timeout_message=_("Steam services unreachable — timeout"),
                generic_issue=ConnectivityIssueType.GENERIC_NETWORK,
                generic_message=_("Generic network error"),
            )
        if status != 200:
            return ConnectivityDiagnosis(
                issue_type=ConnectivityIssueType.GENERIC_NETWORK,
                message=_("Steam services unreachable"),
                technical_details=f"HTTP {status} from {host}",
                origin=ConnectivityOrigin.STEAM,
                retry_action=_("Retry"),
                host=host,
            )
        return ConnectivityDiagnosis(
            issue_type=ConnectivityIssueType.OK,
            message=_("Steam services reachable"),
            technical_details=f"HTTP 200 from {host}",
            origin=ConnectivityOrigin.STEAM,
            retry_action=None,
            is_retryable=False,
        )

    async def check_workshop_connectivity(self) -> ConnectivityDiagnosis:
        """Check if Steam Workshop API is reachable and not rate-limited."""
        host = "api.steampowered.com"
        try:
            status = await self._http_get(
                self.WORKSHOP_ENDPOINT + "/GetPublishedFileDetails/v1/", timeout=5.0
            )
        except OSError as exc:
            return self._transport_diagnosis(
                exc,
                origin=ConnectivityOrigin.WORKSHOP,
                host=host,
                port=None,
                timeout_issue=ConnectivityIssueType.WORKSHOP_UNAVAILABLE,
                timeout_message=_("Workshop unreachable — timeout"),
                generic_issue=ConnectivityIssueType.WORKSHOP_UNAVAILABLE,
                generic_message=_("Workshop unreachable"),
            )
        if status == 429:
            return ConnectivityDiagnosis(
                issue_type=ConnectivityIssueType.WORKSHOP_RATE_LIMIT,
                message=_("Workshop: rate limit reached (too many requests)"),
                technical_details="HTTP 429 from Workshop API",
                origin=ConnectivityOrigin.WORKSHOP,
                retry_action=_("Wait and retry"),
            )
        if status >= 500:
            return ConnectivityDiagnosis(
                issue_type=ConnectivityIssueType.WORKSHOP_UNAVAILABLE,
                message=_("Workshop unreachable"),
                technical_details=f"HTTP {status} from Workshop API",
                origin=ConnectivityOrigin.WORKSHOP,
                retry_action=_("Retry"),
            )
        return ConnectivityDiagnosis(
            issue_type=ConnectivityIssueType.OK,
            message=_("Workshop accessible"),
            technical_details=f"HTTP {status} from Workshop API",
            origin=ConnectivityOrigin.WORKSHOP,
            retry_action=None,
            is_retryable=False,
        )

    async def _http_get(self, url: str, timeout: float) -> int:
        """Run a blocking HTTP GET in an executor and return its status code."""
        loop = asyncio.get_running_loop()
        return await loop.run_in_executor(None, self._http_get_sync, url, timeout)

    @staticmethod
    def _http_get_sync(url: str, timeout: float) -> int:
        """Perform an HTTP GET and return the status code.

        HTTP error statuses are returned as-is (the server answered); only
        transport failures propagate as ``OSError``. The body is not read:
        only the status matters, and a truncated body would raise
        ``http.client.IncompleteRead`` despite a usable status.
        """
        request = urllib.request.Request(url, headers={"User-Agent": _USER_AGENT})
        try:
            with urllib.request.urlopen(request, timeout=timeout) as response:
                return int(response.status)
        except urllib.error.HTTPError as exc:
            try:
                return int(exc.code)
            finally:
                exc.close()
