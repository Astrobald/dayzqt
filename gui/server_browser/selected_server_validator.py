"""Selected Server Validator - Server Data Validation.

This module provides validation utilities for server data and error message
sanitization to ensure data integrity and prevent sensitive information exposure.
"""

from __future__ import annotations

import ipaddress
from typing import Any, Protocol, runtime_checkable

from core.utils.safe_logging import get_safe_logger, sanitize_error_message

logger = get_safe_logger(__name__)


@runtime_checkable
class ISelectedServerValidator(Protocol):
    """Interface for server data validation."""

    def validate_server_data(self, server: dict[str, Any]) -> bool:
        """Return True when the server data meets minimum requirements."""
        ...

    def sanitize_error_message(self, error: BaseException) -> str:
        """Return a sanitized error message safe for display."""
        ...


class SelectedServerValidator(ISelectedServerValidator):
    """Validates server data and sanitizes error messages."""

    def validate_server_data(self, server: dict[str, Any]) -> bool:
        """Validate server data to ensure it meets minimum requirements."""
        # Check required fields
        if not server.get("id"):
            logger.warning("Server data missing required field: id")
            return False
        if not server.get("ip"):
            logger.warning("Server data missing required field: ip")
            return False
        if not server.get("port"):
            logger.warning("Server data missing required field: port")
            return False

        # Validate data types
        if not isinstance(server.get("ip"), str):
            logger.warning(f"Server data invalid type for ip: {type(server.get('ip'))}")
            return False
        if not isinstance(server.get("port"), (int, str)):
            logger.warning(
                f"Server data invalid type for port: {type(server.get('port'))}"
            )
            return False

        # Validate port can be converted to integer
        port = server.get("port")
        if isinstance(port, str):
            try:
                int(port)
            except ValueError:
                logger.warning(f"Server data port is not a valid number: {port}")
                return False

        # Validate IP address format using ipaddress module
        ip = server.get("ip", "")
        if isinstance(ip, str) and ip:
            try:
                ipaddress.ip_address(ip)
            except ValueError:
                logger.warning(f"Server data IP format may be invalid: {ip}")
                return False

        return True

    def sanitize_error_message(self, error: BaseException) -> str:
        """Sanitize error message to avoid exposing sensitive data."""
        error_type = type(error).__name__
        sanitized = sanitize_error_message(str(error))
        if len(sanitized) > 100:
            sanitized = sanitized[:100] + "..."
        return f"{error_type}: {sanitized}"
