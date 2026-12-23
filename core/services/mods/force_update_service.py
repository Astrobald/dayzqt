"""Force Update Service - Force update all installed mods.

Service for forcing all installed mods to check for updates from Steam Workshop,
bypassing normal timestamp caching.
"""

from core.interfaces.mod_interfaces import IForceUpdateService
from core.interfaces.mod_management_interface import IModManagementController
from core.services.mods.mod_lock_service import ModLockService
from core.utils.safe_logging import get_safe_logger

logger = get_safe_logger(__name__)


class ForceUpdateService(IForceUpdateService):
    """Service for forcing updates of all installed mods.

    Provides functionality to force all installed mods to check for updates
    from Steam Workshop, bypassing normal timestamp caching.
    """

    def __init__(
        self,
        mod_management_controller: IModManagementController,
        mod_lock_service: ModLockService,
    ) -> None:
        """Initialize the force update service.

        Args:
            mod_management_controller: Controller for mod management operations
            mod_lock_service: Service for managing operation locks

        """
        self._mod_management_controller = mod_management_controller
        self._mod_lock_service = mod_lock_service

    async def execute_force_update(self) -> tuple[int, int]:
        """Execute force update for all installed mods.

        Returns:
            Tuple of (success_count, fail_count) - number of mods successfully
            updated and number of mods that failed to update.

        """
        logger.info("Starting force update of all installed mods")

        try:
            # Invalidate cache to force fresh check
            logger.info("Invalidating installed mods cache")
            await self._invalidate_cache()

            # Get all installed mods
            installed_mods = (
                await self._mod_management_controller.get_installed_mods_fast()
            )
            if not installed_mods:
                logger.warning("No installed mods found")
                return (0, 0)

            logger.info(f"Found {len(installed_mods)} installed mods to check")

            # Force refresh mod details from API
            mod_list = list(installed_mods)
            success_count = 0
            fail_count = 0
            try:
                # Load fresh details for all mods with force_refresh=True
                await self._mod_management_controller.load_mod_details_batch(
                    mod_list, force_refresh=True
                )
                success_count = len(mod_list)
                fail_count = 0
            except (
                RuntimeError,
                AttributeError,
                KeyError,
                OSError,
                ConnectionError,
            ) as e:
                logger.warning(f"Failed to force refresh mod details: {e}")
                # Count as partial failure - some mods may have been updated
                success_count = 0
                fail_count = len(mod_list)

            logger.info(
                f"Force update completed: {success_count} successful, {fail_count} failed"
            )
            return (success_count, fail_count)

        except (RuntimeError, AttributeError, KeyError, OSError, ConnectionError) as e:
            logger.error(f"Force update failed: {e}")
            return (0, 0)

    async def _invalidate_cache(self) -> None:
        """Invalidate the installed mods cache through the mod management controller."""
        try:
            self._mod_management_controller.invalidate_cache()
            logger.debug("Cache invalidated through mod management controller")
        except (AttributeError, RuntimeError, OSError) as e:
            logger.warning(f"Failed to invalidate cache: {e}")
