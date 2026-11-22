"""
Unit tests for ModValidatorService.

Covers dependency compatibility validation, conflict detection,
and load order validation.
"""

from unittest.mock import AsyncMock, MagicMock

import pytest

from core.interfaces.mod_interfaces import IModMetadataProvider
from core.services.mods.validator_service import ModValidatorService


@pytest.fixture
def mock_metadata_provider() -> IModMetadataProvider:
    """Create a mock IModMetadataProvider."""
    provider = MagicMock(spec=IModMetadataProvider)
    provider.get_workshop_mod_details = AsyncMock(return_value={})
    return provider


@pytest.fixture
def validator(mock_metadata_provider: IModMetadataProvider) -> ModValidatorService:
    """Create a ModValidatorService with mocked provider."""
    return ModValidatorService(mod_metadata_provider=mock_metadata_provider)


class TestValidateDependencyCompatibility:
    """Tests for ModValidatorService.validate_dependency_compatibility()."""

    @pytest.mark.asyncio
    async def test_base_mods_always_valid(
        self, validator: ModValidatorService, mock_metadata_provider: MagicMock
    ) -> None:
        """Base mods are always included in validated set."""
        mock_metadata_provider.get_workshop_mod_details = AsyncMock(
            return_value={"222": {"title": "Good Mod", "file_size": 5000}}
        )

        result = await validator.validate_dependency_compatibility(
            base_mods={"111"}, all_dependencies={"111", "222"}
        )

        assert result == {"111", "222"}

    @pytest.mark.asyncio
    async def test_mod_without_metadata_marked_invalid(
        self, validator: ModValidatorService, mock_metadata_provider: MagicMock
    ) -> None:
        """Dependency mod with no valid metadata is marked invalid."""
        mock_metadata_provider.get_workshop_mod_details = AsyncMock(
            return_value={"222": {}}
        )

        result = await validator.validate_dependency_compatibility(
            base_mods=set(), all_dependencies={"222"}
        )

        assert "222" not in result

    @pytest.mark.asyncio
    async def test_deprecated_mod_marked_invalid(
        self, validator: ModValidatorService, mock_metadata_provider: MagicMock
    ) -> None:
        """Deprecated mod is marked invalid."""
        mock_metadata_provider.get_workshop_mod_details = AsyncMock(
            return_value={"222": {"title": "Old Mod", "deprecated": True}}
        )

        result = await validator.validate_dependency_compatibility(
            base_mods=set(), all_dependencies={"222"}
        )

        assert "222" not in result

    @pytest.mark.asyncio
    async def test_invalid_file_size_marked_invalid(
        self, validator: ModValidatorService, mock_metadata_provider: MagicMock
    ) -> None:
        """Mod with file_size <= 0 is marked invalid."""
        mock_metadata_provider.get_workshop_mod_details = AsyncMock(
            return_value={"222": {"title": "Bad Mod", "file_size": 0}}
        )

        result = await validator.validate_dependency_compatibility(
            base_mods=set(), all_dependencies={"222"}
        )

        assert "222" not in result

    @pytest.mark.asyncio
    async def test_negative_file_size_bitwise_corrected(
        self, validator: ModValidatorService, mock_metadata_provider: MagicMock
    ) -> None:
        """Negative file_size is bitwise-corrected to unsigned 32-bit."""
        mock_metadata_provider.get_workshop_mod_details = AsyncMock(
            return_value={"222": {"title": "Neg Mod", "file_size": -1}}
        )

        result = await validator.validate_dependency_compatibility(
            base_mods=set(), all_dependencies={"222"}
        )

        assert "222" in result

    @pytest.mark.asyncio
    async def test_keyword_in_title_marked_invalid(
        self, validator: ModValidatorService, mock_metadata_provider: MagicMock
    ) -> None:
        """Mod title containing incompatible keywords is marked invalid."""
        for keyword in ["deprecated", "removed", "obsolete", "broken"]:
            mock_metadata_provider.get_workshop_mod_details = AsyncMock(
                return_value={"222": {"title": f"This is {keyword}", "file_size": 1000}}
            )

            result = await validator.validate_dependency_compatibility(
                base_mods=set(), all_dependencies={"222"}
            )

            assert "222" not in result

    @pytest.mark.asyncio
    async def test_valid_dependency_passes(
        self, validator: ModValidatorService, mock_metadata_provider: MagicMock
    ) -> None:
        """Valid dependency mod passes all checks."""
        mock_metadata_provider.get_workshop_mod_details = AsyncMock(
            return_value={
                "222": {"title": "Good Mod", "file_size": 5000, "deprecated": False}
            }
        )

        result = await validator.validate_dependency_compatibility(
            base_mods=set(), all_dependencies={"222"}
        )

        assert result == {"222"}

    @pytest.mark.asyncio
    async def test_conflicting_mods_removed(
        self, validator: ModValidatorService, mock_metadata_provider: MagicMock
    ) -> None:
        """Mods with conflicting tags are removed from validated set."""
        mock_metadata_provider.get_workshop_mod_details = AsyncMock(
            return_value={
                "111": {"title": "Overhaul", "tags": ["overhaul"]},
                "222": {"title": "Vanilla", "tags": ["vanilla"]},
            }
        )

        result = await validator.validate_dependency_compatibility(
            base_mods=set(), all_dependencies={"111", "222"}
        )

        assert "222" not in result or "111" not in result

    @pytest.mark.asyncio
    async def test_exception_falls_back_to_base_mods(
        self, validator: ModValidatorService, mock_metadata_provider: MagicMock
    ) -> None:
        """Exception during validation falls back to base mods only."""
        mock_metadata_provider.get_workshop_mod_details = AsyncMock(
            side_effect=OSError("Network error")
        )

        result = await validator.validate_dependency_compatibility(
            base_mods={"111"}, all_dependencies={"111", "222"}
        )

        assert result == {"111"}

    @pytest.mark.asyncio
    async def test_non_numeric_file_size_handled(
        self, validator: ModValidatorService, mock_metadata_provider: MagicMock
    ) -> None:
        """Non-numeric file_size is treated as 0 and mod marked invalid."""
        mock_metadata_provider.get_workshop_mod_details = AsyncMock(
            return_value={"222": {"title": "Bad Size", "file_size": "unknown"}}
        )

        result = await validator.validate_dependency_compatibility(
            base_mods=set(), all_dependencies={"222"}
        )

        assert "222" not in result


