"""Cleanup section for ModManagementFacade.

This module owns cleanup operations: clean_unused_mods and
cleanup_unused_mods.
"""

from __future__ import annotations

import asyncio
from collections.abc import Callable
from typing import TYPE_CHECKING, Any, cast

from core.utils.safe_logging import get_safe_logger

if TYPE_CHECKING:
    from core.controllers.mod_management_facade.main import ModManagementFacade

logger = get_safe_logger(__name__)


class CleanupSection:
    """Mod cleanup operations."""

    def __init__(self, parent: ModManagementFacade) -> None:
        """Initialize the cleanup section.

        Args:
            parent: The owning ModManagementFacade.

        """
        self.parent = parent

    async def clean_unused_mods(self, mod_ids: set[str] | None = None) -> bool:
        """Clean unused mods.

        Args:
            mod_ids: Optional specific set of mod IDs to clean

        Returns:
            True if cleanup succeeded, False otherwise

        """
        parent = self.parent
        try:
            if mod_ids is None:
                try:
                    installed = await parent.get_installed_mods()
                    report = await parent.get_required_mods_report()
                except (
                    RuntimeError,
                    TimeoutError,
                    KeyError,
                    ConnectionError,
                    ValueError,
                ) as e:
                    logger.warning(
                        f"Failed to detect installed/required mods, "
                        f"treating as nothing to clean: {e}"
                    )
                    installed = set()
                    report = None
                if report is not None and not report.is_complete:
                    logger.error(
                        "Required mods report is incomplete "
                        f"(unresolved favorite servers: {report.unresolved_servers}); "
                        "aborting unused-mod cleanup to avoid deleting "
                        "required mods"
                    )
                    return False
                required = report.mod_ids if report is not None else set()
                mod_ids = installed - required
            else:
                # Caller-supplied set: still guard against an incomplete
                # required-mods report, so a stale/incomplete pre-computed
                # set cannot delete mods required by unresolved favorites.
                try:
                    report = await parent.get_required_mods_report()
                except (
                    RuntimeError,
                    TimeoutError,
                    KeyError,
                    ConnectionError,
                    ValueError,
                ) as e:
                    logger.warning(
                        f"Failed to verify required mods report: {e}; "
                        "aborting cleanup to be safe"
                    )
                    return False
                if not report.is_complete:
                    logger.error(
                        "Required mods report is incomplete "
                        f"(unresolved favorite servers: {report.unresolved_servers}); "
                        "aborting unused-mod cleanup to avoid deleting "
                        "required mods"
                    )
                    return False

            if not mod_ids:
                logger.info("No unused mods to clean.")
                return True

            mod_ids_list = list(mod_ids)
            validation_results = await asyncio.gather(
                *[
                    parent._validation._validate_mod_id_async(mod_id)
                    for mod_id in mod_ids_list
                ]
            )
            if not all(validation_results):
                return False

            await self._unsubscribe_from_steam(mod_ids_list)

            parent._mod_file_system.unsubscribe_from_mods(mod_ids_list)
            # clean_acf_file blocks on an async-runtime future; running it
            # on this loop thread would deadlock until its 10 s timeout.
            await asyncio.to_thread(parent._mod_file_system.clean_acf_file)
            parent._cache_section.invalidate_mod_caches(mod_ids=mod_ids_list)
            return True

        except (OSError, ValueError, AttributeError, ConnectionError) as e:
            logger.error(f"Failed to clean unused mods: {e}")
            return False

    async def _unsubscribe_from_steam(self, mod_ids: list[str]) -> None:
        """Remove the unused mods from the Steam account itself.

        Without this server-side unsubscription the Steam client keeps the
        items subscribed and re-downloads them on game file verification.

        Args:
            mod_ids: Unused mod IDs to unsubscribe from.

        """
        parent = self.parent
        workshop_client = parent._workshop_api_client
        if workshop_client is None:
            logger.info(
                "No workshop API client: skipping Steam-side unsubscription "
                f"for {len(mod_ids)} mod(s)"
            )
            return

        try:
            report = await workshop_client.unsubscribe_mods(mod_ids)
        except (OSError, RuntimeError, ConnectionError) as e:
            logger.error(f"Steam-side unsubscription failed: {e}")
            return

        logger.info(
            "Steam-side unsubscription: "
            f"{len(report.get('unsubscribed', []))} ok, "
            f"{len(report.get('failed', {}))} failed, "
            f"{len(report.get('skipped', []))} skipped"
        )

    async def cleanup_unused_mods(
        self,
        acf_manager: Any = None,
        unused_mod_ids: set[str] | None = None,
        progress_callback: Callable[[int, int], None] | None = None,
    ) -> dict[str, Any]:
        """Clean up unused mods (not required by favorites).

        Args:
            acf_manager: Optional ACFManager instance for cleanup operations.
            unused_mod_ids: Optional pre-computed set of unused mod IDs. When
                provided, the cleanup pipeline skips the redundant
                ``get_installed_mod_ids`` / ``get_required_mod_ids`` round
                and the dependency re-resolution.
            progress_callback: Optional callback invoked as (done, total)
                while mods are unsubscribed from Steam.

        Returns:
            Dict with cleanup results.

        """
        parent = self.parent
        return cast(
            dict[str, Any],
            await parent._mod_business_logic.cleanup_unused_mods(
                acf_manager or parent._acf_manager,
                unused_mod_ids,
                progress_callback,
            ),
        )
