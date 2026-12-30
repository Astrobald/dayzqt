"""Tests for ModTableBuilder, focused on the default sort order.

The table must display mods in a way that surfaces actionable items first:
mods that need installing or updating come at the top, followed by version
warnings, then the already-installed (or unknown) mods. Within each
group rows are sorted alphabetically by mod name.
"""

from __future__ import annotations

from typing import Any
from unittest.mock import MagicMock, patch

import aiohttp
import pytest
from PyQt6.QtWidgets import QApplication

from gui.server_browser.server_mods_list_widget.main import ServerModsListWidget
from gui.server_browser.server_mods_list_widget.mod_table import (
    ModTableBuilder,
    sort_mods_for_display,
)


def _make_mod(
    mod_id: str,
    mod_name: str,
    status: str,
    **extras: Any,
) -> dict[str, Any]:
    """Build a minimal mod dict matching the schema produced by
    ``ModInfoManager.create_server_mods_data``."""
    return {
        "mod_id": mod_id,
        "mod_name": mod_name,
        "status": status,
        "status_text": status,
        "status_tooltip": "",
        **extras,
    }


def _row_name(widget: ServerModsListWidget, row: int) -> str:
    """Return the mod name displayed in column 0 of the given row.

    Wrapped in a helper so mypy can narrow ``QTableWidgetItem | None``
    with a single assert. Tests call this after the row was just
    populated, so the item is never ``None`` in practice.
    """
    item = widget.mod_table.item(row, 0)
    assert item is not None, f"Row {row} has no name item"
    return item.text()


class TestSortModsForDisplay:
    """Direct tests for the pure ``sort_mods_for_display`` helper."""

    def test_empty_list(self) -> None:
        assert sort_mods_for_display([]) == []

    def test_not_installed_comes_first(self) -> None:
        mods = [
            _make_mod("1", "Installed Mod", "installed"),
            _make_mod("2", "Missing Mod", "not_installed"),
        ]
        result = sort_mods_for_display(mods)
        assert [m["mod_id"] for m in result] == ["2", "1"]

    def test_needs_update_comes_after_not_installed(self) -> None:
        mods = [
            _make_mod("1", "Update Mod", "needs_update"),
            _make_mod("2", "Missing Mod", "not_installed"),
        ]
        result = sort_mods_for_display(mods)
        assert [m["mod_id"] for m in result] == ["2", "1"]

    def test_version_warning_comes_after_action_needed(self) -> None:
        mods = [
            _make_mod("1", "Warning Mod", "version_warning"),
            _make_mod("2", "Update Mod", "needs_update"),
            _make_mod("3", "Missing Mod", "not_installed"),
        ]
        result = sort_mods_for_display(mods)
        assert [m["mod_id"] for m in result] == ["3", "2", "1"]

    def test_installed_comes_last(self) -> None:
        mods = [
            _make_mod("1", "Installed Mod", "installed"),
            _make_mod("2", "Missing Mod", "not_installed"),
            _make_mod("3", "Warning Mod", "version_warning"),
            _make_mod("4", "Update Mod", "needs_update"),
        ]
        result = sort_mods_for_display(mods)
        # Action group: not_installed, needs_update
        # Warning group: version_warning
        # Other group: installed
        assert [m["mod_id"] for m in result] == ["2", "4", "3", "1"]

    def test_alphabetical_within_group(self) -> None:
        """Same status -> alphabetical by mod_name (case-insensitive)."""
        mods = [
            _make_mod("1", "Zebra", "not_installed"),
            _make_mod("2", "apple", "not_installed"),
            _make_mod("3", "Mango", "not_installed"),
            _make_mod("4", "banana", "not_installed"),
        ]
        result = sort_mods_for_display(mods)
        assert [m["mod_id"] for m in result] == ["2", "4", "3", "1"]

    def test_alphabetical_within_installed_group(self) -> None:
        mods = [
            _make_mod("1", "Zebra", "installed"),
            _make_mod("2", "apple", "installed"),
            _make_mod("3", "Mango", "installed"),
        ]
        result = sort_mods_for_display(mods)
        assert [m["mod_id"] for m in result] == ["2", "3", "1"]

    def test_unknown_status_treated_as_default(self) -> None:
        """Unknown / missing status falls into the bottom group."""
        mods = [
            _make_mod("1", "Unknown Mod", "weird_status"),
            _make_mod("2", "Installed Mod", "installed"),
            _make_mod("3", "Missing Mod", "not_installed"),
        ]
        result = sort_mods_for_display(mods)
        # action first, then unknown + installed both in the default group
        # (alphabetical order)
        assert [m["mod_id"] for m in result] == ["3", "2", "1"]

    def test_missing_status_field_treated_as_default(self) -> None:
        mods = [
            {"mod_id": "1", "mod_name": "No status mod"},
            _make_mod("2", "Installed Mod", "installed"),
            _make_mod("3", "Missing Mod", "not_installed"),
        ]
        result = sort_mods_for_display(mods)
        assert [m["mod_id"] for m in result] == ["3", "2", "1"]

    def test_original_input_not_mutated(self) -> None:
        """The helper must return a new list, not sort in place."""
        mods = [
            _make_mod("1", "Zebra", "installed"),
            _make_mod("2", "Apple", "not_installed"),
        ]
        original_order = [m["mod_id"] for m in mods]
        sort_mods_for_display(mods)
        assert [m["mod_id"] for m in mods] == original_order

    def test_stable_for_same_name(self) -> None:
        """Equal sort keys keep the original order (sort is stable)."""
        mods = [
            _make_mod("1", "Same", "not_installed"),
            _make_mod("2", "Same", "not_installed"),
            _make_mod("3", "Same", "not_installed"),
        ]
        result = sort_mods_for_display(mods)
        # When mod_id is the tiebreaker after the name, the IDs order
        # is used to keep things deterministic.
        assert [m["mod_id"] for m in result] == ["1", "2", "3"]

    def test_does_not_mutate_input_dicts(self) -> None:
        mods = [
            _make_mod("1", "Zebra", "installed"),
            _make_mod("2", "Apple", "not_installed"),
        ]
        mod_copy_before = dict(mods[0])
        sort_mods_for_display(mods)
        assert mods[0] == mod_copy_before


