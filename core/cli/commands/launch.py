"""``launch`` command: launch the game on a server."""

from __future__ import annotations

import argparse
import sys
from typing import Any

from core.application_context import ApplicationContext
from core.cli.async_util import run as run_async
from core.cli.commands.servers import is_rank_ref, resolve_by_rank
from core.cli.favorite_prompt import maybe_prompt_add_favorite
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


def _resolve_server(ctx: ApplicationContext, ref: str) -> dict[str, Any] | None:
    controller = ctx.get("launcher_controller")
    if is_rank_ref(ref):
        source = ctx.get("server_source")
        if source is not None:
            by_rank = resolve_by_rank(source, int(ref))
            if by_rank is not None:
                return by_rank
        # Numeric ids (e.g. BattleMetrics) fall back to an id lookup so a
        # bare id copied from ``servers list`` JSON stays launchable.
        return controller.find_server_by_id(ref) if controller is not None else None
    resolved: dict[str, Any] | None
    if ":" in ref:
        ip, _, port = ref.rpartition(":")
        try:
            port_int = int(port)
        except ValueError:
            return None
        resolved = controller.find_server_by_ip_port(ip, port_int)
    else:
        resolved = controller.find_server_by_id(ref)
    return resolved


def _has_mod_info(server_data: dict[str, Any]) -> bool:
    """Return True when the server record already carries mod information."""
    details = server_data.get("details")
    if isinstance(details, dict) and isinstance(details.get("modIds"), list):
        return True
    return bool(server_data.get("mods")) or "final_mod_ids" in server_data


def _enrich_server_mods(ctx: ApplicationContext, server_data: dict[str, Any]) -> None:
    """Populate ``details.modIds`` via an A2S query when missing.

    Server lists carry no mod data; without this the launch validator
    falls back to a vanilla launch on modded servers.
    """
    if _has_mod_info(server_data) or not ctx.has_service("a2s_query_service"):
        return
    ip = server_data.get("ip")
    port = server_data.get("port")
    if not ip or not port:
        return
    try:
        port_int = int(port)
    except (TypeError, ValueError):
        return
    query_port_raw = server_data.get("portQuery") or port_int
    try:
        query_port = int(query_port_raw)
    except (TypeError, ValueError):
        query_port = port_int

    print(_("Querying server mods via A2S..."))
    a2s = ctx.get("a2s_query_service")
    mods_list, _info, _source = a2s.get_full_server_data(
        str(ip),
        port_int,
        query_port,
        server_name=server_data.get("name"),
    )
    if mods_list is None:
        print(
            _("warning: could not query server mods; launching without a mod list"),
            file=sys.stderr,
        )
        return
    workshop_ids = [
        str(mod.workshop_id) for mod in mods_list if getattr(mod, "workshop_id", 0)
    ]
    details = server_data.setdefault("details", {})
    details["modIds"] = workshop_ids
    if workshop_ids:
        server_data["mods"] = workshop_ids
    else:
        server_data.pop("mods", None)
    print(_("Server requires {count} mod(s)").format(count=len(workshop_ids)))


def run(ctx: ApplicationContext, args: argparse.Namespace) -> int:
    """Execute the ``launch`` command."""
    controller = ctx.get("launcher_controller")
    if controller is None:
        print(_("launcher controller not available"), file=sys.stderr)
        return 1
    server_data = _resolve_server(ctx, args.server)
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

    # Copy the record: enrichment may add mod information to the
    # resolved server, and the source's cached record must not be
    # polluted with unconfirmed mods.
    server_data = dict(server_data)
    if isinstance(server_data.get("details"), dict):
        server_data["details"] = dict(server_data["details"])
    _enrich_server_mods(ctx, server_data)
    maybe_prompt_add_favorite(ctx, server_data, force=args.add_favorite or args.yes)

    def progress(message: str, percent: int) -> None:
        sys.stdout.write(f"\r[{percent}%] {message}")
        sys.stdout.flush()

    def status(message: str) -> None:
        print(message)

    result = run_async(
        lambda: controller.launch_game(
            server_data,
            force_mod_validation=args.force_mod_validation,
            progress_callback=progress,
            status_callback=status,
        )
    )

    print(getattr(result, "message", result))
    return 0 if getattr(result, "success", False) else 1
