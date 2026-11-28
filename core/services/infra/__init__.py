"""Infrastructure Services Module.

This module provides infrastructure services for DayZQt, including
configuration management, game launcher integration, external link handling,
and secure configuration storage.

Classes:
    ConfigManager: Manages application configuration storage, loading, saving,
                    and backup with auto-detected paths.
    ExternalLinkService: Handles opening external links including Steam Workshop
                         items, web URLs, and Steam protocol commands.
    GameLaunchService: Game launch service with mod validation
                       and download logic.

Note:
    These services provide the foundational infrastructure for DayZQt,
    handling configuration persistence, external resource access, caching, and
    game launching capabilities.

"""

from .config_manager import ConfigManager
from .external_link_service import ExternalLinkService

__all__ = [
    "ConfigManager",
    "ExternalLinkService",
]