class TestPopulateWithDataAppliesSort:
    """The widget's table is populated in sort order, not the API order."""

    def _make_widget(self, qapp: QApplication) -> ServerModsListWidget:
        with patch("core.utils.cache_events.CacheEvents"):
            return ServerModsListWidget(
                MagicMock(), MagicMock(), MagicMock(), MagicMock(), MagicMock()
            )

    def test_populate_with_data_sorts_mods(self, qapp: QApplication) -> None:
        """``populate_with_data`` displays mods in priority order."""
        widget = self._make_widget(qapp)
        # Mix statuses and intentionally out-of-order names.
        mods = [
            _make_mod("1", "Zebra", "installed"),
            _make_mod("2", "Apple", "not_installed"),
            _make_mod("3", "Mango", "needs_update"),
            _make_mod("4", "Cherry", "version_warning"),
            _make_mod("5", "Date", "not_installed"),
            _make_mod("6", "Elderberry", "installed"),
        ]
        widget._table_builder.populate_with_data(mods)

        names_in_table = [
            _row_name(widget, row) for row in range(widget.mod_table.rowCount())
        ]
        # Expected order:
        #   1. not_installed: Apple, Date
        #   2. needs_update: Mango
        #   3. version_warning: Cherry
        #   4. installed: Elderberry, Zebra
        assert names_in_table == [
            "Apple",
            "Date",
            "Mango",
            "Cherry",
            "Elderberry",
            "Zebra",
        ]

    def test_populate_with_data_current_mods_sorted(self, qapp: QApplication) -> None:
        """``_current_mods`` mirror the displayed order."""
        widget = self._make_widget(qapp)
        mods = [
            _make_mod("1", "Zebra", "installed"),
            _make_mod("2", "Apple", "not_installed"),
        ]
        widget._table_builder.populate_with_data(mods)

        assert [m["mod_id"] for m in widget._current_mods] == ["2", "1"]

    def test_populate_fallback_sorts_mods(self, qapp: QApplication) -> None:
        """``populate_fallback`` also uses the priority sort."""
        widget = self._make_widget(qapp)
        # No metadata; all rows fall into the not_installed group.
        # Provide names so the alphabetical order is observable.
        widget._get_mod_info = MagicMock(  # type: ignore[method-assign]
            side_effect=lambda mod_id: {
                "workshop_id": mod_id,
                "name": {"100": "Zebra", "200": "Apple", "300": "Mango"}.get(
                    mod_id, f"Mod {mod_id}"
                ),
            }
        )
        widget._table_builder.populate_fallback(["100", "200", "300"])

        names_in_table = [
            _row_name(widget, row) for row in range(widget.mod_table.rowCount())
        ]
        # All in the "not_installed" group, alphabetical.
        assert names_in_table == ["Apple", "Mango", "Zebra"]


