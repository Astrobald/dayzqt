"""
Unit tests for ModDependencyResolver.

Covers dependency resolution, recursive fetching, validation,
ghost mod handling, and error recovery.
"""

from unittest.mock import AsyncMock, MagicMock

import pytest

from core.interfaces.steam_interfaces_async import IWorkshopAPIClientAsync
from core.services.mods.mod_dependency_resolver import ModDependencyResolver


@pytest.fixture
def mock_workshop_client() -> IWorkshopAPIClientAsync:
    """Create a mock workshop API client."""
    client = MagicMock(spec=IWorkshopAPIClientAsync)
    return client


@pytest.fixture
def resolver(mock_workshop_client: IWorkshopAPIClientAsync) -> ModDependencyResolver:
    """Create a ModDependencyResolver with mocked client."""
    return ModDependencyResolver(workshop_api_client=mock_workshop_client)


class TestGetModDependencies:
    """Tests for ModDependencyResolver.get_mod_dependencies() async."""

    @pytest.mark.asyncio
    async def test_returns_original_mods_when_no_dependencies(
        self, resolver: ModDependencyResolver, mock_workshop_client: MagicMock
    ) -> None:
        """Returns only original mods when API returns empty dependencies."""
        mock_workshop_client.get_mod_details_async = AsyncMock(
            return_value={
                "111": {"children": []},
                "222": {"children": []},
            }
        )

        result = await resolver.get_mod_dependencies(["111", "222"])

        assert result == {"111", "222"}
        mock_workshop_client.get_mod_details_async.assert_called_once_with(
            ["111", "222"]
        )

    @pytest.mark.asyncio
    async def test_resolves_single_level_dependencies(
        self, resolver: ModDependencyResolver, mock_workshop_client: MagicMock
    ) -> None:
        """Resolves dependencies one level deep."""
        mock_workshop_client.get_mod_details_async = AsyncMock(
            side_effect=[
                {"111": {"children": [{"publishedfileid": "333"}]}},
                {"333": {"children": []}},
            ]
        )

        result = await resolver.get_mod_dependencies(["111"])

        assert result == {"111", "333"}
        assert mock_workshop_client.get_mod_details_async.call_count == 2

    @pytest.mark.asyncio
    async def test_resolves_multi_level_dependencies(
        self, resolver: ModDependencyResolver, mock_workshop_client: MagicMock
    ) -> None:
        """Recursively resolves dependencies multiple levels deep."""
        mock_workshop_client.get_mod_details_async = AsyncMock(
            side_effect=[
                {"111": {"children": [{"publishedfileid": "222"}]}},
                {"222": {"children": [{"publishedfileid": "333"}]}},
                {"333": {"children": []}},
            ]
        )

        result = await resolver.get_mod_dependencies(["111"])

        assert result == {"111", "222", "333"}

    @pytest.mark.asyncio
    async def test_handles_multiple_dependencies_per_mod(
        self, resolver: ModDependencyResolver, mock_workshop_client: MagicMock
    ) -> None:
        """Handles mods with multiple dependencies."""
        mock_workshop_client.get_mod_details_async = AsyncMock(
            side_effect=[
                {
                    "111": {
                        "children": [
                            {"publishedfileid": "222"},
                            {"publishedfileid": "333"},
                            {"publishedfileid": "444"},
                        ]
                    },
                },
                {
                    "222": {"children": []},
                    "333": {"children": []},
                    "444": {"children": []},
                },
            ]
        )

        result = await resolver.get_mod_dependencies(["111"])

        assert result == {"111", "222", "333", "444"}

    @pytest.mark.asyncio
    async def test_avoids_infinite_loop_on_missing_dependencies(
        self, resolver: ModDependencyResolver, mock_workshop_client: MagicMock
    ) -> None:
        """Stops if API returns empty for a batch (prevents infinite loops)."""
        mock_workshop_client.get_mod_details_async = AsyncMock(return_value={})

        result = await resolver.get_mod_dependencies(["111", "222"])

        assert result == {"111", "222"}
        mock_workshop_client.get_mod_details_async.assert_called_once_with(
            ["111", "222"]
        )

    @pytest.mark.asyncio
    async def test_empty_input_returns_empty_set(
        self, resolver: ModDependencyResolver, mock_workshop_client: MagicMock
    ) -> None:
        """Empty input list returns empty set."""
        result = await resolver.get_mod_dependencies([])

        assert result == set()
        mock_workshop_client.get_mod_details_async.assert_not_awaited()

    @pytest.mark.asyncio
    async def test_handles_api_failure_gracefully(
        self, resolver: ModDependencyResolver, mock_workshop_client: MagicMock
    ) -> None:
        """Empty API response logs warning and stops."""
        mock_workshop_client.get_mod_details_async = AsyncMock(return_value={})

        result = await resolver.get_mod_dependencies(["999"])

        assert result == {"999"}

    @pytest.mark.asyncio
    async def test_deduplicates_dependencies(
        self, resolver: ModDependencyResolver, mock_workshop_client: MagicMock
    ) -> None:
        """Common dependencies are deduplicated."""
        mock_workshop_client.get_mod_details_async = AsyncMock(
            side_effect=[
                {
                    "111": {"children": [{"publishedfileid": "333"}]},
                    "222": {"children": [{"publishedfileid": "333"}]},
                },
                {"333": {"children": []}},
            ]
        )

        result = await resolver.get_mod_dependencies(["111", "222"])

        assert result == {"111", "222", "333"}

    @pytest.mark.asyncio
    async def test_sorts_mod_ids_before_querying(
        self, resolver: ModDependencyResolver, mock_workshop_client: MagicMock
    ) -> None:
        """Mod IDs are sorted before querying for deterministic behavior."""
        mock_workshop_client.get_mod_details_async = AsyncMock(
            return_value={
                "333": {"children": []},
                "111": {"children": []},
                "222": {"children": []},
            }
        )

        await resolver.get_mod_dependencies(["333", "111", "222"])

        call_args = mock_workshop_client.get_mod_details_async.call_args[0][0]
        assert call_args == ["111", "222", "333"]

    @pytest.mark.asyncio
    async def test_partial_batch_results_processed(
        self, resolver: ModDependencyResolver, mock_workshop_client: MagicMock
    ) -> None:
        """If some mods return details and others don't, valid ones are processed."""
        mock_workshop_client.get_mod_details_async = AsyncMock(
            side_effect=[
                {"111": {"children": [{"publishedfileid": "333"}]}},
                {"333": {"children": []}},
            ]
        )

        result = await resolver.get_mod_dependencies(["111", "222"])

        assert "111" in result
        assert "333" in result

    @pytest.mark.asyncio
    async def test_deep_chain_stops_at_round_cap(
        self, resolver: ModDependencyResolver, mock_workshop_client: MagicMock
    ) -> None:
        """A 15-deep chain stops expanding after the round cap (10)."""

        async def deep_chain(
            ids: list[str],
        ) -> dict[str, dict[str, list[dict[str, str]]]]:
            return {
                mod_id: {
                    "children": [
                        {"publishedfileid": str(int(mod_id) + 1)},
                    ]
                }
                for mod_id in ids
            }

        mock_workshop_client.get_mod_details_async = AsyncMock(side_effect=deep_chain)

        result = await resolver.get_mod_dependencies(["0"])

        # Initial mod + one dep per round for 10 rounds; deeper not expanded.
        assert result == {str(i) for i in range(11)}

    @pytest.mark.asyncio
    async def test_wide_graph_stops_at_total_cap(
        self, resolver: ModDependencyResolver, mock_workshop_client: MagicMock
    ) -> None:
        """A mod advertising thousands of children is truncated at the cap."""
        children = [{"publishedfileid": str(i)} for i in range(1, 3001)]
        mock_workshop_client.get_mod_details_async = AsyncMock(
            return_value={"1": {"children": children}}
        )

        result = await resolver.get_mod_dependencies(["1"])

        assert len(result) == 2000
        assert "1" in result


