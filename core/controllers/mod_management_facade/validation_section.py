"""Validation section for ModManagementFacade.

This module owns mod ID validation and mod operation validation logic,
keeping the main facade focused on orchestration.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from core.utils.mod_id_rules import is_valid_mod_id_format
from core.utils.safe_logging import get_safe_logger

if TYPE_CHECKING:
    from core.controllers.mod_management_facade.main import ModManagementFacade

logger = get_safe_logger(__name__)


class ValidationSection:
    """Mod ID and operation validation logic."""

    def __init__(self, parent: ModManagementFacade) -> None:
        """Initialize the validation section.

        Args:
            parent: The owning ModManagementFacade.

        """
        self.parent = parent

    def _validate_mod_id_sync(self, mod_id: str) -> bool:
        """Validate mod ID format synchronously.

        The format check is unconditional: it is a security guard, not a
        preference. The ``validate_mod_format_enabled`` preference no longer
        disables it.

        Args:
            mod_id: Mod ID to validate

        Returns:
            True if valid, False otherwise

        """
        parent = self.parent

        try:
            workshop_client = parent._workshop_api_client
            if workshop_client is None:
                return is_valid_mod_id_format(mod_id)
            is_valid, _ = workshop_client.validate_mod_id_format(mod_id)
            return bool(is_valid)
        except (KeyError, RuntimeError, AttributeError, ValueError) as e:
            logger.debug(f"Validation via workshop client failed: {e}, using fallback")
            return is_valid_mod_id_format(mod_id)

    async def _validate_mod_id_async(self, mod_id: str) -> bool:
        """Validate mod ID format asynchronously.

        The format check is unconditional: it is a security guard, not a
        preference. The ``validate_mod_format_enabled`` preference no longer
        disables it.

        Args:
            mod_id: Mod ID to validate

        Returns:
            True if valid, False otherwise

        """
        parent = self.parent

        try:
            workshop_client = parent._workshop_api_client
            if workshop_client is None:
                return is_valid_mod_id_format(mod_id)
            is_valid, _ = workshop_client.validate_mod_id_format(mod_id)
            return bool(is_valid)
        except (KeyError, RuntimeError, AttributeError, ValueError) as e:
            logger.debug(f"Validation via workshop client failed: {e}, using fallback")
            return is_valid_mod_id_format(mod_id)

    def validate_mod_operation(self, mod_ids: list[str]) -> bool:
        """Validate that mod operations can proceed.

        Validation rules:
        - Every mod ID is checked with the workshop client when it is
          available, otherwise with the local 8-12 digit format rule, so a
          missing client never silently disables the guard.
        - The operation is rejected when Steam is not running.

        Args:
            mod_ids: List of mod IDs to validate

        Returns:
            True if operations can proceed, False otherwise

        """
        parent = self.parent

        workshop_client = parent._workshop_api_client
        for mod_id in mod_ids:
            is_valid, error_msg = self._validate_format(mod_id, workshop_client)
            if not is_valid:
                logger.error(f"Invalid mod ID: {mod_id} - {error_msg}")
                return False

        if not self._is_steam_running():
            logger.warning("Steam is not running")
            return False

        return True

    def _validate_format(self, mod_id: str, workshop_client: Any) -> tuple[bool, str]:
        """Validate one mod ID format.

        Args:
            mod_id: Mod ID to validate.
            workshop_client: Workshop API client, or None to use the local rule.

        Returns:
            Tuple of (is_valid, error_message).

        """
        if workshop_client is None:
            logger.debug("workshop_api_client not available, using local mod ID rules")
            is_valid = is_valid_mod_id_format(mod_id)
            return is_valid, "" if is_valid else "Invalid mod ID format"

        try:
            validation: tuple[bool, str] = workshop_client.validate_mod_id_format(
                mod_id
            )
        except (AttributeError, RuntimeError, ValueError) as e:
            logger.debug(f"Validation via workshop client failed: {e}")
            is_valid = is_valid_mod_id_format(mod_id)
            return is_valid, "" if is_valid else str(e)
        return validation

    def _is_steam_running(self) -> bool:
        """Report whether the Steam client is running.

        Note:
            This blocks the calling thread for up to 10s when
            ``is_steam_running`` is awaitable. Callers must already be off
            the GUI thread (e.g. inside an AsyncRuntime coroutine).

        Returns:
            True when Steam is running, False when it is not running or when
            the state cannot be determined.
        """
        parent = self.parent
        try:
            steam_integration = parent._steam_integration
            if steam_integration is None:
                return False
            result = steam_integration.is_steam_running()
            if hasattr(result, "__await__"):
                # is_steam_running is async on the real service: schedule it
                # on the shared runtime and wait for the outcome.
                from core.services.async_runtime import async_runtime

                try:
                    future = async_runtime.submit_coroutine(result)
                except Exception:
                    result.close()
                    raise
                return bool(future.result(timeout=10))
            return bool(result)
        except (
            AttributeError,
            RuntimeError,
            OSError,
            ValueError,
            TypeError,
            ConnectionError,
            TimeoutError,
        ) as e:
            logger.error(f"Failed to check Steam status: {e}")
            return False
