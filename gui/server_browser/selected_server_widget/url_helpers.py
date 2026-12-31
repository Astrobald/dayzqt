"""URL Helpers - Handle external link operations.

This module provides functionality for resolving and opening external links,
particularly BattleMetrics URLs with IP:port placeholders.
"""

from __future__ import annotations

import platform
import re
import subprocess
import urllib.parse
import webbrowser
from collections.abc import Callable
from typing import Any

from PyQt6.QtCore import Qt, QThreadPool
from PyQt6.QtCore import pyqtSlot as Slot

from core.config.default_config import DefaultConfig
from core.interfaces.infrastructure_interfaces import (
    IExternalLinkService,
    IPreferencesController,
)
from core.interfaces.steam_interfaces import ISteamIntegrationService
from core.utils.safe_logging import get_safe_logger
from gui.common.background_worker import Worker
from gui.server_browser.input_validator import InputValidator

# BattleMetrics link built by the display layer as a placeholder
# (.../dayz/<IP>:<port>) — it must be resolved to the numeric server ID
# before being opened. Numeric-only IDs (no dot) are opened directly.
_BM_IP_PORT_RE = re.compile(
    r"^https://www\.battlemetrics\.com/servers/dayz/(\d+(?:\.\d+){1,3}):(\d+)$"
)
# Bare "<IP>:<port>" href emitted for steam_/dzsa_/direct_ servers; it is
# normalized to the full placeholder URL before resolution.
_BM_IP_PORT_BARE_RE = re.compile(r"^(\d+(?:\.\d+){1,3}):(\d+)$")
_BM_IP_PORT_BASE = "https://www.battlemetrics.com/servers/dayz/"

logger = get_safe_logger(__name__)


