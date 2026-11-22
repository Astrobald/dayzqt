"""
Tests for ServerDataManager.refresh_server_data_if_needed.

Regression: the API rarely provides a geolocated country (or returns None),
while the country shown in the table is resolved locally by the geolocation
service. Refreshing server data in place must NOT overwrite a valid local
country with the API's missing/None value.
"""

from typing import Any
from unittest.mock import MagicMock

from gui.server_browser.server_data_manager import ServerDataManager


def _make_manager(
    fresh_server: dict[str, Any] | None,
) -> tuple[ServerDataManager, MagicMock]:
    server_source = MagicMock()
    preferences = MagicMock()
    launcher = MagicMock()
    launcher.find_server_by_id.return_value = fresh_server
    a2s = MagicMock()
    manager = ServerDataManager(
        server_source=server_source,
        preferences_controller=preferences,
        launcher_controller=launcher,
        a2s_query_service=a2s,
    )
    return manager, launcher


def test_refresh_preserves_geolocated_country_when_api_has_none() -> None:
    """A favorite (needs refresh) must keep its local country after refresh."""
    manager, _ = _make_manager(
        fresh_server={"id": "s1", "players": 10, "maxPlayers": 50, "status": "online"}
    )

    server = {
        "id": "s1",
        "_from_favorites": True,
        "country": "FR",
        "players": 10,
        "maxPlayers": 50,
        "status": "online",
    }

    result = manager.refresh_server_data_if_needed(server)

    assert result["country"] == "FR"


def test_refresh_keeps_api_country_when_provided() -> None:
    """When the API does provide a country, it takes precedence."""
    manager, _ = _make_manager(
        fresh_server={
            "id": "s1",
            "players": 10,
            "maxPlayers": 50,
            "status": "online",
            "country": "US",
        }
    )

    server = {
        "id": "s1",
        "_from_favorites": True,
        "country": "FR",
        "players": 10,
        "maxPlayers": 50,
        "status": "online",
    }

    result = manager.refresh_server_data_if_needed(server)

    assert result["country"] == "US"


def test_refresh_does_not_add_country_when_missing_everywhere() -> None:
    """No crash and no fabricated country if none is available."""
    manager, _ = _make_manager(
        fresh_server={"id": "s1", "players": 10, "maxPlayers": 50, "status": "online"}
    )

    server = {
        "id": "s1",
        "players": 10,
        "maxPlayers": 50,
        "status": "online",
    }

    result = manager.refresh_server_data_if_needed(server)

    assert "country" not in result or result.get("country") in (None, "")


def test_refresh_skipped_when_fresh_data_present() -> None:
    """Servers with complete fresh data are not re-fetched (no API call)."""
    manager, launcher = _make_manager(fresh_server={"id": "s1", "country": "DE"})

    server = {
        "id": "s1",
        "country": "FR",
        "players": 10,
        "maxPlayers": 50,
        "status": "online",
        "rank": 3,
    }

    result = manager.refresh_server_data_if_needed(server)

    launcher.find_server_by_id.assert_not_called()
    assert result["country"] == "FR"
