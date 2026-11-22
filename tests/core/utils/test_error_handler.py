"""Tests for handle_mod_errors decorator."""

from __future__ import annotations

import asyncio
import inspect
from typing import Any

import pytest

from core.utils.error_handler import handle_mod_errors


class TestAsyncWrapper:
    """Tests for async function wrapping."""

    @pytest.mark.asyncio
    async def test_async_success(self) -> None:
        """Async function returns value on success."""

        @handle_mod_errors(default_return="fallback")
        async def success() -> str:
            return "ok"

        result = await success()
        assert result == "ok"

    @pytest.mark.asyncio
    async def test_async_exception_returns_default(self) -> None:
        """Async exception returns default_return."""

        @handle_mod_errors(default_return="fallback")
        async def fail() -> str:
            raise ValueError("test error")

        result = await fail()
        assert result == "fallback"

    @pytest.mark.asyncio
    async def test_async_cancelled_error_reraised(self) -> None:
        """CancelledError is re-raised after logging."""

        @handle_mod_errors(default_return=None)
        async def cancelled_func() -> str:
            raise asyncio.CancelledError("cancelled")

        with pytest.raises(asyncio.CancelledError):
            await cancelled_func()

    @pytest.mark.asyncio
    async def test_async_with_custom_args(self) -> None:
        """Async wrapper passes arguments correctly."""

        @handle_mod_errors(default_return=0)
        async def add(a: int, b: int) -> int:
            return a + b

        result = await add(3, 4)
        assert result == 7

    @pytest.mark.asyncio
    async def test_async_os_error_returns_default(self) -> None:
        """OSError is caught and returns default."""

        @handle_mod_errors(default_return=False)
        async def fail() -> bool:
            raise OSError("disk error")

        result = await fail()
        assert result is False

    @pytest.mark.asyncio
    async def test_async_type_error_returns_default(self) -> None:
        """TypeError is caught and returns default."""

        @handle_mod_errors(default_return=None)
        async def fail() -> None:
            raise TypeError("bad type")

        result = await fail()
        assert result is None

    @pytest.mark.asyncio
    async def test_async_attribute_error_returns_default(self) -> None:
        """AttributeError is caught and returns default."""

        @handle_mod_errors(default_return={})
        async def fail() -> dict[str, Any]:
            raise AttributeError("no attr")

        result = await fail()
        assert result == {}

    @pytest.mark.asyncio
    async def test_async_runtime_error_returns_default(self) -> None:
        """RuntimeError is caught and returns default."""

        @handle_mod_errors(default_return=42)
        async def fail() -> int:
            raise RuntimeError("boom")

        result = await fail()
        assert result == 42

    @pytest.mark.asyncio
    async def test_async_connection_error_returns_default(self) -> None:
        """ConnectionError is caught and returns default."""

        @handle_mod_errors(default_return=False)
        async def fail() -> bool:
            raise ConnectionError("network down")

        result = await fail()
        assert result is False

    @pytest.mark.asyncio
    async def test_async_key_error_returns_default(self) -> None:
        """KeyError is caught and returns default."""

        @handle_mod_errors(default_return={})
        async def fail() -> dict[str, Any]:
            raise KeyError("missing key")

        result = await fail()
        assert result == {}

    @pytest.mark.asyncio
    async def test_preserves_function_name(self) -> None:
        """functools.wraps preserves __name__."""

        @handle_mod_errors()
        async def my_func() -> None:
            pass

        assert my_func.__name__ == "my_func"

    @pytest.mark.asyncio
    async def test_preserves_function_docs(self) -> None:
        """functools.wraps preserves __doc__."""

        @handle_mod_errors()
        async def my_func() -> None:
            """My docstring."""

        assert my_func.__doc__ == "My docstring."


