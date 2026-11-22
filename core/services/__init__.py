"""Services Module.

This module provides core services for DayZQt, organized by domain:

Cache Services:
    - GeolocationService: IP to country mapping with MaxMind database
    - ModsCacheService: SQLite cache for workshop mods metadata
    - ServersCacheService: SQLite cache for server data

Infrastructure Services:
    - ConfigManager: Application configuration management
    - ExternalLinkService: External link handling (Steam Workshop, URLs)

Server Services:
    - Server discovery and management services
    - Server filtering and favorites management

Steam Services:
    - Steam integration and executable detection
    - DayZQt integration
    - Steam API client

Service Architecture:
    - ApplicationContext: Explicit dependency injection container
      (see gui/composition_root.py)

Note:
    Import services from their concrete submodules (e.g.
    ``core.services.cache.servers_cache_service``); there is no
    package-level re-export surface.
"""
