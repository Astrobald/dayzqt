"""Read/write DayZ Launch Options in Steam's localconfig.vdf.

Steam applies per-app Launch Options (``VAR=value … %command%``) through
/bin/sh when starting a game, which makes them the only reliable channel to
inject environment variables or wrapper commands (e.g. gamescope) into the
game, even when the Steam client is already running for the next launches.

The file is only re-read on client startup and rewritten on exit, so callers
must ensure Steam is stopped before writing.
"""

from __future__ import annotations

import contextlib
import os
import re
import shlex
import shutil
import tempfile
from pathlib import Path
from typing import Any

import vdf

from core.config.default_config import DefaultConfig
from core.utils.safe_logging import get_safe_logger

logger = get_safe_logger(__name__)

# Offset between a SteamID64 and the account id used in userdata/ folders
STEAM_ID64_BASE = 76561197960265728
COMMAND_PLACEHOLDER = "%command%"

# A leading ``KEY=VALUE`` token is treated as an environment assignment.
_ASSIGNMENT_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*=")

# Canonical VDF path to the per-app section (keys are case-insensitive)
_APP_SECTION_PATH = ["UserLocalConfigStore", "Software", "Valve", "Steam", "apps"]
_LAUNCH_OPTIONS_KEY = "LaunchOptions"


def _get_ci_key(data: dict[str, Any], key: str) -> str | None:
    """Return the actual dict key matching ``key`` case-insensitively."""
    lowered = key.lower()
    for existing in data:
        if existing.lower() == lowered:
            return existing
    return None


def _get_ci(data: dict[str, Any], key: str) -> Any:
    """Case-insensitive dict lookup (VDF keys vary in casing across installs)."""
    actual = _get_ci_key(data, key)
    return data[actual] if actual is not None else None


