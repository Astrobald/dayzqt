"""``services`` command: inspect the application context."""

from __future__ import annotations

import argparse
from typing import Any

from core.application_context import ApplicationContext
from core.cli.render import json_enabled, print_json
from core.i18n import _


def register(subparsers: Any) -> None:
    """Register the ``services`` subcommands."""
    parser = subparsers.add_parser("services", help=_("Inspect registered services"))
    parser.add_argument(
        "--initialized",
        action="store_true",
        help=_("Only show services already instantiated"),
    )


def run(ctx: ApplicationContext, args: argparse.Namespace) -> int:
    """Execute the ``services`` command."""
    names = sorted(ctx.get_service_names())
    if args.initialized:
        names = [name for name in names if ctx.get_initialized(name) is not None]
    if json_enabled():
        print_json(names)
        return 0
    for name in names:
        print(name)
    return 0