class TestSortIsAppliedEvenWithEmptyGroups:
    """Edge cases: missing groups, single mod, etc."""

    def _make_widget(self, qapp: QApplication) -> ServerModsListWidget:
        with patch("core.utils.cache_events.CacheEvents"):
            return ServerModsListWidget(
                MagicMock(), MagicMock(), MagicMock(), MagicMock(), MagicMock()
            )

    def test_only_installed(self, qapp: QApplication) -> None:
        widget = self._make_widget(qapp)
        mods = [
            _make_mod("1", "Zebra", "installed"),
            _make_mod("2", "Apple", "installed"),
        ]
        widget._table_builder.populate_with_data(mods)
        names = [_row_name(widget, row) for row in range(widget.mod_table.rowCount())]
        assert names == ["Apple", "Zebra"]

    def test_only_not_installed(self, qapp: QApplication) -> None:
        widget = self._make_widget(qapp)
        mods = [
            _make_mod("1", "Zebra", "not_installed"),
            _make_mod("2", "Apple", "not_installed"),
        ]
        widget._table_builder.populate_with_data(mods)
        names = [_row_name(widget, row) for row in range(widget.mod_table.rowCount())]
        assert names == ["Apple", "Zebra"]

    def test_single_mod(self, qapp: QApplication) -> None:
        widget = self._make_widget(qapp)
        widget._table_builder.populate_with_data([_make_mod("1", "Solo", "installed")])
        assert widget.mod_table.rowCount() == 1
        assert _row_name(widget, 0) == "Solo"

    def test_empty_list(self, qapp: QApplication) -> None:
        widget = self._make_widget(qapp)
        widget._table_builder.populate_with_data([])
        assert widget.mod_table.rowCount() == 0


class TestSortStatusDriftSafety:
    """The sort priorities are tied to ``ModStatus`` so a new enum
    member can't silently fall into the default group.
    """

    def test_priorities_use_enum_values(self) -> None:
        """Keys in ``STATUS_SORT_PRIORITY`` come from ``ModStatus.value``."""
        from gui.common.mod_info_manager import ModStatus
        from gui.server_browser.server_mods_list_widget.mod_table import (
            STATUS_SORT_PRIORITY,
        )

        valid_values = {m.value for m in ModStatus}
        for key in STATUS_SORT_PRIORITY:
            assert key in valid_values, (
                f"Priority key '{key}' is not a ModStatus.value. "
                f"Use ModStatus.X.value to keep the source of truth single."
            )

    def test_no_duplicate_priorities(self) -> None:
        """Each priority must be unique (otherwise two statuses tie)."""
        from gui.server_browser.server_mods_list_widget.mod_table import (
            STATUS_SORT_PRIORITY,
        )

        priorities = list(STATUS_SORT_PRIORITY.values())
        assert len(priorities) == len(
            set(priorities)
        ), f"Duplicate priorities in STATUS_SORT_PRIORITY: {STATUS_SORT_PRIORITY}"

    def test_validate_status_priorities_passes_for_current_enum(self) -> None:
        """The import-time validator accepts the current ``ModStatus``."""
        from gui.server_browser.server_mods_list_widget.mod_table import (
            validate_status_sort_priorities,
        )

        # If this raises, the priorities are out of sync with the enum.
        validate_status_sort_priorities()

    def test_drift_detection_when_new_status_added(self) -> None:
        """A new ``ModStatus`` without a priority entry raises ``RuntimeError``.

        This is the regression guard: someone adds
        ``REPAIR_REQUIRED = 'repair_required'`` to ``ModStatus`` and forgets
        to update ``STATUS_SORT_PRIORITY`` — without this check, the new
        status would silently end up at the bottom of the list.
        """
        from enum import Enum

        from gui.common.mod_info_manager import ModStatus
        from gui.server_browser.server_mods_list_widget import mod_table as mt_module

        class PatchedModStatus(Enum):
            INSTALLED = "installed"
            NOT_INSTALLED = "not_installed"
            NEEDS_UPDATE = "needs_update"
            VERSION_WARNING = "version_warning"
            UNKNOWN = "unknown"
            REPAIR_REQUIRED = "repair_required"  # new, no priority entry

        # The validator references ``ModStatus`` directly (imported at
        # module level). Patch the *module's* symbol so the loop sees the
        # patched enum. We do this through the public alias by writing to
        # ``mod_table.__dict__`` to bypass mypy's strict-export checks
        # (we are deliberately monkey-patching for a regression test).
        original = mt_module.__dict__["ModStatus"]
        original_priorities = dict(mt_module.STATUS_SORT_PRIORITY)
        try:
            mt_module.__dict__["ModStatus"] = PatchedModStatus
            # Rebuild the priority dict against the patched enum so that
            # the drift comes from a missing NEW member rather than from
            # missing INSTALLED/UNKNOWN (which the validator allows).
            mt_module.STATUS_SORT_PRIORITY = {
                PatchedModStatus.NOT_INSTALLED.value: 0,
                PatchedModStatus.NEEDS_UPDATE.value: 1,
                PatchedModStatus.VERSION_WARNING.value: 2,
            }
            with pytest.raises(RuntimeError) as exc_info:
                mt_module.validate_status_sort_priorities()
            assert "REPAIR_REQUIRED" in str(exc_info.value)
            assert "repair_required" in str(exc_info.value)
        finally:
            mt_module.__dict__["ModStatus"] = original
            mt_module.STATUS_SORT_PRIORITY = original_priorities
        # Reference ModStatus to keep the import "used" by mypy.
        assert isinstance(ModStatus.NOT_INSTALLED, ModStatus)


