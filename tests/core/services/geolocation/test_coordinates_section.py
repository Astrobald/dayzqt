"""Tests for CoordinatesSection of the geolocation service."""

from __future__ import annotations

from pathlib import Path
from typing import Any
from unittest.mock import MagicMock, patch

from core.services.geolocation.geolocation_service.coordinates_section import (
    CoordinatesSection,
)
from core.services.geolocation.geolocation_service.helpers import CountryCoords


def _make_parent(
    *,
    country_coords: dict[str, CountryCoords] | None = None,
    coordinate_cache: dict[str, Any] | None = None,
    initialized_class: bool = True,
) -> MagicMock:
    """Build a mock GeolocationService parent for CoordinatesSection tests."""
    parent = MagicMock()
    parent._country_coordinates = country_coords or {
        "FR": (48.8566, 2.352, "France"),
        "DE": (52.52, 13.405, "Germany"),
    }
    parent._coordinate_cache = coordinate_cache or {}
    parent._initialized_class = initialized_class

    mock_maxmind = MagicMock()
    mock_maxmind.get_statistics.return_value = {"engine": "maxmind", "looked_up": 5}
    parent._maxmind_lookup = mock_maxmind

    mock_cache = MagicMock()
    mock_cache.get_stats.return_value = {"total_entries": 10}
    parent._cache = mock_cache

    return parent


class TestLoadCountryCoordinates:
    """Tests for CoordinatesSection.load_country_coordinates."""

    def test_loads_valid_coordinates(self) -> None:
        """Valid JSON data is parsed into coordinate tuples."""
        coords = CoordinatesSection.load_country_coordinates()
        assert isinstance(coords, dict)
        assert len(coords) > 0
        for country_code, coord in coords.items():
            assert isinstance(country_code, str)
            assert isinstance(coord, tuple)
            assert len(coord) == 3
            assert isinstance(coord[0], float)
            assert isinstance(coord[1], float)
            assert isinstance(coord[2], str)

    def test_file_not_found_logs_warning(self) -> None:
        """Missing data file logs a warning and returns empty dict."""
        with patch.object(Path, "exists", return_value=False):
            coords = CoordinatesSection.load_country_coordinates()
        assert coords == {}

    def test_json_load_error_returns_empty(self) -> None:
        """JSON decode error logs an error and returns empty dict."""
        with (
            patch.object(Path, "exists", return_value=True),
            patch("builtins.open", side_effect=ValueError("bad json")),
        ):
            coords = CoordinatesSection.load_country_coordinates()
        assert coords == {}

    def test_malformed_entry_skipped(self) -> None:
        """Entries that are not 3-element lists are skipped."""
        fake_data = {
            "country_coordinates": {
                "FR": [48.8566, 2.352, "France"],  # valid
                "DE": [52.52, 13.405],  # too short — skipped
                "US": "not a list",  # wrong type — skipped
            }
        }
        with (
            patch.object(Path, "exists", return_value=True),
            patch("json.load", return_value=fake_data),
        ):
            coords = CoordinatesSection.load_country_coordinates()
        assert "FR" in coords
        assert "DE" not in coords
        assert "US" not in coords

    def test_missing_country_coordinates_key(self) -> None:
        """Data without 'country_coordinates' key returns empty dict."""
        with (
            patch.object(Path, "exists", return_value=True),
            patch("json.load", return_value={"other_key": {}}),
        ):
            coords = CoordinatesSection.load_country_coordinates()
        assert coords == {}


class TestGetCountryCoordinates:
    """Tests for CoordinatesSection.get_country_coordinates."""

    def test_found_returns_coords(self) -> None:
        """Existing country code returns its coordinates."""
        parent = _make_parent()
        section = CoordinatesSection(parent)
        result = section.get_country_coordinates("fr")
        assert result == (48.8566, 2.352, "France")

    def test_not_found_returns_none(self) -> None:
        """Unknown country code returns None."""
        parent = _make_parent()
        section = CoordinatesSection(parent)
        assert section.get_country_coordinates("XX") is None


class TestGetStatistics:
    """Tests for CoordinatesSection.get_statistics."""

    def test_returns_complete_dict(self) -> None:
        """get_statistics returns all expected keys with correct values."""
        parent = _make_parent()
        section = CoordinatesSection(parent)
        stats = section.get_statistics()

        assert stats["maxmind_lookup"] == {"engine": "maxmind", "looked_up": 5}
        assert stats["cache"] == {"total_entries": 10}
        assert stats["coordinate_cache_size"] == 0
        assert stats["countries_mapped"] == 2
        assert stats["initialized"] is True

    def test_statistics_reflects_state(self) -> None:
        """get_statistics reflects current parent state."""
        parent = _make_parent(
            country_coords={"FR": (48.0, 2.0, "France")},
            coordinate_cache={"key": "value"},
            initialized_class=False,
        )
        parent._maxmind_lookup.get_statistics.return_value = {"engine": "maxmind"}
        parent._cache.get_stats.return_value = {"total_entries": 3}

        section = CoordinatesSection(parent)
        stats = section.get_statistics()

        assert stats["coordinate_cache_size"] == 1
        assert stats["countries_mapped"] == 1
        assert stats["initialized"] is False
