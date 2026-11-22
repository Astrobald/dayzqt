"""Error handling utilities for mod services.

This module provides decorators that standardize exception handling across
the mod-management layer. They are designed for **fire-and-forget** call
sites where the caller cannot meaningfully handle a failure: the error is
logged with full context, the operation returns a safe default, and the
caller continues.

The decorators are **not** appropriate for places where the caller wants
to react to the failure (e.g. UI feedback, retry). For those, let the
exception propagate and use :class:`core.utils.exceptions.DayZQtError`
subclasses to convey structured error information.

Public surface:
    * :func:`handle_mod_errors` — decorator factory that wraps both sync
      and async callables, catches every :class:`Exception` (except
      :class:`asyncio.CancelledError`, which is re-raised so task
      cancellation semantics are preserved).
"""

import asyncio
import functools
import inspect
from collections.abc import Callable
from typing import Any, TypeVar

from core.utils.exceptions import DayZQtError, ModOperationError
from core.utils.safe_logging import get_safe_logger

__all__ = ["handle_mod_errors"]

T = TypeVar("T")
logger = get_safe_logger(__name__)


def handle_mod_errors(
    default_return: Any = None,
    exception_type: type[DayZQtError] = ModOperationError,
) -> Callable[[Callable[..., Any]], Callable[..., Any]]:
    """Wrap a mod-service callable with standardized error handling.

    The returned decorator detects whether ``func`` is a coroutine
    function and produces the matching wrapper:

        * **Async** callable: cancellation is honoured (``CancelledError``
          is re-raised after logging), other exceptions are logged with
          ``exc_info=True`` and the wrapper returns ``default_return``.
        * **Sync** callable: every ``Exception`` is caught, logged with
          ``exc_info=True`` and replaced by ``default_return``.

    Note:
        The ``exception_type`` argument is reserved for future use
        (typed re-raise of a domain-specific exception). It is currently
        accepted for API stability but does not filter which exceptions
        are caught — all ``Exception`` subclasses are handled uniformly.

    Args:
        default_return: Value returned when the wrapped call raises.
            Defaults to ``None``.
        exception_type: Domain exception class reserved for future
            typed re-raise. Defaults to :class:`ModOperationError`.

    Returns:
        A decorator that wraps the target callable while preserving its
        signature (via :func:`functools.wraps`).

    Example:
        Suppress errors in a fire-and-forget mod cleanup::

            @handle_mod_errors(default_return=False)
            async def cleanup_orphaned_mods() -> bool:
                await self._facade.purge()
                return True

    """
    del exception_type  # reserved for future typed re-raise

    def decorator(func: Callable[..., Any]) -> Callable[..., Any]:
        @functools.wraps(func)
        async def async_wrapper(*args: Any, **kwargs: Any) -> Any:
            try:
                return await func(*args, **kwargs)
            except asyncio.CancelledError:
                logger.info("Operation %s was cancelled", func.__name__)
                raise
            except Exception as e:
                logger.error(
                    "Error in mod operation %s: %s",
                    func.__name__,
                    e,
                    exc_info=True,
                )
                return default_return

        @functools.wraps(func)
        def sync_wrapper(*args: Any, **kwargs: Any) -> Any:
            try:
                return func(*args, **kwargs)
            except Exception as e:
                logger.error(
                    "Error in mod operation %s: %s",
                    func.__name__,
                    e,
                    exc_info=True,
                )
                return default_return

        if inspect.iscoroutinefunction(func):
            return async_wrapper
        return sync_wrapper

    return decorator
