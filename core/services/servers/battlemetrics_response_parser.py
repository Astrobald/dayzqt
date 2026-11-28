"""BattleMetrics Response Parser Module.

This module provides a parser for raw server data received from the
BattleMetrics API. It extracts key attributes, enriches data with server
group information, and applies server heuristics to determine server
characteristics.

Classes:
    BattleMetricsResponseParser: Parser for BattleMetrics API server data.

Note:
    The mod list from BattleMetrics is intentionally ignored in favor of
    A2S queries for accuracy.

"""

import logging
from typing import Any

from core.interfaces.server_interfaces import (
    IBattleMetricsResponseParser,
    IServerHeuristics,
)
from core.types.server import Server


class BattleMetricsResponseParser(IBattleMetricsResponseParser):
    """Parser for BattleMetrics API server data.

    Parses raw server data from the BattleMetrics API into a structured
    format, extracting key attributes and enriching with server group data
    (like latitude/longitude). Applies server heuristics to determine if a
    server is official or modded.

    Attributes:
        server_heuristics: Service providing server-specific heuristics.

    Note:
        The mod list from BattleMetrics is intentionally ignored in favor
        of A2S queries for accuracy.

    """

    def __init__(self, server_heuristics: IServerHeuristics | None):
        """Initialize the BattleMetricsResponseParser with a server heuristics service.

        Args:
            server_heuristics (IServerHeuristics): An instance of a service
                                                   that provides server-specific heuristics.

        """
        self.server_heuristics = server_heuristics

    def parse_server_data(
        self, server_data: dict[str, Any], included_data: list[dict[str, Any]]
    ) -> Server | None:
        """Parse a single server's raw data from the BattleMetrics API response.

        Extracts key attributes, enriches with server group data (like lat/lon),
        and applies heuristics to determine if a server is official or modded.
        The mod list from BattleMetrics is intentionally ignored in favor of A2S queries.

        Args:
            server_data (Dict[str, Any]): The 'data' dictionary for a single server
                                          from the BattleMetrics API response.
            included_data (List[Dict[str, Any]]): The 'included' list from the
                                                   BattleMetrics API response,
                                                   containing related resources like server groups.

        Returns:
            Parsed and enriched server information, or None if parsing fails
            due to missing critical data.

        """
        try:
            attributes = server_data.get("attributes", {})
            server_id = str(server_data.get("id", ""))
            if not server_id:
                logging.warning("Server data missing ID, skipping.")
                return None

            name = attributes.get("name", "Unknown Server")
            details = attributes.get("details", {})

            ip = details.get("ip") or attributes.get("ip")
            port = details.get("port") or attributes.get("port")
            port_query = details.get("portQuery") or attributes.get("portQuery")

            if not ip or not port:
                logging.warning(
                    "Server %s (ID: %s) missing IP or port, skipping.",
                    name,
                    server_id,
                )
                return None

            # Ensure port is an integer
            try:
                port = int(port)
            except (ValueError, TypeError):
                logging.warning(
                    "Invalid port value for server %s: %s, skipping.", name, port
                )
                return None

            # Ensure portQuery is an integer if present
            if port_query:
                try:
                    port_query = int(port_query)
                except (ValueError, TypeError):
                    logging.warning(
                        "Invalid portQuery value for server %s: %s",
                        name,
                        port_query,
                    )
                    port_query = None

            server_lat: float | None = attributes.get("lat")
            server_lon: float | None = attributes.get("lon")

            # Attempt to get lat/lon from included serverGroup data if not directly available
            if server_lat is None or server_lon is None:
                server_group_id = (
                    server_data.get("relationships", {})
                    .get("serverGroup", {})
                    .get("data", {})
                    .get("id")
                )
                if server_group_id:
                    for included in included_data:
                        if (
                            included.get("type") == "serverGroup"
                            and included.get("id") == server_group_id
                        ):
                            sg_attrs = included.get("attributes", {})
                            if server_lat is None:
                                server_lat = sg_attrs.get("latitude")
                            if server_lon is None:
                                server_lon = sg_attrs.get("longitude")
                            break

            # Create server_data dict for heuristics
            server_data_dict = {
                "id": server_id,
                "name": name,
                "players": attributes.get("players", 0),
                "maxPlayers": attributes.get("maxPlayers", 0),
                "ip": ip,
                "port": port,
                "country": details.get("country", attributes.get("country", "")),
                "details": details,  # Pass through the full details object for heuristics
            }

            # Add portQuery if available
            if port_query is not None:
                server_data_dict["portQuery"] = port_query

            # Determine is_modded: use BM modIds only if present and non-empty.
            # BM details.modIds is intentionally not populated for mod detection;
            # we rely on A2S queries for accuracy. Without explicit mod data,
            # is_modded must be None (unknown), not False (which would skip A2S).
            raw_mod_ids = details.get("modIds")
            detected_modded: bool | None = (
                bool(raw_mod_ids)
                if isinstance(raw_mod_ids, list) and raw_mod_ids
                else None
            )

            # Ensure modIds are preserved in details for mod management system
            # The mod management system uses details.modIds to determine required mods
            if raw_mod_ids and isinstance(raw_mod_ids, list):
                details["modIds"] = raw_mod_ids

            return Server(
                {
                    **server_data_dict,
                    "is_official": (
                        self.server_heuristics.is_official_server(server_data_dict)
                        if self.server_heuristics
                        else False
                    ),
                    "is_modded": detected_modded,
                    "ping": attributes.get("ping", 0),
                    "rank": attributes.get("rank", 999999),
                    "status": attributes.get("status", "online"),
                    "game_version": attributes.get("version", "1.20.0"),
                    "region": attributes.get("region", "Unknown"),
                    "lat": server_lat,
                    "lon": server_lon,
                    "map": details.get("map") or details.get("dayz_map") or "Unknown",
                    "details": details,  # Pass through the full details object with modIds
                }
            )
        except (AttributeError, KeyError, TypeError) as e:
            logging.error("Error parsing server data: %s", e, exc_info=True)
            return None
