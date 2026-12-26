"""``launch`` command: launch the game on a server."""

from __future__ import annotations

import argparse
import sys
from typing import Any

from core.application_context import ApplicationContext
from core.cli.commands.servers import (
    _launch_resolved_server,
    is_rank_ref,
    resolve_server_ref,
)
from core.i18n import _


def _add_launch_args(parser: Any) -> None:
    """Add the shared arguments of the ``launch``/``connect`` commands."""
    parser.add_argument(
        "server",
        help=_("Server id, ip:port or rank in the default 'servers list' view"),
    )
    parser.add_argument(
        "--force-mod-validation",
        action="store_true",
        help=_("Force mod validation before launch"),
    )
    parser.add_argument(
        "--add-favorite",
        action="store_true",
        help=_("Add the server to favorites without asking"),
    )
    parser.add_argument(
        "-y",
        "--yes",
        action="store_true",
        help=_("Assume yes to prompts (add the server to favorites without asking)"),
    )


def register(subparsers: Any) -> None:
    """Register the ``launch`` and ``connect`` commands."""
    parser = subparsers.add_parser("launch", help=_("Launch the game on a server"))
    _add_launch_args(parser)
    connect_parser = subparsers.add_parser("connect", help=_("Alias for 'launch'"))
    _add_launch_args(connect_parser)


def run(ctx: ApplicationContext, args: argparse.Namespace) -> int:
    """Execute the ``launch`` command."""
    controller = ctx.get("launcher_controller")
    if controller is None:
        print(_("launcher controller not available"), file=sys.stderr)
        return 1
    source = ctx.get("server_source")
    server_data = resolve_server_ref(ctx, source, controller, args.server)
    if server_data is None:
        if is_rank_ref(args.server):
            print(
                _(
                    "no server at rank {rank} or with id {rank} "
                    "(see 'servers list' for the current ranking)"
                ).format(rank=args.server),
                file=sys.stderr,
            )
        else:
            print(
                _(
                    "server not found: {server} "
                    "(use a server id, ip:port or rank — see 'servers list')"
                ).format(server=args.server),
                file=sys.stderr,
            )
        return 1

    return _launch_resolved_server(
        ctx,
        server_data,
        add_favorite=args.add_favorite,
        yes=args.yes,
        force_mod_validation=args.force_mod_validation,
    )
