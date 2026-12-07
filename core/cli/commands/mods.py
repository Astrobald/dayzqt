"""``mods`` commands: manage workshop mods."""

from __future__ import annotations

import argparse
import sys
from collections.abc import Callable
from typing import Any

from core.application_context import ApplicationContext
from core.cli.async_util import run as run_async
from core.cli.render import print_json
from core.i18n import _
from core.types.mod_progress import ModProgress


def _human_size(num: float) -> str:
    """Format a byte count as a human-readable size."""
    for unit in ("B", "KiB", "MiB", "GiB", "TiB"):
        if abs(num) < 1024.0:
            return f"{num:.1f} {unit}"
        num /= 1024.0
    return f"{num:.1f} PiB"


def _mod_progress() -> Callable[[ModProgress], None]:
    """Return a callback rendering per-mod download progress on one line."""

    def _on_progress(progress: ModProgress) -> None:
        parts = [progress.mod_id]
        if progress.percent >= 0:
            parts.append(f"{progress.percent}%")
        if progress.downloaded and progress.total:
            parts.append(
                f"{_human_size(progress.downloaded)}/{_human_size(progress.total)}"
            )
        text = progress.display_text or progress.status
        if text:
            parts.append(text)
        sys.stdout.write("\r" + " ".join(parts))
        sys.stdout.flush()

    return _on_progress


def _batch_progress() -> Callable[[int, int, str], None]:
    """Return a callback rendering (done, total, message) batch progress."""

    def _on_progress(done: int, total: int, message: str) -> None:
        sys.stdout.write(f"\r{done}/{total} {message}")
        sys.stdout.flush()

    return _on_progress


def register(subparsers: Any) -> None:
    """Register the ``mods`` subcommands."""
    parser = subparsers.add_parser("mods", help="Manage workshop mods")
    mods_sub = parser.add_subparsers(dest="mods_action", required=True)

    mods_sub.add_parser("list", help="List installed mods")

    info_parser = mods_sub.add_parser("info", help="Show details for a mod")
    info_parser.add_argument("mod_id")

    sub_parser = mods_sub.add_parser("subscribe", help="Subscribe to a mod")
    sub_parser.add_argument("mod_id")

    unsub_parser = mods_sub.add_parser("unsubscribe", help="Unsubscribe from mods")
    unsub_parser.add_argument("mod_ids", nargs="+")

    mods_sub.add_parser("update", help="Update required mods")
    mods_sub.add_parser("clean", help="Remove unused mods")

    deps_parser = mods_sub.add_parser("deps", help="List dependencies of a mod")
    deps_parser.add_argument("mod_id")


def run(ctx: ApplicationContext, args: argparse.Namespace) -> int:
    """Execute a ``mods`` subcommand."""
    facade = ctx.get("mod_management_facade")

    if args.mods_action == "list":
        installed = run_async(facade.get_installed_mods)
        details: dict[str, dict[str, Any]] = {}
        try:
            fetched = run_async(lambda: facade.get_mod_details(sorted(installed)))
            if isinstance(fetched, dict):
                details = fetched
        except Exception:  # pylint: disable=broad-exception-caught
            details = {}
        for mod_id in sorted(installed):
            name = (details.get(mod_id) or {}).get("name") or mod_id
            print(f"{mod_id}\t{name}")
        return 0

    if args.mods_action == "info":
        details = run_async(lambda: facade.get_mod_details([args.mod_id]))
        print_json(details)
        return 0

    if args.mods_action == "subscribe":
        ok = run_async(
            lambda: facade.subscribe_to_mod(
                args.mod_id, progress_callback=_mod_progress()
            )
        )
        print()
        print(
            _("subscribed") if ok else _("failed"),
            file=sys.stdout if ok else sys.stderr,
        )
        return 0 if ok else 1

    if args.mods_action == "unsubscribe":
        ok = run_async(
            lambda: facade.unsubscribe_from_mods(
                args.mod_ids, progress_callback=_batch_progress()
            )
        )
        print()
        print(
            _("unsubscribed") if ok else _("failed"),
            file=sys.stdout if ok else sys.stderr,
        )
        return 0 if ok else 1

    if args.mods_action == "update":
        updated, failed = run_async(
            lambda: facade.update_all_required_mods(progress_callback=_mod_progress())
        )
        print()
        print(
            _("updated={updated} failed={failed}").format(
                updated=updated, failed=failed
            )
        )
        return 0 if not failed else 1

    if args.mods_action == "clean":
        ok = run_async(facade.clean_unused_mods)
        print(
            _("cleaned") if ok else _("failed"), file=sys.stdout if ok else sys.stderr
        )
        return 0 if ok else 1

    if args.mods_action == "deps":
        resolver = ctx.get("mod_dependency_resolver")
        deps = run_async(lambda: resolver.get_mod_dependencies([args.mod_id]))
        for dep in sorted(deps):
            print(dep)
        return 0

    return 1
