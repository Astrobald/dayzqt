"""Tests for ServerCatalogueMerger."""

from __future__ import annotations

from typing import Any

from core.types.server import Server
from gui.server_browser.services.server_catalogue_merger import ServerCatalogueMerger


class _CacheStub:
    """Minimal cache service returning a fixed payload or raising."""

    def __init__(self, payload: Any) -> None:
        self.payload = payload
        self.requested_keys: list[str] = []

    def get_servers(self, key: str) -> Any:
        """Record the requested key and return or raise the payload."""
        self.requested_keys.append(key)
        if isinstance(self.payload, Exception):
            raise self.payload
        return self.payload


class TestCatalogueKey:
    """Tests for catalogue_key."""

    def test_ip_port_preferred_over_id(self) -> None:
        server = {"id": "42", "ip": "1.2.3.4", "port": 2302}
        assert ServerCatalogueMerger.catalogue_key(server) == "1.2.3.4:2302"

    def test_falls_back_to_id(self) -> None:
        assert ServerCatalogueMerger.catalogue_key({"id": 42}) == "42"

    def test_missing_fields_returns_none(self) -> None:
        assert ServerCatalogueMerger.catalogue_key({}) is None

    def test_ip_without_port_falls_back_to_id(self) -> None:
        server = {"id": "7", "ip": "1.2.3.4"}
        assert ServerCatalogueMerger.catalogue_key(server) == "7"

    def test_no_identity_returns_none(self) -> None:
        assert ServerCatalogueMerger.catalogue_key({"ip": "1.2.3.4"}) is None


class TestMergeFreshIntoCatalogue:
    """Tests for merge_fresh_into_catalogue."""

    def test_fresh_wins_and_cache_tail_preserved(self) -> None:
        cached = [
            {"id": "old", "ip": "1.1.1.1", "port": 2302, "players": 1},
            {"id": "shared", "ip": "2.2.2.2", "port": 2302, "players": 5},
        ]
        fresh = [
            {"id": "shared", "ip": "2.2.2.2", "port": 2302, "players": 99},
            {"id": "new", "ip": "3.3.3.3", "port": 2302, "players": 7},
        ]
        cache = _CacheStub(cached)

        merged = ServerCatalogueMerger.merge_fresh_into_catalogue(
            fresh, cache_service=cache, cache_key="source_key"
        )

        assert cache.requested_keys == ["source_key"]
        assert [s["id"] for s in merged] == ["old", "shared", "new"]
        assert merged[1]["players"] == 99
        assert merged[0]["players"] == 1

    def test_cached_fields_and_ranks_preserved_for_cache_only_entry(self) -> None:
        cached = [
            {
                "id": "cached",
                "ip": "1.1.1.1",
                "port": 2302,
                "api_rank": 3,
                "country": "DE",
                "players": 4,
            }
        ]
        fresh = [{"id": "fresh", "ip": "2.2.2.2", "port": 2302}]
        merged = ServerCatalogueMerger.merge_fresh_into_catalogue(
            fresh,
            cache_service=_CacheStub(cached),
            cache_key="key",
        )
        assert merged[0] == cached[0]

    def test_fresh_entry_with_same_identity_replaces_cached_entry(self) -> None:
        cached = [{"id": "same", "ip": "1.1.1.1", "port": 2302, "players": 1}]
        fresh = [{"id": "other-id", "ip": "1.1.1.1", "port": 2302, "players": 2}]
        merged = ServerCatalogueMerger.merge_fresh_into_catalogue(
            fresh, cache_service=_CacheStub(cached), cache_key="key"
        )
        assert len(merged) == 1
        assert merged[0]["id"] == "other-id"
        assert merged[0]["players"] == 2

    def test_unkeyed_entries_are_appended(self) -> None:
        cached = [{"name": "no id cached"}]
        fresh = [{"name": "no id fresh"}]
        merged = ServerCatalogueMerger.merge_fresh_into_catalogue(
            fresh, cache_service=_CacheStub(cached), cache_key="key"
        )
        assert merged == [{"name": "no id cached"}, {"name": "no id fresh"}]

    def test_identity_is_kept_for_duplicate_cached_key(self) -> None:
        cached = [
            {"id": "one", "ip": "1.1.1.1", "port": 2302, "players": 1},
            {"id": "two", "ip": "1.1.1.1", "port": 2302, "players": 2},
        ]
        merged = ServerCatalogueMerger.merge_fresh_into_catalogue(
            [{"id": "fresh", "ip": "3.3.3.3", "port": 2302}],
            cache_service=_CacheStub(cached),
            cache_key="key",
        )
        ids = [s["id"] for s in merged]
        assert ids[:2] == ["two", "fresh"]

    def test_empty_fresh_returns_input_unchanged(self) -> None:
        fresh: list[dict[str, Any]] = []
        cache = _CacheStub([{"id": "cached"}])
        result = ServerCatalogueMerger.merge_fresh_into_catalogue(
            fresh, cache_service=cache, cache_key="key"
        )
        assert result is fresh
        assert cache.requested_keys == []

    def test_missing_cache_service_returns_fresh_unchanged(self) -> None:
        fresh = [{"id": "1"}]
        result = ServerCatalogueMerger.merge_fresh_into_catalogue(
            fresh, cache_service=None, cache_key="key"
        )
        assert result is fresh

    def test_missing_cache_key_returns_fresh_unchanged(self) -> None:
        fresh = [{"id": "1"}]
        result = ServerCatalogueMerger.merge_fresh_into_catalogue(
            fresh, cache_service=_CacheStub([{"id": "0"}]), cache_key=None
        )
        assert result is fresh

    def test_cache_read_error_returns_fresh_unchanged(self) -> None:
        fresh = [{"id": "1"}]
        cache = _CacheStub(RuntimeError("db gone"))
        result = ServerCatalogueMerger.merge_fresh_into_catalogue(
            fresh, cache_service=cache, cache_key="key"
        )
        assert result is fresh

    def test_empty_or_non_list_cache_returns_fresh_unchanged(self) -> None:
        fresh = [{"id": "1"}]
        payloads: list[Any] = [[], None, {"id": "x"}]
        for payload in payloads:
            result = ServerCatalogueMerger.merge_fresh_into_catalogue(
                fresh, cache_service=_CacheStub(payload), cache_key="key"
            )
            assert result is fresh