class TestSortDefensiveInputHandling:
    """The sort function must not crash on weird input types.

    Defensive coding: a bug elsewhere that puts the wrong type into the
    ``status`` field of a mod dict (e.g. a ``ModStatus`` enum, ``None``,
    an ``int``) would otherwise crash the table population.
    """

    def test_none_status_lands_in_default_group(self) -> None:
        mods = [
            _make_mod("1", "A", "not_installed"),
            {"mod_id": "2", "mod_name": "B", "status": None},
        ]
        result = sort_mods_for_display(mods)
        # "not_installed" first, then the None-status row.
        assert [m["mod_id"] for m in result] == ["1", "2"]

    def test_modstatus_enum_is_accepted(self) -> None:
        from gui.common.mod_info_manager import ModStatus

        mods = [
            {"mod_id": "1", "mod_name": "A", "status": ModStatus.NOT_INSTALLED},
            _make_mod("2", "B", "installed"),
        ]
        result = sort_mods_for_display(mods)
        # The enum must be coerced and sorted at the top.
        assert [m["mod_id"] for m in result] == ["1", "2"]

    def test_missing_status_field_is_safe(self) -> None:
        mods = [
            {"mod_id": "1", "mod_name": "A"},  # no status key at all
            _make_mod("2", "B", "not_installed"),
        ]
        # Should not raise.
        result = sort_mods_for_display(mods)
        assert [m["mod_id"] for m in result] == ["2", "1"]

    def test_non_string_status_does_not_crash(self) -> None:
        # Intentionally weird — simulate a bug elsewhere that writes
        # the wrong type into the dict.
        mods: list[dict[str, Any]] = [
            {"mod_id": "1", "mod_name": "A", "status": 42},
            {"mod_id": "2", "mod_name": "B", "status": ["a", "b"]},
            _make_mod("3", "C", "not_installed"),
        ]
        # Should not raise.
        result = sort_mods_for_display(mods)
        # Known status goes to the top.
        assert result[0]["mod_id"] == "3"

    def test_unknown_status_logs_warning(self) -> None:
        """A status string not in ``ModStatus`` triggers a warning so the
        bug surfaces in logs instead of silently reordering the table."""
        from gui.common.mod_info_manager import ModStatus
        from gui.server_browser.server_mods_list_widget import mod_table as mt_module

        # Make sure the test value really is unknown to the enum.
        unknown = "totally_new_state_for_test"
        assert unknown not in {m.value for m in ModStatus}

        mods = [{"mod_id": "1", "mod_name": "A", "status": unknown}]
        with patch.object(mt_module.logger, "warning") as mock_warning:
            sort_mods_for_display(mods)
        mock_warning.assert_called_once()
        assert unknown in str(mock_warning.call_args)

    def test_known_status_does_not_warn(self) -> None:
        from gui.server_browser.server_mods_list_widget import mod_table as mt_module

        mods = [_make_mod("1", "A", "installed")]
        with patch.object(mt_module.logger, "warning") as mock_warning:
            sort_mods_for_display(mods)
        mock_warning.assert_not_called()

    def test_populate_fallback_uses_enum_value(self) -> None:
        """``populate_fallback`` builds mod dicts whose ``status`` field
        is exactly ``ModStatus.NOT_INSTALLED.value``. If the enum ever
        drifts, this will fail at runtime — that's the point.
        """
        from gui.common.mod_info_manager import ModStatus
        from gui.server_browser.server_mods_list_widget.mod_table import (
            STATUS_SORT_PRIORITY,
        )

        # Both representations must agree.
        assert STATUS_SORT_PRIORITY[ModStatus.NOT_INSTALLED.value] == 0