class TestGetValidModDependenciesAsync:
    """Tests for ModDependencyResolver.get_valid_mod_dependencies_async()."""

    @pytest.mark.asyncio
    async def test_valid_base_mods_with_valid_dependencies(
        self, resolver: ModDependencyResolver, mock_workshop_client: MagicMock
    ) -> None:
        """Returns valid mods when all base mods and dependencies are valid."""
        mock_workshop_client.validate_mods_async = AsyncMock(
            side_effect=[
                {
                    "111": {"valid": True},
                    "222": {"valid": True},
                },
                {
                    "333": {"valid": True},
                },
            ]
        )
        mock_workshop_client.get_mod_details_async = AsyncMock(
            side_effect=[
                {
                    "111": {"children": [{"publishedfileid": "333"}]},
                    "222": {"children": []},
                },
                {
                    "333": {"children": []},
                },
            ]
        )

        result = await resolver.get_valid_mod_dependencies_async(["111", "222"])

        assert result["valid_mods"] == {"111", "222", "333"}
        assert result["invalid_mods"] == {}
        assert result["warnings"] == []

    @pytest.mark.asyncio
    async def test_ghost_base_mods_ignored(
        self, resolver: ModDependencyResolver, mock_workshop_client: MagicMock
    ) -> None:
        """Ghost base mods (not found) are silently ignored."""
        mock_workshop_client.validate_mods_async = AsyncMock(
            return_value={
                "111": {
                    "valid": False,
                    "error_type": "not_found",
                    "error_message": "Not found",
                },
            }
        )

        result = await resolver.get_valid_mod_dependencies_async(["111"])

        assert result["valid_mods"] == set()
        assert result["invalid_mods"] == {}
        assert result["warnings"] == []

    @pytest.mark.asyncio
    async def test_mixed_valid_and_invalid_base_mods(
        self, resolver: ModDependencyResolver, mock_workshop_client: MagicMock
    ) -> None:
        """Handles mix of valid and invalid base mods."""
        mock_workshop_client.validate_mods_async = AsyncMock(
            return_value={
                "111": {"valid": True},
                "222": {
                    "valid": False,
                    "error_type": "private",
                    "error_message": "Private",
                },
            }
        )
        mock_workshop_client.get_mod_details_async = AsyncMock(
            return_value={
                "111": {"children": []},
            }
        )

        result = await resolver.get_valid_mod_dependencies_async(["111", "222"])

        assert "222" in result["invalid_mods"]
        assert result["invalid_mods"]["222"]["error_type"] == "private"
        assert len(result["warnings"]) == 1
        assert "Base mod 222" in result["warnings"][0]

    @pytest.mark.asyncio
    async def test_ghost_dependencies_ignored(
        self, resolver: ModDependencyResolver, mock_workshop_client: MagicMock
    ) -> None:
        """Ghost dependencies are removed from result without warnings."""
        mock_workshop_client.validate_mods_async = AsyncMock(
            side_effect=[
                {"111": {"valid": True}},
                {
                    "222": {
                        "valid": False,
                        "error_type": "not_found",
                        "error_message": "Not found",
                    },
                },
            ]
        )
        mock_workshop_client.get_mod_details_async = AsyncMock(
            return_value={
                "111": {"children": [{"publishedfileid": "222"}]},
            }
        )

        result = await resolver.get_valid_mod_dependencies_async(["111"])

        assert result["valid_mods"] == {"111"}
        assert result["invalid_mods"] == {}
        assert result["warnings"] == []

    @pytest.mark.asyncio
    async def test_invalid_dependencies_generate_warnings(
        self, resolver: ModDependencyResolver, mock_workshop_client: MagicMock
    ) -> None:
        """Invalid dependencies generate warnings."""
        mock_workshop_client.validate_mods_async = AsyncMock(
            side_effect=[
                {"111": {"valid": True}},
                {
                    "222": {
                        "valid": False,
                        "error_type": "removed",
                        "error_message": "Removed",
                    },
                },
            ]
        )
        mock_workshop_client.get_mod_details_async = AsyncMock(
            return_value={
                "111": {"children": [{"publishedfileid": "222"}]},
            }
        )

        result = await resolver.get_valid_mod_dependencies_async(["111"])

        assert result["valid_mods"] == {"111"}
        assert "222" in result["invalid_mods"]
        assert len(result["warnings"]) == 1
        assert "Dependency mod 222" in result["warnings"][0]

    @pytest.mark.asyncio
    async def test_empty_input_returns_empty_result(
        self, resolver: ModDependencyResolver, mock_workshop_client: MagicMock
    ) -> None:
        """Empty input returns empty result structure."""
        result = await resolver.get_valid_mod_dependencies_async([])

        assert result["valid_mods"] == set()
        assert result["invalid_mods"] == {}
        assert result["warnings"] == []
        mock_workshop_client.validate_mods_async.assert_not_awaited()

    @pytest.mark.asyncio
    async def test_all_ghost_mods_returns_empty(
        self, resolver: ModDependencyResolver, mock_workshop_client: MagicMock
    ) -> None:
        """All ghost mods returns empty valid set."""
        mock_workshop_client.validate_mods_async = AsyncMock(
            return_value={
                "111": {"valid": False, "error_type": "not_found"},
                "222": {"valid": False, "error_type": "not_found"},
            }
        )

        result = await resolver.get_valid_mod_dependencies_async(["111", "222"])

        assert result["valid_mods"] == set()
        assert result["invalid_mods"] == {}
        assert result["warnings"] == []

    @pytest.mark.asyncio
    async def test_handles_dependency_resolution_error(
        self, resolver: ModDependencyResolver, mock_workshop_client: MagicMock
    ) -> None:
        """Error during dependency resolution is caught and logged."""
        mock_workshop_client.validate_mods_async = AsyncMock(
            return_value={"111": {"valid": True}}
        )
        mock_workshop_client.get_mod_details_async = AsyncMock(
            side_effect=RuntimeError("API error")
        )

        result = await resolver.get_valid_mod_dependencies_async(["111"])

        assert result["valid_mods"] == set()
        assert len(result["warnings"]) == 1
        assert "Error resolving dependencies" in result["warnings"][0]


