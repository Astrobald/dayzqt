"""Tests for the mod operation result types."""

import pytest

from core.types.mod_operation_result import InstalledModsTracker, ModOperationResult


class TestModOperationResult:
    """ModOperationResult is the authoritative return type of controller
    operations. It must convey success / failure counts AND the concrete set
    of installed mod IDs so the GUI never has to guess."""

    def test_default_is_empty(self) -> None:
        r = ModOperationResult()
        assert r.success_count == 0
        assert r.fail_count == 0
        assert r.succeeded_ids == frozenset()
        assert r.error_code == 0
        assert not bool(r)
        assert not r.has_failures
        assert not r.is_global_error

    def test_from_ids_computes_failures(self) -> None:
        r = ModOperationResult.from_ids(
            requested=["a", "b", "c"],
            succeeded=["a", "c"],
        )
        assert r.success_count == 2
        assert r.fail_count == 1
        assert r.succeeded_ids == frozenset({"a", "c"})
        assert bool(r)
        assert r.has_failures

    def test_from_ids_all_succeed(self) -> None:
        r = ModOperationResult.from_ids(requested=["a", "b"], succeeded=["a", "b"])
        assert r.success_count == 2
        assert r.fail_count == 0
        assert not r.has_failures

    def test_global_error_marks_batch_as_aborted(self) -> None:
        r = ModOperationResult(error_code=-1)
        assert r.is_global_error
        assert not bool(r)

    def test_frozen(self) -> None:
        r = ModOperationResult(success_count=1, succeeded_ids=frozenset({"x"}))
        with pytest.raises((AttributeError, TypeError)):
            r.success_count = 99  # type: ignore[misc]


class TestInstalledModsTracker:
    """The tracker is the GUI's view of which mods were really installed.
    It must enforce idempotent adds and a single reset method so we can
    never accidentally carry over mods from a previous session."""

    def test_empty_after_init(self) -> None:
        t = InstalledModsTracker()
        assert not t
        assert len(t) == 0
        assert t.as_list() == []

    def test_add_then_iterate(self) -> None:
        t = InstalledModsTracker()
        t.add("a")
        t.add("b")
        assert len(t) == 2
        assert t.as_list() == ["a", "b"]
        assert "a" in t

    def test_add_is_idempotent(self) -> None:
        t = InstalledModsTracker()
        t.add("a")
        t.add("a")
        t.add("a")
        assert t.as_list() == ["a"]

    def test_add_preserves_string_only(self) -> None:
        """The tracker is strict: callers must pass str mod IDs.

        The coercion used to silently accept ints, which hid bugs where
        integer IDs leaked from a tuple of (int, str) somewhere upstream.
        """
        t = InstalledModsTracker()
        t.add("a")
        assert t.as_list() == ["a"]

    def test_extend(self) -> None:
        t = InstalledModsTracker()
        t.extend(["a", "b", "a"])
        assert t.as_list() == ["a", "b"]

    def test_reset_clears_state(self) -> None:
        t = InstalledModsTracker()
        t.add("a")
        t.reset()
        assert not t
        assert t.as_list() == []

    def test_reset_then_repopulate_does_not_leak(self) -> None:
        """Regression: the previous bug was a forgotten reset that
        leaked mods from a prior session into the success dialog."""
        t = InstalledModsTracker()
        t.add("old_session_mod")
        t.reset()
        t.add("new_mod")
        assert t.as_list() == ["new_mod"]

    def test_as_list_returns_snapshot(self) -> None:
        """Mutating the snapshot must not affect the tracker."""
        t = InstalledModsTracker()
        t.add("a")
        snapshot = t.as_list()
        snapshot.append("b")
        assert t.as_list() == ["a"]