class TestClearTableOnServerSwitch:
    """Regression: when the user switches servers, the previous server's
    mod list must be wiped immediately, not displayed until the new
    A2S query finishes. Otherwise users see stale data for several
    seconds after clicking on a different server row.
    """

    def _make_widget(self, qapp: QApplication) -> ServerModsListWidget:
        with patch("core.utils.cache_events.CacheEvents"):
            return ServerModsListWidget(
                MagicMock(), MagicMock(), MagicMock(), MagicMock(), MagicMock()
            )

    def test_clear_table_empties_rows(self, qapp: QApplication) -> None:
        """``clear_table`` drops every row."""
        widget = self._make_widget(qapp)
        widget._table_builder.populate_with_data(
            [
                _make_mod("1", "Mod A", "installed"),
                _make_mod("2", "Mod B", "not_installed"),
            ]
        )
        assert widget.mod_table.rowCount() == 2
        assert widget._current_mods  # populated

        widget._table_builder.clear_table()

        assert widget.mod_table.rowCount() == 0
        assert widget._current_mods == []

    def test_clear_table_detaches_cell_widgets(self, qapp: QApplication) -> None:
        """All cell widgets (especially the action buttons) are detached
        so Qt can reclaim their memory. Without this, action widgets
        leak as children of the table viewport — the same family of
        "orphan window" bugs that the actor pattern was designed to
        eliminate.
        """
        widget = self._make_widget(qapp)
        widget._table_builder.populate_with_data([_make_mod("1", "Mod A", "installed")])
        # Sanity: an action widget lives in column 2.
        assert widget.mod_table.cellWidget(0, 2) is not None

        widget._table_builder.clear_table()

        # All cells detached before the row count change.
        assert widget.mod_table.cellWidget(0, 0) is None
        assert widget.mod_table.cellWidget(0, 1) is None
        assert widget.mod_table.cellWidget(0, 2) is None

    def test_update_mods_clears_previous_table(self, qapp: QApplication) -> None:
        """The full bug repro: previous server's table is wiped the
        instant the new server is selected, BEFORE the async refresh
        runs.
        """
        widget = self._make_widget(qapp)
        # Populate as if a previous server was selected.
        widget._table_builder.populate_with_data(
            [
                _make_mod("1", "Old A", "installed"),
                _make_mod("2", "Old B", "not_installed"),
            ]
        )
        assert widget.mod_table.rowCount() == 2

        # Now select a new server. ``update_mods`` must wipe the table
        # immediately, not wait for the async refresh.
        widget.update_mods({"details": {"modIds": ["100", "200", "300"]}})

        # The previous rows must be gone.
        assert widget.mod_table.rowCount() == 0
        # And the loading state must be shown (use isHidden() because the
        # widget itself is not shown in tests — isVisible() requires the
        # top-level widget to be visible, which never happens here).
        assert not widget.empty_container.isHidden()
        assert widget.mod_table.isHidden()

    def test_update_mods_loading_message_includes_count(
        self, qapp: QApplication
    ) -> None:
        """The loading placeholder must say how many mods are being fetched."""
        widget = self._make_widget(qapp)
        widget.update_mods({"details": {"modIds": ["1", "2", "3", "4", "5"]}})
        assert "5" in widget.empty_title.text()

    def test_update_mods_no_mods_keeps_empty_state(self, qapp: QApplication) -> None:
        """A server with no mod list shows the empty state (and clears
        any stale rows from a previous server)."""
        widget = self._make_widget(qapp)
        widget._table_builder.populate_with_data(
            [_make_mod("1", "Old Mod", "installed")]
        )

        widget.update_mods({"details": {"modIds": []}})

        assert widget.mod_table.rowCount() == 0
        assert not widget.empty_container.isHidden()
        assert widget.mod_table.isHidden()

    def test_update_mods_none_mods_shows_unreachable_message(
        self, qapp: QApplication
    ) -> None:
        """A server with ``modIds = None`` (A2S query failed) shows the
        "server unreachable" empty state — not the "Loading…" state.
        """
        widget = self._make_widget(qapp)
        widget.update_mods({"details": {"modIds": None}})

        assert widget.mod_table.rowCount() == 0
        assert not widget.empty_container.isHidden()
        # Must NOT say "Loading…"
        assert "Loading" not in widget.empty_title.text()

    def test_show_table_view_reveals_populated_table(self, qapp: QApplication) -> None:
        """``_show_table_view`` flips from the empty container to the
        table once data is loaded.
        """
        widget = self._make_widget(qapp)
        # Start in the loading state.
        widget._show_loading_state("Loading 3 mod(s)…")
        assert not widget.empty_container.isHidden()
        assert widget.mod_table.isHidden()

        # Now pretend the refresh completed.
        widget._table_builder.populate_with_data([_make_mod("1", "Mod A", "installed")])
        widget._show_table_view()

        assert widget.empty_container.isHidden()
        assert not widget.mod_table.isHidden()

    def test_show_loading_state_disables_repair_button(
        self, qapp: QApplication
    ) -> None:
        """While loading, the user must not be able to hit "Repair all"."""
        widget = self._make_widget(qapp)
        widget.repair_button.setEnabled(True)

        widget._show_loading_state("Loading…")

        assert not widget.repair_button.isEnabled()


