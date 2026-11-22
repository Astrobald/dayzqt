"""Helpers and constants for GeolocationService."""

from __future__ import annotations

# ip-api.com batch endpoint rate limiting
IP_API_RATE_LIMIT = 15
IP_API_RATE_LIMIT_WINDOW = 60  # seconds
IP_API_BATCH_SIZE = 100  # maximum IPs per batch request
# Upper bound on the ip-api.com batch response body.
IP_API_MAX_RESPONSE_BYTES = 256 * 1024

# Cache TTL in seconds (30 days)
CACHE_TTL_SECONDS = 30 * 24 * 60 * 60

# Type aliases
CountryCoords = tuple[float, float, str]  # (lat, lon, country_name)
GeoResult = tuple[float, float, str, str]  # (lat, lon, country, city)


def mask_ip(ip: str) -> str:
    """Return a privacy-preserving form of an IP address for logging."""
    parts = ip.split(".")
    if len(parts) == 4:
        return f"{parts[0]}.{parts[1]}.*.*"
    if ":" in ip:
        return f"{ip.split(':', 1)[0]}:…"
    return "***"
