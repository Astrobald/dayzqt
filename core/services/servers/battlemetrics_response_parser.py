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
from core.types.a2s_data_classes import ModStatus
from core.types.server import Server

# ---- Defensive validation helpers (network input is untrusted) --------------

_SERVER_ID_MAX_LEN = 128
_NAME_MAX_LEN = 200
_MAP_MAX_LEN = 100
_VERSION_MAX_LEN = 50
_REGION_MAX_LEN = 50
_COUNTRY_MAX_LEN = 10
_PLAYERS_MAX = 10_000
_PING_MAX = 60_000
_RANK_MAX = 1_000_000
_STATUS_MAX_LEN = 20


def _safe_str(value: Any, max_len: int) -> str:
    """Return ``value`` as a string trimmed to ``max_len`` (empty if not str)."""
    if not isinstance(value, str):
        return ""
    return value[:max_len]


def _safe_int(value: Any, low: int, high: int, default: int | None = 0) -> int | None:
    """Return ``value`` as an int within ``[low, high]``, else ``default``."""
    try:
        ivalue = int(value)
    except (TypeError, ValueError):
        return default
    return ivalue if low <= ivalue <= high else default


def _safe_bool(value: Any, default: bool = False) -> bool:
    """Interpret a network value as a boolean.

    Accepts real booleans; strings are matched case-insensitively
    against "true"/"false"; any other value falls back to ``default``.
    """
    if isinstance(value, bool):
        return value
    if isinstance(value, str):
        lowered = value.strip().lower()
        if lowered in ("true", "1", "yes"):
            return True
        if lowered in ("false", "0", "no"):
            return False
    return default


def _safe_float(value: Any, low: float, high: float) -> float | None:
    """Return ``value`` as a float within ``[low, high]``, else None."""
    if value is None:
        return None
    try:
        fvalue = float(value)
    except (TypeError, ValueError):
        return None
    return fvalue if low <= fvalue <= high else None


