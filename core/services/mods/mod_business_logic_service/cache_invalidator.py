"""Cache invalidation section for ModBusinessLogicService.

This module owns required-mods cache invalidation.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from core.services.mods.mod_business_logic_service.main import (
        ModBusinessLogicService,
    )


class CacheInvalidator:
    """Required-mods cache invalidation."""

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
