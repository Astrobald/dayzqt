"""Rich server summary tooltip for the server table.

Builds an HTML tooltip from the server dict, which already merges
Steam API fields with live A2S_INFO data probed by ``A2SInfoProber``
(name, map, players, ping, password, VAC, version, environment,
keywords, status).
"""

from __future__ import annotations

import re
from collections.abc import Callable
from html import escape
from typing import Any

from core.i18n import _, ngettext
from core.interfaces.geolocation_interfaces import ICountryResolver
from core.utils.server_perspective import resolve_perspective

from .input_validator import InputValidator
from .mod_count_utils import extract_mod_count
from .server_flags import is_server_passworded

_ENVIRONMENT_LABELS = {"l": "Linux", "w": "Windows"}
_OFFLINE_PING = 9999
_QUEUE_TAG = re.compile(r"^lqs(\d+)$")
_GAME_TIME_TAG = re.compile(r"^\d{1,2}:\d{2}$")
_DAY_ACCEL_TAG = re.compile(r"^etm([\d.]+)$")
_NIGHT_ACCEL_TAG = re.compile(r"^entm([\d.]+)$")


def build_server_tooltip(
    server: dict[str, Any],
    country_resolver: ICountryResolver | None = None,
) -> str:
    """Build an HTML tooltip summarizing a server row.

    Only fields present in the server dict are shown, so the tooltip
    degrades gracefully for sources that do not provide A2S data yet.

    Args:
        server: Server data dictionary (Steam API + optional A2S_INFO).
        country_resolver: Resolver used for the country row. When omitted,
            the raw ``country`` field of the server dict is used.

    Returns:
        HTML string suitable for ``QWidget.setToolTip`` or the model's
        ``ToolTipRole``.

    """
    name = str(server.get("name") or _("Unknown Server"))
    header = f"<b>{escape(name)}</b>"
    if is_server_passworded(server):
        header += " \U0001f512"

    rows = _collect_rows(server, country_resolver)
    body = "".join(f"<div><b>{label}:</b> {value}</div>" for label, value in rows)
    return f"<div>{header}{body}</div>"


def _collect_rows(
    server: dict[str, Any],
    country_resolver: ICountryResolver | None,
) -> list[tuple[str, str]]:
    """Collect (label, html-escaped value) pairs for known fields."""
    rows: list[tuple[str, str]] = []

    def add(label: str, value: Any) -> None:
        if value is None or (isinstance(value, str) and not value):
            return
        rows.append((label, escape(str(value))))

    add(_("Status"), _format_status(server.get("status")))
    add(_("Map"), _format_map(server))
    add(_("Players"), _format_players(server))
    add(_("Ping"), _format_ping(server.get("ping")))

    ip = server.get("ip")
    port = server.get("port")
    if ip and port:
        add(_("Address"), f"{ip}:{port}")
        query_port = server.get("portQuery")
        if query_port and str(query_port) != str(port):
            add(_("Query"), f"{ip}:{query_port}")

    resolver = country_resolver
    country = (
        resolver.get_country(server) if resolver is not None else server.get("country")
    )
    add(_("Country"), country)

    raw_password = server.get("password")
    if raw_password is not None:
        add(
            _("Password"),
            _("Yes") if is_server_passworded(server) else _("No"),
        )

    vac = server.get("vac")
    if vac is True:
        add(_("VAC"), _("Secure"))
    elif vac is False:
        add(_("VAC"), _("Insecure"))

    add(_("Version"), server.get("version"))
    add(_("Environment"), _format_environment(server.get("environment")))

    mod_count = extract_mod_count(server)
    if mod_count is not None:
        add(
            _("Mods"),
            (
                _("Vanilla")
                if not mod_count
                else ngettext("%d mod", "%d mods", mod_count) % mod_count
            ),
        )

    _add_protocol_tag_rows(server, add)
    return rows


