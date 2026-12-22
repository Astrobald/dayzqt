"""``doctor`` command: environment diagnostic for DayZQt."""

from __future__ import annotations

import argparse
from asyncio import iscoroutine
from collections.abc import Callable
from typing import Any

from core.application_context import ApplicationContext
from core.cli.async_util import run as run_async
from core.cli.render import print_json, print_table
from core.i18n import _
from core.types.ownership_status import OwnershipStatus

_OK = "\u2705"
_WARN = "\u26a0"
_ERROR = "\u2717"
_SKIP = "\u2014"  # —


def _resolve(callable_: Callable[[], Any]) -> Any:
    """Call ``callable_`` and await the result if it is a coroutine."""
    result = callable_()
    if iscoroutine(result):
        return run_async(lambda: result)
    return result


def _check_steam_executable(ctx: ApplicationContext) -> dict[str, Any]:
    """Check that the Steam executable can be found."""
    try:
        finder = ctx.get("steam_executable_finder")
        exe = _resolve(finder.find_steam_executable)
        if exe:
            return {"ok": True, "message": f"Steam executable found: {exe}"}
        return {
            "ok": False,
            "message": "Steam executable not found on this system",
            "fix": "Install Steam or configure the Steam executable path in Settings",
        }
    except Exception as exc:  # pylint: disable=broad-exception-caught
        return {"ok": False, "message": f"could not check: {exc}"}


def _check_steam_running(ctx: ApplicationContext) -> dict[str, Any]:
    """Check whether the Steam client process is running."""
    try:
        finder = ctx.get("steam_executable_finder")
        running = _resolve(finder.is_steam_running)
        if running:
            return {"ok": True, "message": "Steam client is running"}
        return {
            "ok": False,
            "message": "Steam client is not running",
            "fix": "Start the Steam client",
        }
    except Exception as exc:  # pylint: disable=broad-exception-caught
        return {"ok": False, "message": f"could not check: {exc}"}


def _check_steam_path(ctx: ApplicationContext) -> dict[str, Any]:
    """Check that the Steam installation path can be resolved."""
    try:
        steam = ctx.get("steam_integration_service")
        path = _resolve(steam.find_steam_path)
        if path:
            return {"ok": True, "message": f"Steam path: {path}"}
        return {
            "ok": False,
            "message": "Steam installation path not found",
            "fix": "Point Steam integration to your Steam installation folder",
        }
    except Exception as exc:  # pylint: disable=broad-exception-caught
        return {"ok": False, "message": f"could not check: {exc}"}


def _check_steam_libraries(ctx: ApplicationContext) -> dict[str, Any]:
    """Check that Steam library folders are discoverable."""
    try:
        steam = ctx.get("steam_integration_service")
        paths = _resolve(steam.get_steam_library_paths)
        if paths:
            return {"ok": True, "message": f"{len(paths)} library folder(s)"}
        return {
            "ok": False,
            "message": "no Steam library folders found",
            "fix": "Add Steam library folders in Settings > Steam",
        }
    except Exception as exc:  # pylint: disable=broad-exception-caught
        return {"ok": False, "message": f"could not check: {exc}"}


def _check_dayz_path(ctx: ApplicationContext) -> dict[str, Any]:
    """Check that the DayZ installation path can be resolved."""
    try:
        steam = ctx.get("steam_integration_service")
        libraries = _resolve(steam.get_steam_library_paths) or []
        dayz_path = _resolve(lambda: steam.find_dayz_game_path(libraries))
        if dayz_path:
            return {"ok": True, "message": f"DayZ path: {dayz_path}"}
        return {
            "ok": False,
            "message": "DayZ installation not found",
            "fix": "Install DayZ via Steam or add a library folder containing DayZ",
        }
    except Exception as exc:  # pylint: disable=broad-exception-caught
        return {"ok": False, "message": f"could not check: {exc}"}


def _check_dayz_prerequisites(ctx: ApplicationContext) -> dict[str, Any]:
    """Check DayZ installation prerequisites."""
    try:
        steam = ctx.get("steam_integration_service")
        libraries = _resolve(steam.get_steam_library_paths) or []
        dayz_path = _resolve(lambda: steam.find_dayz_game_path(libraries))
        if not dayz_path:
            return {"ok": False, "skip": True, "message": "DayZ path not found"}
        validation = _resolve(lambda: steam.validate_dayz_prerequisites(dayz_path))
        if isinstance(validation, dict) and validation.get("valid"):
            return {"ok": True, "message": "DayZ prerequisites valid"}
        errors = validation.get("errors", []) if isinstance(validation, dict) else []
        detail = "; ".join(errors) if errors else "prerequisites not met"
        return {
            "ok": False,
            "message": f"DayZ prerequisites failed: {detail}",
            "fix": "Verify DayZ game files via Steam",
        }
    except Exception as exc:  # pylint: disable=broad-exception-caught
        return {"ok": False, "message": f"could not check: {exc}"}


