"""Cache Services Module.

This module provides cache services for DayZQt, including
SQLite-based caching for servers, mods, and geolocation data.

Classes:
    BaseSQLiteService: Base class for SQLite-based cache services.
    CacheSizeManager: Size management and LRU eviction for caches.
    ModsCacheService: SQLite cache for workshop mods metadata.
    ServersCacheService: SQLite cache for server data.

Modules:
    GeolocationService: Geolocation cache service (imported from core.services.geolocation).

Note:
    All cache services inherit from BaseSQLiteService for centralized
    SQLite best practices including thread-safe operations, connection
    management, and optimizations.

"""

from core.services.geolocation.geolocation_service.main import GeolocationService

from .base_sqlite_service import BaseSQLiteService
from .mods_cache_service import ModsCacheService
from .servers_cache_service import ServersCacheService

__all__ = [
    "BaseSQLiteService",
    "GeolocationService",
    "ModsCacheService",
    "ServersCacheService",
]
