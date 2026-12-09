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
    completion,
    config,
    doctor,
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
    doctor,
    services,
    servers,
    steam,
    mods,
    launch,
    completion,
]

# Top-level command aliases resolved before dispatch.
_COMMAND_ALIASES: dict[str, str] = {"connect": "launch"}

# Short single-character or short aliases for common commands.
_COMMAND_SHORT_ALIASES: dict[str, str] = {
    "s": "servers",
    "m": "mods",
    "l": "launch",
    "c": "config",
    "f": "favorites",
    "ca": "cache",
    "sv": "services",
    "st": "steam",
    "d": "doctor",
}


def _canonical_command(name: str) -> str:
    """Resolve a command or alias to its canonical command name."""
    return _COMMAND_ALIASES.get(name) or _COMMAND_SHORT_ALIASES.get(name, name)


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
    Flags are skipped, including the value of valued flags such as
    ``--log-file``; only the first positional argument is inspected.
    """
    valued_flags = {"--log-file", "--frontend"}
    positionals: list[str] = []
    skip_next = False
    for arg in argv:
        if skip_next:
            skip_next = False
            continue
        if arg in valued_flags:
            skip_next = True
            continue
        if not arg.startswith("-"):
            positionals.append(arg)
    all_names = (
        set(command_names()) | set(_COMMAND_ALIASES) | set(_COMMAND_SHORT_ALIASES)
    )
    return bool(positionals) and positionals[0] in all_names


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
        if module.__name__.rsplit(".", 1)[-1] == _canonical_command(args.command):
            run = cast(
                Callable[[ApplicationContext, argparse.Namespace], int], module.run
            )
            return run(ctx, args)
    return 1


def _aclose_network_clients(ctx: ApplicationContext) -> None:
    """Close shared aiohttp sessions before the runtime loop stops."""
    if not async_runtime.is_running():
        return
    for service_name, method_name in (
        ("steam_user_api_client", "shutdown"),
        ("async_http_client", "close"),
        ("battlemetrics_api_client", "close"),
    ):
        service = ctx.get_initialized(service_name)
        close = getattr(service, method_name, None) if service is not None else None
        if not callable(close):
            continue
        try:
            async_runtime.submit_coroutine(close()).result(timeout=5.0)
        except Exception as e:  # best-effort cleanup
            logging.getLogger(__name__).debug("Failed to close %s: %s", service_name, e)


def main(argv: Sequence[str] | None = None) -> int:
    """Run the CLI.

    Args:
        argv: Optional argument vector (defaults to ``sys.argv[1:]``).

    Returns:
        Process exit code.

    """
    parser = build_parser()
    if argv is None:
        argv = sys.argv[1:]
    argv = list(argv)
    # Resolve short aliases (e.g. "s" -> "servers") before argparse parses,
    # since argparse validates subcommand choices against registered names.
    for index, arg in enumerate(argv):
        if not arg.startswith("-"):
            if arg in _COMMAND_SHORT_ALIASES:
                argv[index] = _COMMAND_SHORT_ALIASES[arg]
            break
    args = parser.parse_args(argv)

    logging.basicConfig(
        level=logging.DEBUG if args.verbose else logging.WARNING,
        format="%(levelname)s %(name)s: %(message)s",
    )
    render.set_json(args.json)

    ctx = create_cli_context()
    try:
        return _dispatch(ctx, args)
    except KeyboardInterrupt:
        print("Interrupted by user.", file=sys.stderr)
        return 130
    finally:
        _aclose_network_clients(ctx)
        if async_runtime.is_running():
            async_runtime.stop()


if __name__ == "__main__":  # pragma: no cover
    sys.exit(main())