class URLHelpers:
    """Helper class for handling external link operations."""

    def __init__(
        self,
        external_link_service: IExternalLinkService | None,
        preferences_controller: IPreferencesController,
        on_url_resolved: Callable[[str], None],
        on_url_resolve_error: Callable[[tuple[type, BaseException, Any]], None],
        current_server_data_getter: Callable[[], dict[str, Any] | None],
        steam_integration_service: ISteamIntegrationService,
    ) -> None:
        """Initialize URL helpers.

        Args:
            external_link_service: Service for external link operations
            preferences_controller: Controller for user preferences
            on_url_resolved: Callback for successful URL resolution
            on_url_resolve_error: Callback for URL resolution errors
            current_server_data_getter: Function to get current server data
            steam_integration_service: Service providing the clean Steam
                subprocess environment

        """
        self._external_link_service = external_link_service
        self._preferences_controller = preferences_controller
        self._on_url_resolved = on_url_resolved
        self._on_url_resolve_error = on_url_resolve_error
        self._current_server_data_getter = current_server_data_getter
        self._steam_integration_service = steam_integration_service

    def resolve_and_open_battlemetrics_url(self, url: str) -> None:
        """Resolve an IP:port BattleMetrics URL to its numeric ID, then open it.

        Resolution needs a network call, so it runs in a background worker to
        keep the UI responsive. If resolution is unavailable, the original URL
        is opened as a fallback.

        Args:
            url: The BattleMetrics URL to resolve

        """
        if _BM_IP_PORT_BARE_RE.match(url):
            url = f"{_BM_IP_PORT_BASE}{url}"
        resolver = getattr(
            self._external_link_service, "get_battlemetrics_id_for_server", None
        )
        server = self._current_server_data_getter()
        if resolver is None or not server:
            self.open_url_external(url)
            return

        worker = Worker(
            self.resolve_battlemetrics_url_worker,
            url=url,
            server=dict(server),
            name="Resolve BattleMetrics ID",
        )
        worker.signals.result.connect(self._on_url_resolved, Qt.ConnectionType.UniqueConnection)  # type: ignore[call-arg]
        worker.signals.error.connect(self._on_url_resolve_error, Qt.ConnectionType.UniqueConnection)  # type: ignore[call-arg]

        thread_pool: QThreadPool | None = QThreadPool.globalInstance()
        if thread_pool is not None:
            thread_pool.start(worker)
        else:
            self.open_url_external(url)

    def resolve_battlemetrics_url_worker(
        self, url: str, server: dict[str, Any], **kwargs: Any
    ) -> str:
        """Resolve the real BattleMetrics URL in a background thread.

        The BattleMetrics API requires a paid subscription, so resolution to the
        exact numeric server ID only works when an API key is configured. When
        it is unavailable (no key / not found / API error), we fall back to the
        public search page filtered by IP — which needs no subscription — rather
        than the unusable ``<IP>:<port>`` placeholder link.

        Args:
            url: The original BattleMetrics URL
            server: Server data dictionary
            **kwargs: Additional keyword arguments

        Returns:
            The resolved BattleMetrics URL or fallback URL

        """
        ip = server.get("ip")
        fallback_url = (
            "https://www.battlemetrics.com/servers/dayz?q="
            f"{urllib.parse.quote(str(ip), safe='')}"
            if ip
            else url
        )

        # Master switch: the BattleMetrics API is paid, so ID resolution is
        # only attempted when the user explicitly enabled it. Otherwise we go
        # straight to the free public search page.
        if not self._preferences_controller.get(
            "battlemetrics_api_enabled", DefaultConfig.BATTLEMETRICS_API_ENABLED
        ):
            return fallback_url

        resolver = getattr(
            self._external_link_service, "get_battlemetrics_id_for_server", None
        )
        if resolver is None:
            return fallback_url

        api_key = self._preferences_controller.get("battlemetrics_api_key")
        game_port = InputValidator.safe_int_conversion(
            server.get("port"), 0, "server_port"
        )
        query_port = InputValidator.safe_int_conversion(
            server.get("portQuery", server.get("port")), 0, "server_query_port"
        )
        battlemetrics_id = resolver(
            server.get("name", ""),
            ip=ip,
            game_port=game_port or None,
            query_port=query_port or None,
            api_key=api_key,
        )
        if battlemetrics_id:
            return f"https://www.battlemetrics.com/servers/dayz/{battlemetrics_id}"
        return fallback_url

    @Slot(object)
    def on_battlemetrics_url_resolved(self, resolved_url: str) -> None:
        """Open the resolved BattleMetrics URL on the main thread.

        Args:
            resolved_url: The resolved BattleMetrics URL

        """
        self.open_url_external(resolved_url)

    @Slot(tuple)
    def on_battlemetrics_url_resolve_error(
        self, error_tuple: tuple[type, BaseException, Any]
    ) -> None:
        """Log BattleMetrics resolution failures without disrupting the UI.

        Args:
            error_tuple: Error tuple containing exception information

        """
        exc_type, value, _tb = error_tuple
        logger.warning(
            "BattleMetrics URL resolution failed (%s): %s", exc_type.__name__, value
        )

    def open_url_external(self, url: str) -> None:
        """Open URL in the system browser (_runs on main thread).

        Only BattleMetrics HTTPS URLs are opened: the URL originates from
        server-provider data, so any other scheme/host (``file://``, custom
        protocol handlers) is refused instead of being handed to xdg-open.

        Args:
            url: The URL to open

        """
        parsed = urllib.parse.urlparse(url)
        if parsed.scheme != "https" or not (
            parsed.hostname == "battlemetrics.com"
            or (parsed.hostname or "").endswith(".battlemetrics.com")
        ):
            # Log only scheme/host/path: a crafted URL may embed userinfo
            # credentials that must not reach the log file verbatim.
            logger.warning(
                "Refusing to open non-BattleMetrics URL: %s://%s%s",
                parsed.scheme or "<no scheme>",
                parsed.hostname or "<no host>",
                parsed.path or "/",
            )
            return
        if platform.system() == "Linux":
            subprocess.Popen(  # pylint: disable=consider-using-with  # Detached process - must not be killed by context manager exit
                ["xdg-open", url],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                start_new_session=True,
                env=self._steam_integration_service.build_steam_subprocess_env(),
            )
        else:
            webbrowser.open(url)

    @staticmethod
    def is_battlemetrics_ip_port_url(url: str) -> bool:
        """Check if URL is a BattleMetrics IP:port placeholder.

        Args:
            url: The URL to check

        Returns:
            True if URL matches BattleMetrics IP:port pattern

        """
        return (
            _BM_IP_PORT_RE.match(url) is not None
            or _BM_IP_PORT_BARE_RE.match(url) is not None
        )
