"""Cache Events Module.

This module provides a centralized event system for cache invalidation
across all services, ensuring consistent cache state. It uses async signals
for event notification and allows services to react to cache changes.

Classes:
    CacheEvents: Centralized cache invalidation events using async signals.

Events:
    favorites_changed: Emitted when favorite servers change (add/remove/update).
    mods_updated: Emitted when mods are downloaded, updated, or deleted.
    cache_invalidated: Emitted when cache is invalidated (generic event).
    unused_mods_cleaned: Emitted when unused mods are cleaned up.

Note:
    All events are async signals that can be connected to and emitted
    from anywhere in the application.

"""

from core.utils.async_signals import AsyncSignal


class CacheEvents:
    """Centralized cache invalidation events using async signals.

    Provides a centralized event system for cache invalidation across
    all services. Services can connect to events to react to cache changes.

    Attributes:
        favorites_changed: Emitted when favorite servers change (add/remove/update).
        mods_updated: Emitted when mods are downloaded, updated, or deleted.
        cache_invalidated: Emitted when cache is invalidated (generic event).
        unused_mods_cleaned: Emitted when unused mods are cleaned up.

    Example:
        from core.services.mods.cache_events import CacheEvents

        # Emit an event
        CacheEvents.favorites_changed.emit()

        # Listen to an event
        CacheEvents.favorites_changed.connect(my_handler)

    """

    # Emitted when favorite servers change (add/remove/update)
    favorites_changed = AsyncSignal()

    # Emitted when mods are downloaded, updated, or deleted
    mods_updated = AsyncSignal()

    # Emitted when cache is invalidated (generic event)
    cache_invalidated = AsyncSignal()

    # Emitted when unused mods are cleaned up
    unused_mods_cleaned = AsyncSignal()