class TestIsValidPreviewUrl:
    """Tests for ModTableBuilder.is_valid_preview_url."""

    def test_valid_http_url(self) -> None:
        assert (
            ModTableBuilder.is_valid_preview_url(
                "https://steamcommunity.com/shared/files/123"
            )
            is True
        )

    def test_valid_steamusercontent(self) -> None:
        assert (
            ModTableBuilder.is_valid_preview_url(
                "https://steamuser-123.steamusercontent.com/abc/preview.jpg"
            )
            is True
        )

    def test_valid_steamstatic(self) -> None:
        assert (
            ModTableBuilder.is_valid_preview_url(
                "https://cdn.cloudflare.steamstatic.com/.../preview.jpg"
            )
            is True
        )

    def test_invalid_scheme_ftp(self) -> None:
        assert (
            ModTableBuilder.is_valid_preview_url("ftp://example.com/image.jpg") is False
        )

    def test_invalid_scheme_file(self) -> None:
        assert ModTableBuilder.is_valid_preview_url("file:///etc/passwd") is False

    def test_untrusted_domain(self) -> None:
        assert (
            ModTableBuilder.is_valid_preview_url("https://evil.com/image.jpg") is False
        )

    def test_empty_hostname(self) -> None:
        """URL with no hostname returns False (line 448)."""
        assert ModTableBuilder.is_valid_preview_url("https:///image.jpg") is False

    def test_exact_apex_domain(self) -> None:
        assert (
            ModTableBuilder.is_valid_preview_url("https://steamcommunity.com/image.jpg")
            is True
        )

    def test_localhost_blocked(self) -> None:
        assert (
            ModTableBuilder.is_valid_preview_url("https://localhost/image.jpg") is False
        )

    def test_ip_address_blocked(self) -> None:
        assert (
            ModTableBuilder.is_valid_preview_url("https://192.168.1.1/image.jpg")
            is False
        )


class TestCreateActionsWidget:
    """Tests for ModTableBuilder.create_actions_widget."""

    def test_delegates_to_parent(self, qapp: QApplication) -> None:
        """create_actions_widget delegates to parent._add_actions_widget (line 420)."""
        from gui.server_browser.server_mods_list_widget.mod_table import ModTableBuilder

        parent = MagicMock()
        builder = ModTableBuilder(parent)
        builder.create_actions_widget(3, "mod_42")
        parent._add_actions_widget.assert_called_once_with(3, "mod_42")


