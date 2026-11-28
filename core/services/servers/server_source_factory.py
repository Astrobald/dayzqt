"""Server Source Factory Module.

This module provides a factory for creating server source instances
based on user preferences. It supports BattleMetrics, Steam API, and
DayZSALauncher server sources.

Classes:
    ServerSourceFactory: Factory for creating server sources.

Note:
    The factory simplifies server source instantiation by handling
    dependency injection and preference-based selection.

"""

import threading
from typing import Any

from core.config.default_config import DefaultConfig
from core.interfaces.infrastructure_interfaces import IPreferencesController
from core.interfaces.server_interfaces import IFavoritesStore
from core.services.servers.battlemetrics_server_source import BattleMetricsServerSource
from core.services.servers.dayz_sa_launcher_server_source import (
    DayZSALauncherServerSource,
)
from core.services.servers.steam_api_server_source import SteamAPIServerSource
from core.utils.safe_logging import get_safe_logger


class ServerSourceFactory:
    """Factory for creating server sources.

    Creates server source instances based on user preferences, handling
    dependency injection for required services. Supports BattleMetrics,
    Steam API, and DayZSALauncher server sources.

    Attributes:
        cache_service: Cache service for server data.
        preferences_controller: Preferences controller for configuration.
        favorites_store: Optional favorites store for server sources.
        battlemetrics_api_client: Optional BattleMetrics API client.
        battlemetrics_response_parser: Optional BattleMetrics response parser.
        logger: Logger instance for this factory.

    """

    def __init__(
        self,
        cache_service: Any,
        preferences_controller: IPreferencesController,
        favorites_store: IFavoritesStore | None = None,
        battlemetrics_api_client: Any | None = None,
        battlemetrics_response_parser: Any | None = None,
    ) -> None:
        """Initialize the ServerSourceFactory."""
        self.cache_service = cache_service
        self.preferences_controller = preferences_controller
        self.favorites_store = favorites_store
        self.battlemetrics_api_client = battlemetrics_api_client
        self.battlemetrics_response_parser = battlemetrics_response_parser
        self.logger = get_safe_logger(__name__)
        self._steam_api_source: Any = None
        self._steam_api_source_lock = threading.Lock()

    def create_server_source(self) -> Any:
        """Create and return a server source based on user preferences."""
        server_source = self.preferences_controller.get(
            "server_source", DefaultConfig.SERVER_SOURCE
        )
        dzsa_enabled = self.preferences_controller.get(
            "dzsa_api_enabled", DefaultConfig.DZSA_API_ENABLED
        )

        if server_source == "battlemetrics":
            if not self.preferences_controller.get(
                "battlemetrics_api_enabled",
                DefaultConfig.BATTLEMETRICS_API_ENABLED,
            ):
                self.logger.warning(
                    "BattleMetrics selected as server source but the "
                    "BattleMetrics API is disabled (paid subscription "
                    "required). Falling back to a free source."
                )
                return self.create_steam_api_server_source()
            return self._create_battlemetrics_source()
        elif server_source == "steam_api":
            return self.create_steam_api_server_source()
        else:  # dayz_sa_launcher
            if not dzsa_enabled:
                self.logger.warning(
                    "DayZ SA Launcher selected as server source but the DZSA "
                    "API is disabled. Falling back to Steam API."
                )
                return self.create_steam_api_server_source()
            return self._create_dayz_sa_launcher_source()

    def _create_battlemetrics_source(self) -> Any:
        """Create BattleMetrics server source."""
        if not self.battlemetrics_api_client or not self.battlemetrics_response_parser:
            self.logger.warning(
                "BattleMetrics selected but not configured, using Steam API"
            )
            return self.create_steam_api_server_source()

        return BattleMetricsServerSource(
            api_client=self.battlemetrics_api_client,
            response_parser=self.battlemetrics_response_parser,
            cache_service=self.cache_service,
            preferences_controller=self.preferences_controller,
        )

    def create_steam_api_server_source(self) -> Any:
        """Create Steam API server source (thread-safe cached singleton)."""
        if self._steam_api_source is None:
            with self._steam_api_source_lock:
                if self._steam_api_source is None:
                    self._steam_api_source = SteamAPIServerSource(
                        cache_service=self.cache_service,
                        preferences_controller=self.preferences_controller,
                        favorites_store=self.favorites_store,
                    )
        return self._steam_api_source

    def _create_dayz_sa_launcher_source(self) -> Any:
        """Create DayZSALauncher server source."""
        return DayZSALauncherServerSource(
            cache_service=self.cache_service,
            preferences_controller=self.preferences_controller,
        )
