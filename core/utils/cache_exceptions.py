"""Cache-specific exceptions for robust error handling.

This module defines a hierarchy of exceptions for cache operations,
providing better error handling and debugging capabilities.

Classes:
    CacheError: Base exception for all cache operations.
    CacheConnectionError: Raised when database connection or operation fails.
    CacheSerializationError: Raised when data serialization/deserialization fails.
    CacheValidationError: Raised when data validation fails.
    CacheSizeLimitError: Raised when cache size limits are exceeded.
    CacheNotFoundError: Raised when requested cache entry is not found.
    CacheExpiredError: Raised when cache entry has expired.
    CacheIntegrityError: Raised when cache data integrity is compromised.
    CachePermissionError: Raised when cache file permissions are insufficient.
    CacheTimeoutError: Raised when cache operation times out.
"""

from typing import Any


class CacheError(Exception):
    """Base exception for all cache operations.

    Attributes:
        message:   Human-readable error description.
        operation: Name of the cache operation that failed (optional).
        details:   Additional context — type depends on the operation (optional).
        error_code: Short machine-readable error category (optional), e.g.
                    ``"timeout"``, ``"permission_denied"``, ``"not_found"``.

    """

    def __init__(
        self,
        message: str = "",
        operation: str | None = None,
        details: Any | None = None,
        error_code: str | None = None,
    ):
        """Initialize CacheError with message and optional context."""
        super().__init__(message)
        self.message: str = message
        self.operation: str | None = operation
        self.details: Any | None = details
        self.error_code: str | None = error_code


class CacheConnectionError(CacheError):
    """Raised when the database connection or a DB operation fails."""

    def __init__(
        self,
        message: str = "",
        operation: str | None = None,
        details: Any | None = None,
        error_code: str | None = None,
    ):
        """Initialize CacheConnectionError with message and optional context."""
        super().__init__(
            f"Cache connection error: {message}",
            operation,
            details,
            error_code or "connection_error",
        )


class CacheSerializationError(CacheError):
    """Raised when data serialization or deserialization fails."""

    def __init__(
        self,
        message: str = "",
        operation: str | None = None,
        details: Any | None = None,
        error_code: str | None = None,
    ):
        """Initialize CacheSerializationError with message and optional context."""
        super().__init__(
            f"Cache serialization error: {message}",
            operation,
            details,
            error_code or "serialization_error",
        )


class CacheValidationError(CacheError):
    """Raised when cached data schema or content validation fails."""

    def __init__(
        self,
        message: str = "",
        operation: str | None = None,
        details: Any | None = None,
        error_code: str | None = None,
    ):
        """Initialize CacheValidationError with message and optional context."""
        super().__init__(
            f"Cache validation error: {message}",
            operation,
            details,
            error_code or "validation_error",
        )


class CacheSizeLimitError(CacheError):
    """Raised when the cache storage limit is exceeded."""

    def __init__(
        self,
        message: str = "",
        operation: str | None = None,
        details: Any | None = None,
        error_code: str | None = None,
    ):
        """Initialize CacheSizeLimitError with message and optional context."""
        super().__init__(
            f"Cache size limit error: {message}",
            operation,
            details,
            error_code or "size_limit_exceeded",
        )


class CacheNotFoundError(CacheError):
    """Raised when the requested cache entry is not found."""

    def __init__(
        self,
        message: str = "",
        operation: str | None = None,
        details: Any | None = None,
        error_code: str | None = None,
    ):
        """Initialize CacheNotFoundError with message and optional context."""
        super().__init__(
            f"Cache not found error: {message}",
            operation,
            details,
            error_code or "not_found",
        )


class CacheExpiredError(CacheError):
    """Raised when a cached entry has expired (TTL exceeded)."""

    def __init__(
        self,
        message: str = "",
        operation: str | None = None,
        details: Any | None = None,
        error_code: str | None = None,
    ):
        """Initialize CacheExpiredError with message and optional context."""
        super().__init__(
            f"Cache expired error: {message}",
            operation,
            details,
            error_code or "expired",
        )


class CacheIntegrityError(CacheError):
    """Raised when cached data integrity is compromised (hash mismatch)."""

    def __init__(
        self,
        message: str = "",
        operation: str | None = None,
        details: Any | None = None,
        error_code: str | None = None,
    ):
        """Initialize CacheIntegrityError with message and optional context."""
        super().__init__(
            f"Cache integrity error: {message}",
            operation,
            details,
            error_code or "integrity_error",
        )


class CachePermissionError(CacheError):
    """Raised when cache file permissions are insufficient."""

    def __init__(
        self,
        message: str = "",
        operation: str | None = None,
        details: Any | None = None,
        error_code: str | None = None,
    ):
        """Initialize CachePermissionError with message and optional context."""
        super().__init__(
            f"Cache permission error: {message}",
            operation,
            details,
            error_code or "permission_error",
        )


class CacheTimeoutError(CacheError):
    """Raised when a cache operation times out."""

    def __init__(
        self,
        message: str = "",
        operation: str | None = None,
        details: Any | None = None,
        error_code: str | None = None,
    ):
        """Initialize CacheTimeoutError with message and optional context."""
        super().__init__(
            f"Cache timeout error: {message}",
            operation,
            details,
            error_code or "timeout",
        )
