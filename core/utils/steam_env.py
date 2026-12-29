"""Steam subprocess environment helpers."""

from __future__ import annotations

import os
from collections.abc import MutableMapping

from core.constants.env_vars import LOADER_ENV_VAR_PREFIXES, LOADER_ENV_VARS
from core.utils.safe_logging import get_safe_logger

logger = get_safe_logger(__name__)


def strip_loader_env_vars(env: dict[str, str]) -> None:
    """Remove inherited loader variables from ``env`` in place."""
    for key in list(env):
        if key in LOADER_ENV_VARS or key.startswith(LOADER_ENV_VAR_PREFIXES):
            logger.debug(
                "Stripping inherited loader variable %s from Steam environment",
                key,
            )
            del env[key]


def filter_appimage_ld_paths(env: MutableMapping[str, str]) -> None:
    """Drop AppImage-internal ``LD_LIBRARY_PATH`` entries from ``env``.

    An AppImage runtime points ``LD_LIBRARY_PATH`` at its own bundled
    libraries (e.g. ``<appdir>/usr/share/dayzqt/_internal``). Forwarding them
    into helper processes breaks shell wrappers (foreign libreadline makes
    ``/bin/sh`` fail with ``undefined symbol``) before the command is
    delivered. Genuine GPU/driver setups outside the AppImage are kept.
    """
    appdir = os.environ.get("APPDIR") or ""
    ld_path = env.get("LD_LIBRARY_PATH")
    if not ld_path:
        return
    kept: list[str] = []
    for entry in ld_path.split(os.pathsep):
        entry = entry.strip()
        if not entry:
            continue
        if appdir and (entry == appdir or entry.startswith(appdir + os.sep)):
            continue
        if "/tmp/.mount_" in entry:
            continue
        kept.append(entry)
    if kept:
        env["LD_LIBRARY_PATH"] = os.pathsep.join(kept)
    else:
        env.pop("LD_LIBRARY_PATH", None)


def build_clean_steam_env() -> dict[str, str]:
    """Return a Steam subprocess environment without AppImage-internal paths."""
    env = os.environ.copy()
    strip_loader_env_vars(env)
    filter_appimage_ld_paths(env)
    return env