class TestGetValidModDependenciesSync:
    """Tests for ModDependencyResolver.get_valid_mod_dependencies() sync wrapper."""

    def test_sync_version_works_without_event_loop(
        self, resolver: ModDependencyResolver, mock_workshop_client: MagicMock
    ) -> None:
        """Sync version works when no event loop is running."""
        mock_workshop_client.validate_mods_async = AsyncMock(
            return_value={"111": {"valid": True}}
        )
        mock_workshop_client.get_mod_details_async = AsyncMock(
            return_value={"111": {"children": []}}
        )

        result = resolver.get_valid_mod_dependencies(["111"])

        assert result["valid_mods"] == {"111"}
        assert result["invalid_mods"] == {}

    def test_sync_version_handles_errors(
        self, resolver: ModDependencyResolver, mock_workshop_client: MagicMock
    ) -> None:
        """Sync version handles errors gracefully."""
        mock_workshop_client.validate_mods_async = AsyncMock(
            return_value={"111": {"valid": True}}
        )
        mock_workshop_client.get_mod_details_async = AsyncMock(
            side_effect=RuntimeError("API error")
        )

        result = resolver.get_valid_mod_dependencies(["111"])

        assert result["valid_mods"] == set()
        assert len(result["warnings"]) > 0


class TestEdgeCases:
    """Tests for edge cases and unusual inputs."""

    @pytest.mark.asyncio
    async def test_mods_with_no_children_field(
        self, resolver: ModDependencyResolver, mock_workshop_client: MagicMock
    ) -> None:
        """Handles mods with missing 'children' field gracefully."""
        mock_workshop_client.get_mod_details_async = AsyncMock(
            return_value={
                "111": {"depends": []},
            }
        )

        result = await resolver.get_mod_dependencies(["111"])

        assert result == {"111"}

    @pytest.mark.asyncio
    async def test_mods_with_empty_children_list(
        self, resolver: ModDependencyResolver, mock_workshop_client: MagicMock
    ) -> None:
        """Handles mods with empty 'children' list."""
        mock_workshop_client.get_mod_details_async = AsyncMock(
            return_value={
                "111": {"children": []},
            }
        )

        result = await resolver.get_mod_dependencies(["111"])

        assert result == {"111"}

    @pytest.mark.asyncio
    async def test_dependencies_with_missing_publishedfileid(
        self, resolver: ModDependencyResolver, mock_workshop_client: MagicMock
    ) -> None:
        """Handles dependency entries missing 'publishedfileid'."""
        mock_workshop_client.get_mod_details_async = AsyncMock(
            return_value={
                "111": {
                    "children": [
                        {"publishedfileid": "222"},
                        {"name": "Missing ID"},
                    ]
                },
            }
        )

        result = await resolver.get_mod_dependencies(["111"])

        assert result == {"111", "222"}

    @pytest.mark.asyncio
    async def test_multiple_calls_increment_batch_counters(
        self, resolver: ModDependencyResolver, mock_workshop_client: MagicMock
    ) -> None:
        """Each batch of dependencies is queried separately."""
        mock_workshop_client.get_mod_details_async = AsyncMock(
            return_value={
                "111": {"children": [{"publishedfileid": "222"}]},
                "222": {"children": [{"publishedfileid": "333"}]},
                "333": {"children": []},
            }
        )

        await resolver.get_mod_dependencies(["111"])

        assert mock_workshop_client.get_mod_details_async.call_count >= 2

    @pytest.mark.asyncio
    async def test_mixed_valid_and_invalid_base_mods(
        self, resolver: ModDependencyResolver, mock_workshop_client: MagicMock
    ) -> None:
        """Handles mix of valid and invalid base mods."""
        mock_workshop_client.validate_mods_async = AsyncMock(
            return_value={
                "111": {"valid": True},
                "222": {
                    "valid": False,
                    "error_type": "private",
                    "error_message": "Private",
                },
            }
        )
        mock_workshop_client.get_mod_details_async = AsyncMock(
            return_value={
                "111": {"children": []},
            }
        )

        result = await resolver.get_valid_mod_dependencies_async(["111", "222"])

        assert "222" in result["invalid_mods"]
        assert result["invalid_mods"]["222"]["error_type"] == "private"
        assert len(result["warnings"]) == 1
