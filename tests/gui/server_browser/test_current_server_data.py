"""Tests for the CurrentServerData encapsulation holder.

Tripwire coverage for anti-pattern #5 in
docs/2026-08-26_ARCHITECTURAL_ANTIPATTERNS_AUDIT.md: the selected
server state is now centralised in a lock-protected object instead of
a bare dict attribute mutated from several slots.
"""

from __future__ import annotations

import threading

from gui.server_browser.selected_server_components.current_server_data import (
    CurrentServerData,
)


class TestCurrentServerDataBasics:
    """Set / get / emptiness behaviour."""

    def test_starts_empty(self) -> None:
        holder = CurrentServerData()
        assert holder.is_empty()
        assert holder.get() is None

    def test_set_then_get_returns_same_object(self) -> None:
        holder = CurrentServerData()
        server = {"id": "1", "name": "srv"}
        holder.set(server)
        assert not holder.is_empty()
        # Live reference (not a copy) so display code can emit it as-is.
        assert holder.get() is server

    def test_merge_into_empty_is_a_noop(self) -> None:
        holder = CurrentServerData()
        assert holder.merge({"id": "1"}) is False
        assert holder.get() is None


class TestCurrentServerDataMutators:
    """Controlled mutation API."""

    def test_merge_updates_in_place(self) -> None:
        holder = CurrentServerData()
        server = {"id": "1"}
        holder.set(server)
        assert holder.merge({"ping": 42}) is True
        assert server == {"id": "1", "ping": 42}

    def test_ensure_details_creates_missing_details(self) -> None:
        holder = CurrentServerData()
        holder.set({"id": "1"})
        details = holder.ensure_details()
        assert details is not None
        details["modIds"] = ["101"]
        stored = holder.get()
        assert stored is not None
        assert stored["details"]["modIds"] == ["101"]

    def test_ensure_details_keeps_existing_details(self) -> None:
        holder = CurrentServerData()
        holder.set({"id": "1", "details": {"modIds": ["101"]}})
        details = holder.ensure_details()
        assert details == {"modIds": ["101"]}

    def test_ensure_details_on_empty_returns_none(self) -> None:
        holder = CurrentServerData()
        assert holder.ensure_details() is None


class TestCurrentServerDataConcurrency:
    """The structural point of the fix: thread-safe access."""

    def test_concurrent_merge_and_get(self) -> None:
        holder = CurrentServerData()
        holder.set({"counter": 0})
        errors: list[BaseException] = []
        barrier = threading.Barrier(4)

        def worker() -> None:
            try:
                barrier.wait(timeout=5)
                for i in range(500):
                    if i % 2 == 0:
                        snapshot = holder.get()
                        assert snapshot is not None
                    else:
                        holder.merge({f"k{i}": i})
            except (
                AttributeError,
                RuntimeError,
                OSError,
                ValueError,
                TypeError,
                KeyError,
            ) as exc:
                errors.append(exc)

        threads = [threading.Thread(target=worker) for _ in range(4)]
        for t in threads:
            t.start()
        for t in threads:
            t.join(timeout=10)
        assert not errors, f"Workers raised: {errors}"
