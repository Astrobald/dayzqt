"""Tests for cache exception hierarchy."""

from __future__ import annotations

import pytest

from core.utils.cache_exceptions import (
    CacheConnectionError,
    CacheError,
    CacheExpiredError,
    CacheIntegrityError,
    CacheNotFoundError,
    CachePermissionError,
    CacheSerializationError,
    CacheSizeLimitError,
    CacheTimeoutError,
    CacheValidationError,
)


class TestCacheError:
    """Tests for the base CacheError."""

    def test_default_values(self) -> None:
        """Default construction leaves optional fields as None."""
        err = CacheError()
        assert str(err) == ""
        assert err.operation is None
        assert err.details is None
        assert err.error_code is None

    def test_custom_values(self) -> None:
        """All fields are stored correctly."""
        err = CacheError(
            message="something broke",
            operation="read",
            details={"key": "value"},
            error_code="custom",
        )
        assert str(err) == "something broke"
        assert err.operation == "read"
        assert err.details == {"key": "value"}
        assert err.error_code == "custom"


class TestCacheConnectionError:
    """Tests for CacheConnectionError."""

    def test_message_prefixed(self) -> None:
        """Message gets 'Cache connection error: ' prefix."""
        err = CacheConnectionError("db down")
        assert str(err) == "Cache connection error: db down"

    def test_default_error_code(self) -> None:
        """Default error_code is 'connection_error'."""
        err = CacheConnectionError("db down")
        assert err.error_code == "connection_error"

    def test_custom_error_code(self) -> None:
        """Custom error_code is preserved."""
        err = CacheConnectionError("db down", error_code="db_locked")
        assert err.error_code == "db_locked"

    def test_all_fields_stored(self) -> None:
        """operation and details are passed through to base."""
        err = CacheConnectionError("db down", operation="connect", details="info")
        assert err.operation == "connect"
        assert err.details == "info"

    def test_is_subclass_of_cache_error(self) -> None:
        """CacheConnectionError is a CacheError."""
        assert issubclass(CacheConnectionError, CacheError)

    def test_is_exception(self) -> None:
        """CacheConnectionError is an Exception."""
        assert issubclass(CacheConnectionError, Exception)


class TestCacheSerializationError:
    """Tests for CacheSerializationError."""

    def test_message_prefixed(self) -> None:
        """Message gets 'Cache serialization error: ' prefix."""
        err = CacheSerializationError("bad json")
        assert str(err) == "Cache serialization error: bad json"

    def test_default_error_code(self) -> None:
        """Default error_code is 'serialization_error'."""
        err = CacheSerializationError("bad json")
        assert err.error_code == "serialization_error"

    def test_custom_error_code(self) -> None:
        """Custom error_code is preserved."""
        err = CacheSerializationError("bad json", error_code="json_decode")
        assert err.error_code == "json_decode"


class TestCacheValidationError:
    """Tests for CacheValidationError."""

    def test_message_prefixed(self) -> None:
        """Message gets 'Cache validation error: ' prefix."""
        err = CacheValidationError("type mismatch")
        assert str(err) == "Cache validation error: type mismatch"

    def test_default_error_code(self) -> None:
        """Default error_code is 'validation_error'."""
        err = CacheValidationError("type mismatch")
        assert err.error_code == "validation_error"

    def test_custom_error_code(self) -> None:
        """Custom error_code is preserved."""
        err = CacheValidationError("type mismatch", error_code="type_check")
        assert err.error_code == "type_check"


class TestCacheSizeLimitError:
    """Tests for CacheSizeLimitError."""

    def test_message_prefixed(self) -> None:
        """Message gets 'Cache size limit error: ' prefix."""
        err = CacheSizeLimitError("too big")
        assert str(err) == "Cache size limit error: too big"

    def test_default_error_code(self) -> None:
        """Default error_code is 'size_limit_exceeded'."""
        err = CacheSizeLimitError("too big")
        assert err.error_code == "size_limit_exceeded"

    def test_custom_error_code(self) -> None:
        """Custom error_code is preserved."""
        err = CacheSizeLimitError("too big", error_code="overflow")
        assert err.error_code == "overflow"


