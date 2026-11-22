"""Settings Pages Package.

Specialized UI components for different settings categories in DayZQt.
Each module represents a specific settings page with its own UI and configuration logic.

Available Settings Pages:
- GeneralSettingsPage: Basic application settings and user preferences.
- ApiSettingsPage: API key configuration for external services.
- SteamSettingsPage: Steam integration and authentication settings.
- NetworkSettingsPage: Network and geolocation configuration.
- ModSettingsPage: Mod management settings.
- CacheSettingsPage: Cache management configuration.
- GeolocationSettingsPage: Geolocation service settings.
- ValidationSettingsPage: Security and validation configuration.
- EnvironmentSettingsPage: Environment variables (audio, Steam overlay, etc.).

Each page provides UI creation, configuration loading/saving, and input validation.
"""

from .api_settings_page import ApiSettingsPage
from .cache_settings_page import CacheSettingsPage
from .environment_settings_page import EnvironmentSettingsPage
from .general_settings_page import GeneralSettingsPage
from .geolocation_settings_page import GeolocationSettingsPage
from .mod_settings_page import ModSettingsPage
from .network_settings_page import NetworkSettingsPage
from .steam_settings_page import SteamSettingsPage
from .validation_settings_page import ValidationSettingsPage

__all__ = [
    "ApiSettingsPage",
    "CacheSettingsPage",
    "EnvironmentSettingsPage",
    "GeneralSettingsPage",
    "GeolocationSettingsPage",
    "ModSettingsPage",
    "NetworkSettingsPage",
    "SteamSettingsPage",
    "ValidationSettingsPage",
]
