"""Service context container for GameLaunchService dependencies."""

from dataclasses import dataclass
from typing import Any


@dataclass
class GameLaunchServicesContext:
    """Container for services required by GameLaunchService.

    Reduces constructor parameter count (Gate 2 compliance).
    """

    server_source: Any
    mod_manager: Any
    steam_service: Any
    preferences: Any
    mod_file_system: Any | None = None
    dayzqt: Any | None = None
    workshop_mod_downloader: Any | None = None
    mod_metadata_provider: Any | None = None
    steam_ownership_verifier: Any | None = None
