"""Thread-safe encapsulation of the currently selected server state."""

import threading
from typing import Any


class CurrentServerData:
    """Lock-protected holder for the currently selected server data.

    All reads and writes go through an internal ``threading.RLock``.
    ``merge`` performs an in-place ``dict.update``; ``ensure_details``
    returns the nested ``"details"`` dict, creating it on first access.
    """

    def __init__(self) -> None:
        """Initialize with no server selected."""
        self._lock = threading.RLock()
        self._data: dict[str, Any] | None = None

    def set(self, server: dict[str, Any] | None) -> None:
        """Replace the held server data.

        Args:
            server: Server data dictionary, or None to clear.

        """
        with self._lock:
            self._data = server

    def get(self) -> dict[str, Any] | None:
        """Get the current server data (live reference).

        Returns:
            The current server dictionary, or None if nothing selected.

        """
        with self._lock:
            return self._data

    def is_empty(self) -> bool:
        """Return True if no server is currently selected."""
        with self._lock:
            return self._data is None

    def merge(self, other: dict[str, Any]) -> bool:
        """Update the held data in place with ``other``.

        Args:
            other: Dictionary whose keys overwrite the held data.

        Returns:
            True if merged, False if no server is currently selected.

        """
        with self._lock:
            if self._data is None:
                return False
            self._data.update(other)
            return True

    def ensure_details(self) -> dict[str, Any] | None:
        """Return the nested ``"details"`` dict, creating it if missing.

        Returns:
            The mutable ``details`` sub-dictionary, or None if no
            server is currently selected.

        """
        with self._lock:
            if self._data is None:
                return None
            details = self._data.setdefault("details", {})
            assert isinstance(details, dict)
            return details
