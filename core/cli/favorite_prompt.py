"""Prompt offering to add the launched server to favorites."""

from __future__ import annotations

import sys
from typing import Any

from core.application_context import ApplicationContext
from core.cli.render import json_enabled
from core.i18n import _
from core.interfaces.server_interfaces import IFavoritesStore

_AFFIRMATIVE_ANSWERS = {"y", "yes", "o", "oui"}


def _canonical_id(server_data: dict[str, Any]) -> str | None:
    """Return the canonical ``ip:port`` id, or None when unavailable."""
    return IFavoritesStore.canonical_server_id(
        server_data.get("ip"), server_data.get("port")
    )


def maybe_prompt_add_favorite(
    ctx: ApplicationContext,
    server_data: dict[str, Any],
    *,
    force: bool = False,
) -> None:
    """Offer to add ``server_data`` to favorites before the launch.

    Does nothing when the favorites manager is unavailable, the server
    has no canonical ``ip:port`` id, or it is already a favorite. With
    ``force`` the server is added without asking; otherwise the user is
    prompted only on an interactive terminal — non-interactive runs skip
    silently. Failures are reported on stderr and never abort the launch.

    Args:
        ctx: Application context used to resolve services.
        server_data: Server record about to be launched.
        force: Add the favorite without prompting.
    """
    if not ctx.has_service("server_manager_service"):
        return
    canonical_id = _canonical_id(server_data)
    if canonical_id is None:
        return

    manager = ctx.get("server_manager_service")
    try:
        if manager.is_favorite(server_data):
            return
    except (AttributeError, KeyError, TypeError):
        return

    if not force:
        if not sys.stdin.isatty():
            return
        name = server_data.get("name") or canonical_id
        try:
            answer = input(_("Add '{name}' to favorites? [y/N] ").format(name=name))
        except EOFError:
            print()
            return
        except KeyboardInterrupt:
            # Ctrl-C aborts the whole command (exit 130 via the CLI
            # dispatcher); it must not fall through to launching the game.
            print()
            raise
        if answer.strip().lower() not in _AFFIRMATIVE_ANSWERS:
            return

    name = server_data.get("name") or canonical_id
    try:
        added = manager.add_favorite_server(dict(server_data))
    except (OSError, RuntimeError, ValueError, AttributeError) as exc:
        print(
            _("Could not add '{name}' to favorites: {error}").format(
                name=name, error=exc
            ),
            file=sys.stderr,
        )
        return
    if added:
        print(
            _("Added '{name}' to favorites.").format(name=name),
            file=sys.stderr if json_enabled() else sys.stdout,
        )
    else:
        print(
            _("Could not add '{name}' to favorites.").format(name=name),
            file=sys.stderr,
        )
