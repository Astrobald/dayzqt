"""Infrastructure and utility interfaces for DayZQt.

This module provides interfaces for infrastructure services including configuration
management, caching, external link handling, path detection, game launching, server
management, and theme management. These interfaces define contracts for utility services
that support the core application functionality.

Classes:
    IConfigStore: Interface for configuration storage and persistence.
    IExternalLinkService: Interface for opening external URLs.
    ICacheService: Interface for generic caching with domain support.
    IPreferencesController: Interface for managing application preferences.
    IPathAutoDetector: Interface for automatic installation path detection.
    IDayZQt: Interface for launching the DayZ game.
    IServerManagerService: Interface for advanced server management.
"""

from abc import ABC, abstractmethod
from pathlib import Path
from typing import Any


class IConfigStore(ABC):
    """Interface for configuration storage and persistence.

    Defines the contract for services that store and retrieve application
    configuration, supporting both in-memory access and persistent storage.
    """

    @property
    @abstractmethod
    def config(self) -> dict[str, Any]:
        """Provides access to the current configuration.

        Returns:
            Dict[str, Any]: The configuration dictionary.

        """

    @abstractmethod
    def load_config(self) -> dict[str, Any]:
        """Load configuration from storage.

        Returns:
            Dict[str, Any]: The loaded configuration as a dictionary.

        """

    @abstractmethod
    def save_config(self, config: dict[str, Any]) -> bool:
        """Save the given configuration to storage.

        Args:
            config (Dict[str, Any]): The configuration dictionary to save.

        """

    @abstractmethod
    def save_steam_username(self, username: str) -> None:
        """Save the Steam username to configuration.

        Args:
            username (str): The Steam username to save.

        """


class IExternalLinkService(ABC):
    """Interface for opening external links (URLs).

    Defines the contract for services that open URLs using the system's
    default application (e.g., web browser, Steam client).
    """

    @abstractmethod
    def open_url(self, url: str) -> None:
        """Open a given URL using the system's default application (e.g., web browser).

        Args:
            url (str): The URL to open.

        """


class ICacheService(ABC):
    """Interface for a generic caching service.

    Defines the contract for services that provide caching functionality with
    support for domain-based organization, TTL (time-to-live), and invalidation.
    """

    @abstractmethod
    def get(self, key: str) -> Any | None:
        """Retrieve an item from the cache."""

    @abstractmethod
    def set(self, key: str, value: Any, ttl: int | None = None) -> None:
        """Save an item to the cache with an optional time-to-live (TTL)."""

    @abstractmethod
    def delete(self, key: str) -> None:
        """Delete an item from the cache."""

    @abstractmethod
    def get_domain(
        self,
        domain: str,
        key: str,
        include_expired: bool = False,
        delete_expired: bool = True,
    ) -> Any | None:
        """Retrieve an item from a specific domain in the cache.

        Args:
            domain: The cache domain name
            key: The cache key within the domain
            include_expired: If True, returns data even if TTL is exceeded
            delete_expired: If True, removes expired items from cache

        Returns:
            The cached value or None if not found

        """

    @abstractmethod
    def set_domain(
        self,
        domain: str,
        key: str,
        value: Any,
        ttl: int | None = None,
        auto_save: bool = True,
    ) -> None:
        """Save an item to a specific domain in the cache.

        Args:
            domain: The cache domain name
            key: The cache key within the domain
            value: The value to cache
            ttl: Time-to-live in seconds (uses domain default if None)
            auto_save: Whether to save to disk immediately

        """

    @abstractmethod
    def get_cache_age(self, cache_key: str) -> int | None:
        """Get the age of a cached item in seconds.

        Args:
            cache_key: The cache key

        Returns:
            Age in seconds if found, None otherwise.
        """

    def get_domain_stats(self, domain: str) -> dict[str, Any]:
        """Get statistics for a specific cache domain.

        Args:
            domain: The cache domain name

        Returns:
            Dict with domain statistics (items_count, hits, misses, …).
            Returns an empty dict if the domain is not tracked.

        """
        return {}


