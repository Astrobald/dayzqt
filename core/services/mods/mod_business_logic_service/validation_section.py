"""Validation section for ModBusinessLogicService.

This module owns dependency validation, conflict detection, and load-order
topological sort, keeping the main service focused on orchestration.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from core.utils.safe_logging import get_safe_logger

if TYPE_CHECKING:
    from core.services.mods.mod_business_logic_service.main import (
        ModBusinessLogicService,
    )

logger = get_safe_logger(__name__)


class ValidationSection:
    """Dependency validation, conflict detection, and load-order logic."""

    def __init__(self, parent: ModBusinessLogicService) -> None:
        """Initialize the validation section.

        Args:
            parent: The owning ModBusinessLogicService.

        """
        self.parent = parent

    async def validate_dependency_compatibility(
        self, base_mods: set[str], all_dependencies: set[str]
    ) -> set[str]:
        """Validate dependency compatibility to prevent crashes from incompatible/broken dependencies.

        Args:
            base_mods: Set of base mod IDs from servers
            all_dependencies: Set of all resolved dependencies

        Returns:
            Set of validated, compatible mod IDs

        """
        parent = self.parent
        try:
            validated_mods = set(base_mods)
            invalid_mods = set()

            dependency_metadata = (
                await parent.mod_metadata_provider.get_workshop_mod_details(
                    list(all_dependencies - base_mods), force_refresh=False
                )
            )

            for mod_id in all_dependencies:
                if mod_id in base_mods:
                    validated_mods.add(mod_id)
                    continue

                mod_detail = dependency_metadata.get(mod_id, {})
                title = (
                    mod_detail.get("title") if isinstance(mod_detail, dict) else None
                )
                if not isinstance(title, str) or not title:
                    logger.warning(f"Dependency mod {mod_id} has no valid metadata")
                    invalid_mods.add(mod_id)
                    continue

                if mod_detail.get("deprecated", False):
                    logger.warning(f"Dependency mod {mod_id} is deprecated")
                    invalid_mods.add(mod_id)
                    continue

                file_size = mod_detail.get("file_size", 0)
                try:
                    file_size = int(file_size)
                except (ValueError, TypeError):
                    file_size = 0
                if file_size <= 0:
                    logger.warning(
                        f"Dependency mod {mod_id} has invalid file size: {file_size}"
                    )
                    invalid_mods.add(mod_id)
                    continue

                mod_title = mod_detail.get("title", "").lower()
                if any(
                    keyword in mod_title
                    for keyword in ["deprecated", "removed", "obsolete", "broken"]
                ):
                    logger.warning(
                        f"Dependency mod {mod_id} appears to be incompatible: {mod_title}"
                    )
                    invalid_mods.add(mod_id)
                    continue

                validated_mods.add(mod_id)

            conflicts = self.parent._detect_mod_conflicts(
                validated_mods, dependency_metadata
            )
            if conflicts:
                logger.warning(f"Detected {len(conflicts)} mod conflicts")
                for mod_id, conflicting_mods in conflicts.items():
                    logger.warning(f"Mod {mod_id} conflicts with: {conflicting_mods}")
                    if mod_id not in base_mods:
                        invalid_mods.add(mod_id)

            validated_mods -= invalid_mods

            if invalid_mods:
                logger.info(
                    f"Dependency validation completed: {len(validated_mods)} valid, {len(invalid_mods)} invalid"
                )
                for invalid_mod in invalid_mods:
                    detail = dependency_metadata.get(invalid_mod, {})
                    title = detail.get("title", "Unknown")
                    logger.debug(f"Invalid dependency: {invalid_mod} ({title})")
            else:
                logger.info("All dependencies passed compatibility validation")

            return validated_mods

        except (OSError, RuntimeError, ConnectionError) as e:
            logger.error(f"Error during dependency compatibility validation: {e}")
            logger.warning("Falling back to base mods only due to validation failure")
            return set(base_mods)

    @staticmethod
    def detect_mod_conflicts(
        mod_ids: set[str], mod_metadata: dict[str, dict[str, Any]]
    ) -> dict[str, list[str]]:
        """Detect conflicts between mods based on their metadata.

        Optimized O(n) algorithm using tag-to-mod reverse index instead of O(n²) pairwise checks.

        Args:
            mod_ids: Set of mod IDs to check
            mod_metadata: Dictionary of mod metadata

        Returns:
            Dictionary mapping mod IDs to list of conflicting mod IDs

        """
        conflicts: dict[str, list[str]] = {}

        try:
            mod_tags: dict[str, set[str]] = {}
            for mod_id in mod_ids:
                detail = mod_metadata.get(mod_id)
                if not isinstance(detail, dict):
                    mod_tags[mod_id] = set()
                    continue
                tags = detail.get("tags", [])
                if isinstance(tags, list):
                    normalized_tags = []
                    for tag in tags:
                        if isinstance(tag, dict):
                            tag = tag.get("tag", "")
                        normalized_tags.append(str(tag).lower())
                    mod_tags[mod_id] = set(normalized_tags)
                else:
                    mod_tags[mod_id] = set()

            tag_to_mods: dict[str, set[str]] = {}
            for mod_id, tags in mod_tags.items():
                for tag in tags:
                    if tag not in tag_to_mods:
                        tag_to_mods[tag] = set()
                    tag_to_mods[tag].add(mod_id)

            conflicting_tag_pairs = [
                ("overhaul", "vanilla"),
                ("hardcore", "easy"),
                ("pve", "pvp"),
                ("realism", "arcade"),
            ]

            for tag1, tag2 in conflicting_tag_pairs:
                mods_with_tag1 = tag_to_mods.get(tag1, set())
                mods_with_tag2 = tag_to_mods.get(tag2, set())

                for mod_id in mods_with_tag1:
                    for conflicting_mod_id in mods_with_tag2:
                        if mod_id != conflicting_mod_id:
                            if mod_id not in conflicts:
                                conflicts[mod_id] = []
                            if conflicting_mod_id not in conflicts[mod_id]:
                                conflicts[mod_id].append(conflicting_mod_id)

                for mod_id in mods_with_tag2:
                    for conflicting_mod_id in mods_with_tag1:
                        if mod_id != conflicting_mod_id:
                            if mod_id not in conflicts:
                                conflicts[mod_id] = []
                            if conflicting_mod_id not in conflicts[mod_id]:
                                conflicts[mod_id].append(conflicting_mod_id)

            if conflicts:
                logger.warning(
                    f"Detected {len(conflicts)} mods with potential conflicts"
                )

        except (OSError, RuntimeError) as e:
            logger.error(f"Error detecting mod conflicts: {e}")

        return conflicts
