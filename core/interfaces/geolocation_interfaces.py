"""Geolocation related interfaces for DayZQt.

This module provides interfaces for country resolution and IP-based
geolocation services used by the server browser and settings pages.

Classes:
    ICountryResolver: Interface for the shared server-country store.
    IGeolocationService: Interface for IP geolocation and distance lookup.
"""

from abc import ABC, abstractmethod
from typing import Any


class ICountryResolver(ABC):
    """Interface for the shared server-country resolver.

    Stores the geolocated country per server identity (server id or
    ``ip:port``) so it survives dict copies and merges across the
    server-browser pipeline.
    """

    @abstractmethod
    def set_country(self, server: dict[str, Any], country_code: str | None) -> None:
        """Store the geolocated country for a server (idempotent)."""

    @abstractmethod
    def get_country(self, server: dict[str, Any]) -> str | None:
        """Return the country for a server, or ``None`` if unknown."""

    @abstractmethod
    def clear(self) -> None:
        """Reset the store."""


class IGeolocationService(ABC):
    """Interface for IP geolocation and distance calculations."""

    @abstractmethod
    def get_country(self, ip: str) -> str | None:
        """Return the country code for an IP address, if known."""

    @abstractmethod
    def get_coordinates(self, ip: str) -> tuple[float, float, str, str] | None:
        """Return ``(lat, lon, country, city)`` for an IP address."""

    @abstractmethod
    def estimate_countries_batch(self, ips: list[str]) -> dict[str, str | None]:
        """Estimate country codes for a batch of IPs."""

    @abstractmethod
    def calculate_distance_to_server_ip(
        self, user_lat: float | None, user_lon: float | None, server_ip: str
    ) -> float | None:
        """Calculate the distance between user coordinates and a server IP."""

    @abstractmethod
    def process_server_data(self, server_data: dict[str, Any]) -> dict[str, Any]:
        """Enrich server data with geolocation fields."""

    @abstractmethod
    def get_country_coordinates(
        self, country_code: str
    ) -> tuple[float, float, str] | None:
        """Return ``(lat, lon, country_name)`` for a country code."""

    @abstractmethod
    def country_codes(self) -> list[str]:
        """Return the country codes known to the coordinate map."""

    @abstractmethod
    def reload_database(self) -> None:
        """Reload the geolocation database."""

    @abstractmethod
    def get_statistics(self) -> dict[str, Any]:
        """Return geolocation service statistics."""

    @abstractmethod
    def clear_cache(self) -> None:
        """Clear the geolocation caches."""

    @abstractmethod
    def set_active_lookup(self, lookup_type: str) -> None:
        """Select the active geolocation lookup backend."""