class IPreferencesController(ABC):
    """Interface for managing application preferences.

    Defines the contract for controllers that manage application preferences,
    supporting get/set operations, persistence, and change notifications via signals.
    """

    @property
    @abstractmethod
    def config_saved(self) -> Any:
        """Callback signal emitted when configuration is saved.

        Exposes a ``connect``/``emit`` surface (e.g.
        ``core.utils.callback_signal.CallbackSignal``); no Qt types are
        required.
        """

    @abstractmethod
    def get(self, key: str, default: Any = None) -> Any:
        """Retrieve a value from the preferences.

        Args:
            key (str): The key of the preference to retrieve.
            default (Any, optional): The default value to return if the key is not found.

        Returns:
            Any: The value associated with the key, or the default value.

        """

    @abstractmethod
    def set(self, key: str, value: Any) -> None:
        """Set a value for a preference.

        Args:
            key (str): The key of the preference to set.
            value (Any): The value to associate with the key.

        """

    @abstractmethod
    def save_config(self) -> bool:
        """Save the current preferences to the underlying configuration store.

        Returns:
            True when the store reports the write succeeded.

        """

    def unset(self, key: str) -> bool:
        """Remove a preference.

        Args:
            key: The key of the preference to remove.

        Returns:
            True if the key existed and was removed, False otherwise.
        """
        raise NotImplementedError

    @abstractmethod
    def get_config(self) -> dict[str, Any]:
        """Return the entire configuration dictionary.

        Returns:
            Dict[str, Any]: The complete configuration dictionary.

        """

    def is_first_run(self) -> bool:
        """Check if this is the first run of the application.

        Returns:
            True if the first-run guide has not been shown yet, False otherwise.
        """
        return False

    @abstractmethod
    def mark_first_run_shown(self) -> None:
        """Mark the first-run guide as shown."""
        raise NotImplementedError


class IPathAutoDetector(ABC):
    """Interface for automatic installation path detection.

    Defines the contract for services that automatically detect Steam and DayZ
    installation paths across different platforms and library configurations.
    """

    @abstractmethod
    def find_steam_path(self) -> Path | None:
        """Attempt to find the Steam installation directory.

        Returns:
            Optional[Path]: The path to the Steam installation directory if found, otherwise None.

        """

    def resolve_steam_path(self, configured_path: str | Path | None) -> Path | None:
        """Resolve the Steam installation path.

        Returns the configured path when it points to an existing directory,
        otherwise falls back to :meth:`find_steam_path`.

        Args:
            configured_path: User-configured Steam path (may be empty/None).

        Returns:
            Resolved Steam path, or ``None`` when detection fails.
        """
        if configured_path:
            candidate = Path(configured_path)
            if candidate.is_dir():
                return candidate
        return self.find_steam_path()

    @abstractmethod
    def find_dayz_path(self, steam_path: Path | None = None) -> Path | None:
        """Attempt to find the DayZ game installation directory.

        Args:
            steam_path (Optional[Path]): The path to the Steam installation directory.

        Returns:
            Optional[Path]: The path to the DayZ game directory if found, otherwise None.

        """

    @abstractmethod
    def invalidate_cache(self) -> None:
        """Invalidates the path cache, forcing re-detection on next call.

        This is useful when Steam installation changes or when the user
        modifies Steam library configurations.
        """

    @property
    @abstractmethod
    def case_sensitive(self) -> bool:
        """Returns whether the filesystem is case-sensitive.

        Returns:
            bool: True if filesystem is case-sensitive, False otherwise.

        """


class IDayZQt(ABC):
    """Interface for launching the DayZ game.

    Defines the contract for services that launch DayZ via Steam with connection
    parameters, mod loading, and launch options. Also supports file integrity verification.
    """

    @abstractmethod
    async def launch_dayz(
        self,
        ip: str,
        port: str,
        mod_string: str,
        player_name: str,
        ui_options: dict[str, bool] | None = None,
        performance_options: dict[str, Any] | None = None,
        extra_params: str = "",
    ) -> None:
        """Launch the DayZ game client via Steam with connection and mod parameters.

        Args:
            ip (str): The IP address of the DayZ server.
            port (str): The port of the DayZ server.
            mod_string (str): A string containing all mods to load.
            player_name (str): The in-game player name.
            ui_options (dict): UI-related launch options (nolauncher, nosplash, skipintro).
            performance_options (dict): Performance-related launch options (cpuCount, exThreads, etc.).
            extra_params (str): Additional custom launch parameters.

        """

    @abstractmethod
    def validate_game_files(self) -> None:
        """Triggers Steam's file integrity verification for DayZ.

        This opens Steam and starts the "Verify integrity of game files" process
        for the DayZ game installation, which can help fix corrupted game files.

        Note:
            This is equivalent to: Steam > DayZ > Properties > Local Files > Verify integrity of game files

        """


