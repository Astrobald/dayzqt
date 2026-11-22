"""Qt-free signal-like callback registry.

``CallbackSignal`` exposes the ``connect`` / ``emit`` surface that Qt
signals provide, so core services can notify listeners without importing
PyQt6. Delivery is synchronous on the emitting thread unless a ``marshal``
callable is supplied — the GUI composition root injects one that hops onto
the Qt main thread, matching queued-signal semantics.
"""

from __future__ import annotations

import inspect
from collections.abc import Callable
from typing import Any

from core.utils.safe_logging import get_safe_logger

logger = get_safe_logger(__name__)

Callback = Callable[..., None]
Marshal = Callable[[Callable[[], None]], None]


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
        self._callbacks: list[tuple[Callback, Callback]] = []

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
        # Equality (not identity) so repeated accesses to the same bound
        # method deduplicate and disconnect correctly, like Qt does.
        if all(original != callback for original, _ in self._callbacks):
            self._callbacks.append((callback, self._adapt(callback)))
        return callback

    def disconnect(self, callback: Callback) -> None:
        """Remove ``callback`` if registered."""
        self._callbacks = [pair for pair in self._callbacks if pair[0] != callback]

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
        if not positional:
            return lambda *args, **kwargs: callback()
        return lambda *args, **kwargs: callback(*args[:positional])

    @property
    def receivers(self) -> int:
        """Number of registered callbacks."""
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
        for _original, adapted in list(self._callbacks):
            try:
                adapted(*args)
            except Exception:  # pylint: disable=broad-exception-caught
                logger.exception(
                    "CallbackSignal %s callback %r failed",
                    self.name or id(self),
                    _original,
                )
