"""Tests for ModCacheService thread safety.

Regression coverage for anti-pattern #5 in
docs/2026-08-26_ARCHITECTURAL_ANTIPATTERNS_AUDIT.md: the required-mods
cache was previously mutated from multiple asyncio tasks (some of which
run on background threads via the global QThreadPool) without any
synchronisation, which could cause partial reads, lost writes, or
RuntimeError during set iteration.
"""

from __future__ import annotations

import threading
import time
from typing import Any

import pytest

from core.services.mods.cache_service import ModCacheService


class TestBasicBehaviour:
    """The cache behaves as a simple LRU-less set cache."""

    def test_init_caches_are_empty(self) -> None:
        svc = ModCacheService()
        assert svc.get_required_mods_cache() is None

    def test_set_then_get(self) -> None:
        svc = ModCacheService()
        svc.set_required_mods_cache({"a", "b", "c"})
        assert svc.get_required_mods_cache() == {"a", "b", "c"}

    def test_invalidate_clears_cache(self) -> None:
        svc = ModCacheService()
        svc.set_required_mods_cache({"a"})
        svc.invalidate_required_mods_cache()
        assert svc.get_required_mods_cache() is None

    def test_get_returns_defensive_copy(self) -> None:
        """Callers cannot mutate the underlying cache by mutating the
        returned set.
        """
        svc = ModCacheService()
        original: set[str] = {"a"}
        svc.set_required_mods_cache(original)
        snapshot = svc.get_required_mods_cache()
        assert snapshot is not None
        snapshot.add("b")
        # The original cache must be unchanged.
        assert svc.get_required_mods_cache() == {"a"}

    def test_set_copies_input(self) -> None:
        """Mutating the input set after caching must not affect the cache."""
        svc = ModCacheService()
        source: set[str] = {"a"}
        svc.set_required_mods_cache(source)
        source.add("b")
        assert svc.get_required_mods_cache() == {"a"}


class TestReentrantLock:
    """The internal lock must be re-entrant from the same thread."""

    def test_set_inside_get_does_not_deadlock(self) -> None:
        svc = ModCacheService()
        with svc._cache_lock:
            # Re-entry: a method that also takes the lock.
            svc.set_required_mods_cache({"a"})
        assert svc.get_required_mods_cache() == {"a"}

    def test_invalidate_inside_get_does_not_deadlock(self) -> None:
        svc = ModCacheService()
        svc.set_required_mods_cache({"a"})
        with svc._cache_lock:
            svc.invalidate_required_mods_cache()
        assert svc.get_required_mods_cache() is None


