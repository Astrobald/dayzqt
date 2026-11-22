"""Cache invalidation section for ModBusinessLogicService.

This module owns required-mods cache invalidation and the debounced
favorites-changed signal emission.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

from core.services.mods.cache_events import CacheEvents
from core.utils.safe_logging import get_safe_logger

if TYPE_CHECKING:
    from core.services.mods.mod_business_logic_service.main import (
        ModBusinessLogicService,
    )

logger = get_safe_logger(__name__)


class CacheInvalidator:
    """Required-mods cache invalidation and favorites-change signaling."""

    def __init__(self, parent: ModBusinessLogicService) -> None:
        """Initialize the cache invalidator.

        Args:
            parent: The owning ModBusinessLogicService.

        """
        self.parent = parent

    def invalidate_required_mods_cache(self) -> None:
        """Invalidate the required mods cache when favorites change."""
        parent = self.parent
        parent._cache_service.invalidate_required_mods_cache()

    def _emit_favorites_changed(self) -> None:
        """Emit the favorites_changed event (called by debounce timer)."""
        parent = self.parent
        with parent._invalidate_lock:
            parent._invalidate_timer = None
        CacheEvents.favorites_changed.emit_sync()
        logger.debug("Favorites changed event emitted after debounce.")
