"""Mod Dependency Resolver Module.

This module provides a service for resolving mod dependencies recursively
from the Steam Workshop API. It handles batch processing, validation,
and error recovery for dependency resolution.

Classes:
    ModDependencyResolver: Service for resolving mod dependencies.

Note:
    The resolver handles ghost mods gracefully and provides validation
    to identify invalid or removed mods.

"""

from typing import Any

from core.interfaces.mod_interfaces import IModDependencyResolver
from core.interfaces.steam_interfaces_async import IWorkshopAPIClientAsync
from core.utils.safe_logging import get_safe_logger

# Create a module-level logger
logger = get_safe_logger(__name__)

# Hard bounds for resolution against untrusted Workshop graphs: a hostile
# or pathological dependency chain must not turn into unbounded sequential
# API rounds or an unbounded in-memory set. Real DayZ dependency chains are
# a few levels deep with at most dozens of transitive deps, so these caps
# only engage on abusive graphs.
_MAX_RESOLUTION_ROUNDS = 10
_MAX_RESOLVED_DEPS = 2000


class ModDependencyResolver(IModDependencyResolver):
    """Service for resolving mod dependencies.

    Recursively fetches all dependencies for a given list of mod IDs
    in batches. Handles partial API failures gracefully and provides
    validation to identify invalid or removed mods.

    Attributes:
        workshop_api_client: IWorkshopAPIClientAsync for API interactions.

    """

    def __init__(self, workshop_api_client: IWorkshopAPIClientAsync):
        """Initialize the ModDependencyResolver."""
        self.workshop_api_client = workshop_api_client

    async def get_mod_dependencies(self, mod_ids: list[str]) -> set[str]:
        """Resolve dependencies recursively for the given mod IDs.

        Convenience alias for get_mod_dependencies_async (single implementation
        shared by both entry points to avoid duplicated resolution logic).
        """
        return await self.get_mod_dependencies_async(mod_ids)

    async def get_mod_dependencies_async(self, mod_ids: list[str]) -> set[str]:
        """Resolve dependencies recursively for the given mod IDs in batches.

        Args:
            mod_ids: List of mod IDs to resolve dependencies for.

        Returns:
            Set of all mod IDs including the original mods and their dependencies.

        """
        all_deps: set[str] = set(mod_ids)
        to_check: set[str] = set(mod_ids)

        logger.debug(f"Initial mods for dependency check: {mod_ids}")

        rounds = 0
        while to_check:
            if rounds >= _MAX_RESOLUTION_ROUNDS:
                logger.warning(
                    f"\u26a0\ufe0f Dependency resolution stopped after "
                    f"{_MAX_RESOLUTION_ROUNDS} rounds ({len(all_deps)} deps "
                    "resolved); deeper dependencies not expanded"
                )
                break
            rounds += 1
            mods_to_query = sorted([str(mod_id) for mod_id in to_check])
            logger.debug(f"Checking dependencies for batch: {mods_to_query}")
            details_batch = await self.workshop_api_client.get_mod_details_async(
                mods_to_query
            )

            # If details_batch is empty, it means the API call failed for this batch
            # or all mods in the batch were invalid. We should still try to process
            # any mods that *did* return details.
            if not details_batch and mods_to_query:
                logger.warning(
                    f"\u26a0\ufe0f No details returned for batch {mods_to_query}. Skipping these mods for dependency resolution."
                )
                # Clear to_check to break the loop if no progress can be made
                to_check.clear()
                continue

            new_deps_found: set[str] = set()
            for mod_id, details in details_batch.items():
                dependencies = details.get("children", [])
                for dep in dependencies:
                    if not isinstance(dep, dict):
                        continue
                    raw_dep_id = dep.get("publishedfileid")
                    if not raw_dep_id:
                        continue
                    # Steam returns publishedfileid as an integer while mod
                    # IDs are handled as strings everywhere else; normalize
                    # so set membership and cache keys stay consistent.
                    dep_id = str(raw_dep_id)
                    # Log every dependency relation found to help debug ghost mods
                    logger.debug(f"Dependency relation: Mod {mod_id} requires {dep_id}")

                    if dep_id not in all_deps:
                        if len(all_deps) >= _MAX_RESOLVED_DEPS:
                            logger.warning(
                                f"\u26a0\ufe0f Dependency resolution truncated at "
                                f"{_MAX_RESOLVED_DEPS} mods; remaining dependencies "
                                "not expanded"
                            )
                            return all_deps
                        new_deps_found.add(dep_id)
                        all_deps.add(dep_id)
                        logger.debug(f"Found NEW dependency: {dep_id} for mod {mod_id}")

            # Only continue if new dependencies were actually found, otherwise we might loop infinitely
            # if get_workshop_mod_details keeps returning empty for the same mods.
            if not new_deps_found:
                break

            to_check = new_deps_found
            logger.debug(f"New dependencies found in this round: {new_deps_found}")

        logger.debug(f"All resolved dependencies: {all_deps}")
        return all_deps

    async def get_valid_mod_dependencies_async(
        self, mod_ids: list[str]
    ) -> dict[str, Any]:
        """Async version of get_valid_mod_dependencies with validation and error handling.

        Args:
            mod_ids: List of mod IDs to validate and resolve dependencies for.

        Returns:
            Dictionary containing:
                - valid_mods: Set of valid mod IDs
                - invalid_mods: Dict of mod_id to validation error details
                - warnings: List of warning messages

        """
        result: dict[str, Any] = {
            "valid_mods": set(),
            "invalid_mods": {},
            "warnings": [],
        }

        if not mod_ids:
            return result

        logger.info(f"\U0001f50d Validating {len(mod_ids)} base mods...")

        # Validate base mods first
        base_validation = await self.workshop_api_client.validate_mods_async(mod_ids)
        valid_base_mods = []
        invalid_base_mods = {}

        for mod_id, validation in base_validation.items():
            if validation["valid"]:
                valid_base_mods.append(mod_id)
            else:
                # Handle ghost mods gracefully
                if validation.get("error_type") == "not_found":
                    logger.info(
                        f"[i] Ignoring ghost base mod {mod_id} (not found on Workshop). This is likely an obsolete server requirement."
                    )
                    # Do not add to invalid_base_mods or warnings to avoid pollution
                    continue

                invalid_base_mods[mod_id] = validation
                error_msg = f"Base mod {mod_id}: {validation['error_message']}"
                result["warnings"].append(error_msg)
                logger.warning(f"\u26a0\ufe0f {error_msg}")

        logger.debug(
            f"\u2705 Validated {len(valid_base_mods)} base mods: {valid_base_mods}"
        )

        result["invalid_mods"].update(invalid_base_mods)

        if not valid_base_mods and not invalid_base_mods:
            # If all mods were ghosts, we might have an empty list, which is fine
            pass
        elif not valid_base_mods:
            result["warnings"].append("No valid base mods found")
            return result

        # Get dependencies for valid mods
        try:
            all_deps = await self.get_mod_dependencies_async(valid_base_mods)
            result["valid_mods"] = all_deps

            # Validate dependencies
            dep_ids = list(all_deps - set(valid_base_mods))
            if dep_ids:
                logger.info(f"\U0001f50d Validating {len(dep_ids)} dependency mods...")
                dep_validation = await self.workshop_api_client.validate_mods_async(
                    dep_ids
                )

                valid_deps = []
                invalid_deps = {}

                for mod_id, validation in dep_validation.items():
                    if validation["valid"]:
                        valid_deps.append(mod_id)
                    else:
                        # Handle ghost dependencies gracefully
                        if validation.get("error_type") == "not_found":
                            logger.info(
                                f"[i] Ignoring ghost dependency {mod_id} (not found on Workshop). This is likely an obsolete dependency."
                            )
                            # Do not add to invalid_deps or warnings
                            continue

                        invalid_deps[mod_id] = validation
                        error_msg = (
                            f"Dependency mod {mod_id}: {validation['error_message']}"
                        )
                        result["warnings"].append(error_msg)
                        logger.warning(f"\u26a0\ufe0f {error_msg}")

                logger.debug(
                    f"\u2705 Validated {len(valid_deps)} dependency mods: {valid_deps}"
                )

                result["invalid_mods"].update(invalid_deps)

                # Remove invalid dependencies AND ghost dependencies from valid_mods
                # valid_deps contains only truly valid mods.
                # valid_base_mods contains valid base mods.
                # So the final valid set is valid_base_mods + valid_deps
                result["valid_mods"] = set(valid_base_mods) | set(valid_deps)

        except (OSError, RuntimeError, ValueError) as e:
            logger.error(f"Error in get_valid_mod_dependencies_async: {e}")
            result["warnings"].append(f"Error resolving dependencies: {e}")

        return result

    def get_valid_mod_dependencies(self, mod_ids: list[str]) -> dict[str, Any]:
        """Resolve valid mod dependencies synchronously for non-async contexts.

        Args:
            mod_ids: List of mod IDs to validate and resolve dependencies for.

        Returns:
            Dictionary containing:
                - valid_mods: Set of valid mod IDs
                - invalid_mods: Dict of mod_id to validation error details
                - warnings: List of warning messages

        """
        import asyncio

        try:
            asyncio.get_running_loop()
            # We're in an async context, cannot use asyncio.run()
            logger.error(
                "Cannot execute sync get_valid_mod_dependencies in async context: Event loop already running"
            )
            return {
                "valid_mods": set(),
                "invalid_mods": {},
                "warnings": ["Cannot execute in async context"],
            }
        except RuntimeError:
            # No event loop running, safe to use asyncio.run()
            return asyncio.run(self.get_valid_mod_dependencies_async(mod_ids))
