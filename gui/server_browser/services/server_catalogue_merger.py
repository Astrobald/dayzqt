"""Catalogue merge helpers for the server browser.

Pure helpers operating on server records: stable catalogue keys, merging of
freshly fetched servers into the cached catalogue, rank mapping, lookup sets
for new servers, and removal of duplicate favorites.
"""

from __future__ import annotations

from collections.abc import Sequence
from typing import Any

from core.types.server import Server
from core.utils.safe_logging import get_safe_logger
from core.utils.server_details import details_of

logger = get_safe_logger(__name__)

__all__ = ["ServerCatalogueMerger"]


class ServerCatalogueMerger:
    """Catalogue merge and deduplication helpers.

    Every method operates on passed server records and returns its result
    explicitly; callers own any controller state updates.
    """

    @staticmethod
    def catalogue_key(server: dict[str, Any]) -> str | None:
        """Return the stable identity of a catalogue server.

        The key is ``ip:port`` when both fields are present, otherwise the
        server ``id`` as a string, or None when neither is available.
        """
        return Server.key_of(server)

    @classmethod
    def merge_fresh_into_catalogue(
        cls,
        fresh_servers: Sequence[dict[str, Any]],
        *,
        cache_service: Any | None = None,
        cache_key: Any | None = None,
    ) -> Sequence[dict[str, Any]]:
        """Merge freshly fetched servers into the cached catalogue.

        The displayed universe is the catalogue: cache entries provide the
        long tail while fresh API data wins on identity conflicts. Falls back
        to the fresh list when the fresh list is empty, the cache is
        unavailable, or the cache read fails.

        Args:
            fresh_servers: Newly fetched server records.
            cache_service: Cache service exposing ``get_servers(key)``.
            cache_key: Active source cache key handed to the cache service.

        Returns:
            The merged catalogue, or ``fresh_servers`` unchanged when no
            cached catalogue can be read.
        """
        if not fresh_servers:
            return fresh_servers
        if cache_service is None or cache_key is None:
            return fresh_servers
        try:
            cached = cache_service.get_servers(str(cache_key))
        except Exception as exc:  # worker boundary: degrade to fresh list
            logger.debug(f"Catalogue merge skipped, cache read failed: {exc}")
            return fresh_servers
        if not isinstance(cached, list) or not cached:
            return fresh_servers

        merged: dict[str, dict[str, Any]] = {}
        unkeyed: list[dict[str, Any]] = []
        # Cached entries first, fresh last: fresh data wins on conflicts
        # while keeping the cache's stable ordering for the rest.
        for server in [*cached, *fresh_servers]:
            key = cls.catalogue_key(server)
            if key is None:
                unkeyed.append(server)
            else:
                merged[key] = server
        return [*merged.values(), *unkeyed]

    @staticmethod
    def process_server_ranks(servers_page: Sequence[dict[str, Any]]) -> None:
        """Map the API-provided rank to ``api_rank``.

        BattleMetrics is the only API providing a server rank. For
        Steam/DZSA sources, a house rank is computed on the full list once
        loaded (see the controller's house rank assignment).
        """
        for server in servers_page:
            rank = server.get("rank")
            if rank is not None:
                if isinstance(server, Server):
                    server.api_rank = rank
                else:
                    server["api_rank"] = rank

    @staticmethod
    def create_new_server_lookups(
        servers_page: Sequence[dict[str, Any]],
    ) -> tuple[set[str], set[str]]:
        """Create lookup sets for new server IDs and IP:Port combinations.

        IDs are collected from the top-level ``id``, ``battlemetrics_id`` and
        ``steam_id`` fields plus the nested ``steamId`` and ``id`` details.
        IP:port pairs use both ``port`` and ``portQuery`` when present.
        """
        new_server_ids = set()
        new_server_ip_ports = set()

        for s in servers_page:
            # Top level IDs
            if s.get("id"):
                new_server_ids.add(str(s["id"]))
            if s.get("battlemetrics_id"):
                new_server_ids.add(str(s["battlemetrics_id"]))
            if s.get("steam_id"):
                new_server_ids.add(str(s["steam_id"]))

            # Nested IDs in details
            details = details_of(s)
            if details.get("steamId"):
                new_server_ids.add(str(details["steamId"]))
            if details.get("id"):
                new_server_ids.add(str(details["id"]))

            if s.get("ip"):
                if s.get("port"):
                    new_server_ip_ports.add(f"{s['ip']}:{s['port']}")
                if s.get("portQuery"):
                    new_server_ip_ports.add(f"{s['ip']}:{s['portQuery']}")

        return new_server_ids, new_server_ip_ports

    @classmethod
    def remove_duplicate_favorites(
        cls,
        servers: Sequence[dict[str, Any]],
        new_server_ids: set[str],
        new_server_ip_ports: set[str],
    ) -> tuple[list[dict[str, Any]], bool]:
        """Filter out favorite entries matching newly loaded servers.

        Args:
            servers: Catalogue entries to filter.
            new_server_ids: IDs of the newly loaded servers.
            new_server_ip_ports: IP:port pairs of the newly loaded servers.

        Returns:
            The kept servers and whether any entry was removed. When no
            duplicate exists, a copy of the input list is returned with
            ``False``.
        """
        if not any(
            cls.is_duplicate_favorite(server, new_server_ids, new_server_ip_ports)
            for server in servers
        ):
            return list(servers), False
        kept = [
            server
            for server in servers
            if not cls.is_duplicate_favorite(
                server, new_server_ids, new_server_ip_ports
            )
        ]
        return kept, True

    @staticmethod
    def is_duplicate_favorite(
        server: dict[str, Any],
        new_server_ids: set[str],
        new_server_ip_ports: set[str],
    ) -> bool:
        """Check whether a server is a duplicate favorite to remove.

        Only records flagged with ``_from_favorites`` are candidates. A match
        is found by any of the top-level IDs, the nested ``steamId`` detail,
        or the ``ip:port`` pair.
        """
        if not server.get("_from_favorites"):
            return False

        details = details_of(server)
        return bool(
            (server.get("id") and str(server["id"]) in new_server_ids)
            or (
                server.get("battlemetrics_id")
                and str(server["battlemetrics_id"]) in new_server_ids
            )
            or (server.get("steam_id") and str(server["steam_id"]) in new_server_ids)
            or (details.get("steamId") and str(details["steamId"]) in new_server_ids)
            or (
                server.get("ip")
                and server.get("port")
                and f"{server['ip']}:{server['port']}" in new_server_ip_ports
            )
        )
