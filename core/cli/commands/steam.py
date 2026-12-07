"""``steam`` commands: inspect Steam integration."""

from __future__ import annotations

import argparse
import sys
from pathlib import Path
from typing import Any

from core.application_context import ApplicationContext
from core.cli.async_util import run as run_async
from core.i18n import _


def register(subparsers: Any) -> None:
    """Register the ``steam`` subcommands."""
    parser = subparsers.add_parser("steam", help="Inspect Steam integration")
    steam_sub = parser.add_subparsers(dest="steam_action", required=True)

    steam_sub.add_parser("status", help="Check whether Steam is running")

    verify_parser = steam_sub.add_parser(
        "verify-ownership", help="Verify DayZ ownership for a Steam ID"
    )
    verify_parser.add_argument(
        "steam_id", nargs="?", default=None, help="Steam ID (default: preference)"
    )

    options_parser = steam_sub.add_parser(
        "launch-options", help="Read or write Steam launch options"
    )
    options_sub = options_parser.add_subparsers(dest="options_action", required=True)
    options_sub.add_parser("get", help="Read launch options")
    set_parser = options_sub.add_parser("set", help="Write launch options")
    set_parser.add_argument("value", help="Launch options string")


def _steam_path(ctx: ApplicationContext) -> Path | None:
    raw = ctx.get("preferences_controller").get("STEAM_PATH", "")
    return Path(raw) if raw else None


def run(ctx: ApplicationContext, args: argparse.Namespace) -> int:
    """Execute a ``steam`` subcommand."""
    if args.steam_action == "status":
        steam = ctx.get("steam_integration_service")
        running = run_async(steam.is_steam_running)
        print(_("running") if running else _("stopped"))
        return 0

    if args.steam_action == "verify-ownership":
        steam_id = args.steam_id or ctx.get("preferences_controller").get(
            "STEAM_ID", ""
        )
        if not steam_id:
            print(_("no Steam ID provided or configured"), file=sys.stderr)
            return 1
        verifier = ctx.get("steam_ownership_verifier")
        status = run_async(lambda: verifier.verify_dayz_ownership(str(steam_id)))
        print(str(status))
        return 0 if str(status) == "OWNED" else 1

    if args.steam_action == "launch-options":
        service = ctx.get("steam_launch_options_service")
        steam_path = _steam_path(ctx)
        if steam_path is None:
            print("STEAM_PATH not configured", file=sys.stderr)
            return 1
        if args.options_action == "get":
            value = service.read_launch_options(steam_path)
            print(value if value is not None else "")
            return 0
        if args.options_action == "set":
            ok = service.write_launch_options(steam_path, args.value)
            print(
                _("written") if ok else _("failed"),
                file=sys.stdout if ok else sys.stderr,
            )
            return 0 if ok else 1

    return 1
