"""Tests for the ThreadSafeFlag utility (AP #9 tripwire coverage)."""

from __future__ import annotations

import threading

from core.utils.thread_safe_flag import ThreadSafeFlag


def test_default_and_value_roundtrip() -> None:
    flag = ThreadSafeFlag()
    assert flag.value is False
    flag.value = True
    assert flag.value is True
    flag.value = False
    assert flag.value is False


def test_initial_value() -> None:
    assert ThreadSafeFlag(True).value is True


def test_get_and_set_returns_previous_atomically() -> None:
    flag = ThreadSafeFlag(False)
    assert flag.get_and_set(True) is False
    # Second claim fails: guard already taken.
    assert flag.get_and_set(True) is True
    assert flag.get_and_set(False) is True
    assert flag.value is False


def test_concurrent_get_and_set_claims_exactly_once() -> None:
    """N threads race to claim the guard; exactly one must win."""
    flag = ThreadSafeFlag(False)
    winners: list[bool] = []
    barrier = threading.Barrier(8)

    def worker() -> None:
        barrier.wait(timeout=5)
        winners.append(not flag.get_and_set(True))

    threads = [threading.Thread(target=worker) for _ in range(8)]
    for t in threads:
        t.start()
    for t in threads:
        t.join(timeout=5)
    assert sum(winners) == 1
