"""Coordinates section for GeolocationService.

This module owns country coordinates loading and mapping logic.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import TYPE_CHECKING, Any

from core.utils.exceptions import EXPECTED_ERRORS
from core.utils.safe_logging import get_safe_logger

from .helpers import CountryCoords

if TYPE_CHECKING:
    from core.services.geolocation.geolocation_service.main import GeolocationService

logger = get_safe_logger(__name__)


class CoordinatesSection:
    """Country coordinates loading and mapping logic."""

    def __init__(self, parent: GeolocationService) -> None:
        """Initialize the coordinates section."""
        self.parent = parent

    @staticmethod
    def load_country_coordinates() -> dict[str, CountryCoords]:
        """Load country coordinates from JSON file."""
        country_coords: dict[str, CountryCoords] = {}

        try:
            data_file = (
                Path(__file__).parent.parent.parent.parent
                / "data"
                / "country_coordinates.json"
            )
            if data_file.exists():
                with open(data_file, encoding="utf-8") as f:
                    data = json.load(f)
                    if "country_coordinates" in data:
                        for country_code, coords in data["country_coordinates"].items():
                            if isinstance(coords, list) and len(coords) == 3:
                                country_coords[country_code] = (
                                    coords[0],
                                    coords[1],
                                    coords[2],
                                )
                        logger.info(
                            f"Loaded {len(country_coords)} country coordinates from JSON"
                        )
            else:
                logger.warning(f"Country coordinates file not found: {data_file}")
        except EXPECTED_ERRORS as e:
            logger.error(f"Failed to load country coordinates from JSON: {e}")

        return country_coords

    def get_country_coordinates(self, country_code: str) -> CountryCoords | None:
        """Get coordinates for a country code."""
        return self.parent._country_coordinates.get(country_code.upper())

    def list_country_codes(self) -> list[str]:
        """Return the country codes known to the coordinate map."""
        return list(self.parent._country_coordinates.keys())

    def get_statistics(self) -> dict[str, Any]:
        """Get comprehensive statistics."""
        return {
            "maxmind_lookup": self.parent._maxmind_lookup.get_statistics(),
            "cache": self.parent._cache.get_stats(),
            "coordinate_cache_size": len(self.parent._coordinate_cache),
            "countries_mapped": len(self.parent._country_coordinates),
            "initialized": self.parent._initialized_class,
        }
