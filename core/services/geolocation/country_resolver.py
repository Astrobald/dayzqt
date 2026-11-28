"""CountryResolver — stable store for geolocated country codes.

Server data is copied, re-fetched (cache / API) and merged from several
sources. The geolocated country must survive these operations, so it is kept
here, keyed by a stable server identity, instead of living only inside the
mutable server dictionary (which is overwritten by every refresh/merge).

The resolver is the single source of truth for the *displayed* country:
- populated by the geolocation step (load time and background batch),
- read by the server table model (Country column), the Country filter and
  the distance calculation.

Lookup order for ``get_country``:
1. resolver store (keyed by server id, then ip:port)
    2. the ``country`` field still present in the server dict
"""

from __future__ import annotations

import threading
from typing import Any

from core.interfaces.geolocation_interfaces import ICountryResolver


class CountryResolver(ICountryResolver):
    """Thread-safe store mapping a server identity to its country code."""

    _instance: CountryResolver | None = None
    _instance_lock = threading.Lock()

    def __init__(self) -> None:
        """Initialize the CountryResolver."""
        self._lock = threading.Lock()
        self._by_id: dict[str, str] = {}
        self._by_ip_port: dict[str, str] = {}

    @classmethod
    def get_instance(cls) -> CountryResolver:
        """Return the shared singleton instance."""
        with cls._instance_lock:
            if cls._instance is None:
                cls._instance = cls()
        return cls._instance

    @staticmethod
    def _identity_keys(
        server: dict[str, Any],
    ) -> tuple[str | None, str | None]:
        """Compute the stable lookup keys for a server.

        Returns (server_id, ip:port). Either may be None when unavailable.
        """
        server_id = server.get("id")
        ip = server.get("ip")
        port = server.get("port")
        ip_port = f"{ip}:{port}" if ip and port else None
        return (str(server_id) if server_id else None, ip_port)

    def set_country(self, server: dict[str, Any], country_code: str | None) -> None:
        """Store the geolocated country for a server (idempotent)."""
        if not country_code:
            return
        server_id, ip_port = self._identity_keys(server)
        with self._lock:
            if server_id:
                self._by_id[server_id] = country_code
            if ip_port:
                self._by_ip_port[ip_port] = country_code

    def get_country(self, server: dict[str, Any]) -> str | None:
        """Return the country for a server, or ``None`` if unknown.

        Falls back to the server dict ``country`` field when the resolver has
        no entry yet (e.g. before geolocation has run).
        """
        server_id, ip_port = self._identity_keys(server)
        with self._lock:
            if server_id is not None and server_id in self._by_id:
                return self._by_id[server_id]
            if ip_port is not None and ip_port in self._by_ip_port:
                return self._by_ip_port[ip_port]
        return server.get("country")

    def clear(self) -> None:
        """Reset the store (mainly useful for tests)."""
        with self._lock:
            self._by_id.clear()
            self._by_ip_port.clear()
