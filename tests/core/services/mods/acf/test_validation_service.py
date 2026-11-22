"""Tests for ACF validation service."""

from pathlib import Path
from typing import Any, cast

import pytest

from core.services.mods.acf.services.validation_service import ACFValidationService


class TestACFValidationService:
    """Test suite for ACFValidationService."""

    @pytest.fixture
    def validation_service(self) -> ACFValidationService:
        """Create validation service instance."""
        return ACFValidationService(default_app_id="221100")

    def test_init_default_app_id(self) -> None:
        """Test default initialization."""
        service = ACFValidationService(default_app_id="221100")
        assert service._default_app_id == "221100"

    def test_init_custom_app_id(self) -> None:
        """Test custom AppID initialization."""
        service = ACFValidationService(default_app_id="12345")
        assert service._default_app_id == "12345"

    def test_validate_empty_dict_passes_non_strict(
        self, validation_service: ACFValidationService
    ) -> None:
        """Test that empty dict passes in non-strict mode.

        An empty dict {} has AppWorkshop defaulting to {} which is a valid dict,
        so it passes basic structure validation in non-strict mode.
        """
        acf_path = Path("/fake/appworkshop.acf")
        result = validation_service.validate_acf_content({}, acf_path, strict=False)
        # Empty dict passes because AppWorkshop defaults to {} which is a valid dict
        assert result is True

    def test_validate_non_dict_fails(
        self, validation_service: ACFValidationService
    ) -> None:
        """Test that non-dict data fails validation."""
        acf_path = Path("/fake/appworkshop.acf")
        result = validation_service.validate_acf_content(
            cast(dict[str, Any], "not a dict"), acf_path
        )
        assert result is False

    def test_validate_valid_minimal_acf(
        self, validation_service: ACFValidationService
    ) -> None:
        """Test valid minimal ACF structure."""
        acf_path = Path("/fake/appworkshop.acf")
        data: dict[str, Any] = {
            "AppWorkshop": {
                "WorkshopItemsInstalled": {},
                "WorkshopItemDetails": {},
            }
        }
        result = validation_service.validate_acf_content(data, acf_path, strict=False)
        assert result is True

    def test_validate_wrong_appid_fails(
        self, validation_service: ACFValidationService
    ) -> None:
        """Test that wrong AppID fails validation."""
        acf_path = Path("/fake/appworkshop.acf")
        data = {
            "appid": "12345",  # Wrong AppID
            "AppWorkshop": {
                "WorkshopItemsInstalled": {},
                "WorkshopItemDetails": {},
            },
        }
        result = validation_service.validate_acf_content(data, acf_path)
        assert result is False

    def test_validate_correct_appid_passes(
        self, validation_service: ACFValidationService
    ) -> None:
        """Test that correct DayZ AppID passes validation."""
        acf_path = Path("/fake/appworkshop.acf")
        data = {
            "appid": "221100",  # Correct DayZ AppID
            "AppWorkshop": {
                "WorkshopItemsInstalled": {},
                "WorkshopItemDetails": {},
            },
        }
        result = validation_service.validate_acf_content(data, acf_path)
        assert result is True

    def test_validate_missing_required_field_in_items(
        self, validation_service: ACFValidationService
    ) -> None:
        """Test strict validation catches missing required fields."""
        acf_path = Path("/fake/appworkshop.acf")
        data = {
            "AppWorkshop": {
                "WorkshopItemsInstalled": {
                    "123456": {
                        "timeupdated": "12345",
                        # Missing "size" and "manifest"
                    }
                },
                "WorkshopItemDetails": {},
            }
        }
        result = validation_service.validate_acf_content(data, acf_path, strict=True)
        assert result is False

    def test_validate_complete_mod_entry_passes(
        self, validation_service: ACFValidationService
    ) -> None:
        """Test that complete mod entry passes strict validation."""
        acf_path = Path("/fake/appworkshop.acf")
        data = {
            "AppWorkshop": {
                "WorkshopItemsInstalled": {
                    "123456": {
                        "timeupdated": "12345",
                        "size": "1000",
                        "manifest": "abc123",
                    }
                },
                "WorkshopItemDetails": {
                    "123456": {
                        "timeupdated": "12345",
                        "manifest": "abc123",
                    }
                },
            }
        }
        result = validation_service.validate_acf_content(data, acf_path, strict=True)
        assert result is True

    def test_validate_non_strict_allows_partial(
        self, validation_service: ACFValidationService
    ) -> None:
        """Test non-strict mode allows partial data."""
        acf_path = Path("/fake/appworkshop.acf")
        data = {
            "AppWorkshop": {
                "WorkshopItemsInstalled": {
                    "123456": {
                        # Missing fields, but non-strict should allow
                        "timeupdated": "12345",
                    }
                },
                "WorkshopItemDetails": {},
            }
        }
        # In non-strict mode, we don't validate individual entries
        result = validation_service.validate_acf_content(data, acf_path, strict=False)
        assert result is True

    def test_validate_invalid_workshop_items_type(
        self, validation_service: ACFValidationService
    ) -> None:
        """Test validation catches invalid WorkshopItemsInstalled type."""
        acf_path = Path("/fake/appworkshop.acf")
        data = {
            "AppWorkshop": {
                "WorkshopItemsInstalled": "not a dict",  # Invalid type
                "WorkshopItemDetails": {},
            }
        }
        result = validation_service.validate_acf_content(data, acf_path, strict=False)
        assert result is False

    def test_validate_invalid_workshop_details_type(
        self, validation_service: ACFValidationService
    ) -> None:
        """Test strict validation catches invalid WorkshopItemDetails type."""
        acf_path = Path("/fake/appworkshop.acf")
        data = {
            "AppWorkshop": {
                "WorkshopItemsInstalled": {},
                "WorkshopItemDetails": "not a dict",  # Invalid type
            }
        }
        result = validation_service.validate_acf_content(data, acf_path, strict=True)
        assert result is False

    def test_validate_mod_data_not_dict(
        self, validation_service: ACFValidationService
    ) -> None:
        """Test validation catches when mod data is not a dict."""
        acf_path = Path("/fake/appworkshop.acf")
        data = {
            "AppWorkshop": {
                "WorkshopItemsInstalled": {"123456": "not a dict"},  # Invalid type
                "WorkshopItemDetails": {},
            }
        }
        result = validation_service.validate_acf_content(data, acf_path, strict=True)
        assert result is False

    def test_validate_details_missing_field(
        self, validation_service: ACFValidationService
    ) -> None:
        """Test strict validation catches missing fields in details."""
        acf_path = Path("/fake/appworkshop.acf")
        data = {
            "AppWorkshop": {
                "WorkshopItemsInstalled": {},
                "WorkshopItemDetails": {
                    "123456": {
                        "timeupdated": "12345",
                        # Missing "manifest"
                    }
                },
            }
        }
        result = validation_service.validate_acf_content(data, acf_path, strict=True)
        assert result is False

    def test_get_validation_summary_empty(
        self, validation_service: ACFValidationService
    ) -> None:
        """Test summary for empty data."""
        summary = validation_service.get_validation_summary({})

        assert summary["is_dict"] is True
        assert summary["has_appid"] is False
        # Empty dict has no AppWorkshop key, so has_appworkshop is False
        assert summary["has_appworkshop"] is False
        assert summary["workshop_items_count"] == 0
        assert summary["workshop_details_count"] == 0

    def test_get_validation_summary_non_dict(
        self, validation_service: ACFValidationService
    ) -> None:
        """Test summary for non-dict data."""
        summary = validation_service.get_validation_summary(
            cast(dict[str, Any], "not a dict")
        )

        assert summary["is_dict"] is False
        assert "Data is not a dictionary" in summary["issues"]

    def test_get_validation_summary_complete(
        self, validation_service: ACFValidationService
    ) -> None:
        """Test summary for complete ACF data."""
        data = {
            "appid": "221100",
            "AppWorkshop": {
                "WorkshopItemsInstalled": {
                    "111": {"timeupdated": "1"},
                    "222": {"timeupdated": "2"},
                },
                "WorkshopItemDetails": {
                    "111": {"timeupdated": "1"},
                },
            },
        }
        summary = validation_service.get_validation_summary(data)

        assert summary["is_dict"] is True
        assert summary["has_appid"] is True
        assert summary["appid_value"] == "221100"
        assert summary["has_appworkshop"] is True
        assert summary["workshop_items_count"] == 2
        assert summary["workshop_details_count"] == 1

    def test_validate_with_custom_expected_appid(
        self, validation_service: ACFValidationService
    ) -> None:
        """Test validation with custom expected AppID."""
        acf_path = Path("/fake/appworkshop.acf")
        data = {
            "appid": "99999",  # Different from default
            "AppWorkshop": {
                "WorkshopItemsInstalled": {},
                "WorkshopItemDetails": {},
            },
        }
        # Pass custom expected AppID
        result = validation_service.validate_acf_content(
            data, acf_path, expected_app_id="99999"
        )
        assert result is True
