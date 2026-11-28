"""Application-specific exception hierarchy for DayZQt.

This module defines the base exception and specific exception classes
for different error scenarios in the application.

Classes:
    DayZQtError:         Base exception for all application errors.
    ServerFetchError:    Raised when server list fetching fails.
    ModOperationError:   Raised when mod operations fail.
    CacheError:          Raised when cache operations fails (alias, see ``cache_exceptions``).
    ConfigError:         Raised when configuration validation or loading fails.
    GeolocationError:   Raised when geolocation operations fail.

These exceptions support an optional ``error_code`` attribute to facilitate
filtering and error-handling decisions without parsing the message string.
"""

from typing import Any

# Exception types routinely caught by defensive handlers across services:
# attribute/runtime/os errors plus malformed-value errors. Use as
# ``except EXPECTED_ERRORS`` — a named tuple keeps handlers readable and
# gives the set a single definition point.
EXPECTED_ERRORS: tuple[type[BaseException], ...] = (
    AttributeError,
    RuntimeError,
    OSError,
    ValueError,
    TypeError,
)


class DayZQtError(Exception):
    """Base exception for DayZQt application.

    All application-specific exceptions inherit from this class to provide
    a consistent error handling interface.

    Attributes:
        error_code: Optional short string identifying the error category
                    (e.g. ``"timeout"``, ``"http_500"``).  Used by callers
                    to branch on error type without parsing ``args[0]``.

    """

    def __init__(
        self,
        message: str = "",
        error_code: str | None = None,
    ) -> None:
        """Initialize the DayZQtError."""
        super().__init__(message)
        self.error_code: str | None = error_code


class ServerFetchError(DayZQtError):
    """Raised when fetching the server list fails and no fallback is available."""


class ModOperationError(DayZQtError):
    """Raised when a mod operation (download, install) fails."""


class ConfigError(DayZQtError):
    """Raised when configuration validation or loading fails.

    Attributes:
        details: Optional dict with extra context.

    """

    def __init__(
        self,
        message: str = "",
        error_code: str | None = None,
        details: dict[str, Any] | None = None,
    ) -> None:
        """Initialize the ConfigError."""
        super().__init__(message, error_code)
        self.details: dict[str, Any] = details or {}


class GeolocationError(DayZQtError):
    """Raised when IP geolocation lookup fails."""
