"""Tests for the typed Server record."""

from __future__ import annotations

import json
from typing import Any

from core.types.server import Server


class TestServerIdentity:
    def test_from_dict_returns_same_object_for_server(self) -> None:
        server = Server({"id": "1"})
        assert Server.from_dict(server) is server

    def test_from_dict_copies_plain_dict(self) -> None:
        data: dict[str, Any] = {"id": "1", "ip": "1.2.3.4"}
        server = Server.from_dict(data)
        assert isinstance(server, Server)
        assert server is not data
        assert server == data

    def test_is_dict_compatible(self) -> None:
        server = Server({"id": "1", "name": "Test"})
        assert isinstance(server, dict)
        assert server["name"] == "Test"
        assert server.get("missing") is None
        assert json.loads(json.dumps(server)) == {"id": "1", "name": "Test"}

    def test_copy_returns_server_and_is_independent(self) -> None:
        server = Server({"id": "1", "players": 5})
        cloned = server.copy()
        assert isinstance(cloned, Server)
        assert cloned == server
        cloned["players"] = 99
        assert server["players"] == 5

    def test_key_prefers_ip_port(self) -> None:
        server = Server({"id": "abc", "ip": "1.2.3.4", "port": 2302})
        assert server.key == "1.2.3.4:2302"

    def test_key_falls_back_to_id(self) -> None:
        assert Server({"id": "abc"}).key == "abc"
        assert Server({}).key is None

    def test_key_of_accepts_plain_mapping(self) -> None:
        assert Server.key_of({"ip": "9.9.9.9", "port": 1}) == "9.9.9.9:1"
        assert Server.key_of({"id": 42}) == "42"
        assert Server.key_of({}) is None


class TestServerAccessors:
    def test_scalar_accessors(self) -> None:
        server = Server(
            {
                "id": 7,
                "ip": "5.6.7.8",
                "port": "2302",
                "portQuery": "2303",
                "name": "DayZ Server",
                "map": "chernarusplus",
                "players": "12",
                "maxPlayers": "60",
                "ping": "45",
                "version": "1.26",
                "password": True,
                "official": True,
                "battleye": True,
                "vac": True,
            }
        )
        assert server.server_id == "7"
        assert server.ip == "5.6.7.8"
        assert server.port == 2302
        assert server.port_query == 2303
        assert server.name == "DayZ Server"
        assert server.map_name == "chernarusplus"
        assert server.players == 12
        assert server.max_players == 60
        assert server.ping == 45
        assert server.version == "1.26"
        assert server.password is True
        assert server.official is True
        assert server.battleye is True
        assert server.vac is True

    def test_missing_fields_have_safe_defaults(self) -> None:
        server = Server({})
        assert server.server_id == ""
        assert server.ip == ""
        assert server.port is None
        assert server.players == 0
        assert server.max_players == 0
        assert server.ping is None
        assert server.api_rank is None
        assert server.country is None
        assert server.from_favorites is False

    def test_max_players_prefers_max_players_key(self) -> None:
        server = Server({"max_players": 50, "maxPlayers": 99})
        assert server.max_players == 50

    def test_list_accessors(self) -> None:
        server = Server({"mods": ["@cf"], "modIds": ["123"], "keywords": ["PvE"]})
        assert server.mods == ["@cf"]
        assert server.mod_ids == ["123"]
        assert server.keywords == ["PvE"]
        assert Server({}).mods == []


class TestServerRuntimeFields:
    def test_api_rank_roundtrip(self) -> None:
        server = Server({})
        assert server.api_rank is None
        server.api_rank = 3
        assert server["api_rank"] == 3
        assert server.api_rank == 3

    def test_display_rank_and_country(self) -> None:
        server = Server({})
        server.display_rank = 1
        server.country = "FR"
        assert server["display_rank"] == 1
        assert server["country"] == "FR"
        assert server.country == "FR"

    def test_favorite_markers(self) -> None:
        server = Server({})
        server.from_favorites = True
        server.favorite_stale = True
        assert server["_from_favorites"] is True
        assert server["_favorite_stale"] is True
        assert server.from_favorites is True
        assert server.favorite_stale is True

    def test_rank_accessors(self) -> None:
        server = Server({"rank": "4"})
        assert server.rank == 4
        server.rank = 2
        assert server["rank"] == 2