class TestDetectModConflicts:
    """Tests for ModValidatorService._detect_mod_conflicts()."""

    def test_no_conflicts_when_no_tags(self, validator: ModValidatorService) -> None:
        """No conflicts when mods have no tags."""
        conflicts = validator._detect_mod_conflicts(
            mod_ids={"111", "222"},
            mod_metadata={
                "111": {},
                "222": {},
            },
        )

        assert conflicts == {}

    def test_detects_overhaul_vanilla_conflict(
        self, validator: ModValidatorService
    ) -> None:
        """Detects conflict between overhaul and vanilla tags."""
        conflicts = validator._detect_mod_conflicts(
            mod_ids={"111", "222"},
            mod_metadata={
                "111": {"tags": ["overhaul"]},
                "222": {"tags": ["vanilla"]},
            },
        )

        assert "111" in conflicts
        assert "222" in conflicts

    def test_no_conflict_with_same_tag(self, validator: ModValidatorService) -> None:
        """No conflict when both mods share the same tag."""
        conflicts = validator._detect_mod_conflicts(
            mod_ids={"111", "222"},
            mod_metadata={
                "111": {"tags": ["realism"]},
                "222": {"tags": ["realism"]},
            },
        )

        assert conflicts == {}

    def test_case_insensitive_tag_matching(
        self, validator: ModValidatorService
    ) -> None:
        """Tag matching is case-insensitive."""
        conflicts = validator._detect_mod_conflicts(
            mod_ids={"111", "222"},
            mod_metadata={
                "111": {"tags": ["OVERHAUL"]},
                "222": {"tags": ["Vanilla"]},
            },
        )

        assert "111" in conflicts
        assert "222" in conflicts

    def test_non_list_tags_handled(self, validator: ModValidatorService) -> None:
        """Non-list tags are handled gracefully."""
        conflicts = validator._detect_mod_conflicts(
            mod_ids={"111"},
            mod_metadata={
                "111": {"tags": "not_a_list"},
            },
        )

        assert conflicts == {}

    def test_pvp_pve_conflict_detected(self, validator: ModValidatorService) -> None:
        """Detects PvP vs PvE conflict."""
        conflicts = validator._detect_mod_conflicts(
            mod_ids={"111", "222"},
            mod_metadata={
                "111": {"tags": ["pvp"]},
                "222": {"tags": ["pve"]},
            },
        )

        assert "111" in conflicts
        assert "222" in conflicts

    def test_exception_returns_empty_conflicts(
        self, validator: ModValidatorService
    ) -> None:
        """Exception during conflict detection returns empty dict."""
        result = validator._detect_mod_conflicts(
            mod_ids={"111"},
            mod_metadata={"111": {"tags": None}},
        )

        assert result == {}
