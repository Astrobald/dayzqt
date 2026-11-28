"""Unit tests for server_mods_list_widget.events immutable event dataclasses."""

from __future__ import annotations

from dataclasses import FrozenInstanceError
from typing import cast

import pytest

from gui.server_browser.server_mods_list_widget.events import (
    InvalidateEvent,
    RefreshEvent,
)


class TestRefreshEvent:
    def test_defaults(self) -> None:
        evt = RefreshEvent()
        assert evt.mod_ids == ()
        assert evt.force_refresh is False
        assert evt.reason == ""

    def test_from_list_dedups(self) -> None:
        """Duplicate IDs are dropped while preserving order (line 46)."""
        evt = RefreshEvent.from_list(
            ["mod_A", "mod_B", "mod_A", "mod_C", "mod_B"],
            force_refresh=True,
            reason="test",
        )
        assert evt.mod_ids == ("mod_A", "mod_B", "mod_C")
        assert evt.force_refresh is True
        assert evt.reason == "test"

    def test_from_list_empty(self) -> None:
        evt = RefreshEvent.from_list([])
        assert evt.mod_ids == ()

    def test_from_list_unique_preserves_order(self) -> None:
        evt = RefreshEvent.from_list(["c", "a", "b"])
        assert evt.mod_ids == ("c", "a", "b")

    @pytest.mark.parametrize("mod_id", [123, 12.0])
    def test_from_list_str_coercion(self, mod_id: object) -> None:
        """from_list coerces non-str ids to str (line 44)."""
        evt = RefreshEvent.from_list([cast(str, mod_id)])
        assert evt.mod_ids == (str(mod_id),)

    def test_frozen(self) -> None:
        """RefreshEvent is immutable (frozen=True)."""
        evt = RefreshEvent(mod_ids=("a",))
        with pytest.raises(FrozenInstanceError):
            evt.mod_ids = ("b",)  # type: ignore[misc]


class TestInvalidateEvent:
    def test_defaults(self) -> None:
        evt = InvalidateEvent()
        assert evt.reason == ""

    def test_custom_reason(self) -> None:
        evt = InvalidateEvent(reason="cleanup")
        assert evt.reason == "cleanup"

    def test_frozen(self) -> None:
        """InvalidateEvent is immutable (frozen=True)."""
        evt = InvalidateEvent(reason="a")
        with pytest.raises(FrozenInstanceError):
            evt.reason = "b"  # type: ignore[misc]
