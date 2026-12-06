"""CLI entry point and dispatcher."""

from __future__ import annotations

import argparse
import logging
import sys
from collections.abc import Callable, Sequence
from types import ModuleType
from typing import cast

from core.application_context import ApplicationContext
from core.async_runtime import async_runtime
from core.cli import render
from core.cli.commands import (
    cache,
    config,
    favorites,
    launch,
    mods,
    servers,
    services,
    steam,
)
from core.cli.context import create_cli_context

_COMMAND_MODULES: list[ModuleType] = [
    config,
    favorites,
    cache,
    services,
    servers,
    steam,
    mods,
    launch,
]


def _version() -> str:
    from importlib.metadata import PackageNotFoundError, version

    try:
        return version("dayzqt")
    except PackageNotFoundError:
        return "unknown"


def command_names() -> list[str]:
    """Return the registered top-level command names."""
    return [module.__name__.rsplit(".", 1)[-1] for module in _COMMAND_MODULES]


def looks_like_cli_invocation(argv: Sequence[str]) -> bool:
    """Return True when ``argv`` starts with a registered CLI command.

    Used by the entry point to route ``dayzqt servers list``-style
    invocations to the CLI frontend when none was explicitly chosen.
    Flags are skipped; only the first positional argument is inspected.
    """
    positionals = [arg for arg in argv if not arg.startswith("-")]
    return bool(positionals) and positionals[0] in command_names()


def build_parser() -> argparse.ArgumentParser:
    """Build the top-level argument parser."""
    parser = argparse.ArgumentParser(
        prog="dayzqt",
        description="DayZQt - DayZ Server Browser and Mod Manager (CLI)",
        epilog="Global options (--json, -v/--verbose) must be placed "
        "before the subcommand.",
    )
    parser.add_argument(
        "--version",
        action="version",
        version=f"dayzqt {_version()}",
    )
    parser.add_argument(
        "--json",
        action="store_true",
        help="Emit machine-readable JSON output",
    )
    parser.add_argument(
        "-v",
        "--verbose",
        action="store_true",
        help="Enable debug logging",
    )
    subparsers = parser.add_subparsers(dest="command", required=True)
    for module in _COMMAND_MODULES:
        module.register(subparsers)
    return parser


def _dispatch(ctx: ApplicationContext, args: argparse.Namespace) -> int:
    for module in _COMMAND_MODULES:
        if module.__name__.rsplit(".", 1)[-1] == args.command:
            run = cast(
                Callable[[ApplicationContext, argparse.Namespace], int], module.run
            )
            return run(ctx, args)
    return 1


def main(argv: Sequence[str] | None = None) -> int:
    """Run the CLI.

    Args:
        argv: Optional argument vector (defaults to ``sys.argv[1:]``).

    Returns:
        Process exit code.

    """
    parser = build_parser()
    args = parser.parse_args(argv)

    logging.basicConfig(
        level=logging.DEBUG if args.verbose else logging.WARNING,
        format="%(levelname)s %(name)s: %(message)s",
    )
    render.set_json(args.json)

    ctx = create_cli_context()
    try:
        return _dispatch(ctx, args)
    finally:
        if async_runtime.is_running():
            async_runtime.stop()


if __name__ == "__main__":  # pragma: no cover
    sys.exit(main())