class TestCacheNotFoundError:
    """Tests for CacheNotFoundError."""

    def test_message_prefixed(self) -> None:
        """Message gets 'Cache not found error: ' prefix."""
        err = CacheNotFoundError("missing key")
        assert str(err) == "Cache not found error: missing key"

    def test_default_error_code(self) -> None:
        """Default error_code is 'not_found'."""
        err = CacheNotFoundError("missing key")
        assert err.error_code == "not_found"

    def test_custom_error_code(self) -> None:
        """Custom error_code is preserved."""
        err = CacheNotFoundError("missing key", error_code="gone")
        assert err.error_code == "gone"


class TestCacheExpiredError:
    """Tests for CacheExpiredError."""

    def test_message_prefixed(self) -> None:
        """Message gets 'Cache expired error: ' prefix."""
        err = CacheExpiredError("stale")
        assert str(err) == "Cache expired error: stale"

    def test_default_error_code(self) -> None:
        """Default error_code is 'expired'."""
        err = CacheExpiredError("stale")
        assert err.error_code == "expired"

    def test_custom_error_code(self) -> None:
        """Custom error_code is preserved."""
        err = CacheExpiredError("stale", error_code="ttl")
        assert err.error_code == "ttl"


class TestCacheIntegrityError:
    """Tests for CacheIntegrityError."""

    def test_message_prefixed(self) -> None:
        """Message gets 'Cache integrity error: ' prefix."""
        err = CacheIntegrityError("hash mismatch")
        assert str(err) == "Cache integrity error: hash mismatch"

    def test_default_error_code(self) -> None:
        """Default error_code is 'integrity_error'."""
        err = CacheIntegrityError("hash mismatch")
        assert err.error_code == "integrity_error"

    def test_custom_error_code(self) -> None:
        """Custom error_code is preserved."""
        err = CacheIntegrityError("hash mismatch", error_code="corrupt")
        assert err.error_code == "corrupt"


class TestCachePermissionError:
    """Tests for CachePermissionError."""

    def test_message_prefixed(self) -> None:
        """Message gets 'Cache permission error: ' prefix."""
        err = CachePermissionError("denied")
        assert str(err) == "Cache permission error: denied"

    def test_default_error_code(self) -> None:
        """Default error_code is 'permission_error'."""
        err = CachePermissionError("denied")
        assert err.error_code == "permission_error"

    def test_custom_error_code(self) -> None:
        """Custom error_code is preserved."""
        err = CachePermissionError("denied", error_code="forbidden")
        assert err.error_code == "forbidden"


class TestCacheTimeoutError:
    """Tests for CacheTimeoutError."""

    def test_message_prefixed(self) -> None:
        """Message gets 'Cache timeout error: ' prefix."""
        err = CacheTimeoutError("took too long")
        assert str(err) == "Cache timeout error: took too long"

    def test_default_error_code(self) -> None:
        """Default error_code is 'timeout'."""
        err = CacheTimeoutError("took too long")
        assert err.error_code == "timeout"

    def test_custom_error_code(self) -> None:
        """Custom error_code is preserved."""
        err = CacheTimeoutError("took too long", error_code="deadline")
        assert err.error_code == "deadline"


class TestAllSubclassesAreCacheErrors:
    """Verify all exception subclasses inherit from CacheError."""

    @pytest.mark.parametrize(
        "exc_class",
        [
            CacheConnectionError,
            CacheSerializationError,
            CacheValidationError,
            CacheSizeLimitError,
            CacheNotFoundError,
            CacheExpiredError,
            CacheIntegrityError,
            CachePermissionError,
            CacheTimeoutError,
        ],
    )
    def test_is_subclass_of_cache_error(self, exc_class: type) -> None:
        """Every cache exception subclass inherits from CacheError."""
        assert issubclass(exc_class, CacheError)

    @pytest.mark.parametrize(
        "exc_class",
        [
            CacheConnectionError,
            CacheSerializationError,
            CacheValidationError,
            CacheSizeLimitError,
            CacheNotFoundError,
            CacheExpiredError,
            CacheIntegrityError,
            CachePermissionError,
            CacheTimeoutError,
        ],
    )
    def test_is_raiseable(self, exc_class: type) -> None:
        """Every cache exception subclass can be raised and caught as CacheError."""
        with pytest.raises(CacheError):
            raise exc_class("test")
