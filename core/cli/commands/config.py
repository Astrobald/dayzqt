"""``config`` commands: read/write user preferences."""

from __future__ import annotations

import argparse
import json
import sys
from typing import Any, cast, get_type_hints

from core.application_context import ApplicationContext
from core.cli.coerce import CoerceKind, coerce_value
from core.cli.render import print_json
from core.config.default_config import DefaultConfigDict
from core.i18n import _

_KNOWN_KEYS = frozenset(get_type_hints(DefaultConfigDict))


def register(subparsers: Any) -> None:
    """Register the ``config`` subcommands."""
    parser = subparsers.add_parser("config", help="Read or write preferences")
    config_sub = parser.add_subparsers(dest="config_action", required=True)

    config_sub.add_parser("list", help="List all preferences")

    get_parser = config_sub.add_parser("get", help="Get a preference value")
    get_parser.add_argument("key")

    set_parser = config_sub.add_parser("set", help="Set a preference value")
    set_parser.add_argument("key")
    set_parser.add_argument("value")
    set_parser.add_argument(
        "--type",
        choices=["auto", "str", "int", "float", "bool", "json"],
        default="auto",
        help="Value type (default: auto)",
    )

    unset_parser = config_sub.add_parser("unset", help="Remove a preference")
    unset_parser.add_argument("key")


def _warn_unknown_key(key: str) -> None:
    if key.upper() not in _KNOWN_KEYS:
        print(_("warning: unknown preference '{key}'").format(key=key), file=sys.stderr)


def run(ctx: ApplicationContext, args: argparse.Namespace) -> int:
    """Execute a ``config`` subcommand."""
    prefs = ctx.get("preferences_controller")

    if args.config_action == "list":
        print_json(prefs.get_config())
        return 0

    if args.config_action == "get":
        print_json(prefs.get(args.key))
        return 0

    if args.config_action == "set":
        try:
            value = coerce_value(args.value, cast(CoerceKind, args.type))
        except (ValueError, json.JSONDecodeError) as exc:
            print(_("invalid value: {error}").format(error=exc), file=sys.stderr)
            return 1
        _warn_unknown_key(args.key)
        prefs.set(args.key, value)
        prefs.save_config()
        print(_("{key} = {value}").format(key=args.key, value=value))
        return 0

    if args.config_action == "unset":
        if not prefs.unset(args.key):
            print(_("{key} is not set").format(key=args.key), file=sys.stderr)
            return 1
        prefs.save_config()
        print(_("{key} removed").format(key=args.key))
        return 0

    return 1
