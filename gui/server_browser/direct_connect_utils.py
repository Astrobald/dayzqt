"""Helpers for direct-connect server entries."""

from __future__ import annotations

from core.types.server import Server


def build_direct_connect_server(
    ip: str, port: int, query_port: int | None = None
) -> Server:
    """Build a minimal server entry for an address unknown to all sources.

    Selection triggers the regular update pipeline, which queries the
    server via A2S and fills in name, map, players and mods.
    """
    return Server(
        {
            "id": f"direct_{ip}_{port}",
            "name": f"{ip}:{port}",
            "ip": ip,
            "port": port,
            "portQuery": query_port or port,
            "players": 0,
            "maxPlayers": 0,
            "map": "",
            "version": "",
            "password": False,
            "vac": False,
            "perspective": "",
            "type": "Community",
            "country": "",
            "keywords": "",
            "status": "online",
            "mod_status": "UNKNOWN",
        }
    )