def _check_dayz_owned(ctx: ApplicationContext) -> dict[str, Any]:
    """Check whether DayZ is owned by the configured Steam account."""
    try:
        prefs = ctx.get("preferences_controller")
        steam_id = prefs.get("USER_STEAM_ID", "")
        if not steam_id:
            return {
                "ok": False,
                "skip": True,
                "message": "no USER_STEAM_ID configured",
                "fix": "Set your Steam ID in Settings > Account",
            }
        verifier = ctx.get("steam_ownership_verifier")
        status = _resolve(lambda: verifier.verify_dayz_ownership(str(steam_id)))
        if status == OwnershipStatus.OWNED:
            return {"ok": True, "message": "DayZ owned on this Steam account"}
        return {
            "ok": False,
            "message": f"DayZ ownership: {status}",
            "fix": "Purchase DayZ on Steam",
        }
    except Exception as exc:  # pylint: disable=broad-exception-caught
        return {"ok": False, "message": f"could not check: {exc}"}


def _check_steam_api_key(ctx: ApplicationContext) -> dict[str, Any]:
    """Check that a Steam Web API key is configured."""
    try:
        prefs = ctx.get("preferences_controller")
        api_key = prefs.get("STEAM_API_KEY", "")
        if api_key:
            return {"ok": True, "message": "Steam API key configured"}
        return {
            "ok": False,
            "message": "STEAM_API_KEY not configured in preferences",
            "fix": "Add a Steam Web API key in Settings > API",
        }
    except Exception as exc:  # pylint: disable=broad-exception-caught
        return {"ok": False, "message": f"could not check: {exc}"}


def _check_servers_cache(ctx: ApplicationContext) -> dict[str, Any]:
    """Check that the servers cache service is reachable."""
    try:
        source = ctx.get("server_source")
        pages = source.get_servers_paginated()
        count = 0
        for page in pages:
            count += len(page)
            if count >= 5:
                break
        if count > 0:
            return {"ok": True, "message": f"{count}+ servers reachable in cache"}
        return {
            "ok": False,
            "message": "no servers available in cache",
            "fix": "Refresh the server list in the Server Browser",
        }
    except Exception as exc:  # pylint: disable=broad-exception-caught
        return {"ok": False, "message": f"could not check: {exc}"}


def _check_mods_installed(ctx: ApplicationContext) -> dict[str, Any]:
    """Check how many Workshop mods are installed."""
    try:
        facade = ctx.get("mod_management_facade")
        mods = _resolve(facade.get_installed_mods)
        count = len(mods) if mods else 0
        if count > 0:
            return {"ok": True, "message": f"{count} mod(s) installed"}
        return {"ok": True, "message": "no mods installed"}
    except Exception as exc:  # pylint: disable=broad-exception-caught
        return {"ok": False, "message": f"could not check: {exc}"}


def _check_config_file(ctx: ApplicationContext) -> dict[str, Any]:
    """Check that the user configuration file exists."""
    try:
        prefs = ctx.get("preferences_controller")
        config = prefs.get_config()
        if config:
            return {"ok": True, "message": "configuration file present"}
        return {
            "ok": False,
            "message": "configuration file is empty or missing",
            "fix": "Run DayZQt once to create the user configuration",
        }
    except Exception as exc:  # pylint: disable=broad-exception-caught
        return {"ok": False, "message": f"could not check: {exc}"}


_CHECKS: list[Callable[[ApplicationContext], dict[str, Any]]] = [
    _check_steam_executable,
    _check_steam_running,
    _check_steam_path,
    _check_steam_libraries,
    _check_dayz_path,
    _check_dayz_prerequisites,
    _check_dayz_owned,
    _check_steam_api_key,
    _check_servers_cache,
    _check_mods_installed,
    _check_config_file,
]


def _status_symbol(result: dict[str, Any]) -> str:
    """Return the symbol for a check result."""
    if result.get("skip"):
        return _SKIP
    if result.get("ok"):
        return _OK
    return _ERROR


def register(subparsers: Any) -> None:
    """Register the ``doctor`` subcommand."""
    parser = subparsers.add_parser(
        "doctor", help=_("Run environment diagnostic checks")
    )
    parser.add_argument(
        "--format",
        choices=("table", "json"),
        default="table",
        help=_("Output format (default: table)"),
    )


def run(ctx: ApplicationContext, args: argparse.Namespace) -> int:
    """Execute the ``doctor`` diagnostic command."""
    results: list[dict[str, Any]] = []
    for check in _CHECKS:
        try:
            result = check(ctx)
        except Exception as exc:  # pylint: disable=broad-exception-caught
            result = {"ok": False, "message": f"check failed: {exc}"}
        if "name" not in result:
            result["name"] = check.__name__.replace("_check_", "")
        results.append(result)

    # Exit non-zero when a check reports a problem so the command can gate
    # scripts; skipped checks stay neutral. The full report is printed
    # either way.
    failed = any(not r.get("skip") and not r.get("ok") for r in results)

    if args.format == "json":
        print_json(results)
        return 1 if failed else 0

    rows = [
        {
            "status": _status_symbol(r),
            "check": r["name"],
            "message": r.get("message", ""),
            "fix": r.get("fix", ""),
        }
        for r in results
    ]
    print_table(rows, ["status", "check", "message", "fix"], no_header=False)
    return 1 if failed else 0