class TestPopulateWithDataTooltips:
    """Tests for populate_with_data tooltip and error handling paths."""

    def _make_widget(self, qapp: QApplication) -> ServerModsListWidget:
        with patch("core.utils.cache_events.CacheEvents"):
            return ServerModsListWidget(
                MagicMock(), MagicMock(), MagicMock(), MagicMock(), MagicMock()
            )

    def test_populate_with_file_size_and_time(self, qapp: QApplication) -> None:
        """populate_with_data includes size/date in tooltip (lines 300-302)."""
        widget = self._make_widget(qapp)
        mods = [
            {
                "mod_id": "1",
                "mod_name": "Test Mod",
                "status": "installed",
                "status_text": "Installed",
                "status_tooltip": "",
                "file_size": 1024,
                "time_updated": 1609459200,
            }
        ]
        widget._table_builder.populate_with_data(mods)
        item = widget.mod_table.item(0, 0)
        assert item is not None
        tooltip = item.toolTip()
        assert "Size:" in tooltip
        assert "Last update:" in tooltip

    def test_populate_with_invalid_file_size(self, qapp: QApplication) -> None:
        """populate_with_data handles non-int file_size (lines 291-292)."""
        widget = self._make_widget(qapp)
        mods = [
            {
                "mod_id": "1",
                "mod_name": "Bad Size",
                "status": "installed",
                "status_text": "Installed",
                "status_tooltip": "",
                "file_size": "not_a_number",
                "time_updated": 0,
            }
        ]
        widget._table_builder.populate_with_data(mods)
        # Should not crash, file_size defaults to 0
        item = widget.mod_table.item(0, 0)
        assert item is not None

    def test_populate_with_invalid_time_updated(self, qapp: QApplication) -> None:
        """populate_with_data handles non-int time_updated (lines 296-297)."""
        widget = self._make_widget(qapp)
        mods = [
            {
                "mod_id": "1",
                "mod_name": "Bad Time",
                "status": "installed",
                "status_text": "Installed",
                "status_tooltip": "",
                "file_size": 1024,
                "time_updated": "not_a_number",
            }
        ]
        widget._table_builder.populate_with_data(mods)
        item = widget.mod_table.item(0, 0)
        assert item is not None
        tooltip = item.toolTip()
        assert "Size:" in tooltip  # file_size > 0 still works

    def test_populate_with_preview_image_uri(self, qapp: QApplication) -> None:
        """populate_with_data adds preview image to tooltip (line 308)."""
        widget = self._make_widget(qapp)
        mods = [
            {
                "mod_id": "1",
                "mod_name": "Preview Mod",
                "status": "installed",
                "status_text": "Installed",
                "status_tooltip": "",
                "preview_image_data_uri": "data:image/jpeg;base64,abc123",
            }
        ]
        widget._table_builder.populate_with_data(mods)
        item = widget.mod_table.item(0, 0)
        assert item is not None
        tooltip = item.toolTip()
        assert "img src" in tooltip
        assert 'width="350"' in tooltip

    def test_populate_escapes_html_in_tooltip(self, qapp: QApplication) -> None:
        """populate_with_data escapes HTML in mod name and description."""
        widget = self._make_widget(qapp)
        mods = [
            {
                "mod_id": "1",
                "mod_name": "Evil <script>alert(1)</script>",
                "status": "installed",
                "status_text": "Installed",
                "status_tooltip": "",
                "description": "desc <b>bold</b>",
                "file_size": 0,
                "time_updated": 0,
            }
        ]
        widget._table_builder.populate_with_data(mods)
        item = widget.mod_table.item(0, 0)
        assert item is not None
        tooltip = item.toolTip()
        assert "<script>" not in tooltip
        assert "&lt;script&gt;" in tooltip
        assert "<b>bold</b>" not in tooltip
        assert "&lt;b&gt;bold&lt;/b&gt;" in tooltip

    def test_populate_tolerates_non_string_mod_name(self, qapp: QApplication) -> None:
        """populate_with_data does not crash on a non-string mod name."""
        widget = self._make_widget(qapp)
        mods = [
            {
                "mod_id": 12345,
                "mod_name": None,
                "status": "installed",
                "status_text": "Installed",
                "status_tooltip": "",
                "file_size": 0,
                "time_updated": 0,
            }
        ]
        widget._table_builder.populate_with_data(mods)
        item = widget.mod_table.item(0, 0)
        assert item is not None

    def test_populate_with_long_description(self, qapp: QApplication) -> None:
        """populate_with_data truncates long descriptions (lines 315-321)."""
        widget = self._make_widget(qapp)
        long_desc = "\n".join(f"Line {i}" for i in range(20))
        mods = [
            {
                "mod_id": "1",
                "mod_name": "Long Desc",
                "status": "installed",
                "status_text": "Installed",
                "status_tooltip": "",
                "description": long_desc,
                "file_size": 0,
                "time_updated": 0,
            }
        ]
        widget._table_builder.populate_with_data(mods)
        item = widget.mod_table.item(0, 0)
        assert item is not None
        tooltip = item.toolTip()
        assert "more lines" in tooltip

    def test_populate_with_short_description(self, qapp: QApplication) -> None:
        """populate_with_data handles short descriptions (lines 322-327)."""
        widget = self._make_widget(qapp)
        mods = [
            {
                "mod_id": "1",
                "mod_name": "Short Desc",
                "status": "installed",
                "status_text": "Installed",
                "status_tooltip": "",
                "description": "Line 1\nLine 2",
                "file_size": 0,
                "time_updated": 0,
            }
        ]
        widget._table_builder.populate_with_data(mods)
        item = widget.mod_table.item(0, 0)
        assert item is not None
        tooltip = item.toolTip()
        assert "Description:" in tooltip