def _add_protocol_tag_rows(
    server: dict[str, Any],
    add: Callable[[str, Any], None],
) -> None:
    """Add rows decoded from the DayZ protocol tags in ``keywords``.

    Recognized tags: ``lqs<N>`` (players queue), ``battleye``,
    ``etm``/``entm`` (day/night time acceleration) and ``HH:MM``
    (current game time).
    """
    tags = _parse_protocol_tags(server.get("keywords"))

    queue = tags.get("queue", 0)
    if queue:
        add(_("Queue"), _("{} waiting").format(queue))
    if tags.get("battleye"):
        add(_("BattlEye"), _("Protected"))
    if tags.get("game_time"):
        add(_("Game time"), tags["game_time"])

    accel_parts = []
    if tags.get("day_accel"):
        accel_parts.append(_("{}x day").format(tags["day_accel"]))
    if tags.get("night_accel"):
        accel_parts.append(_("{}x night").format(tags["night_accel"]))
    if accel_parts:
        add(_("Time accel"), " / ".join(accel_parts))


def _parse_protocol_tags(keywords: Any) -> dict[str, Any]:
    """Extract structured fields from the comma-separated keywords string."""
    parsed: dict[str, Any] = {}
    if not keywords:
        return parsed
    for tag in str(keywords).split(","):
        tag = tag.strip()
        if not tag:
            continue
        if match := _QUEUE_TAG.match(tag):
            parsed["queue"] = int(match.group(1))
        elif tag == "battleye":
            parsed["battleye"] = True
        elif _GAME_TIME_TAG.match(tag):
            parsed["game_time"] = tag
        elif match := _DAY_ACCEL_TAG.match(tag):
            parsed["day_accel"] = match.group(1)
        elif match := _NIGHT_ACCEL_TAG.match(tag):
            parsed["night_accel"] = match.group(1)
    return parsed


def _format_status(status: Any) -> str | None:
    """Normalize the status field for display."""
    if not status:
        return None
    status_str = str(status).lower()
    if status_str == "online":
        return _("Online")
    if status_str == "offline":
        return _("Offline")
    return _("Unknown")


def _format_map(server: dict[str, Any]) -> str | None:
    """Format the map name with the 1PP/3PP perspective suffix."""
    map_name = server.get("map")
    if not map_name:
        return None
    perspective = server.get("perspective")
    if perspective not in ("1PP", "3PP"):
        perspective = _resolve_perspective_from_tags(server)
    suffix = f" ({perspective})" if perspective else ""
    return f"{str(map_name)[:1].upper() + str(map_name)[1:]}{suffix}"


def _resolve_perspective_from_tags(server: dict[str, Any]) -> str | None:
    """Resolve 1PP/3PP from protocol tags when no explicit field exists."""
    keywords = str(server.get("keywords") or "")
    tags = {tag.strip().lower() for tag in keywords.split(",")}
    if "no3rd" not in tags and "3rd" not in tags:
        return None
    version = server.get("version")
    version_str = version if isinstance(version, str) else ""
    return resolve_perspective(keywords, version_str)


def _format_players(server: dict[str, Any]) -> str | None:
    """Format the player count as ``current/max``."""
    players = server.get("players")
    max_players = server.get("maxPlayers")
    if players is None and max_players is None:
        return None
    current = InputValidator.safe_int_conversion(players, 0, "players")
    maximum = InputValidator.safe_int_conversion(max_players, 0, "maxPlayers")
    return f"{current}/{maximum}"


def _format_ping(ping: Any) -> str | None:
    """Format ping, mapping the offline sentinel to a readable label."""
    if ping is None:
        return None
    ping_int = InputValidator.safe_int_conversion(ping, _OFFLINE_PING, "ping")
    if ping_int == _OFFLINE_PING:
        return _("Offline")
    return _("{} ms").format(ping_int)


def _format_environment(environment: Any) -> str | None:
    """Map the A2S environment byte to a readable label."""
    if not environment:
        return None
    key = str(environment).strip().lower()
    label = _ENVIRONMENT_LABELS.get(key)
    return _(label) if label is not None else str(environment)