class TestSyncWrapper:
    """Tests for sync function wrapping."""

    def test_sync_success(self) -> None:
        """Sync function returns value on success."""

        @handle_mod_errors(default_return="fallback")
        def success() -> str:
            return "ok"

        result = success()
        assert result == "ok"

    def test_sync_exception_returns_default(self) -> None:
        """Sync exception returns default_return."""

        @handle_mod_errors(default_return="fallback")
        def fail() -> str:
            raise ValueError("test error")

        result = fail()
        assert result == "fallback"

    def test_sync_os_error_returns_default(self) -> None:
        """OSError is caught and returns default."""

        @handle_mod_errors(default_return=False)
        def fail() -> bool:
            raise OSError("disk error")

        result = fail()
        assert result is False

    def test_sync_type_error_returns_default(self) -> None:
        """TypeError is caught and returns default."""

        @handle_mod_errors(default_return=None)
        def fail() -> None:
            raise TypeError("bad type")

        result = fail()
        assert result is None

    def test_sync_attribute_error_returns_default(self) -> None:
        """AttributeError is caught and returns default."""

        @handle_mod_errors(default_return={})
        def fail() -> dict[str, Any]:
            raise AttributeError("no attr")

        result = fail()
        assert result == {}

    def test_sync_runtime_error_returns_default(self) -> None:
        """RuntimeError is caught and returns default."""

        @handle_mod_errors(default_return=42)
        def fail() -> int:
            raise RuntimeError("boom")

        result = fail()
        assert result == 42

    def test_sync_connection_error_returns_default(self) -> None:
        """ConnectionError is caught and returns default."""

        @handle_mod_errors(default_return=False)
        def fail() -> bool:
            raise ConnectionError("network down")

        result = fail()
        assert result is False

    def test_sync_key_error_returns_default(self) -> None:
        """KeyError is caught and returns default."""

        @handle_mod_errors(default_return={})
        def fail() -> dict[str, Any]:
            raise KeyError("missing key")

        result = fail()
        assert result == {}

    def test_sync_with_args(self) -> None:
        """Sync wrapper passes arguments correctly."""

        @handle_mod_errors(default_return=0)
        def add(a: int, b: int) -> int:
            return a + b

        result = add(3, 4)
        assert result == 7

    def test_sync_preserves_function_name(self) -> None:
        """functools.wraps preserves __name__ for sync."""

        @handle_mod_errors()
        def my_func() -> None:
            pass

        assert my_func.__name__ == "my_func"


class TestDecoratorFactory:
    """Tests for handle_mod_errors decorator factory behavior."""

    def test_returns_decorator(self) -> None:
        """handle_mod_errors returns a decorator callable."""
        result = handle_mod_errors()
        assert callable(result)

    def test_decorator_wraps_func(self) -> None:
        """The decorator wraps and returns a callable."""

        decorator = handle_mod_errors(default_return=None)

        @decorator
        def my_func() -> str:
            return "hello"

        assert callable(my_func)
        assert my_func() == "hello"

    def test_default_return_none(self) -> None:
        """Default default_return is None."""

        @handle_mod_errors()
        def fail() -> None:
            raise ValueError()

        assert fail() is None

    def test_default_return_empty_list(self) -> None:
        """Custom default_return works."""

        @handle_mod_errors(default_return=[])
        def fail() -> list[str]:
            raise ValueError()

        assert fail() == []

    def test_default_return_custom_object(self) -> None:
        """Any object can be used as default_return."""
        sentinel = object()

        @handle_mod_errors(default_return=sentinel)
        def fail() -> None:
            raise ValueError()

        assert fail() is sentinel

    def test_exception_type_arg_accepted(self) -> None:
        """exception_type argument is accepted (reserved for future use)."""
        from core.utils.exceptions import ModOperationError

        @handle_mod_errors(exception_type=ModOperationError)
        async def my_async() -> str:
            return "ok"

        assert inspect.iscoroutinefunction(my_async)
        assert my_async.__name__ == "my_async"

    def test_wrapped_async_is_coroutine_function(self) -> None:
        """Async functions wrapped are still detected as coroutines."""

        @handle_mod_errors()
        async def my_async() -> None:
            pass

        assert asyncio.iscoroutinefunction(my_async)

    def test_wrapped_sync_is_not_coroutine_function(self) -> None:
        """Sync functions wrapped are not coroutines."""

        @handle_mod_errors()
        def my_sync() -> None:
            pass

        assert not asyncio.iscoroutinefunction(my_sync)