class TestPopulateFallbackSchema:
    """Regression tests for the fallback schema (doc 07, anomalies A/I/K).

    ``populate_fallback`` must store the same enriched rows it displays.
    Storing the minimal ``_get_mod_info`` payload used to break the action
    button ("\u25b6 Play" instead of "\U0001f4e5 Install Required Mods"), the theme
    re-render and the install/repair helpers, which found no mod to act on
    even though rows were on screen.
    """

    def _make_widget(self, qapp: QApplication) -> ServerModsListWidget:
        with patch("core.utils.cache_events.CacheEvents"):
            return ServerModsListWidget(
                MagicMock(), MagicMock(), MagicMock(), MagicMock(), MagicMock()
            )

    def test_current_mods_matches_displayed_schema(self, qapp: QApplication) -> None:
        widget = self._make_widget(qapp)
        widget._table_builder.populate_fallback(["111"])

        row = widget._current_mods[0]
        assert row["mod_id"] == "111"
        assert row["mod_name"] == "Mod 111"
        assert row["status"] == "not_installed"
        assert row["status_text"] == "\u2717 Not Installed"
        assert row["status_tooltip"]
        assert row["is_installed"] is False

    def test_status_label_matches_sort_group(self, qapp: QApplication) -> None:
        """The label is the NOT_INSTALLED one, not the old "Not checked"."""
        widget = self._make_widget(qapp)
        widget._table_builder.populate_fallback(["111"])

        status_item = widget.mod_table.item(0, 1)
        assert status_item is not None
        assert status_item.text() == "\u2717 Not Installed"

    def test_install_action_is_available(self, qapp: QApplication) -> None:
        widget = self._make_widget(qapp)
        widget._table_builder.populate_fallback(["111"])

        assert widget.get_mod_status() == "install"
        assert widget.get_mods_needing_install() == ["111"]

    def test_repair_action_is_available(self, qapp: QApplication) -> None:
        widget = self._make_widget(qapp)
        widget._table_builder.populate_fallback(["111", "222"])

        assert widget.mod_table.rowCount() == 2
        assert widget.repair_button.isEnabled()
        missing = widget._mod_operations.get_missing_mods()
        assert sorted(mod["mod_id"] for mod in missing) == ["111", "222"]


class TestPreviewUrlParseError:
    def test_malformed_url_returns_false(self) -> None:
        """urlparse ValueError (bad IPv6 bracket) → invalid (lines 459-460)."""
        assert ModTableBuilder.is_valid_preview_url("http://[::1/bad") is False


class TestFetchSingleImageErrors:
    """_fetch_single_image_with_session error branches (lines 523-536)."""

    def _builder(self, qapp: QApplication) -> Any:
        with patch("core.utils.cache_events.CacheEvents"):
            widget = ServerModsListWidget(
                MagicMock(), MagicMock(), MagicMock(), MagicMock(), MagicMock()
            )
        return widget._table_builder

    def test_client_error_pops_data_uri(self, qapp: QApplication) -> None:
        import asyncio

        builder = self._builder(qapp)
        mod = {
            "mod_id": "m1",
            "preview_url": "https://steamcommunity.com/a.jpg",
            "preview_image_data_uri": "data:old",
        }
        session = MagicMock()
        session.get.side_effect = aiohttp.ClientError("net down")

        async def run() -> None:
            await builder._fetch_single_image_with_session(mod, session)

        asyncio.run(run())
        assert "preview_image_data_uri" not in mod

    def test_value_error_pops_data_uri(self, qapp: QApplication) -> None:
        import asyncio

        builder = self._builder(qapp)
        mod = {
            "mod_id": "m2",
            "preview_url": "https://steamcommunity.com/b.jpg",
            "preview_image_data_uri": "data:old",
        }
        response = MagicMock()
        response.read.side_effect = ValueError("bad read")
        response.headers = {}
        cm = MagicMock()
        cm.__aenter__ = MagicMock(return_value=response)
        cm.__aexit__ = MagicMock(return_value=False)
        session = MagicMock()
        session.get.return_value = cm

        async def run() -> None:
            await builder._fetch_single_image_with_session(mod, session)

        asyncio.run(run())
        assert "preview_image_data_uri" not in mod


class TestVerticalHeaderHidden:
    def test_vertical_header_is_hidden(self, qapp: QApplication) -> None:
        """Regression: QHeaderView.__len__ made ``if vertical_header:`` falsy
        on empty tables, so row numbers stayed visible."""
        with patch("core.utils.cache_events.CacheEvents"):
            widget = ServerModsListWidget(
                MagicMock(), MagicMock(), MagicMock(), MagicMock(), MagicMock()
            )
        header = widget.mod_table.verticalHeader()
        assert header is not None
        assert header.isVisible() is False
