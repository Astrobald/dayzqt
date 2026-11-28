"""A thread-safe boolean flag for multi-writer state guards."""

import threading


class ThreadSafeFlag:
    """Boolean flag whose reads and writes are serialized by a lock.

    Replacement for bare ``self._flag: bool`` attributes mutated from
    several methods or callbacks. Guarantees that every read observes a
    complete write and offers an atomic test-and-set for re-entrance
    guards.

    Attributes:
        value: Current boolean value.

    """

    def __init__(self, initial: bool = False) -> None:
        """Initialize the flag.

        Args:
            initial: Starting value.

        """
        self._lock = threading.Lock()
        self._value = initial

    @property
    def value(self) -> bool:
        """Get the current value."""
        with self._lock:
            return self._value

    @value.setter
    def value(self, new_value: bool) -> None:
        """Set the value."""
        with self._lock:
            self._value = new_value

    def get_and_set(self, new_value: bool) -> bool:
        """Atomically set a new value and return the previous one.

        Useful for re-entrance guards: ``if flag.get_and_set(True):
        return`` either claims the guard or detects it was already
        taken, with no interleave window.
        """
        with self._lock:
            previous = self._value
            self._value = new_value
            return previous
