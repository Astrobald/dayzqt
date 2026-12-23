"""``cache`` commands: clear/invalidate caches."""

from __future__ import annotations

import argparse
import sys
from typing import Any

from core.application_context import ApplicationContext
from core.i18n import _

# Domains with an actual effect in ``ModsCacheService.invalidate_cache``;
# any other value is a no-op there, so reject it here instead of
# reporting a successful clear that cleared nothing.
_VALID_DOMAINS = frozenset({"mods", "mod_cache", "all"})


def register(subparsers: Any) -> None:
    """Register the ``cache`` subcommands."""
    parser = subparsers.add_parser("cache", help=_("Clear or invalidate caches"))
    cache_sub = parser.add_subparsers(dest="cache_action", required=True)

    clear_parser = cache_sub.add_parser("clear", help=_("Clear caches"))
    clear_parser.add_argument(
        "--domain",
        action="append",
        default=None,
        help=_("Cache domain to invalidate (repeatable)"),
    )


def run(ctx: ApplicationContext, args: argparse.Namespace) -> int:
    """Execute a ``cache`` subcommand."""
    if args.cache_action != "clear":
        return 1

    domains = args.domain or [None]
    for domain in domains:
        if domain is not None and domain not in _VALID_DOMAINS:
            print(
                _(
                    "unknown cache domain '{domain}' (valid: mods, mod_cache, all)"
                ).format(domain=domain),
                file=sys.stderr,
            )
            return 1

    manager = ctx.get("cache_manager_service")
    if manager is None:
        print(_("cache manager service not available"), file=sys.stderr)
        return 1
    if not manager.clear_timestamp_cache():
        print(_("failed to clear timestamp cache"), file=sys.stderr)
        return 1

    mods_cache = ctx.get("mods_cache_service")
    if mods_cache is None:
        print(_("mods cache service not available"), file=sys.stderr)
        return 1
    for domain in domains:
        if not mods_cache.invalidate_cache(domain):
            print(
                _("failed to invalidate cache domain '{domain}'").format(
                    domain=domain or "all"
                ),
                file=sys.stderr,
            )
            return 1

    print(_("cache cleared"))
    return 0
