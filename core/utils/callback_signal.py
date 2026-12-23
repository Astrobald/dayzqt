"""Qt-free signal-like callback registry.

``CallbackSignal`` exposes the ``connect`` / ``emit`` surface that Qt
signals provide, so core services can notify listeners without importing
PyQt6. Delivery is synchronous on the emitting thread unless a ``marshal``
callable is supplied — the GUI composition root injects one that hops onto
the Qt main thread, matching queued-signal semantics.
"""

from __future__ import annotations

import inspect
import weakref
from collections.abc import Callable
from typing import Any

from core.utils.safe_logging import get_safe_logger

logger = get_safe_logger(__name__)

Callback = Callable[..., None]
Marshal = Callable[[Callable[[], None]], None]

# Registered entry: (original, adapted, owner_ref, func, method_name).
# Bound methods are held through a weak reference to their owner so a
# destroyed receiver (e.g. a closed widget) is pruned instead of being
# called forever, mirroring Qt signal auto-disconnect. Plain callables
# keep a strong reference, as before.
_Entry = tuple[
    "Callback | None",
    Callback,
    "weakref.ReferenceType[Any] | None",
    "Callable[..., Any] | None",
    "str | None",
]


class CallbackSignal:
    """Minimal signal replacement based on registered callbacks.

    Attributes:
        name: Optional label used in ``repr`` for debugging.

    """

    def __init__(self, name: str = "", marshal: Marshal | None = None) -> None:
        """Initialize the signal.

        Args:
            name: Optional name shown by ``repr``.
            marshal: Optional callable receiving a nullary delivery
                function; used to hop onto another thread (e.g. the Qt
                GUI thread). ``None`` delivers synchronously.

        """
        self.name = name
        self._marshal = marshal
        self._callbacks: list[_Entry] = []

    def __repr__(self) -> str:
        """Return a debug representation including the signal name."""
        return f"<CallbackSignal {self.name or id(self)}>"

    def connect(self, callback: Callback, *args: Any, **kwargs: Any) -> Callback:
        """Register ``callback`` for emission.

        Extra positional/keyword arguments (e.g. Qt connection types) are
        accepted and ignored so call sites written for Qt signals keep
        working.

        Returns:
            The registered callback, for decorator-style usage.

        """
        self._prune_dead()
        if inspect.ismethod(callback):
            owner = callback.__self__
            func = callback.__func__
            try:
                owner_ref: weakref.ReferenceType[Any] | None = weakref.ref(owner)
            except TypeError:
                owner_ref = None
            if owner_ref is not None:
                # Identity of owner + function, like Qt deduplication of
                # repeated bound-method accesses (fn.__self__ / __func__).
                if not any(
                    entry[2] is not None and entry[2]() is owner and entry[3] is func
                    for entry in self._callbacks
                ):
                    self._callbacks.append(
                        (
                            None,
                            self._adapt_method(owner_ref, func, callback),
                            owner_ref,
                            func,
                            func.__name__,
                        )
                    )
                return callback
        # Equality (not identity) so equal plain callables deduplicate.
        if all(entry[0] is None or entry[0] != callback for entry in self._callbacks):
            self._callbacks.append((callback, self._adapt(callback), None, None, None))
        return callback

    def disconnect(self, callback: Callback) -> None:
        """Remove ``callback`` if registered."""
        self._prune_dead()
        if inspect.ismethod(callback):
            owner = callback.__self__
            func = callback.__func__
            self._callbacks = [
                entry
                for entry in self._callbacks
                if not (
                    entry[2] is not None and entry[2]() is owner and entry[3] is func
                )
            ]
            return
        self._callbacks = [
            entry
            for entry in self._callbacks
            if entry[0] is None or entry[0] != callback
        ]

    def _prune_dead(self) -> None:
        """Drop bound-method entries whose owner has been destroyed."""
        self._callbacks = [
            entry
            for entry in self._callbacks
            if entry[2] is None or entry[2]() is not None
        ]

    @staticmethod
    def _adapt(callback: Callback) -> Callback:
        """Adapt ``callback`` to tolerate surplus emission arguments.

        Qt signals drop signal arguments that the connected slot does not
        declare; this mirrors that behaviour so slots written for Qt
        signals keep working. Callables whose signature cannot be
        inspected are invoked with all emitted arguments unchanged.
        """
        try:
            parameters = list(inspect.signature(callback).parameters.values())
        except (TypeError, ValueError):
            return callback
        if any(p.kind is p.VAR_POSITIONAL for p in parameters):
            return callback
        positional = sum(
            p.kind in (p.POSITIONAL_ONLY, p.POSITIONAL_OR_KEYWORD) for p in parameters
        )
        required = sum(
            1
            for p in parameters
            if p.kind in (p.POSITIONAL_ONLY, p.POSITIONAL_OR_KEYWORD)
            and p.default is p.empty
        )

        def _call_with_surplus_args(*args: Any, **kwargs: Any) -> None:
            if len(args) < required:
                return
            call_args = list(args[:positional])
            for p in parameters:
                if (
                    p.kind in (p.POSITIONAL_ONLY, p.POSITIONAL_OR_KEYWORD)
                    and p.default is not p.empty
                    and len(call_args) < positional
                ):
                    call_args.append(p.default)
            callback(*call_args, **kwargs)

        return _call_with_surplus_args

    @staticmethod
    def _adapt_method(
        owner_ref: weakref.ReferenceType[Any],
        func: Callable[..., Any],
        callback: Callback,
    ) -> Callback:
        """Adapt a bound method, resolving its owner weakly at call time."""
        try:
            parameters = list(inspect.signature(callback).parameters.values())
        except (TypeError, ValueError):
            parameters = []

        def _call(*args: Any, **kwargs: Any) -> None:
            owner = owner_ref()
            if owner is None:
                return
            method = getattr(owner, func.__name__)
            if any(p.kind is p.VAR_POSITIONAL for p in parameters):
                method(*args, **kwargs)
                return
            positional = sum(
                p.kind in (p.POSITIONAL_ONLY, p.POSITIONAL_OR_KEYWORD)
                for p in parameters
            )
            if not positional:
                method()
            else:
                method(*args[:positional])

        return _call

    @property
    def receivers(self) -> int:
        """Number of registered callbacks."""
        self._prune_dead()
        return len(self._callbacks)

    def emit(self, *args: Any) -> None:
        """Deliver ``args`` to every registered callback.

        With a ``marshal`` callable the whole delivery is scheduled
        through it; otherwise callbacks run synchronously. A failing
        callback is logged and does not prevent the others from running.
        """

        def deliver() -> None:
            """Deliver the captured args to all callbacks."""
            self._deliver(args)

        if self._marshal is not None:
            self._marshal(deliver)
        else:
            deliver()

    def _deliver(self, args: tuple[Any, ...]) -> None:
        """Invoke all callbacks, isolating per-callback failures."""
        self._prune_dead()
        for original, adapted, _owner_ref, _func, _name in list(self._callbacks):
            try:
                adapted(*args)
            except Exception:  # pylint: disable=broad-exception-caught
                logger.exception(
                    "CallbackSignal %s callback %r failed",
                    self.name or id(self),
                    original if original is not None else adapted,
                )
