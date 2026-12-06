"""``launch`` command: launch the game on a server."""

from __future__ import annotations

import argparse
import sys
from typing import Any

from core.application_context import ApplicationContext
from core.cli.async_util import run as run_async


def register(subparsers: Any) -> None:
    """Register the ``launch`` subcommands."""
    parser = subparsers.add_parser("launch", help="Launch the game on a server")
    parser.add_argument("server", help="Server id or ip:port")
    parser.add_argument(
        "--force-mod-validation",
        action="store_true",
        help="Force mod validation before launch",
    )


def _resolve_server(ctx: ApplicationContext, ref: str) -> dict[str, Any] | None:
    controller = ctx.get("launcher_controller")
    resolved: dict[str, Any] | None
    if ":" in ref:
        ip, _, port = ref.rpartition(":")
        resolved = controller.find_server_by_ip_port(ip, int(port))
    else:
        resolved = controller.find_server_by_id(ref)
    return resolved


def run(ctx: ApplicationContext, args: argparse.Namespace) -> int:
    """Execute the ``launch`` command."""
    server_data = _resolve_server(ctx, args.server)
    if server_data is None:
        print(f"server not found: {args.server}", file=sys.stderr)
        return 1

    controller = ctx.get("launcher_controller")

    def progress(message: str, percent: int) -> None:
        print(f"[{percent}%] {message}")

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
