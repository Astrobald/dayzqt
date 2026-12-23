"""``favorites`` commands: manage favorite servers."""

from __future__ import annotations

import argparse
import sys
from typing import Any

from core.application_context import ApplicationContext
from core.cli.render import print_table
from core.i18n import _


def register(subparsers: Any) -> None:
    """Register the ``favorites`` subcommands."""
    parser = subparsers.add_parser("favorites", help=_("Manage favorite servers"))
    fav_sub = parser.add_subparsers(dest="favorites_action", required=True)

    fav_sub.add_parser("list", help=_("List favorite servers"))

    add_parser = fav_sub.add_parser("add", help=_("Add a favorite server"))
    add_parser.add_argument("ip", help=_("Server IP address"))
    add_parser.add_argument("port", type=int, help=_("Server port"))
    add_parser.add_argument("--name", default=None, help=_("Optional display name"))

    remove_parser = fav_sub.add_parser("remove", help=_("Remove a favorite by id"))
    remove_parser.add_argument("server_id")


def run(ctx: ApplicationContext, args: argparse.Namespace) -> int:
    """Execute a ``favorites`` subcommand."""
    manager = ctx.get("server_manager_service")
    if manager is None:
        print(_("server manager service not available"), file=sys.stderr)
        return 1

    if args.favorites_action == "list":
        rows = manager.get_favorite_servers()
        print_table(rows, ["name", "ip", "port", "id"])
        return 0

    if args.favorites_action == "add":
        server_data: dict[str, Any] = {"ip": args.ip, "port": args.port}
        if args.name:
            server_data["name"] = args.name
        ok = manager.add_favorite_server(server_data)
        print(_("added") if ok else _("failed"), file=sys.stdout if ok else sys.stderr)
        return 0 if ok else 1

    if args.favorites_action == "remove":
        if manager.get_favorite_server_by_canonical_id(args.server_id) is None:
            print(
                _("favorite not found: {server_id}").format(server_id=args.server_id),
                file=sys.stderr,
            )
            return 1
        if not manager.remove_favorite_server_by_id(args.server_id):
            print(
                _("failed to remove {server_id}").format(server_id=args.server_id),
                file=sys.stderr,
            )
            return 1
        print(_("removed {server_id}").format(server_id=args.server_id))
        return 0

    return 1