class IServerManagerService(ABC):
    """Interface for advanced server management.

    Defines the contract for services that manage favorite servers, including
    adding, removing, querying, and change notifications via signals.
    """

    @property
    def favorite_added(self) -> Any:
        """Callback signal emitted on favorite add: (server_id, server)."""
        return None

    @property
    def favorite_removed(self) -> Any:
        """Callback signal emitted on favorite remove: (server_id)."""
        return None

    @abstractmethod
    def add_favorite_server(self, server_data: dict[str, Any]) -> bool:
        """Add a server to the favorite servers list.

        Args:
            server_data (Dict[str, Any]): Server data dictionary containing server information

        Returns:
            True if the server was added or updated, False if it was skipped.

        """

    @abstractmethod
    def remove_favorite_server(self, server_data: dict[str, Any]) -> None:
        """Remove a server from the favorite servers list.

        Args:
            server_data (Dict[str, Any]): The server data to remove

        """

    @abstractmethod
    def remove_favorite_server_by_id(self, server_id: str) -> bool:
        """Remove a server from the favorite servers list by its canonical ID.

        Args:
            server_id (str): The canonical ID (ip:port) of the server to remove

        Returns:
            True when removed (or absent), False on store failure.

        """

    @abstractmethod
    def get_favorite_servers(self) -> list[dict[str, Any]]:
        """Retrieve the list of favorite servers.

        Returns:
            List[Dict[str, Any]]: List of favorite server dictionaries

        """

    @abstractmethod
    def is_favorite(self, server_data: dict[str, Any]) -> bool:
        """Check if a server is marked as favorite.

        Args:
            server_data (Dict[str, Any]): The server data to check.

        Returns:
            bool: True if the server is a favorite, False otherwise.

        """

    @abstractmethod
    def get_favorite_server_ids(self) -> list[str]:
        """Retrieve a list of IDs for all favorite servers.

        Returns:
            List[str]: A list of server IDs that are marked as favorite.

        """

    @abstractmethod
    def get_favorite_server_by_canonical_id(
        self, canonical_id: str
    ) -> dict[str, Any] | None:
        """Retrieve a single favorite server by its canonical ID (ip:port).

        Args:
            canonical_id: The canonical ID (ip:port) of the server to retrieve.

        Returns:
            Optional[Dict[str, Any]]: The server data if found, None otherwise.

        """
        pass


class IAsyncRuntime(ABC):
    """Interface for the asynchronous runtime service.

    Defines the contract for submitting coroutines to a background event
    loop, allowing GUI code to depend on an abstraction rather than the
    concrete ``AsyncRuntime`` singleton.
    """

    @abstractmethod
    def submit_coroutine(
        self,
        coro_or_factory: Any,
    ) -> Any:
        """Submit a coroutine to the event loop.

        Args:
            coro_or_factory: Coroutine or nullary callable returning a coroutine.

        Returns:
            A Future to track the execution.

        """

    @abstractmethod
    def submit_fire_and_forget(
        self,
        coro_or_factory: Any,
        error_signal: Any | None = None,
    ) -> None:
        """Submit a coroutine without returning its result.

        Args:
            coro_or_factory: Coroutine or nullary callable returning a coroutine.
            error_signal: Optional signal to emit on failure.

        """

    @abstractmethod
    def is_running(self) -> bool:
        """Check if the event loop is active."""

    @abstractmethod
    def stop(self) -> None:
        """Gracefully stop the event loop."""


class IShutdownService(ABC):
    """Interface for application shutdown orchestration."""

    @abstractmethod
    def shutdown_application(self) -> None:
        """Shut down the application synchronously."""

    @abstractmethod
    async def shutdown_application_async(self) -> None:
        """Shut down the application asynchronously."""
