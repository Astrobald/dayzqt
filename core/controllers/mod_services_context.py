"""Services Context container for ModManagementFacade dependencies."""

from dataclasses import dataclass
from typing import Any


@dataclass
class ModServicesContext:
    """Container for services required by ModManagementFacade.

    Reduces constructor parameter count (Gate 2 compliance).
    """

    mod_business_logic: Any
    local_mod_parser: Any
    mod_file_system: Any
    mod_metadata_provider: Any
    mod_downloader: Any = None
    steam_integration: Any = None
    external_links: Any = None
    acf_manager: Any = None
    workshop_display_service: Any | None = None
    servers_cache_service: Any | None = None
    mods_cache_service: Any | None = None
    preferences_controller: Any | None = None
    workshop_api_client: Any | None = None
