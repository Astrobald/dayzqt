"""ACF Validation Service Module.

This module provides a service for validating ACF file content structure.
It validates that ACF data structure is correct and not corrupted, with
support for strict and lenient validation modes.

Classes:
    ACFValidationService: Service for validating ACF file content structure.

Note:
    The service validates basic structure, AppID matching, AppWorkshop
    section, WorkshopItemsInstalled, and WorkshopItemDetails entries.
    Strict mode requires all fields while lenient mode allows partial data.

"""

from pathlib import Path
from typing import Any, ClassVar

from core.utils.safe_logging import get_safe_logger

logger = get_safe_logger(__name__)


class ACFValidationService:
    """Service for validating ACF file content structure.

    Validates that ACF data structure is correct and not corrupted, with
    support for strict and lenient validation modes. Performs comprehensive
    validation including basic structure verification, AppID matching,
    AppWorkshop section validation, and workshop items/details validation.

    Attributes:
        _default_app_id: Default expected AppID.
        WORKSHOP_ITEMS_REQUIRED_FIELDS: Required fields for WorkshopItemsInstalled entries.
        WORKSHOP_DETAILS_REQUIRED_FIELDS: Required fields for WorkshopItemDetails entries.

    """

    # Required fields for WorkshopItemsInstalled entries
    WORKSHOP_ITEMS_REQUIRED_FIELDS: ClassVar[list[str]] = [
        "timeupdated",
        "size",
        "manifest",
    ]
    # Required fields for WorkshopItemDetails entries
    WORKSHOP_DETAILS_REQUIRED_FIELDS: ClassVar[list[str]] = [
        "timeupdated",
        "manifest",
    ]

    def __init__(self, default_app_id: str) -> None:
        """Initialize validation service.

        Args:
            default_app_id: Default expected AppID.

        """
        self._default_app_id = default_app_id

    def validate_acf_content(
        self,
        data: dict[str, Any],
        acf_path: Path,
        strict: bool = True,
        expected_app_id: str | None = None,
        phase: str = "in-memory",
    ) -> bool:
        """Validate ACF data structure is correct and not corrupted.

        Performs comprehensive validation of ACF file content including:
        - Basic structure verification (must be dict)
        - AppID matching (if provided)
        - AppWorkshop section validation
        - WorkshopItemsInstalled validation
        - WorkshopItemDetails validation (strict mode only)

        Args:
            data: ACF data to validate
            acf_path: Path to ACF file for logging
            strict: If True, requires all fields; if False, allows partial data
            expected_app_id: Expected AppID (defaults to configured default)
            phase: Where the data comes from, for the log message
                (``in-memory``, ``temp-file`` or ``final-file``)

        Returns:
            True if valid, False otherwise

        """
        try:
            # Verify AppID matches expected
            app_id_to_check = expected_app_id or self._default_app_id
            app_id = data.get("appid") or data.get("AppID")
            if app_id is not None and str(app_id) != app_id_to_check:
                logger.error(
                    "ACF file %s has wrong AppID: %s (expected %s)",
                    acf_path,
                    app_id,
                    app_id_to_check,
                )
                return False

            # Validate AppWorkshop section
            if not self._validate_app_workshop(data, acf_path):
                return False

            # In non-strict mode, allow partial data
            if strict:
                # Validate WorkshopItemsInstalled
                if not self._validate_workshop_items(data, acf_path):
                    return False

                # Validate WorkshopItemDetails
                if not self._validate_workshop_details(data, acf_path):
                    return False

            logger.debug(
                "ACF validation passed for %s (%s, strict=%s)",
                acf_path,
                phase,
                strict,
            )
            return True

        except (KeyError, TypeError, AttributeError) as e:
            logger.error("ACF validation failed for %s: %s", acf_path, e)
            return False

    def _validate_app_workshop(self, data: dict[str, Any], acf_path: Path) -> bool:
        """Validate AppWorkshop section structure.

        Args:
            data: ACF data dict
            acf_path: Path for logging

        Returns:
            True if valid, False otherwise

        """
        app_workshop = data.get("AppWorkshop", {})
        if not isinstance(app_workshop, dict):
            logger.error("ACF file %s has invalid AppWorkshop section", acf_path)
            return False

        # Check WorkshopItemsInstalled exists and is dict
        workshop_items = app_workshop.get("WorkshopItemsInstalled")
        if workshop_items is not None and not isinstance(workshop_items, dict):
            logger.error(
                "ACF file %s has invalid WorkshopItemsInstalled section", acf_path
            )
            return False

        return True

    def _validate_workshop_items(self, data: dict[str, Any], acf_path: Path) -> bool:
        """Validate WorkshopItemsInstalled entries.

        Checks that each mod entry has required fields:
        - timeupdated
        - size
        - manifest

        Args:
            data: ACF data dict
            acf_path: Path for logging

        Returns:
            True if valid, False otherwise

        """
        app_workshop = data.get("AppWorkshop", {})
        workshop_items = app_workshop.get("WorkshopItemsInstalled", {})

        if not workshop_items:
            return True  # Empty is valid

        for mod_id, mod_data in workshop_items.items():
            if not isinstance(mod_data, dict):
                logger.error(
                    "ACF file %s has invalid data for mod %s", acf_path, mod_id
                )
                return False

            # Check required fields exist
            for field in self.WORKSHOP_ITEMS_REQUIRED_FIELDS:
                if field not in mod_data:
                    logger.error(
                        "ACF file %s missing required field '%s' for mod %s",
                        acf_path,
                        field,
                        mod_id,
                    )
                    return False

        return True

    def _validate_workshop_details(self, data: dict[str, Any], acf_path: Path) -> bool:
        """Validate WorkshopItemDetails entries.

        Checks that each mod detail entry has required fields:
        - timeupdated
        - manifest

        Args:
            data: ACF data dict
            acf_path: Path for logging

        Returns:
            True if valid, False otherwise

        """
        app_workshop = data.get("AppWorkshop", {})
        workshop_details = app_workshop.get("WorkshopItemDetails", {})

        if not workshop_details:
            return True  # Empty is valid

        if not isinstance(workshop_details, dict):
            logger.error(
                "ACF file %s has invalid WorkshopItemDetails section", acf_path
            )
            return False

        for mod_id, mod_data in workshop_details.items():
            if not isinstance(mod_data, dict):
                logger.error(
                    "ACF file %s has invalid details data for mod %s",
                    acf_path,
                    mod_id,
                )
                return False

            # Check required fields exist
            for field in self.WORKSHOP_DETAILS_REQUIRED_FIELDS:
                if field not in mod_data:
                    logger.error(
                        "ACF file %s missing required field '%s' in details for mod %s",
                        acf_path,
                        field,
                        mod_id,
                    )
                    return False

        return True

    def get_validation_summary(self, data: Any) -> dict[str, Any]:
        """Get a summary of ACF content without strict validation.

        Useful for diagnostics and debugging. Returns information about
        the structure without failing on minor issues.

        Args:
            data: ACF data to analyze

        Returns:
            Dictionary with summary information

        """
        summary: dict[str, Any] = {
            "is_dict": isinstance(data, dict),
            "has_appid": False,
            "appid_value": None,
            "has_appworkshop": False,
            "workshop_items_count": 0,
            "workshop_details_count": 0,
            "issues": [],
        }

        # Check if data is a dict
        if not isinstance(data, dict):
            summary["issues"].append("Data is not a dictionary")
            return summary

        # Check AppID
        app_id = data.get("appid") or data.get("AppID")
        if app_id is not None:
            summary["has_appid"] = True
            summary["appid_value"] = str(app_id)

        # Check AppWorkshop
        app_workshop = data.get("AppWorkshop", {})
        # has_appworkshop is True if AppWorkshop key exists and is a dict (even if empty)
        if "AppWorkshop" in data and isinstance(app_workshop, dict):
            summary["has_appworkshop"] = True

            # Count items
            workshop_items = app_workshop.get("WorkshopItemsInstalled", {})
            if workshop_items:
                summary["workshop_items_count"] = len(workshop_items)

            workshop_details = app_workshop.get("WorkshopItemDetails", {})
            if workshop_details:
                summary["workshop_details_count"] = len(workshop_details)

        return summary
