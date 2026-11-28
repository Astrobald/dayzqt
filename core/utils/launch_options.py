"""Pure helpers for Steam per-app Launch Options strings.

Launch Options follow the grammar ``VAR=value … [wrapper …] %command%
[post-args …]`` and are composed/read without touching Steam's files —
these functions only transform the string representation.
"""

from __future__ import annotations

import re
import shlex

from core.utils.safe_logging import get_safe_logger

logger = get_safe_logger(__name__)

COMMAND_PLACEHOLDER = "%command%"

# A leading ``KEY=VALUE`` token is treated as an environment assignment.
_ASSIGNMENT_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*=")


def build_launch_options(env_vars: dict[str, str], wrapper_command: str = "") -> str:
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


def parse_launch_options(launch_options: str) -> tuple[dict[str, str], str]:
    """Decompose a LaunchOptions string into env vars and a wrapper.

    Inverse of :func:`build_launch_options`. The grammar is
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
