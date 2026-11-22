"""DayZ server perspective (1PP/3PP) resolution.

Interprets the ``no3rd``/``3rd`` tokens of the Steam ``gametype`` string.
Since the DayZ 1.30 dedicated server build, ``no3rd`` is emitted with
inverted meaning: the tag is present when third-person view is enabled,
while first-person-only servers no longer advertise it.
"""

from __future__ import annotations

import re

_VERSION_PATTERN = re.compile(r"(\d+)\.(\d+)")


def is_no3rd_inverted(version: str) -> bool:
    """Return True when the server version uses inverted ``no3rd`` semantics.

    Args:
        version: Server version string (e.g. ``"1.30.164289"``).

    Returns:
        True for DayZ 1.30 and later, False for earlier or unparseable
        versions.
    """
    match = _VERSION_PATTERN.search(version or "")
    if match is None:
        return False
    return (int(match.group(1)), int(match.group(2))) >= (1, 30)


def resolve_perspective(gametype: str, version: str = "") -> str:
    """Resolve the camera perspective from a gametype string.

    Args:
        gametype: Raw Steam ``gametype``/keywords string.
        version: Server version string, used to detect the inverted
            ``no3rd`` semantics introduced in DayZ 1.30.

    Returns:
        ``"1PP"`` or ``"3PP"``. Empty gametype defaults to ``"3PP"``.
    """
    if not gametype or not gametype.strip():
        return "3PP"
    tags = {tag.strip().lower() for tag in gametype.split(",")}
    no3rd = "no3rd" in tags
    if is_no3rd_inverted(version):
        return "3PP" if (no3rd or "3rd" in tags) else "1PP"
    return "1PP" if no3rd else "3PP"
