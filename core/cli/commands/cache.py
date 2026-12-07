"""``cache`` commands: clear/invalidate caches."""

from __future__ import annotations

import argparse
from typing import Any

from core.application_context import ApplicationContext
from core.i18n import _


def register(subparsers: Any) -> None:
    """Register the ``cache`` subcommands."""
    parser = subparsers.add_parser("cache", help="Clear or invalidate caches")
    cache_sub = parser.add_subparsers(dest="cache_action", required=True)

    clear_parser = cache_sub.add_parser("clear", help="Clear caches")
    clear_parser.add_argument(
        "--domain",
        action="append",
        default=None,
        help="Cache domain to invalidate (repeatable)",
    )


def run(ctx: ApplicationContext, args: argparse.Namespace) -> int:
    """Execute a ``cache`` subcommand."""
    if args.cache_action != "clear":
        return 1

    manager = ctx.get("cache_manager_service")
    manager.clear_timestamp_cache()

    mods_cache = ctx.get("mods_cache_service")
    domains = args.domain or [None]
    for domain in domains:
        mods_cache.invalidate_cache(domain)

    print(_("cache cleared"))
    return 0
