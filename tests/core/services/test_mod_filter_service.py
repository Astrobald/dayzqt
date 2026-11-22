"""Tests for the ModFilterService server filtering by mods.

Covers filtering by mod name / workshop ID against the mod data carried
by each server dict (``mods``, ``mod_names``, ``details.modIds``).
"""

from typing import Any

from core.services.mod_filter_service import (
    ModFilterService,
    get_mod_filter_service,
)


def _server_with_mods(mods: list[dict[str, Any]], name: str = "Srv") -> dict[str, Any]:
    """Build a server dict with the given mod metadata."""
    return {"name": name, "mods": mods}


class TestFilterServersByMod:
    """Tests for single-mod server filtering."""

    def test_empty_filter_returns_all(self) -> None:
        """An empty filter returns the input untouched."""
        servers = [_server_with_mods([]), _server_with_mods([])]
        result = ModFilterService.filter_servers_by_mod(servers, "")
        assert result == servers

    def test_whitespace_filter_returns_all(self) -> None:
        """A whitespace-only filter returns the input untouched."""
        servers = [_server_with_mods([]), _server_with_mods([])]
        result = ModFilterService.filter_servers_by_mod(servers, "   ")
        assert result == servers

    def test_match_by_workshop_id(self) -> None:
        """Servers are matched by workshop ID."""
        servers = [
            _server_with_mods([{"steamWorkshopId": 111, "name": "A"}], name="A"),
            _server_with_mods([{"steamWorkshopId": 222, "name": "B"}], name="B"),
        ]
        result = ModFilterService.filter_servers_by_mod(servers, "111")
        assert len(result) == 1
        assert result[0]["name"] == "A"

    def test_match_by_mod_name_case_insensitive(self) -> None:
        """Servers are matched by (case-insensitive) mod name."""
        servers = [
            _server_with_mods(
                [{"steamWorkshopId": 111, "name": "Expansion"}], name="A"
            ),
            _server_with_mods([{"steamWorkshopId": 222, "name": "Other"}], name="B"),
        ]
        result = ModFilterService.filter_servers_by_mod(servers, "EXPANSION")
        assert len(result) == 1
        assert result[0]["name"] == "A"

    def test_match_from_mod_names_field(self) -> None:
        """Resolved mod names in the 'mod_names' field are matched."""
        servers = [
            {"name": "A", "mods": [], "mod_names": ["Resolved Mod"]},
            {"name": "B", "mods": [], "mod_names": ["Other"]},
        ]
        result = ModFilterService.filter_servers_by_mod(servers, "resolved")
        assert len(result) == 1
        assert result[0]["name"] == "A"

    def test_match_from_details_mod_ids(self) -> None:
        """Workshop IDs in details.modIds are matched (BattleMetrics)."""
        servers = [
            {"name": "A", "mods": [], "details": {"modIds": ["123"]}},
            {"name": "B", "mods": [], "details": {"modIds": ["456"]}},
        ]
        result = ModFilterService.filter_servers_by_mod(servers, "123")
        assert len(result) == 1
        assert result[0]["name"] == "A"

    def test_string_mods_field(self) -> None:
        """String entries in the mods list are treated as workshop IDs."""
        servers = [
            {"name": "A", "mods": ["100"]},
            {"name": "B", "mods": ["200"]},
        ]
        result = ModFilterService.filter_servers_by_mod(servers, "200")
        assert len(result) == 1
        assert result[0]["name"] == "B"

    def test_no_match_returns_empty(self) -> None:
        """Non-matching servers are not returned."""
        servers = [_server_with_mods([{"steamWorkshopId": 111, "name": "A"}])]
        result = ModFilterService.filter_servers_by_mod(servers, "999")
        assert result == []

    def test_server_without_mods_field_is_skipped(self) -> None:
        """Servers without mod data never match."""
        servers = [{"name": "NoMods"}, {"name": "B", "mods": "nope"}]
        result = ModFilterService.filter_servers_by_mod(servers, "anything")
        assert result == []


class TestGlobalAccessor:
    """Tests for the module-level singleton accessor."""

    def test_get_mod_filter_service_returns_instance(self) -> None:
        """Accessor returns a ModFilterService singleton."""
        from core.services import mod_filter_service as module

        module.mod_filter_service = None
        instance = get_mod_filter_service()
        assert isinstance(instance, ModFilterService)
        assert get_mod_filter_service() is instance
        module.mod_filter_service = None

    def test_reset_mod_filter_service(self) -> None:
        """reset_mod_filter_service clears the singleton."""
        from core.services import mod_filter_service as module

        module.mod_filter_service = None
        instance = get_mod_filter_service()
        module.reset_mod_filter_service()
        assert module.mod_filter_service is None
        assert get_mod_filter_service() is not instance
        module.mod_filter_service = None
