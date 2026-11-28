"""Mod Services Module.

This module provides services for managing Steam Workshop mods,
including metadata retrieval, dependency resolution, download management,
local mod parsing, and mod business logic operations.

Key Services:
    WorkshopAPIClient: Client for Steam Workshop API interactions.
    ModDependencyResolver: Service for resolving mod dependencies.
    WorkshopModDownloader: Service for downloading mods from Steam Workshop.
    ModMetadataService: Service for managing mod metadata with caching.
    HybridModMetadataProvider: Provider combining cache and API strategies.
    ModBusinessLogicService: Service for mod business logic operations.
    ModFileSystemService: Service for mod file system operations.
    ACFManager: Service for managing Steam ACF files.

Note:
    Services use async/await patterns for I/O operations and implement
    caching strategies to optimize performance and reduce API calls.

"""
