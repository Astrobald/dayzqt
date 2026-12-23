"""Tests for gui.common.worker_cancellation helpers."""

from __future__ import annotations

import threading

from gui.common.worker_cancellation import (
    is_cancel_requested,
    is_cancellable,
    request_cancel,
)


class _Token:
    """Token-like object with ``cancel``/``is_cancelled``."""

    def __init__(self) -> None:
        self.cancelled = False

    def cancel(self) -> None:
        self.cancelled = True

    def is_cancelled(self) -> bool:
        return self.cancelled


class TestIsCancellable:
    def test_threading_event_is_cancellable(self) -> None:
        assert is_cancellable(threading.Event()) is True

    def test_token_like_is_cancellable(self) -> None:
        assert is_cancellable(_Token()) is True

    def test_plain_object_is_not_cancellable(self) -> None:
        assert is_cancellable(object()) is False


class TestRequestCancel:
    def test_threading_event_is_set(self) -> None:
        event = threading.Event()
        request_cancel(event)
        assert event.is_set() is True

    def test_token_like_is_cancelled(self) -> None:
        token = _Token()
        request_cancel(token)
        assert token.cancelled is True

    def test_plain_object_is_ignored(self) -> None:
        request_cancel(object())


class TestIsCancelRequested:
    def test_threading_event(self) -> None:
        event = threading.Event()
        assert is_cancel_requested(event) is False
        event.set()
        assert is_cancel_requested(event) is True

    def test_token_like(self) -> None:
        token = _Token()
        assert is_cancel_requested(token) is False
        token.cancel()
        assert is_cancel_requested(token) is True

    def test_plain_object(self) -> None:
        assert is_cancel_requested(object()) is False
