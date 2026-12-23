"""Shared cancellation helpers for background workers."""

import threading
from typing import Any


def is_cancellable(obj: Any) -> bool:
    """Return True if ``obj`` is a threading.Event or a token-like object."""
    if isinstance(obj, threading.Event):
        return True
    return callable(getattr(obj, "cancel", None)) or hasattr(obj, "is_cancelled")


def request_cancel(event: Any) -> None:
    """Request cancellation on the event or token."""
    if isinstance(event, threading.Event):
        event.set()
        return
    cancel = getattr(event, "cancel", None)
    if callable(cancel):
        cancel()


def is_cancel_requested(event: Any) -> bool:
    """Return True if cancellation was requested on the event or token."""
    if isinstance(event, threading.Event):
        return event.is_set()
    is_cancelled = getattr(event, "is_cancelled", None)
    if is_cancelled is not None:
        if callable(is_cancelled):
            return bool(is_cancelled())
        return bool(is_cancelled)
    return False
