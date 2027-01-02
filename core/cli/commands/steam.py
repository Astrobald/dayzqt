"""``steam`` commands: inspect Steam integration."""

from __future__ import annotations

import argparse
import sys
from asyncio import iscoroutine
from pathlib import Path
from typing import Any

from core.application_context import ApplicationContext
from core.cli.async_util import run as run_async
from core.i18n import _
from core.types.ownership_status import OwnershipStatus


def register(subparsers: Any) -> None:
    """Register the ``steam`` subcommands."""
    parser = subparsers.add_parser("steam", help=_("Inspect Steam integration"))
    steam_sub = parser.add_subparsers(dest="steam_action", required=True)

    steam_sub.add_parser("status", help=_("Check whether Steam is running"))

    verify_parser = steam_sub.add_parser(
        "verify-ownership", help=_("Verify DayZ ownership for a Steam ID")
    )
    verify_parser.add_argument(
        "steam_id", nargs="?", default=None, help=_("Steam ID (default: preference)")
    )

    options_parser = steam_sub.add_parser(
        "launch-options", help=_("Read or write Steam launch options")
    )
    options_sub = options_parser.add_subparsers(dest="options_action", required=True)
    options_sub.add_parser("get", help=_("Read launch options"))
    set_parser = options_sub.add_parser("set", help=_("Write launch options"))
    set_parser.add_argument("value", help=_("Launch options string"))


def _steam_path(ctx: ApplicationContext) -> Path | None:
    """Return the configured Steam path, falling back to auto-detection.

    Mirrors ``doctor``: the ``STEAM_PATH`` preference wins when it points
    at an existing directory, otherwise the integration service resolver
    is consulted so an auto-detectable install works without a stale or
    missing preference.
    """
    raw = ctx.get("preferences_controller").get("STEAM_PATH", "")
    if raw is not None and not isinstance(raw, str):
        # A preference stored with the wrong type (e.g. via
        # ``config set STEAM_PATH 123 --type int``) must not crash Path().
        raw = str(raw)
    if raw and Path(raw).is_dir():
        return Path(raw)
    try:
        steam = ctx.get("steam_integration_service")
        resolved = steam.find_steam_path()
        if iscoroutine(resolved):
            resolved = run_async(lambda: resolved)
        if resolved and Path(resolved).is_dir():
            return Path(resolved)
    except (AttributeError, KeyError, OSError, RuntimeError, TypeError, ValueError):
        pass
    return Path(raw) if raw else None


def run(ctx: ApplicationContext, args: argparse.Namespace) -> int:
    """Execute a ``steam`` subcommand."""
    if args.steam_action == "status":
        steam = ctx.get("steam_integration_service")
        if steam is None:
            print(_("steam integration service not available"), file=sys.stderr)
            return 1
        running = run_async(steam.is_steam_running)
        print(_("running") if running else _("stopped"))
        # Stopped is a failed health probe, so scripts can gate on it
        # the same way they do on ``doctor``.
        return 0 if running else 1

    if args.steam_action == "verify-ownership":
        steam_id = args.steam_id or ctx.get("preferences_controller").get(
            "USER_STEAM_ID", ""
        )
        if not steam_id:
            print(_("no Steam ID provided or configured"), file=sys.stderr)
            return 1
        verifier = ctx.get("steam_ownership_verifier")
        if verifier is None:
            print(_("steam ownership verifier not available"), file=sys.stderr)
            return 1
        status = run_async(lambda: verifier.verify_dayz_ownership(str(steam_id)))
        print(str(status))
        return 0 if status == OwnershipStatus.OWNED else 1

    if args.steam_action == "launch-options":
        service = ctx.get("steam_launch_options_service")
        steam_path = _steam_path(ctx)
        if steam_path is None:
            print(_("STEAM_PATH not configured"), file=sys.stderr)
            return 1
        if service is None:
            print(_("steam launch options service not available"), file=sys.stderr)
            return 1
        if args.options_action == "get":
            value = service.read_launch_options(steam_path)
            if value is None:
                print(
                    _("could not read launch options (Steam path not found?)"),
                    file=sys.stderr,
                )
                return 1
            print(value)
            return 0
        if args.options_action == "set":
            ok = service.write_launch_options(steam_path, args.value)
            print(
                _("written") if ok else _("failed"),
                file=sys.stdout if ok else sys.stderr,
            )
            return 0 if ok else 1

    return 1
