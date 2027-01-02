"""CLI entry point and dispatcher."""

from __future__ import annotations

import argparse
import contextlib
import logging
import os
import signal
import sys
from collections.abc import Callable, Sequence
from types import ModuleType
from typing import Any, cast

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
from core.config.app_config import AppConfig
from core.i18n import _, setup_i18n
from core.utils.exceptions import ServerFetchError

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
        description=_("DayZQt - DayZ Server Browser and Mod Manager (CLI)"),
        epilog=_(
            "Global options (--json, -v/--verbose) must be placed "
            "before the subcommand."
        ),
    )
    parser.add_argument(
        "--version",
        action="version",
        version=f"dayzqt {_version()}",
    )
    parser.add_argument(
        "--json",
        action="store_true",
        help=_("Emit machine-readable JSON output"),
    )
    parser.add_argument(
        "-v",
        "--verbose",
        action="store_true",
        help=_("Enable debug logging"),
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
        try:
            service = ctx.get_initialized(service_name)
            close = getattr(service, method_name, None) if service is not None else None
            if not callable(close):
                continue
            async_runtime.submit_coroutine(close()).result(timeout=5.0)
        except Exception as e:  # best-effort cleanup
            logging.getLogger(__name__).debug("Failed to close %s: %s", service_name, e)


def _drain_acf_queue(ctx: ApplicationContext) -> None:
    """Wait for queued ACF operations before the runtime stops.

    Mod subscribe/unsubscribe enqueue work on a daemon worker thread;
    without draining, process exit can kill it mid-ACF-write or
    mid-folder-deletion after the CLI already reported success.
    """
    manager = ctx.get_initialized("acf_manager")
    if manager is None:
        return
    try:
        queue_service = manager.queue_service
        completed = queue_service.wait_for_completion(timeout=30.0)
    except Exception as e:  # best-effort cleanup
        logging.getLogger(__name__).debug("Failed to drain ACF queue: %s", e)
        return
    if not completed:
        logging.getLogger(__name__).warning(
            "Timed out waiting for queued mod operations to finish"
        )


def _install_sigterm_handler() -> Any:
    """Route SIGTERM through the normal cleanup path (exit 143).

    The handler raises ``SystemExit`` in the main thread, so the
    ``finally`` cleanup in :func:`main` (network clients, ACF drain,
    runtime stop) runs instead of the process dying mid-operation.
    Returns the previous handler for restoration, or ``None`` when a
    handler cannot be installed (e.g. not the main thread).
    """

    def _handler(signum: int, frame: Any) -> None:
        raise SystemExit(128 + signum)

    try:
        return signal.signal(signal.SIGTERM, _handler)
    except (ValueError, OSError):
        return None


def _restore_sigterm_handler(previous: Any) -> None:
    """Restore the SIGTERM handler replaced by :func:`_install_sigterm_handler`."""
    if previous is None:
        return
    with contextlib.suppress(ValueError, OSError):
        signal.signal(signal.SIGTERM, previous)


def _stored_language_preference() -> str:
    """Return the stored LANGUAGE preference (empty when absent)."""
    return AppConfig.get_stored_preference("LANGUAGE")


def main(argv: Sequence[str] | None = None) -> int:
    """Run the CLI.

    Args:
        argv: Optional argument vector (defaults to ``sys.argv[1:]``).

    Returns:
        Process exit code.

    """
    # Load translations before building the parser: parser help and
    # descriptions use translated msgids.
    setup_i18n(_stored_language_preference())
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

    # The async runtime is a process singleton: only stop it if this
    # invocation started it (via the context). A host embedding the CLI
    # in its own process keeps ownership of a runtime it already runs.
    runtime_was_running = async_runtime.is_running()
    previous_sigterm_handler = _install_sigterm_handler()
    ctx: ApplicationContext | None = None
    try:
        try:
            ctx = create_cli_context()
        except BaseException:
            # Context creation may have started the runtime before
            # failing; with no context to clean up, stop it here so it
            # is not orphaned (only when this invocation started it).
            if not runtime_was_running:
                with contextlib.suppress(
                    RuntimeError, OSError, ValueError, TimeoutError
                ):
                    if async_runtime.is_running():
                        async_runtime.stop()
            raise
        return _dispatch(ctx, args)
    except KeyboardInterrupt:
        with contextlib.suppress(BrokenPipeError, OSError):
            print(_("Interrupted by user."), file=sys.stderr)
        return 130
    except BrokenPipeError:
        # Downstream pipe closed (e.g. `| head`): redirect stdout to
        # devnull so interpreter shutdown does not flush into the
        # broken pipe and print "Exception ignored" noise.
        with contextlib.suppress(OSError):
            sys.stdout = open(os.devnull, "w", encoding="utf-8")  # noqa: SIM115
        return 1
    except ServerFetchError as exc:
        print(_("error: {error}").format(error=exc), file=sys.stderr)
        return 1
    finally:
        # Restore the previous SIGTERM handler first: a second SIGTERM
        # during cleanup then uses the host's disposition instead of
        # re-raising SystemExit through the cleanup steps below.
        _restore_sigterm_handler(previous_sigterm_handler)
        if ctx is not None:
            # Each cleanup step is isolated: a second Ctrl-C (or any other
            # failure) during one step must not skip the remaining steps,
            # in particular stopping the async runtime.
            try:
                _aclose_network_clients(ctx)
            except KeyboardInterrupt:
                pass
            except Exception as e:  # pylint: disable=broad-exception-caught
                logging.getLogger(__name__).debug(
                    "Network client cleanup failed: %s", e
                )
            try:
                _drain_acf_queue(ctx)
            except KeyboardInterrupt:
                pass
            except Exception as e:  # pylint: disable=broad-exception-caught
                logging.getLogger(__name__).debug("ACF queue drain failed: %s", e)
            try:
                if not runtime_was_running and async_runtime.is_running():
                    async_runtime.stop()
            except (KeyboardInterrupt, RuntimeError, OSError, ValueError):
                pass


if __name__ == "__main__":  # pragma: no cover
    sys.exit(main())
