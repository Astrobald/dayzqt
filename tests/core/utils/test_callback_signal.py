"""Unit tests for core.utils.callback_signal.CallbackSignal."""

from typing import Any
from unittest.mock import MagicMock

from core.utils.callback_signal import CallbackSignal


class TestConnectEmit:
    """Basic connect/emit behaviour."""

    def test_emit_calls_callback_with_args(self) -> None:
        sig = CallbackSignal("test")
        cb = MagicMock()
        sig.connect(cb)
        sig.emit("a", 1)
        cb.assert_called_once_with("a", 1)

    def test_connect_returns_callback(self) -> None:
        sig = CallbackSignal()
        cb = MagicMock()
        assert sig.connect(cb) is cb

    def test_multiple_callbacks_all_called(self) -> None:
        sig = CallbackSignal()
        cb1, cb2 = MagicMock(), MagicMock()
        sig.connect(cb1)
        sig.connect(cb2)
        sig.emit()
        cb1.assert_called_once_with()
        cb2.assert_called_once_with()

    def test_failing_callback_does_not_block_others(self) -> None:
        sig = CallbackSignal()
        bad = MagicMock(side_effect=RuntimeError("boom"))
        good = MagicMock()
        sig.connect(bad)
        sig.connect(good)
        sig.emit()
        good.assert_called_once_with()

    def test_receivers_counts_callbacks(self) -> None:
        sig = CallbackSignal()
        assert sig.receivers == 0
        sig.connect(MagicMock())
        assert sig.receivers == 1


class TestDisconnect:
    """disconnect() removes registered callbacks."""

    def test_disconnect_removes_callback(self) -> None:
        sig = CallbackSignal()
        cb = MagicMock()
        sig.connect(cb)
        sig.disconnect(cb)
        sig.emit()
        cb.assert_not_called()

    def test_disconnect_unknown_is_noop(self) -> None:
        sig = CallbackSignal()
        sig.disconnect(MagicMock())  # must not raise

    def test_bound_method_dedup_and_disconnect(self) -> None:
        """Repeated bound-method accesses compare equal like Qt slots."""

        class Owner:
            def __init__(self) -> None:
                self.calls = 0

            def slot(self) -> None:
                self.calls += 1

        owner = Owner()
        sig = CallbackSignal()
        sig.connect(owner.slot)
        sig.connect(owner.slot)  # same bound method, new object
        sig.emit()
        assert owner.calls == 1
        sig.disconnect(owner.slot)
        sig.emit()
        assert owner.calls == 1


class TestArityAdaptation:
    """Surplus emission args are dropped, mirroring Qt slot semantics."""

    def test_zero_arg_callback_receives_no_args(self) -> None:
        sig = CallbackSignal()
        calls: list[tuple[Any, ...]] = []

        def slot() -> None:
            calls.append(())

        sig.connect(slot)
        sig.emit("server_id", {"k": "v"})
        assert calls == [()]

    def test_fewer_params_than_emitted(self) -> None:
        sig = CallbackSignal()
        received: list[tuple[Any, ...]] = []

        def slot(server_id: str) -> None:
            received.append((server_id,))

        sig.connect(slot)
        sig.emit("id1", {"extra": "dict"})
        assert received == [("id1",)]

    def test_exact_arity_unchanged(self) -> None:
        sig = CallbackSignal()
        received: list[tuple[Any, ...]] = []

        def slot(a: str, b: int) -> None:
            received.append((a, b))

        sig.connect(slot)
        sig.emit("x", 2)
        assert received == [("x", 2)]

    def test_varargs_callback_gets_all_args(self) -> None:
        sig = CallbackSignal()
        received: list[tuple[Any, ...]] = []

        def slot(*args: object) -> None:
            received.append(args)

        sig.connect(slot)
        sig.emit(1, 2, 3)
        assert received == [(1, 2, 3)]

    def test_too_few_emitted_skips_slot(self) -> None:
        sig = CallbackSignal()
        received: list[Any] = []

        def slot(server_id: str) -> None:
            received.append(server_id)

        sig.connect(slot)
        sig.emit()
        assert received == []

    def test_default_params_tolerate_fewer_emitted(self) -> None:
        sig = CallbackSignal()
        received: list[tuple[Any, ...]] = []

        def slot(a: str, b: str = "d") -> None:
            received.append((a, b))

        sig.connect(slot)
        sig.emit("only")
        assert received == [("only", "d")]


class TestMarshal:
    """marshal callable controls delivery scheduling."""

    def test_marshal_receives_delivery_callable(self) -> None:
        scheduled: list[Any] = []
        sig = CallbackSignal(marshal=scheduled.append)
        cb = MagicMock()
        sig.connect(cb)
        sig.emit("x")
        assert len(scheduled) == 1
        cb.assert_not_called()  # not delivered until marshal runs it
        scheduled[0]()
        cb.assert_called_once_with("x")


class TestWeakReceiverPruning:
    """Bound-method receivers are pruned once their owner is gone."""

    def test_dead_receiver_pruned_and_not_called(self) -> None:
        import gc

        sig = CallbackSignal()
        calls: list[str] = []

        class Receiver:
            def on_event(self, value: str) -> None:
                calls.append(value)

        receiver = Receiver()
        sig.connect(receiver.on_event)
        sig.emit("alive")
        assert calls == ["alive"]
        assert sig.receivers == 1

        del receiver
        gc.collect()

        assert sig.receivers == 0
        sig.emit("dead")
        assert calls == ["alive"]

    def test_bound_method_dedup_and_disconnect(self) -> None:
        sig = CallbackSignal()

        class Receiver:
            def __init__(self) -> None:
                self.calls = 0

            def on_event(self) -> None:
                self.calls += 1

        receiver = Receiver()
        sig.connect(receiver.on_event)
        sig.connect(receiver.on_event)
        assert sig.receivers == 1
        sig.emit()
        assert receiver.calls == 1
        sig.disconnect(receiver.on_event)
        assert sig.receivers == 0