class TestConcurrentAccess:
    """The structural fix: concurrent reads and writes are safe.

    We exercise the cache from N threads doing M iterations of mixed
    set/invalidate/get. Without the lock, the GIL protects single
    operations but the test would still race on compound operations
    (e.g. set followed by get in another thread). The lock guarantees
    that no read sees a partially-mutated state.
    """

    @pytest.mark.parametrize("thread_count", [4, 8])
    def test_concurrent_set_get_invalidate(self, thread_count: int) -> None:
        svc = ModCacheService()
        errors: list[BaseException] = []
        iterations = 200
        barrier = threading.Barrier(thread_count)
        # Global deadline: if any thread exceeds this, the test fails
        # rather than hanging the entire pytest process.
        deadline = time.monotonic() + 30.0

        def worker(thread_id: int) -> None:
            try:
                remaining = max(0.5, deadline - time.monotonic())
                barrier.wait(timeout=remaining)
                for i in range(iterations):
                    value = {f"t{thread_id}-i{i}"}
                    svc.set_required_mods_cache(value)
                    # Read after write: must see a complete set, never
                    # a partial or inconsistent state.
                    snapshot = svc.get_required_mods_cache()
                    assert snapshot is not None
                    assert snapshot == value or snapshot == set()
                    if i % 17 == 0:
                        svc.invalidate_required_mods_cache()
            except (
                AttributeError,
                RuntimeError,
                OSError,
                ValueError,
                TypeError,
                KeyError,
            ) as exc:
                errors.append(exc)

        threads = [
            threading.Thread(target=worker, args=(i,)) for i in range(thread_count)
        ]
        # Daemon: a hung thread must never block pytest from exiting.
        for t in threads:
            t.daemon = True
            t.start()
        for t in threads:
            remaining = max(0.5, deadline - time.monotonic())
            t.join(timeout=remaining)

        # Fail-fast: any thread still alive after the global deadline
        # indicates a deadlock or a race in the test harness itself.
        alive = [t for t in threads if t.is_alive()]
        if alive:
            barrier.abort()
            pytest.fail(
                f"{len(alive)} thread(s) still alive after global deadline "
                f"— deadlock or harness race detected."
            )

        assert not errors, f"Workers raised: {errors}"
        # Final state must be a valid set (or None after invalidate).
        final = svc.get_required_mods_cache()
        assert final is None or isinstance(final, set)

    def test_no_runtime_error_during_dict_iteration(self) -> None:
        """Regression: without the lock, mutating _required_mods_cache
        while another thread iterates a returned copy could raise
        RuntimeError. With the lock + defensive copy this is impossible.
        """
        svc = ModCacheService()
        stop = threading.Event()
        errors: list[BaseException] = []

        def reader() -> None:
            try:
                while not stop.is_set():
                    snapshot = svc.get_required_mods_cache()
                    if snapshot is not None:
                        # Force iteration to exercise the copy.
                        for _ in snapshot:
                            pass
                    time.sleep(0)
            except (
                AttributeError,
                RuntimeError,
                OSError,
                ValueError,
                TypeError,
                KeyError,
            ) as exc:
                errors.append(exc)

        def writer() -> None:
            try:
                for i in range(500):
                    svc.set_required_mods_cache({f"x{i}"})
                    if i % 50 == 0:
                        svc.invalidate_required_mods_cache()
                    time.sleep(0)
            except (
                AttributeError,
                RuntimeError,
                OSError,
                ValueError,
                TypeError,
                KeyError,
            ) as exc:
                errors.append(exc)

        threads = [threading.Thread(target=reader) for _ in range(4)]
        writer_thread = threading.Thread(target=writer)
        threads.append(writer_thread)
        for t in threads:
            t.start()

        # Let the writer complete its 500 iterations, then signal readers
        # to stop BEFORE joining them. The original code called stop.set()
        # after the joins, which created a race: if a reader missed the
        # event during join timeout, it stayed stuck in a busy-spin loop
        # ``while not stop.is_set()`` with ``time.sleep(0)`` and never
        # observed the late stop.set(), hanging the test process.
        writer_thread.join(timeout=10)
        stop.set()
        for t in threads:
            t.join(timeout=10)

        assert not errors, f"Workers raised: {errors}"


class TestDebounceLockUnchanged:
    """The debounce timer lock is independent of the data lock.

    It must still be a separate ``Lock`` (not part of the data RLock)
    so its state machine is isolated from cache I/O.
    """

    def test_invalidate_lock_is_a_separate_lock(self) -> None:
        svc = ModCacheService()
        # ``Any`` avoids mypy's non-overlapping identity check between
        # the distinct LockType and RLock static types.
        cache_lock: Any = svc._cache_lock
        invalidate_lock: Any = svc._invalidate_lock
        # They must be different objects (separate state machines).
        assert invalidate_lock is not cache_lock
        # Both must be lock-like primitives supporting context-managers.
        for lock in (invalidate_lock, cache_lock):
            assert hasattr(lock, "acquire")
            assert hasattr(lock, "release")
            assert hasattr(lock, "__enter__")
            assert hasattr(lock, "__exit__")

    def test_debounced_invalidate_still_works(self) -> None:
        svc = ModCacheService()
        called: list[int] = []

        def invalidate() -> None:
            called.append(1)

        svc.debounced_invalidate(invalidate)
        # Wait for the debounce to fire.
        time.sleep(0.8)
        assert called == [1]