class TestProcessServerRanks:
    """Tests for process_server_ranks."""

    def test_maps_rank_to_api_rank_for_dicts(self) -> None:
        page: list[dict[str, Any]] = [{"id": "1", "rank": 5}, {"id": "2"}]
        ServerCatalogueMerger.process_server_ranks(page)
        assert page[0]["api_rank"] == 5
        assert "api_rank" not in page[1]

    def test_none_rank_is_ignored(self) -> None:
        page: list[dict[str, Any]] = [{"id": "1", "rank": None}]
        ServerCatalogueMerger.process_server_ranks(page)
        assert "api_rank" not in page[0]

    def test_maps_rank_to_api_rank_property_for_server(self) -> None:
        server = Server({"id": "1", "rank": 8})
        ServerCatalogueMerger.process_server_ranks([server])
        assert server.api_rank == 8


class TestCreateNewServerLookups:
    """Tests for create_new_server_lookups."""

    def test_collects_top_level_and_nested_ids(self) -> None:
        page: list[dict[str, Any]] = [
            {
                "id": "1",
                "battlemetrics_id": 7,
                "steam_id": 9,
                "details": {"steamId": "s1", "id": "d1"},
                "ip": "1.2.3.4",
                "port": 2302,
                "portQuery": 27015,
            }
        ]
        ids, ports = ServerCatalogueMerger.create_new_server_lookups(page)
        assert ids == {"1", "7", "9", "s1", "d1"}
        assert ports == {"1.2.3.4:2302", "1.2.3.4:27015"}

    def test_missing_fields_yield_empty_sets(self) -> None:
        ids, ports = ServerCatalogueMerger.create_new_server_lookups([{}])
        assert ids == set()
        assert ports == set()

    def test_ip_without_ports_adds_no_pair(self) -> None:
        ids, ports = ServerCatalogueMerger.create_new_server_lookups(
            [{"ip": "1.2.3.4"}]
        )
        assert ids == set()
        assert ports == set()

    def test_non_dict_details_are_ignored(self) -> None:
        ids, ports = ServerCatalogueMerger.create_new_server_lookups(
            [{"id": "3", "details": "broken"}]
        )
        assert ids == {"3"}
        assert ports == set()


