from typing import Any
from unittest.mock import MagicMock

import pytest

from core.interfaces.server_interfaces import IServerHeuristics
from core.services.servers.battlemetrics_response_parser import (
    BattleMetricsResponseParser,
    _safe_bool,
)


@pytest.fixture
def mock_heuristics() -> MagicMock:
    """Provides a mocked IServerHeuristics."""
    mock = MagicMock(spec=IServerHeuristics)
    # Configure the mock to return predictable values
    mock.is_official_server.return_value = False
    mock.is_modded_server.return_value = True
    return mock


@pytest.fixture
def parser(mock_heuristics: MagicMock) -> BattleMetricsResponseParser:
    """Provides a BattleMetricsResponseParser instance with mocked heuristics."""
    return BattleMetricsResponseParser(server_heuristics=mock_heuristics)


def get_sample_server_data(
    overrides: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Helper function to create a sample server data dictionary."""
    if overrides is None:
        overrides = {}

    base_data: dict[str, Any] = {
        "id": "12345",
        "attributes": {
            "name": "Test Server",
            "ip": "127.0.0.1",
            "port": 2302,
            "players": 10,
            "maxPlayers": 60,
            "details": {"map": "chernarusplus", "modIds": ["mod1", "mod2"]},
            "country": "US",
            "status": "online",
            "rank": 100,
        },
    }
    # Deep update dictionary
    for key, value in overrides.items():
        if isinstance(value, dict):
            base_data["attributes"][key].update(value)
        else:
            base_data["attributes"][key] = value

    return base_data


def test_parse_server_data_success(
    parser: BattleMetricsResponseParser, mock_heuristics: MagicMock
) -> None:
    """Test successful parsing of a standard server data object."""
    server_data = get_sample_server_data()

    parsed = parser.parse_server_data(server_data, included_data=[])

    assert parsed is not None
    assert parsed["id"] == "12345"
    assert parsed["name"] == "Test Server"
    assert parsed["ip"] == "127.0.0.1"
    assert parsed["port"] == 2302
    assert parsed["players"] == 10
    assert parsed["maxPlayers"] == 60
    assert parsed["map"] == "chernarusplus"

    # Check that official heuristics is still called
    mock_heuristics.is_official_server.assert_called_once()

    # is_modded is derived directly from details.modIds (not heuristics):
    # sample data has modIds=["mod1","mod2"] → is_modded=True
    assert parsed["is_modded"] is True


def test_parse_server_data_missing_id(parser: BattleMetricsResponseParser) -> None:
    """Test that parsing fails if the server ID is missing."""
    server_data = get_sample_server_data()
    del server_data["id"]

    assert parser.parse_server_data(server_data, []) is None


def test_parse_server_data_missing_ip_or_port(
    parser: BattleMetricsResponseParser,
) -> None:
    """Test that parsing fails if IP or port are missing."""
    server_data_no_ip = get_sample_server_data({"ip": None})
    server_data_no_port = get_sample_server_data({"port": None})

    assert parser.parse_server_data(server_data_no_ip, []) is None
    assert parser.parse_server_data(server_data_no_port, []) is None


def test_parse_server_data_with_server_group_location(
    parser: BattleMetricsResponseParser,
) -> None:
    """Test that lat/lon are correctly extracted from the 'included' data."""
    # Server data has no lat/lon, but has a relationship to a server group
    server_data = get_sample_server_data(
        {
            "lat": None,
            "lon": None,
        }
    )
    server_data["relationships"] = {"serverGroup": {"data": {"id": "sg1"}}}

    # 'included' data contains the server group with location info
    included_data = [
        {
            "type": "serverGroup",
            "id": "sg1",
            "attributes": {"latitude": 48.8566, "longitude": 2.3522},
        }
    ]

    parsed = parser.parse_server_data(server_data, included_data)

    assert parsed is not None
    assert parsed["lat"] == 48.8566
    assert parsed["lon"] == 2.3522


def test_parse_server_data_with_direct_location(
    parser: BattleMetricsResponseParser,
) -> None:
    """Test that lat/lon are correctly extracted directly from attributes."""
    server_data = get_sample_server_data(
        {
            "lat": 51.5074,
            "lon": -0.1278,
        }
    )

    parsed = parser.parse_server_data(server_data, [])

    assert parsed is not None
    assert parsed["lat"] == 51.5074
    assert parsed["lon"] == -0.1278


def test_parse_server_data_with_port_query(
    parser: BattleMetricsResponseParser,
) -> None:
    """Test that portQuery is correctly extracted when available."""
    server_data = get_sample_server_data()
    # Add portQuery to details
    server_data["attributes"]["details"]["portQuery"] = 27017

    parsed = parser.parse_server_data(server_data, [])

    assert parsed is not None
    assert parsed["portQuery"] == 27017


def test_parse_server_data_with_port_query_in_attributes(
    parser: BattleMetricsResponseParser,
) -> None:
    """Test that portQuery is correctly extracted from attributes if not in details."""
    server_data = get_sample_server_data()
    # Add portQuery directly to attributes
    server_data["attributes"]["portQuery"] = 27018

    parsed = parser.parse_server_data(server_data, [])

    assert parsed is not None
    assert parsed["portQuery"] == 27018


def test_parse_server_data_without_port_query(
    parser: BattleMetricsResponseParser,
) -> None:
    """Test that portQuery is None when not provided."""
    server_data = get_sample_server_data()

    parsed = parser.parse_server_data(server_data, included_data=[])

    assert parsed is not None
    assert parsed.get("portQuery") is None


def test_parse_server_data_is_modded_true_when_modIds_present(
    parser: BattleMetricsResponseParser,
) -> None:
    """Test that is_modded=True when details.modIds is a non-empty list."""
    server_data = get_sample_server_data()
    parsed = parser.parse_server_data(server_data, included_data=[])

    assert parsed is not None
    assert parsed["is_modded"] is True


def test_parse_server_data_is_modded_none_when_no_modIds(
    parser: BattleMetricsResponseParser,
) -> None:
    """Test that is_modded=None when details.modIds is absent (standard BM response).

    BattleMetrics does not provide modIds in individual server responses,
    so is_modded must be None (unknown), not False (vanilla).
    The absence of modIds should not mask modded servers by skipping A2S.
    """
    server_data = get_sample_server_data()
    # Remove modIds from details to simulate a standard BM response without mod info
    no_mods_details = {
        k: v for k, v in server_data["attributes"]["details"].items() if k != "modIds"
    }
    server_data["attributes"]["details"] = no_mods_details

    parsed = parser.parse_server_data(server_data, included_data=[])

    assert parsed is not None
    assert parsed["is_modded"] is None


def test_parse_server_data_invalid_port_returns_none(
    parser: BattleMetricsResponseParser,
) -> None:
    """A non-numeric port cannot be converted and the server is skipped."""
    server_data = get_sample_server_data({"port": "not-a-port"})

    assert parser.parse_server_data(server_data, []) is None


def test_parse_server_data_invalid_port_query_is_dropped(
    parser: BattleMetricsResponseParser,
) -> None:
    """A non-numeric portQuery is discarded but the server is still parsed."""
    server_data = get_sample_server_data()
    server_data["attributes"]["details"]["portQuery"] = "bad-port-query"

    parsed = parser.parse_server_data(server_data, [])

    assert parsed is not None
    assert parsed.get("portQuery") is None


def test_parse_server_data_malformed_attributes_returns_none(
    parser: BattleMetricsResponseParser,
) -> None:
    """Non-dict attributes raise inside parsing and yield None."""
    server_data = {"id": "12345", "attributes": "not-a-dict"}

    assert parser.parse_server_data(server_data, []) is None


# ---- Defensive validation tests (network input is untrusted) ----------------


def test_parse_server_data_id_none_rejected(
    parser: BattleMetricsResponseParser,
) -> None:
    """A missing ID (str(None) -> 'None') must be rejected, not accepted."""
    server_data = get_sample_server_data()
    server_data["id"] = None  # json null → str(None) would be "None"

    assert parser.parse_server_data(server_data, []) is None


def test_parse_server_data_id_empty_rejected(
    parser: BattleMetricsResponseParser,
) -> None:
    """An empty ID must be rejected."""
    server_data = get_sample_server_data()
    server_data["id"] = ""

    assert parser.parse_server_data(server_data, []) is None


def test_parse_server_data_players_exceed_max_clamped(
    parser: BattleMetricsResponseParser,
) -> None:
    """players > maxPlayers is clamped to maxPlayers, not rejected."""
    server_data = get_sample_server_data({"players": 90, "maxPlayers": 60})

    parsed = parser.parse_server_data(server_data, [])
    assert parsed is not None
    assert parsed["players"] == 60
    assert parsed["maxPlayers"] == 60


def test_parse_server_data_players_beyond_bound_defaults_zero(
    parser: BattleMetricsResponseParser,
) -> None:
    """players beyond the absolute bound falls back to 0."""
    server_data = get_sample_server_data({"players": 99_999})

    parsed = parser.parse_server_data(server_data, [])
    assert parsed is not None
    assert parsed["players"] == 0


def test_parse_server_data_ping_beyond_bound_defaults_zero(
    parser: BattleMetricsResponseParser,
) -> None:
    """ping beyond the absolute bound falls back to 0."""
    server_data = get_sample_server_data({"ping": 99_999})

    parsed = parser.parse_server_data(server_data, [])
    assert parsed is not None
    assert parsed["ping"] == 0


def test_parse_server_data_rank_beyond_bound_defaults_zero(
    parser: BattleMetricsResponseParser,
) -> None:
    """rank beyond the absolute bound falls back to None (unknown)."""
    server_data = get_sample_server_data({"rank": 9_999_999})

    parsed = parser.parse_server_data(server_data, [])
    assert parsed is not None
    assert parsed["rank"] is None


def test_parse_server_data_lat_out_of_bounds_is_none(
    parser: BattleMetricsResponseParser,
) -> None:
    """lat outside [-90, 90] becomes None."""
    server_data = get_sample_server_data({"lat": 200.0})

    parsed = parser.parse_server_data(server_data, [])
    assert parsed is not None
    assert parsed["lat"] is None


def test_parse_server_data_lon_out_of_bounds_is_none(
    parser: BattleMetricsResponseParser,
) -> None:
    """lon outside [-180, 180] becomes None."""
    server_data = get_sample_server_data({"lon": 500.0})

    parsed = parser.parse_server_data(server_data, [])
    assert parsed is not None
    assert parsed["lon"] is None


def test_parse_server_data_name_too_long_trimmed(
    parser: BattleMetricsResponseParser,
) -> None:
    """A name longer than 200 chars is trimmed, not rejected."""
    server_data = get_sample_server_data({"name": "x" * 500})

    parsed = parser.parse_server_data(server_data, [])
    assert parsed is not None
    assert len(parsed["name"]) == 200


def test_parse_server_data_map_too_long_trimmed(
    parser: BattleMetricsResponseParser,
) -> None:
    """A map name longer than 100 chars is trimmed."""
    server_data = get_sample_server_data()
    server_data["attributes"]["details"]["map"] = "x" * 500

    parsed = parser.parse_server_data(server_data, [])
    assert parsed is not None
    assert len(parsed["map"]) == 100


def test_parse_server_data_players_non_numeric_defaults_zero(
    parser: BattleMetricsResponseParser,
) -> None:
    """A non-numeric players value falls back to 0."""
    server_data = get_sample_server_data({"players": "not-a-number"})

    parsed = parser.parse_server_data(server_data, [])
    assert parsed is not None
    assert parsed["players"] == 0


def test_parse_server_data_port_out_of_range_rejected(
    parser: BattleMetricsResponseParser,
) -> None:
    """A port outside [1, 65535] results in server rejection."""
    server_data = get_sample_server_data({"port": 99999})

    assert parser.parse_server_data(server_data, []) is None


def test_parse_server_data_id_129_chars_trimmed(
    parser: BattleMetricsResponseParser,
) -> None:
    """An ID longer than 128 chars is trimmed."""
    server_data = get_sample_server_data()
    server_data["id"] = "x" * 150  # root-level id (canonical in JSON:API)

    parsed = parser.parse_server_data(server_data, [])
    assert parsed is not None
    assert len(parsed["id"]) == 128


def test_parse_server_data_string_booleans(
    parser: BattleMetricsResponseParser, mock_heuristics: MagicMock
) -> None:
    """String booleans are parsed; non-boolean garbage is not truthy."""
    server_data = get_sample_server_data(
        overrides={
            "vac": "false",
            "password": "0",
            "battlEye": "true",
            "dedicated": "1",
        }
    )
    parsed = parser.parse_server_data(server_data, included_data=[])
    assert parsed is not None
    assert parsed["vac"] is False
    assert parsed["password"] is False
    assert parsed["battlEye"] is True
    assert parsed["dedicated"] is True


def test_safe_bool_unrecognized_values_fall_back_to_default() -> None:
    """Unrecognized strings and non-bool values fall back to the default."""
    assert _safe_bool("maybe") is False
    assert _safe_bool(5) is False
    assert _safe_bool(object()) is False
    assert _safe_bool("") is False
    assert _safe_bool("true") is True
    assert _safe_bool("false") is False