def _safe_server_id(value: Any) -> str | None:
    """Return a non-empty, non-'None' server ID trimmed to max length."""
    if not isinstance(value, str):
        return None
    sid = value.strip()
    if not sid or sid.lower() == "none":
        return None
    return sid[:_SERVER_ID_MAX_LEN]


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
            attributes = server_data.get("attributes", {}) or {}
            details = attributes.get("details", {}) or {}

            # ---- ID (never accept str(None) from a missing/malformed field) ----
            # data.id is canonical in JSON:API; fall back to attributes.id then
            # battlemetrics_id. Check data.id first so it wins on conflict.
            server_id = _safe_server_id(server_data.get("id"))
            if not server_id:
                server_id = _safe_server_id(attributes.get("id"))
            if not server_id:
                server_id = _safe_server_id(attributes.get("battlemetrics_id"))
            if not server_id:
                return None  # Cannot index a server without a usable ID

            # ---- Name (bounded, fallback) ----
            name = _safe_str(attributes.get("name"), _NAME_MAX_LEN) or "Unknown Server"

            # ---- IP + ports (bounded) ----
            ip = _safe_str(details.get("ip") or attributes.get("ip"), 45)
            if not ip:
                return None  # Cannot index a server without an IP

            port = _safe_int(details.get("port") or attributes.get("port"), 1, 65535, 0)
            if not port:
                return None  # Cannot index a server without a usable port
            port_query = (
                _safe_int(
                    details.get("portQuery") or attributes.get("portQuery"),
                    1,
                    65535,
                    0,
                )
                or None
            )

            # ---- Player counts (bounded) ----
            players = _safe_int(attributes.get("players"), 0, _PLAYERS_MAX, 0)
            max_players = _safe_int(attributes.get("maxPlayers"), 0, _PLAYERS_MAX, 0)

            # ---- Ping / rank (bounded) ----
            ping = _safe_int(attributes.get("ping"), 0, _PING_MAX, 0)
            rank = _safe_int(attributes.get("rank"), 1, _RANK_MAX, None)

            # ---- Geo (bounded floats) ----
            server_lat = _safe_float(attributes.get("lat"), -90.0, 90.0)
            server_lon = _safe_float(attributes.get("lon"), -180.0, 180.0)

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
                                server_lat = _safe_float(
                                    sg_attrs.get("latitude"), -90.0, 90.0
                                )
                            if server_lon is None:
                                server_lon = _safe_float(
                                    sg_attrs.get("longitude"), -180.0, 180.0
                                )
                            break

            # ---- Version / region / country / map (bounded strings) ----
            game_version = (
                _safe_str(attributes.get("version"), _VERSION_MAX_LEN) or "1.20.0"
            )
            region = _safe_str(attributes.get("region"), _REGION_MAX_LEN) or "Unknown"
            country = _safe_str(
                details.get("country") or attributes.get("country"), _COUNTRY_MAX_LEN
            )
            map_name = (
                _safe_str(details.get("map"), _MAP_MAX_LEN)
                or _safe_str(details.get("dayz_map"), _MAP_MAX_LEN)
                or "Unknown"
            )

            # ---- Players/maxPlayers sanity: players must not exceed max (if known) ----
            if (
                max_players is not None
                and players is not None
                and max_players > 0
                and players > max_players
            ):
                players = max_players

            # ---- VAC / password / battlEye (booleans, default False) ----
            vac = _safe_bool(attributes.get("vac", False))
            password = _safe_bool(attributes.get("password", False))
            battleye = _safe_bool(attributes.get("battlEye", False))

            # ---- Versioned fields ----
            allowed_build = _safe_int(attributes.get("allowedBuild"), 0, 10_000_000, 0)
            dedicated = _safe_bool(attributes.get("dedicated", False))
            island = _safe_str(details.get("island"), _MAP_MAX_LEN)
            language = _safe_int(attributes.get("language"), 0, 10, 0)
            platform = _safe_str(attributes.get("platform"), 50)
            required_build = _safe_str(
                attributes.get("requiredBuild"), _VERSION_MAX_LEN
            )
            required_version = _safe_str(
                attributes.get("requiredVersion"), _VERSION_MAX_LEN
            )
            time_left = _safe_int(attributes.get("timeLeft"), 0, 2_147_483_647, 0)
            description = _safe_str(details.get("description"), 1000)

            # ---- DayZ-specific rules (from details) ----
            dlcs: list[int] = []
            for raw_dlc in details.get("dlcs", []) or []:
                if isinstance(raw_dlc, dict) and "id" in raw_dlc:
                    try:
                        dlcs.append(int(raw_dlc["id"]))
                    except (TypeError, ValueError):
                        continue
                elif isinstance(raw_dlc, (int, str)):
                    try:
                        dlcs.append(int(raw_dlc))
                    except (TypeError, ValueError):
                        continue

            # Preserve raw modIds in details for mod management system
            raw_mod_ids = details.get("modIds")
            detected_modded: bool | None = (
                bool(raw_mod_ids)
                if isinstance(raw_mod_ids, list) and raw_mod_ids
                else None
            )
            if raw_mod_ids and isinstance(raw_mod_ids, list):
                details["modIds"] = raw_mod_ids

            logging.debug(
                "Parsed BattleMetrics server %s: %d modIds, rank=%d, ping=%d",
                server_id,
                len(raw_mod_ids) if isinstance(raw_mod_ids, list) else 0,
                rank,
                ping,
            )

            return Server(
                {
                    "id": server_id,
                    "name": name,
                    "ip": ip,
                    "port": port,
                    "portQuery": port_query,
                    "players": players,
                    "maxPlayers": max_players,
                    "ping": ping,
                    "rank": rank,
                    "map": map_name,
                    "version": game_version,
                    "region": region,
                    "country": country,
                    "lat": server_lat,
                    "lon": server_lon,
                    "vac": vac,
                    "password": password,
                    "battlEye": battleye,
                    "dedicated": dedicated,
                    "allowedBuild": allowed_build,
                    "language": language,
                    "platform": platform,
                    "requiredBuild": required_build,
                    "requiredVersion": required_version,
                    "timeLeft": time_left,
                    "description": description,
                    "dlcs": dlcs,
                    "island": island,
                    "status": _safe_str(attributes.get("status"), _STATUS_MAX_LEN)
                    or "online",
                    "is_modded": detected_modded,
                    "mod_status": (
                        ModStatus.MODDED.name
                        if detected_modded
                        else ModStatus.UNKNOWN.name
                    ),
                    "details": details,
                    "is_official": (
                        self.server_heuristics.is_official_server(
                            {
                                "id": server_id,
                                "name": name,
                                "players": players,
                                "maxPlayers": max_players,
                                "ip": ip,
                                "port": port,
                                "country": country,
                                "version": game_version,
                            }
                        )
                        if self.server_heuristics
                        else False
                    ),
                }
            )
        except (AttributeError, KeyError, TypeError) as e:
            logging.error("Error parsing server data: %s", e, exc_info=True)
            return None
