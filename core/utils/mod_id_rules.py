"""Canonical Steam Workshop mod ID rules.

Every layer that accepts, parses, or filters a Workshop mod ID uses the rules
defined here, so a mod accepted by one layer is never silently dropped by
another.

Scope: these rules apply to user-provided and persisted mod IDs. Parsing of
server-reported payloads (A2S/BattleMetrics/DZSA) and path-safety guards keep
their permissive ``str.isdigit()`` checks, since those accept any numeric
workshop ID regardless of length.
"""

from __future__ import annotations

import re

from core.utils.safe_logging import get_safe_logger

logger = get_safe_logger(__name__)

#: Length bounds (inclusive) of a Workshop published file ID.
MIN_MOD_ID_DIGITS = 8
MAX_MOD_ID_DIGITS = 12

#: Minimum reasonable mod ID value (filters out unrealistic IDs like 00000001)
MIN_REASONABLE_MOD_ID = 10000000

#: Compiled form of the rule above.
MOD_ID_PATTERN: re.Pattern[str] = re.compile(
    rf"^\d{{{MIN_MOD_ID_DIGITS},{MAX_MOD_ID_DIGITS}}}$"
)

__all__ = [
    "MAX_MOD_ID_DIGITS",
    "MIN_MOD_ID_DIGITS",
    "MIN_REASONABLE_MOD_ID",
    "MOD_ID_PATTERN",
    "is_ascii_digit_mod_id",
    "is_valid_mod_id",
    "is_valid_mod_id_format",
]


def is_ascii_digit_mod_id(value: object) -> bool:
    """Report whether ``value`` is a non-empty ASCII-digit string.

    Unlike ``str.isdigit()``, this rejects non-ASCII digits (e.g.
    Arabic-Indic numerals) which can never be Workshop IDs. No length
    bound is applied: server-reported and persisted IDs are accepted at
    any digit count, unlike :func:`is_valid_mod_id_format`.
    """
    return isinstance(value, str) and value.isascii() and value.isdigit()


def is_valid_mod_id_format(mod_id: object) -> bool:
    """Report whether a string is a valid Workshop mod ID.

    Args:
        mod_id: Candidate mod ID.

    Returns:
        True when the value is 8-12 digits, False otherwise.
    """
    if not isinstance(mod_id, str) or not mod_id:
        return False
    return MOD_ID_PATTERN.match(mod_id) is not None


def is_valid_mod_id(mod_id: str, *, log_invalid: bool = True) -> bool:
    """Validate a mod ID with enhanced checks.

    This function checks:
    1. Format (8-12 digits)
    2. Reasonable value range (>= MIN_REASONABLE_MOD_ID)

    Args:
        mod_id: Candidate mod ID.
        log_invalid: Whether to log invalid mod IDs for security monitoring.

    Returns:
        True when the mod ID is valid, False otherwise.
    """
    if not is_valid_mod_id_format(mod_id):
        if log_invalid:
            logger.warning("Invalid mod ID format: %s", mod_id)
        return False

    try:
        mod_id_int = int(mod_id)
        if mod_id_int < MIN_REASONABLE_MOD_ID:
            if log_invalid:
                logger.warning(
                    "Mod ID below reasonable threshold: %s (< %d)",
                    mod_id,
                    MIN_REASONABLE_MOD_ID,
                )
            return False
    except (ValueError, TypeError):
        if log_invalid:
            logger.warning("Mod ID not convertible to int: %s", mod_id)
        return False

    return True
