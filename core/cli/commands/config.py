"""``config`` commands: read/write user preferences."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any, cast

from core.application_context import ApplicationContext
from core.cli.coerce import CoerceKind, coerce_value
from core.cli.render import YELLOW, paint, print_json, print_table
from core.config.default_config import DefaultConfig
from core.i18n import _

_KNOWN_KEYS = frozenset(DefaultConfig.get_all_defaults())


def register(subparsers: Any) -> None:
    """Register the ``config`` subcommands."""
    parser = subparsers.add_parser("config", help=_("Read or write preferences"))
    config_sub = parser.add_subparsers(dest="config_action", required=True)

    list_parser = config_sub.add_parser("list", help=_("List all preferences"))
    list_parser.add_argument(
        "--filter",
        default=None,
        help=_("Only show keys starting with this prefix (case-insensitive)"),
    )
    list_parser.add_argument(
        "--user-only",
        action="store_true",
        help=_("Only show keys that differ from the default values"),
    )
    list_parser.add_argument(
        "--format",
        choices=("json", "table", "lines"),
        default="json",
        help=_("Output format (default: json)"),
    )

    get_parser = config_sub.add_parser("get", help=_("Get a preference value"))
    get_parser.add_argument("key")

    set_parser = config_sub.add_parser("set", help=_("Set a preference value"))
    set_parser.add_argument("key")
    set_parser.add_argument("value")
    set_parser.add_argument(
        "--type",
        choices=["auto", "str", "int", "float", "bool", "json"],
        default="auto",
        help=_("Value type (default: auto)"),
    )

    unset_parser = config_sub.add_parser("unset", help=_("Remove a preference"))
    unset_parser.add_argument("key")


def _warn_unknown_key(key: str) -> None:
    if key.upper() not in _KNOWN_KEYS:
        print(_("warning: unknown preference '{key}'").format(key=key), file=sys.stderr)


_VALUE_MAX_WIDTH = 72


def _display_value(value: Any) -> str:
    """Return a human-readable representation of a config value."""
    if isinstance(value, str):
        return value
    return json.dumps(value, ensure_ascii=False, default=str)


def _truncate(text: str, width: int = _VALUE_MAX_WIDTH) -> str:
    """Truncate ``text`` to ``width`` characters with an ellipsis."""
    if len(text) <= width:
        return text
    return text[: width - 3] + "..."


def _values_equal(left: Any, right: Any) -> bool:
    """Compare config values, treating ``Path`` and ``str`` forms as equal.

    Path defaults are ``Path`` objects while the same values reloaded
    from JSON are strings; a plain ``!=`` would report them modified.
    """
    if isinstance(left, Path) or isinstance(right, Path):
        return str(left) == str(right)
    return bool(left == right)


def _is_user_modified(key: str, value: Any, defaults: dict[str, Any]) -> bool:
    """Return True when ``value`` differs from the default for ``key``."""
    return key not in defaults or not _values_equal(defaults[key], value)


def _modified_marker(key: str, value: Any, defaults: dict[str, Any]) -> str:
    """Return a ``*`` marker (colored on TTY) for user-modified keys."""
    if not _is_user_modified(key, value, defaults):
        return ""
    return paint("*", YELLOW)


def _filter_config(
    config: dict[str, Any],
    filter_prefix: str | None,
    user_only: bool,
) -> dict[str, Any]:
    """Filter configuration keys by prefix and/or user-modified status."""
    result: dict[str, Any] = {}
    defaults: dict[str, Any] = {}
    if user_only:
        defaults = DefaultConfig.get_all_defaults()

    for key, value in config.items():
        if filter_prefix is not None and not key.upper().startswith(
            filter_prefix.upper()
        ):
            continue
        if user_only and not _is_user_modified(key, value, defaults):
            continue
        result[key] = value
    return result


def run(ctx: ApplicationContext, args: argparse.Namespace) -> int:
    """Execute a ``config`` subcommand."""
    prefs = ctx.get("preferences_controller")
    if prefs is None:
        print(_("preferences controller not available"), file=sys.stderr)
        return 1
    config = prefs.get_config()

    if args.config_action == "list":
        filtered = _filter_config(config, args.filter, args.user_only)
        defaults = DefaultConfig.get_all_defaults()
        if args.format == "table":
            rows = [
                {
                    "key": k + _modified_marker(k, v, defaults),
                    "value": _truncate(_display_value(v)),
                }
                for k, v in sorted(filtered.items())
            ]
            print_table(rows, ["key", "value"], no_header=False)
        elif args.format == "lines":
            for key, value in sorted(filtered.items()):
                print(
                    f"{key}{_modified_marker(key, value, defaults)}"
                    f"={_display_value(value)}"
                )
        else:
            print_json(filtered)
        return 0

    if args.config_action == "get":
        # Absent keys are an error (like ``unset``), so scripts can tell
        # "not set anywhere" apart from a stored null value. Keys are
        # stored uppercase (the controller normalizes get/set/unset).
        if args.key.upper() not in config:
            print(_("{key} is not set").format(key=args.key), file=sys.stderr)
            return 1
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
        if not prefs.save_config():
            print(
                _("failed to save {key}").format(key=args.key),
                file=sys.stderr,
            )
            return 1
        print(_("{key} = {value}").format(key=args.key, value=value))
        return 0

    if args.config_action == "unset":
        if not prefs.unset(args.key):
            print(_("{key} is not set").format(key=args.key), file=sys.stderr)
            return 1
        if not prefs.save_config():
            print(
                _("failed to save {key}").format(key=args.key),
                file=sys.stderr,
            )
            return 1
        print(_("{key} removed").format(key=args.key))
        return 0

    return 1
