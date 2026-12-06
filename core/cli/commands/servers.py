"""``servers`` commands: browse servers."""

from __future__ import annotations

import argparse
import sys
from dataclasses import asdict, is_dataclass
from typing import Any, cast

from core.application_context import ApplicationContext
from core.cli.async_util import run as run_async
from core.cli.coerce import coerce_value
from core.cli.render import print_json, print_table

_FILTER_KEYS = (
    "map, search_text, country, server_type, perspective, "
    "min_players, max_players, mod_filter, favorites_only, hide_modded"
)


def register(subparsers: Any) -> None:
    """Register the ``servers`` subcommands."""
    parser = subparsers.add_parser("servers", help="Browse servers")
    servers_sub = parser.add_subparsers(dest="servers_action", required=True)

    list_parser = servers_sub.add_parser(
        "list",
        help="List servers (first page)",
        epilog=f"Filter keys: {_FILTER_KEYS}",
    )
    list_parser.add_argument("--limit", type=int, default=50)
    list_parser.add_argument(
        "--refresh",
        action="store_true",
        help="Bypass the cache and fetch fresh data",
    )
    list_parser.add_argument(
        "--filter",
        action="append",
        default=None,
        metavar="KEY=VALUE",
        help="Server filter (repeatable)",
    )

    info_parser = servers_sub.add_parser("info", help="Show a server by id")
    info_parser.add_argument("server_id")

    a2s_parser = servers_sub.add_parser("a2s", help="Query server info via A2S")
    a2s_parser.add_argument("ip")
    a2s_parser.add_argument("port", type=int)


def _to_dict(server: Any) -> dict[str, Any]:
    if is_dataclass(server):
        return asdict(cast(Any, server))
    if isinstance(server, dict):
        return server
    return dict(vars(server))


def _parse_filters(raw: list[str] | None) -> dict[str, Any] | None:
    if not raw:
        return None
    filters: dict[str, Any] = {}
    for item in raw:
        key, sep, value = item.partition("=")
        if not sep:
            raise ValueError(f"invalid filter (expected KEY=VALUE): {item!r}")
        filters[key] = coerce_value(value)
    return filters


def run(ctx: ApplicationContext, args: argparse.Namespace) -> int:
    """Execute a ``servers`` subcommand."""
    source = ctx.get("server_source")

    if args.servers_action == "list":
        try:
            filters = _parse_filters(args.filter)
        except ValueError as exc:
            print(str(exc), file=sys.stderr)
            return 1
        pages = source.get_servers_paginated(
            filters=filters, force_refresh=args.refresh
        )
        first: list[Any] = next(pages, [])
        rows = [_to_dict(server) for server in first[: args.limit]]
        print_table(rows, ["name", "ip", "port", "id"])
        return 0

    if args.servers_action == "info":
        server = source.get_server_by_id(args.server_id)
        if server is None:
            print(f"server not found: {args.server_id}", file=sys.stderr)
            return 1
        print_json(_to_dict(server))
        return 0

    if args.servers_action == "a2s":
        a2s = ctx.get("a2s_query_service")
        info = run_async(lambda: a2s.get_server_info_async(args.ip, args.port))
        if info is None:
            print(f"no A2S response for {args.ip}:{args.port}", file=sys.stderr)
            return 1
        print_json(_to_dict(info))
        return 0

    return 1
