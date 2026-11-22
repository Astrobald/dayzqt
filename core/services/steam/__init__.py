"""Steam Services Module.

This module provides services for interacting with Steam, including
executable finding, game launching, API integration, and ownership
verification.

Services:
    AsyncTaskManager: Async task management with graceful shutdown.
    DayZQt: DayZ game launching service.
    SteamExecutableFinder: Steam executable detection service.
    SteamExecutableFinderMacOS: macOS-specific Steam executable finder.
    SteamIntegrationService: Steam integration and library path management.
    SteamOwnershipVerifier: Steam game ownership verification.
    SteamUserAPIClient: Steam Web API client.
    steam_utils: Shared utility functions for Steam services.

Note:
    All services are designed to be asynchronous where possible to prevent
    blocking the UI during I/O operations.

"""