class TestIsDuplicateFavorite:
    """Tests for is_duplicate_favorite."""

    def test_non_favorite_is_never_duplicate(self) -> None:
        server = {"id": "1", "ip": "1.2.3.4", "port": 2302}
        assert not ServerCatalogueMerger.is_duplicate_favorite(
            server, {"1"}, {"1.2.3.4:2302"}
        )

    def test_matches_id_battlemetrics_id_and_steam_id(self) -> None:
        assert ServerCatalogueMerger.is_duplicate_favorite(
            {"_from_favorites": True, "id": 1}, {"1"}, set()
        )
        assert ServerCatalogueMerger.is_duplicate_favorite(
            {"_from_favorites": True, "battlemetrics_id": 7}, {"7"}, set()
        )
        assert ServerCatalogueMerger.is_duplicate_favorite(
            {"_from_favorites": True, "steam_id": 9}, {"9"}, set()
        )

    def test_matches_nested_steam_id_detail(self) -> None:
        server = {"_from_favorites": True, "details": {"steamId": "s"}}
        assert ServerCatalogueMerger.is_duplicate_favorite(server, {"s"}, set())

    def test_matches_ip_port(self) -> None:
        server = {"_from_favorites": True, "ip": "1.2.3.4", "port": 2302}
        assert ServerCatalogueMerger.is_duplicate_favorite(
            server, set(), {"1.2.3.4:2302"}
        )

    def test_incomplete_ip_port_does_not_match(self) -> None:
        assert not ServerCatalogueMerger.is_duplicate_favorite(
            {"_from_favorites": True, "ip": "1.2.3.4"},
            set(),
            {"1.2.3.4:2302"},
        )

    def test_no_match_returns_false(self) -> None:
        server = {"_from_favorites": True, "id": "other", "ip": "9.9.9.9", "port": 1}
        assert not ServerCatalogueMerger.is_duplicate_favorite(
            server, {"1"}, {"1.2.3.4:2302"}
        )

    def test_non_dict_details_are_ignored(self) -> None:
        server = {"_from_favorites": True, "details": None}
        assert not ServerCatalogueMerger.is_duplicate_favorite(server, {"s"}, set())


class TestRemoveDuplicateFavorites:
    """Tests for remove_duplicate_favorites."""

    def test_removes_matching_favorites_and_keeps_unique(self) -> None:
        servers: list[dict[str, Any]] = [
            {"_from_favorites": True, "id": 1, "ip": "1.2.3.4", "port": 2302},
            {"_from_favorites": True, "id": 99},
            {"_from_favorites": False, "id": 1},
        ]
        kept, removed = ServerCatalogueMerger.remove_duplicate_favorites(
            servers, {"1", "1.2.3.4:2302"}, {"1.2.3.4:2302"}
        )
        assert removed is True
        assert len(kept) == 2
        assert kept[0]["id"] == 99
        assert kept[1]["_from_favorites"] is False

    def test_no_duplicate_returns_copy_and_false(self) -> None:
        servers: list[dict[str, Any]] = [{"_from_favorites": True, "id": "9"}]
        kept, removed = ServerCatalogueMerger.remove_duplicate_favorites(
            servers, {"1"}, set()
        )
        assert removed is False
        assert kept == servers
        assert kept is not servers

    def test_does_not_mutate_input_list(self) -> None:
        servers: list[dict[str, Any]] = [
            {"_from_favorites": True, "id": "1"},
            {"id": "2"},
        ]
        kept, removed = ServerCatalogueMerger.remove_duplicate_favorites(
            servers, {"1"}, set()
        )
        assert removed is True
        assert len(servers) == 2
        assert kept == [servers[1]]

    def test_empty_input_returns_empty_copy(self) -> None:
        servers: list[dict[str, Any]] = []
        kept, removed = ServerCatalogueMerger.remove_duplicate_favorites(
            servers, {"1"}, set()
        )
        assert removed is False
        assert kept == []
        assert kept is not servers