class SteamLaunchOptionsService:
    """Synchronous accessor for per-app LaunchOptions in localconfig.vdf.

    All methods are blocking file I/O and must be called off the event loop
    (e.g. via ``asyncio.to_thread``).
    """

    def __init__(self, app_id: str = DefaultConfig.GAME_APP_ID) -> None:
        """Initialize the SteamLaunchOptionsService."""
        self._app_id = app_id

    @staticmethod
    def build_launch_options(
        env_vars: dict[str, str], wrapper_command: str = ""
    ) -> str:
        """Compose a LaunchOptions string from env vars and optional wrapper.

        Args:
            env_vars: Environment variables to prepend (``KEY=value``).
            wrapper_command: Optional wrapper (e.g. ``gamescope -f -- %command%``).
                ``%command%`` is appended automatically when missing.

        Returns:
            The LaunchOptions string, or "" when nothing must be injected.

        """
        parts = []
        for key, value in env_vars.items():
            # Use double quotes for empty values (e.g. LD_PRELOAD="")
            # This is the standard format for unsetting LD_PRELOAD in shell
            if not value:
                parts.append(f'{key}=""')
            else:
                parts.append(f"{key}={shlex.quote(value)}")
        wrapper = wrapper_command.strip()
        if wrapper:
            if COMMAND_PLACEHOLDER not in wrapper:
                wrapper = f"{wrapper} {COMMAND_PLACEHOLDER}"
            parts.append(wrapper)
        elif parts:
            parts.append(COMMAND_PLACEHOLDER)
        return " ".join(parts)

    @staticmethod
    def parse_launch_options(launch_options: str) -> tuple[dict[str, str], str]:
        """Decompose a LaunchOptions string into env vars and a wrapper.

        Inverse of :meth:`build_launch_options`. The grammar is
        ``VAR=value … [wrapper …] %command% [post-args …]``: leading
        ``KEY=VALUE`` tokens are parsed as environment variables, and the
        remainder (from the first non-assignment token onward) is treated as
        the wrapper command.

        Args:
            launch_options: The raw LaunchOptions string from localconfig.vdf.

        Returns:
            A ``(env_vars, wrapper)`` tuple. ``wrapper`` is "" when the
            remainder is empty or reduces to a bare ``%command%``. On a
            malformed (unbalanced quotes) string, returns ``({}, "")``.

        """
        try:
            tokens = shlex.split(launch_options)
        except ValueError:
            logger.warning("Malformed LaunchOptions ignored (unbalanced quotes)")
            return {}, ""

        env_vars: dict[str, str] = {}
        for i, token in enumerate(tokens):
            if _ASSIGNMENT_RE.match(token):
                key, value = token.split("=", 1)
                # Normalize empty quoted strings to actual empty string
                # Both "" and '' represent an empty value
                if value in ('""', "''"):
                    value = ""
                env_vars[key] = value
            else:
                index = i
                break
        else:
            # All tokens were assignments (no wrapper part).
            index = len(tokens)

        remainder = tokens[index:]
        if not remainder or remainder == [COMMAND_PLACEHOLDER]:
            return env_vars, ""
        return env_vars, " ".join(shlex.quote(token) for token in remainder)

    def find_localconfig(self, steam_path: Path) -> Path | None:
        """Locate localconfig.vdf of the active (most recent) Steam account."""
        userdata = steam_path / "userdata"
        if not userdata.is_dir():
            logger.warning(f"Steam userdata directory not found: {userdata}")
            return None

        account_id = self._find_most_recent_account_id(steam_path)
        if account_id is not None:
            candidate = userdata / str(account_id) / "config" / "localconfig.vdf"
            if candidate.is_file():
                return candidate
            logger.warning(
                f"localconfig.vdf not found for most recent account {account_id}, "
                "falling back to most recently modified one"
            )

        candidates: list[Path] = [
            path for path in userdata.glob("*/config/localconfig.vdf") if path.is_file()
        ]
        if not candidates:
            logger.warning(f"No localconfig.vdf found under {userdata}")
            return None
        return max(candidates, key=lambda path: path.stat().st_mtime)

    def read_launch_options(self, steam_path: Path) -> str | None:
        """Return current LaunchOptions for the app.

        Returns:
            The LaunchOptions string ("" when unset), or None when the
            localconfig.vdf could not be located or parsed.

        """
        localconfig = self.find_localconfig(steam_path)
        if localconfig is None:
            return None
        data = self._load_vdf(localconfig)
        if data is None:
            return None
        app_section = self._navigate_to_app(data, create=False)
        if app_section is None:
            return ""
        value = _get_ci(app_section, _LAUNCH_OPTIONS_KEY)
        return str(value) if value is not None else ""

    def write_launch_options(self, steam_path: Path, launch_options: str) -> bool:
        """Write LaunchOptions for the app (backup + atomic replace).

        Steam must NOT be running: the client rewrites localconfig.vdf on
        exit and would discard this change.

        Args:
            steam_path: Steam installation directory.
            launch_options: New value; "" removes the entry.

        Returns:
            True on success, False otherwise.

        """
        localconfig = self.find_localconfig(steam_path)
        if localconfig is None:
            return False
        data = self._load_vdf(localconfig)
        if data is None:
            return False

        app_section = self._navigate_to_app(data, create=True)
        if app_section is None:
            logger.error(f"Could not create app section in {localconfig}")
            return False

        existing_key = _get_ci_key(app_section, _LAUNCH_OPTIONS_KEY)
        if launch_options:
            app_section[existing_key or _LAUNCH_OPTIONS_KEY] = launch_options
        elif existing_key is not None:
            del app_section[existing_key]

        try:
            backup_path = localconfig.with_name(localconfig.name + ".dayzqt.bak")
            shutil.copy2(localconfig, backup_path)

            # Atomic replace: write to a temp file in the same directory
            fd, tmp_name = tempfile.mkstemp(dir=str(localconfig.parent), suffix=".tmp")
            try:
                with os.fdopen(fd, "w", encoding="utf-8") as file_handle:
                    vdf.dump(data, file_handle, pretty=True)
                os.replace(tmp_name, localconfig)
            except OSError:
                with contextlib.suppress(OSError):
                    os.unlink(tmp_name)
                raise
        except OSError as e:
            logger.error(f"Failed to write LaunchOptions to {localconfig}: {e}")
            return False

        logger.info(
            f"LaunchOptions for app {self._app_id} written to {localconfig}: "
            f"{launch_options!r}"
        )
        return True

    def _find_most_recent_account_id(self, steam_path: Path) -> int | None:
        """Resolve the active account id from config/loginusers.vdf."""
        loginusers = steam_path / "config" / "loginusers.vdf"
        if not loginusers.is_file():
            return None
        data = self._load_vdf(loginusers)
        if data is None:
            return None
        users = _get_ci(data, "users")
        if not isinstance(users, dict):
            return None
        for steam_id64, info in users.items():
            if not isinstance(info, dict):
                continue
            if str(_get_ci(info, "MostRecent") or "0") == "1":
                try:
                    return int(steam_id64) - STEAM_ID64_BASE
                except ValueError:
                    logger.warning(f"Invalid SteamID64 in loginusers.vdf: {steam_id64}")
                    return None
        return None

    def _navigate_to_app(
        self, data: dict[str, Any], create: bool
    ) -> dict[str, Any] | None:
        """Walk the VDF tree down to the per-app section (case-insensitive)."""
        node: dict[str, Any] = data
        for section in [*_APP_SECTION_PATH, self._app_id]:
            actual_key = _get_ci_key(node, section)
            if actual_key is None:
                if not create:
                    return None
                node[section] = {}
                actual_key = section
            child = node[actual_key]
            if not isinstance(child, dict):
                if not create:
                    return None
                child = {}
                node[actual_key] = child
            node = child
        return node

    @staticmethod
    def _load_vdf(path: Path) -> dict[str, Any] | None:
        """Parse a VDF file, returning None on any read/parse failure."""
        try:
            with open(path, encoding="utf-8", errors="replace") as file_handle:
                loaded: dict[str, Any] = vdf.load(file_handle)
            return loaded
        except (OSError, SyntaxError, ValueError) as e:
            logger.warning(f"Could not parse VDF file {path}: {e}")
            return None
