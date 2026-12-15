"""Shared server-identity helpers for favorites/recents matching.

A server dict may carry a provider ``id`` (DZSA/BattleMetrics schemes
differ) and/or an ``ip``/``port`` pair. The favorites store, the GUI
favorite helpers and the recent-servers filter all need the same two
questions answered consistently:

- :func:`server_identity_id` — the preferred identity of a server dict
  (provider id when present, else canonical ``ip:port``).
- :func:`matches_server_identity` — whether a server dict matches a
  stored identity in *either* form, so servers recorded under one form
  still match when later listed under the other.
"""

from typing import Any

from core.interfaces.server_interfaces import IFavoritesStore


def server_identity_id(server: dict[str, Any]) -> str:
    """Return the preferred identity of a server dict.

    The provider ``id`` when present, else the canonical ``ip:port``
    form. Returns ``""`` when neither is usable.
    """
    server_id = server.get("id")
    if server_id is not None:
        return str(server_id)
    return (
        IFavoritesStore.canonical_server_id(server.get("ip"), server.get("port")) or ""
    )


def server_ip_port_id(server: dict[str, Any]) -> str:
    """Return the canonical ``ip:port`` identity of a server dict, or ``""``."""
    return (
        IFavoritesStore.canonical_server_id(server.get("ip"), server.get("port")) or ""
    )


def matches_server_identity(server: dict[str, Any], target_id: str) -> bool:
    """Check whether a server dict matches ``target_id`` in either form.

    An empty target never matches: servers without a usable identity
    must not satisfy an empty stored id.
    """
    if not target_id:
        return False
    if str(server.get("id") or "") == target_id:
        return True
    return server_ip_port_id(server) == target_id
