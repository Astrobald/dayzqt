"""Tests for the AsyncSignal utility."""

from __future__ import annotations

from typing import Any
from unittest.mock import MagicMock

from core.utils.async_signals import AsyncSignal


class TestConnect:
    """Tests for AsyncSignal.connect."""

    def test_connect_appends_slot(self) -> None:
        """A connected callable appears in the internal slot list."""
        signal = AsyncSignal()

        def slot() -> None:
            pass

        signal.connect(slot)
        assert slot in signal._slots

    def test_connect_idempotent(self) -> None:
        """Connecting the same slot twice does not duplicate."""
        signal = AsyncSignal()

        def slot() -> None:
            pass

        signal.connect(slot)
        signal.connect(slot)
        assert signal._slots.count(slot) == 1

    def test_connect_distinct_slots(self) -> None:
        """Multiple distinct slots can be connected."""
        signal = AsyncSignal()

        def slot_a() -> None:
            pass

        def slot_b() -> None:
            pass

        signal.connect(slot_a)
        signal.connect(slot_b)
        assert slot_a in signal._slots
        assert slot_b in signal._slots
        assert len(signal._slots) == 2


class TestDisconnect:
    """Tests for AsyncSignal.disconnect."""

    def test_disconnect_removes_slot(self) -> None:
        """A disconnected slot is removed."""
        signal = AsyncSignal()

        def slot() -> None:
            pass

        signal.connect(slot)
        signal.disconnect(slot)
        assert slot not in signal._slots

    def test_disconnect_unknown_slot_is_noop(self) -> None:
        """Disconnecting a slot that was never connected is a no-op."""
        signal = AsyncSignal()

        def slot_a() -> None:
            pass

        def slot_b() -> None:
            pass

        signal.connect(slot_a)
        signal.disconnect(slot_b)
        assert len(signal._slots) == 1

    def test_disconnect_non_connected_no_error(self) -> None:
        """Disconnecting from empty signal list does not raise."""
        signal = AsyncSignal()

        def slot() -> None:
            pass

        signal.disconnect(slot)
        assert len(signal._slots) == 0


class TestEmit:
    """Tests for AsyncSignal.emit."""

    def test_emit_calls_slot_with_args(self) -> None:
        """emit forwards positional and keyword arguments to the slot."""
        signal = AsyncSignal()
        mock = MagicMock()
        signal.connect(mock)
        signal.emit(1, 2, key="value")
        mock.assert_called_once_with(1, 2, key="value")

    def test_emit_calls_multiple_slots(self) -> None:
        """All connected slots are called."""
        signal = AsyncSignal()
        mock_a = MagicMock()
        mock_b = MagicMock()
        signal.connect(mock_a)
        signal.connect(mock_b)
        signal.emit("hello")
        mock_a.assert_called_once_with("hello")
        mock_b.assert_called_once_with("hello")

    def test_emit_handles_coroutine_slot(self) -> None:
        """Coroutine slots are detected and called without crashing."""
        signal = AsyncSignal()

        async def async_slot(data: str) -> None:
            pass

        signal.connect(async_slot)
        signal.emit("data")

    def test_emit_slot_raises_runtime_error_is_swallowed(self) -> None:
        """A RuntimeError in a slot does not propagate."""
        signal = AsyncSignal()

        def bad_slot() -> None:
            raise RuntimeError("boom")

        signal.connect(bad_slot)
        signal.emit()

    def test_emit_slot_raises_type_error_is_swallowed(self) -> None:
        """A TypeError in a slot does not propagate."""
        signal = AsyncSignal()

        def bad_slot() -> None:
            raise TypeError("boom")

        signal.connect(bad_slot)
        signal.emit()

    def test_emit_slot_raises_value_error_is_swallowed(self) -> None:
        """A ValueError in a slot does not propagate."""
        signal = AsyncSignal()

        def bad_slot() -> None:
            raise ValueError("boom")

        signal.connect(bad_slot)
        signal.emit()

    def test_emit_no_slots_is_safe(self) -> None:
        """Emitting with no connected slots does not raise."""
        signal = AsyncSignal()
        signal.emit()

    def test_emit_with_slot_disconnecting_another(self) -> None:
        """A slot that disconnects another slot during emit does not crash."""
        signal = AsyncSignal()
        mock_a = MagicMock()
        mock_b = MagicMock()

        def a_disconnects_b(*args: Any, **kwargs: Any) -> None:
            signal.disconnect(mock_b)

        mock_a.side_effect = a_disconnects_b

        signal.connect(mock_a)
        signal.connect(mock_b)
        signal.emit()

        mock_a.assert_called_once()


class TestEmitSync:
    """Tests for AsyncSignal.emit_sync."""

    def test_emit_sync_is_alias_for_emit(self) -> None:
        """emit_sync behaves identically to emit."""
        signal = AsyncSignal()
        mock = MagicMock()
        signal.connect(mock)
        signal.emit_sync(42)
        mock.assert_called_once_with(42)


class TestCall:
    """Tests for AsyncSignal.__call__."""

    def test_call_is_alias_for_emit(self) -> None:
        """Calling the signal directly delegates to emit."""
        signal = AsyncSignal()
        mock = MagicMock()
        signal.connect(mock)
        signal("test_value")
        mock.assert_called_once_with("test_value")


class TestInit:
    """Tests for AsyncSignal.__init__."""

    def test_init_starts_with_empty_slots(self) -> None:
        """A new signal has no connected slots."""
        signal = AsyncSignal()
        assert signal._slots == []

    def test_init_has_lock(self) -> None:
        """A threading.Lock is created for thread-safe access."""
        signal = AsyncSignal()
        assert signal._lock is not None
        assert hasattr(signal._lock, "acquire")
        assert hasattr(signal._lock, "release")
