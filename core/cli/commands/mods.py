"""``mods`` commands: manage workshop mods."""

from __future__ import annotations

import argparse
import sys
from collections.abc import Callable
from typing import Any

from core.application_context import ApplicationContext
from core.cli.async_util import run as run_async
from core.cli.progress import mod_progress_callback
from core.cli.render import json_enabled, print_json
from core.i18n import _


def _batch_progress() -> Callable[[int, int, str], None]:
    """Return a callback rendering (done, total, message) batch progress."""

    def _on_progress(done: int, total: int, message: str) -> None:
        sys.stdout.write(f"\r{done}/{total} {message}")
        sys.stdout.flush()

    return _on_progress


def register(subparsers: Any) -> None:
    """Register the ``mods`` subcommands."""
    parser = subparsers.add_parser("mods", help=_("Manage workshop mods"))
    mods_sub = parser.add_subparsers(dest="mods_action", required=True)

    mods_sub.add_parser("list", help=_("List installed mods"))

    info_parser = mods_sub.add_parser("info", help=_("Show details for a mod"))
    info_parser.add_argument("mod_id")

    sub_parser = mods_sub.add_parser("subscribe", help=_("Subscribe to a mod"))
    sub_parser.add_argument("mod_id")

    unsub_parser = mods_sub.add_parser("unsubscribe", help=_("Unsubscribe from mods"))
    unsub_parser.add_argument("mod_ids", nargs="+")

    mods_sub.add_parser("update", help=_("Update required mods"))
    mods_sub.add_parser("clean", help=_("Remove unused mods"))

    deps_parser = mods_sub.add_parser("deps", help=_("List dependencies of a mod"))
    deps_parser.add_argument("mod_id")


def run(ctx: ApplicationContext, args: argparse.Namespace) -> int:
    """Execute a ``mods`` subcommand."""
    facade = ctx.get("mod_management_facade")
    if facade is None:
        print(_("mod management facade not available"), file=sys.stderr)
        return 1

    if args.mods_action == "list":
        installed = run_async(facade.get_installed_mods)
        details: dict[str, dict[str, Any]] = {}
        try:
            fetched = run_async(lambda: facade.get_mod_details(sorted(installed)))
            if isinstance(fetched, dict):
                details = fetched
        except (KeyError, OSError, RuntimeError, TypeError, ValueError):
            details = {}
        entries = []
        for mod_id in sorted(installed):
            entry = details.get(mod_id) or {}
            name = entry.get("title") or entry.get("name") or mod_id
            entries.append({"id": mod_id, "name": name})
        if json_enabled():
            print_json(entries)
            return 0
        for entry in entries:
            print(f"{entry['id']}\t{entry['name']}")
        return 0

    if args.mods_action == "info":
        details = run_async(lambda: facade.get_mod_details([args.mod_id]))
        if not details or args.mod_id not in details:
            print(
                _("mod not found: {mod_id}").format(mod_id=args.mod_id),
                file=sys.stderr,
            )
            return 1
        print_json(details)
        return 0

    if args.mods_action == "subscribe":
        ok = run_async(
            lambda: facade.subscribe_to_mod(
                args.mod_id, progress_callback=mod_progress_callback()
            )
        )
        print()
        print(
            _("subscribed") if ok else _("failed"),
            file=sys.stdout if ok else sys.stderr,
        )
        return 0 if ok else 1

    if args.mods_action == "unsubscribe":
        # The facade method is synchronous: wrapping it in ``run_async``
        # would await its ``bool`` result and raise after the side effect.
        ok = facade.unsubscribe_from_mods(
            args.mod_ids, progress_callback=_batch_progress()
        )
        print()
        print(
            _("unsubscribed") if ok else _("failed"),
            file=sys.stdout if ok else sys.stderr,
        )
        return 0 if ok else 1

    if args.mods_action == "update":
        updated, failed = run_async(
            lambda: facade.update_all_required_mods(
                progress_callback=mod_progress_callback()
            )
        )
        print()
        print(
            _("updated={updated} failed={failed}").format(
                updated=updated, failed=failed
            )
        )
        # The facade uses updated=-1 as its indeterminate-failure
        # sentinel (insufficient disk, or an aborted update).
        return 0 if not failed and updated >= 0 else 1

    if args.mods_action == "clean":
        ok = run_async(facade.clean_unused_mods)
        print(
            _("cleaned") if ok else _("failed"), file=sys.stdout if ok else sys.stderr
        )
        return 0 if ok else 1

    if args.mods_action == "deps":
        resolver = ctx.get("mod_dependency_resolver")
        if resolver is None:
            print(_("mod dependency resolver not available"), file=sys.stderr)
            return 1
        deps = run_async(lambda: resolver.get_mod_dependencies([args.mod_id]))
        # The resolver contract includes the requested mod itself; the
        # ``deps`` listing is about what the mod needs, so hide it here.
        for dep in sorted(deps - {args.mod_id}):
            print(dep)
        return 0

    return 1
