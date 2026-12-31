"""Unit tests for ServerFiltersWidget."""

from __future__ import annotations

from typing import Any
from unittest.mock import MagicMock, Mock, patch

import pytest

from core.interfaces.infrastructure_interfaces import (
    IServerManagerService,
)
from core.services.map_filter_service import MapFilterService
from gui.server_browser.server_filters_widget import ServerFiltersWidget


class _FakePrefs:
    """Minimal IPreferencesController stub."""

    def __init__(self, values: dict[str, Any] | None = None) -> None:
        self.config_saved = Mock()
        self._values = values or {"server_source": "dayz_sa_launcher"}

    def get(self, key: str, default: Any = None) -> Any:
        return self._values.get(key, default)

    def set(self, key: str, value: Any) -> None:
        pass

    def save_config(self) -> None:
        pass

    def get_config(self) -> dict[str, Any]:
        return {}


@pytest.fixture
def mock_prefs() -> _FakePrefs:
    return _FakePrefs()


@pytest.fixture
def mock_server_mgr_svc() -> MagicMock:
    svc = MagicMock(spec=IServerManagerService)
    svc.get_favorite_servers.return_value = []
    return svc


@pytest.fixture
def widget(
    qapp: Any,
    mock_prefs: _FakePrefs,
    mock_server_mgr_svc: MagicMock,
) -> ServerFiltersWidget:
    mock_map_service = MagicMock()
    mock_map_service.get_filter_options.return_value = [("All Maps", "")]
    mock_map_service.get_dynamic_filter_options.side_effect = (
        MapFilterService().get_dynamic_filter_options
    )
    mock_mod_service = MagicMock()
    return ServerFiltersWidget(
        preferences_controller=mock_prefs,  # type: ignore[arg-type]
        server_manager_service=mock_server_mgr_svc,
        map_filter_service=mock_map_service,
        mod_filter_service=mock_mod_service,
    )


class TestGetCurrentFilters:
    def test_all_defaults(self, widget: ServerFiltersWidget) -> None:
        """All filters at default values produce expected dict."""
        filters = widget.get_current_filters()
        assert "search_text" in filters
        assert "country" in filters
        assert "map" in filters
        assert "mod_filter" in filters
        assert "perspective" in filters
        assert "server_type" in filters
        assert "hide_modded" in filters
        assert "min_players" in filters
        assert "max_players" in filters
        assert "favorites_only" in filters
        assert "favorite_ids" not in filters
        assert "favorite_servers" not in filters

    def test_favorites_only_reflects_checkbox(
        self, widget: ServerFiltersWidget
    ) -> None:
        """favorites_only comes from the widget's own checkbox."""
        assert widget.get_current_filters()["favorites_only"] is False
        widget.favorites_only_checkbox.setChecked(True)
        assert widget.get_current_filters()["favorites_only"] is True

    def test_recent_only_reflects_checkbox(self, widget: ServerFiltersWidget) -> None:
        """recent_only comes from the widget's own checkbox."""
        assert widget.get_current_filters()["recent_only"] is False
        widget.recent_only_checkbox.setChecked(True)
        assert widget.get_current_filters()["recent_only"] is True

    def test_search_text_sanitized(self, widget: ServerFiltersWidget) -> None:
        """Invalid search text is sanitized and set back (lines 290-291)."""
        widget.search_edit.setText("valid text")
        filters = widget.get_current_filters()
        assert filters["search_text"] == "valid text"

    def test_search_text_invalid_chars(self, widget: ServerFiltersWidget) -> None:
        """Control chars are sanitized on emit, not on read; punctuation is kept."""
        widget.search_edit.setText("test\x00text")
        filters = widget.get_current_filters()
        # Getter is pure: sanitized value in dict, widget text untouched
        assert filters["search_text"] == "testtext"
        assert widget.search_edit.text() == "test\x00text"
        # Emission path rewrites the field in place
        widget._emit_filters()
        assert widget.search_edit.text() == "testtext"

    def test_mod_search_invalid_chars(self, widget: ServerFiltersWidget) -> None:
        """Control chars are sanitized on emit, not on read; punctuation is kept."""
        widget.mod_search_edit.setText("mod\x00name")
        filters = widget.get_current_filters()
        assert filters["mod_filter"] == "modname"
        assert widget.mod_search_edit.text() == "mod\x00name"
        widget._emit_filters()
        assert widget.mod_search_edit.text() == "modname"

    def test_get_current_filters_does_not_fetch_favorites(
        self, widget: ServerFiltersWidget, mock_server_mgr_svc: MagicMock
    ) -> None:
        """Favorite data must not be fetched on every filter emission."""
        widget.get_current_filters()
        mock_server_mgr_svc.get_favorite_servers.assert_not_called()

    def test_min_players_positive(self, widget: ServerFiltersWidget) -> None:
        """min_players > 0 is included (lines 310-313)."""
        widget.min_players_spin.setValue(5)
        filters = widget.get_current_filters()
        assert filters["min_players"] == 5

    def test_min_players_zero(self, widget: ServerFiltersWidget) -> None:
        """min_players == 0 results in 0 (lines 314-315)."""
        widget.min_players_spin.setValue(0)
        filters = widget.get_current_filters()
        assert filters["min_players"] == 0

    def test_max_players_positive(self, widget: ServerFiltersWidget) -> None:
        """max_players > 0 is included (lines 315-318)."""
        widget.max_players_spin.setValue(30)
        filters = widget.get_current_filters()
        assert filters["max_players"] == 30

    def test_max_players_zero(self, widget: ServerFiltersWidget) -> None:
        """max_players == 0 results in 0 (lines 318-319)."""
        widget.max_players_spin.setValue(0)
        filters = widget.get_current_filters()
        assert filters["max_players"] == 0

    def test_country_combo_data(self, widget: ServerFiltersWidget) -> None:
        """Country combo currentData is used (line 302)."""
        widget.country_combo.addItem("France", "FR")
        widget.country_combo.setCurrentIndex(1)
        filters = widget.get_current_filters()
        assert filters["country"] == "FR"

    def test_country_combo_no_data(self, widget: ServerFiltersWidget) -> None:
        """Country combo with empty data defaults to '' (line 302)."""
        filters = widget.get_current_filters()
        assert filters["country"] == ""

    def test_map_combo_data(self, widget: ServerFiltersWidget) -> None:
        """Map combo currentData is used (line 303)."""
        widget.map_combo.addItem("Chernarus", "chernarus")
        # Set index to the Chernarus item (after "All Maps" at index 0)
        idx = widget.map_combo.findData("chernarus")
        widget.map_combo.setCurrentIndex(idx)
        filters = widget.get_current_filters()
        assert filters["map"] == "chernarus"

    def test_perspective_combo_data(self, widget: ServerFiltersWidget) -> None:
        """Perspective combo currentData is used (line 307)."""
        widget.perspective_combo.setCurrentIndex(1)  # "1PP Only"
        filters = widget.get_current_filters()
        assert filters["perspective"] == "1PP"

    def test_server_type_combo_data(self, widget: ServerFiltersWidget) -> None:
        """Server type combo currentData is used (line 308)."""
        widget.type_combo.setCurrentIndex(1)  # "Official"
        filters = widget.get_current_filters()
        assert filters["server_type"] == "Official"

    def test_hide_modded_checkbox(self, widget: ServerFiltersWidget) -> None:
        """hide_modded checkbox state is reported (line 309)."""
        widget.hide_modded_checkbox.setChecked(True)
        filters = widget.get_current_filters()
        assert filters["hide_modded"] is True

    def test_mod_search_sanitized(self, widget: ServerFiltersWidget) -> None:
        """Mod search text is stripped (line 305)."""
        widget.mod_search_edit.setText("  mod  ")
        filters = widget.get_current_filters()
        assert filters["mod_filter"] == "mod"


class TestOnFiltersChanged:
    def test_emits_signal(self, widget: ServerFiltersWidget) -> None:
        """Filter changes emit filters_changed after the debounce delay."""
        received: list[dict[str, Any]] = []
        widget.filters_changed.connect(lambda f: received.append(f))
        widget._emit_filters()
        assert len(received) >= 1
        assert "search_text" in received[0]

    def test_non_text_change_is_debounced(self, widget: ServerFiltersWidget) -> None:
        """_on_filters_changed no longer emits synchronously."""
        received: list[dict[str, Any]] = []
        widget.filters_changed.connect(lambda f: received.append(f))
        widget.hide_modded_checkbox.setChecked(True)
        # Signal is debounced through _filter_timer, not emitted inline
        assert received == []
        widget._emit_filters()
        assert len(received) == 1
        assert received[0]["hide_modded"] is True


class TestUpdateCountryList:
    def test_updates_combo(self, widget: ServerFiltersWidget) -> None:
        """update_country_list populates the combo (lines 326-337)."""
        widget.update_country_list(["US", "FR", "DE"])
        # "All Countries" + 3 countries = 4 items
        assert widget.country_combo.count() == 4
        assert widget.country_combo.itemText(0) == "All Countries"
        assert widget.country_combo.itemText(1) == "DE"
        assert widget.country_combo.itemText(2) == "FR"
        assert widget.country_combo.itemText(3) == "US"

    def test_preserves_current_country(self, widget: ServerFiltersWidget) -> None:
        """Current country is preserved after update (line 334-336)."""
        widget.update_country_list(["FR", "US"])
        widget.country_combo.setCurrentIndex(2)  # "US"
        widget.update_country_list(["FR", "DE", "US"])
        # US should still be found and selected
        idx = widget.country_combo.findData("US")
        assert idx != -1
        assert widget.country_combo.currentData() == "US"

    def test_empty_list(self, widget: ServerFiltersWidget) -> None:
        """Empty country list only has 'All Countries'."""
        widget.update_country_list([])
        assert widget.country_combo.count() == 1
        assert widget.country_combo.itemText(0) == "All Countries"


class TestUpdateMapList:
    def test_dynamic_options_from_servers(self, widget: ServerFiltersWidget) -> None:
        """Maps present in loaded servers become selectable."""
        servers = [
            {"map": "Chernarus"},
            {"map": "My_Custom_Map"},
            {"map": "My_Custom_Map"},
        ]
        widget.update_map_list(servers)
        assert widget.map_combo.count() == 3
        assert widget.map_combo.itemText(0) == "All Maps"
        values = [widget.map_combo.itemData(i) for i in range(widget.map_combo.count())]
        assert "ChernarusPlus" in values
        assert "My Custom Map" in values
        # Static-only maps absent from the server list are not offered
        assert "Namalsk" not in values

    def test_preserves_current_map(self, widget: ServerFiltersWidget) -> None:
        """Current map selection survives an options refresh."""
        servers = [{"map": "Chernarus"}, {"map": "Namalsk"}]
        widget.update_map_list(servers)
        widget.map_combo.setCurrentIndex(widget.map_combo.findData("Namalsk"))
        widget.update_map_list([*servers, {"map": "Sakhal"}])
        assert widget.map_combo.currentData() == "Namalsk"

    def test_selection_reset_when_map_disappears(
        self, widget: ServerFiltersWidget
    ) -> None:
        """Selection falls back to All Maps when the map is gone."""
        widget.update_map_list([{"map": "Namalsk"}])
        widget.map_combo.setCurrentIndex(widget.map_combo.findData("Namalsk"))
        widget.update_map_list([{"map": "Sakhal"}])
        assert widget.map_combo.currentData() == ""

    def test_empty_servers_shows_only_all_maps(
        self, widget: ServerFiltersWidget
    ) -> None:
        """Empty server list collapses the combo to All Maps."""
        widget.update_map_list([])
        assert widget.map_combo.count() == 1
        assert widget.map_combo.itemText(0) == "All Maps"


class TestEditableMapCombo:
    """Editable map combo: typing resolves to a confirmed selection."""

    def test_combo_is_editable_with_completer(
        self, widget: ServerFiltersWidget
    ) -> None:
        """The map combo accepts typed input with completion."""
        assert widget.map_combo.isEditable()
        assert widget.map_combo.completer() is widget._map_completer

    def test_typed_text_resolves_display_match(
        self, widget: ServerFiltersWidget
    ) -> None:
        """A substring of a display name selects that map."""
        widget.update_map_list([{"map": "Namalsk"}, {"map": "Sakhal"}])
        line_edit = widget.map_combo.lineEdit()
        assert line_edit is not None
        line_edit.setText("sakh")
        line_edit.editingFinished.emit()
        assert widget.map_combo.currentData() == "Sakhal"

    def test_typed_internal_value_resolves(self, widget: ServerFiltersWidget) -> None:
        """The internal map value also resolves (case-insensitive)."""
        widget.update_map_list([{"map": "takistan"}])
        line_edit = widget.map_combo.lineEdit()
        assert line_edit is not None
        line_edit.setText("takistanplus")
        line_edit.editingFinished.emit()
        assert widget.map_combo.currentData() == "TakistanPlus"

    def test_unknown_text_reverts_to_selection(
        self, widget: ServerFiltersWidget
    ) -> None:
        """Unmatched text restores the previously confirmed selection."""
        widget.update_map_list([{"map": "Namalsk"}])
        widget.map_combo.setCurrentIndex(widget.map_combo.findData("Namalsk"))
        line_edit = widget.map_combo.lineEdit()
        assert line_edit is not None
        line_edit.setText("no_such_map")
        line_edit.editingFinished.emit()
        assert widget.map_combo.currentData() == "Namalsk"
        assert widget.map_combo.currentText() == "Namalsk"

    def test_empty_text_selects_all_maps(self, widget: ServerFiltersWidget) -> None:
        """Clearing the field selects All Maps."""
        widget.update_map_list([{"map": "Namalsk"}])
        widget.map_combo.setCurrentIndex(widget.map_combo.findData("Namalsk"))
        line_edit = widget.map_combo.lineEdit()
        assert line_edit is not None
        line_edit.setText("")
        line_edit.editingFinished.emit()
        assert widget.map_combo.currentData() == ""

    def test_completion_model_refreshes_with_items(
        self, widget: ServerFiltersWidget
    ) -> None:
        """The completer model tracks the dynamic combo items."""
        widget.update_map_list([{"map": "Namalsk"}])
        completions = widget._map_completion_model.stringList()
        assert "All Maps" in completions
        assert "Namalsk" in completions


class TestClearAllFilters:
    def test_clears_all(self, widget: ServerFiltersWidget) -> None:
        """clear_all_filters resets all widgets (lines 341-348)."""
        widget.search_edit.setText("test")
        widget.mod_search_edit.setText("mod")
        widget.min_players_spin.setValue(10)
        widget.max_players_spin.setValue(50)
        widget.hide_modded_checkbox.setChecked(True)
        widget.favorites_only_checkbox.setChecked(True)

        widget.clear_all_filters()

        assert widget.search_edit.text() == ""
        assert widget.mod_search_edit.text() == ""
        assert widget.min_players_spin.value() == 0
        assert widget.max_players_spin.value() == 0
        assert widget.hide_modded_checkbox.isChecked() is False
        assert widget.favorites_only_checkbox.isChecked() is False
        assert widget.country_combo.currentIndex() == 0
        # map_combo has no default items in the mock; setCurrentIndex(0) on empty → -1
        assert widget.map_combo.currentIndex() <= 0
        assert widget.perspective_combo.currentIndex() == 0
        assert widget.type_combo.currentIndex() == 0


class TestGetAdvancedFilters:
    def test_with_min_and_max(self, widget: ServerFiltersWidget) -> None:
        """Both min and max players > 0 (lines 353-358)."""
        widget.min_players_spin.setValue(5)
        widget.max_players_spin.setValue(30)
        filters = widget.get_advanced_filters()
        assert filters == {"min_players": 5, "max_players": 30}

    def test_min_only(self, widget: ServerFiltersWidget) -> None:
        widget.min_players_spin.setValue(10)
        widget.max_players_spin.setValue(0)
        filters = widget.get_advanced_filters()
        assert filters == {"min_players": 10}

    def test_max_only(self, widget: ServerFiltersWidget) -> None:
        widget.min_players_spin.setValue(0)
        widget.max_players_spin.setValue(25)
        filters = widget.get_advanced_filters()
        assert filters == {"max_players": 25}

    def test_empty(self, widget: ServerFiltersWidget) -> None:
        widget.min_players_spin.setValue(0)
        widget.max_players_spin.setValue(0)
        filters = widget.get_advanced_filters()
        assert filters == {}

    def test_neither(self, widget: ServerFiltersWidget) -> None:
        """When both are 0, returns empty dict."""
        filters = widget.get_advanced_filters()
        assert filters == {}


class TestMinMaxPlayersValidation:
    def test_min_greater_than_max_shows_toast(
        self, widget: ServerFiltersWidget
    ) -> None:
        """min_players > max_players triggers a warning toast."""
        widget.min_players_spin.blockSignals(True)
        widget.max_players_spin.blockSignals(True)
        widget.min_players_spin.setValue(30)
        widget.max_players_spin.setValue(10)
        widget.min_players_spin.blockSignals(False)
        widget.max_players_spin.blockSignals(False)
        with patch("gui.common.toast_notification.show_toast") as toast:
            widget._on_filters_changed()
        toast.assert_called_once()
        args = toast.call_args.args
        assert "Min players" in args[0]

    def test_invalid_range_clamps_the_other_control(
        self, widget: ServerFiltersWidget
    ) -> None:
        """Raising Min above Max pulls Max up instead of keeping a dead range."""
        widget.max_players_spin.setValue(50)
        widget.min_players_spin.setValue(100)
        assert widget.max_players_spin.value() == 100

    def test_min_not_greater_no_toast(self, widget: ServerFiltersWidget) -> None:
        widget.min_players_spin.setValue(5)
        widget.max_players_spin.setValue(10)
        with patch("gui.common.toast_notification.show_toast") as toast:
            widget._on_filters_changed()
        toast.assert_not_called()


class TestMapCompletionActivation:
    def test_completion_activated_resolves_text(
        self, widget: ServerFiltersWidget
    ) -> None:
        """_on_map_completion_activated delegates to _resolve_map_edit_text."""
        widget.map_combo.addItem("Namalsk", "namalsk")
        widget._on_map_completion_activated("Namalsk")
        assert widget.map_combo.currentIndex() == widget.map_combo.findData("namalsk")

    def test_item_text_match_resolves(self, widget: ServerFiltersWidget) -> None:
        """Display-text match wins when itemData differs."""
        widget.map_combo.addItem("TestMap", "internal_id")
        widget._resolve_map_edit_text("TestMap")
        assert widget.map_combo.currentIndex() == 1

    def test_same_index_sets_edit_text(self, widget: ServerFiltersWidget) -> None:
        """Resolving to the current index refreshes the edit text."""
        widget.map_combo.addItem("Namalsk", "namalsk")
        idx = widget.map_combo.findData("namalsk")
        widget.map_combo.setCurrentIndex(idx)
        widget.map_combo.setEditText("typo")
        widget._resolve_map_edit_text("namalsk")
        assert widget.map_combo.currentIndex() == idx
        assert widget.map_combo.currentText() == "Namalsk"


class TestSaveRestoreFilters:
    def _prefs_with_values(self, mock_prefs: Any, values: dict[str, Any]) -> None:
        mock_prefs.get = lambda key, default=None: values.get(key, default)

    def test_save_filters_exception_logged(
        self, widget: ServerFiltersWidget, mock_prefs: Any
    ) -> None:
        """OSError during save_config is swallowed with a warning."""
        widget.search_edit.setText("abc")
        with patch.object(mock_prefs, "save_config", side_effect=OSError("disk full")):
            widget.save_filters()  # must not raise

    def test_restore_filters_all_values(
        self, widget: ServerFiltersWidget, mock_prefs: Any
    ) -> None:
        """Every persisted filter value is applied to the widgets."""
        widget.country_combo.addItem("France", "FR")
        widget.map_combo.addItem("Chernarus", "chernarus")
        self._prefs_with_values(
            mock_prefs,
            {
                "filter_search_text": "search",
                "filter_country": "FR",
                "filter_map": "chernarus",
                "filter_mod_search": "mod",
                "filter_perspective": "1PP",
                "filter_server_type": "Official",
                "filter_hide_modded": True,
                "filter_min_players": 5,
                "filter_max_players": 30,
                "filter_favorites_only": True,
            },
        )
        widget.restore_filters()
        assert widget.search_edit.text() == "search"
        assert widget.country_combo.currentData() == "FR"
        assert widget.map_combo.currentData() == "chernarus"
        assert widget.mod_search_edit.text() == "mod"
        assert widget.perspective_combo.currentData() == "1PP"
        assert widget.type_combo.currentData() == "Official"
        assert widget.hide_modded_checkbox.isChecked() is True
        assert widget.min_players_spin.value() == 5
        assert widget.max_players_spin.value() == 30
        assert widget.favorites_only_checkbox.isChecked() is True

    def test_restore_filters_unmatched_data_ignored(
        self, widget: ServerFiltersWidget, mock_prefs: Any
    ) -> None:
        """Persisted values with no matching combo item keep index 0."""
        self._prefs_with_values(
            mock_prefs,
            {
                "filter_country": "ZZ",
                "filter_map": "unknown_map",
                "filter_perspective": "bad",
                "filter_server_type": "bad",
            },
        )
        widget.restore_filters()
        assert widget.country_combo.currentIndex() == 0
        assert widget.perspective_combo.currentIndex() == 0
        assert widget.type_combo.currentIndex() == 0

    def test_restore_filters_exception_logged(
        self, widget: ServerFiltersWidget, mock_prefs: Any
    ) -> None:
        """OSError during restore is swallowed with a warning."""
        with patch.object(mock_prefs, "get", side_effect=OSError("corrupt")):
            widget.restore_filters()  # must not raise


class TestModFilterAvailability:
    """Mod filter is only available for sources carrying mod lists."""

    def _set_source(self, mock_prefs: Any, source: str) -> None:
        mock_prefs.get = lambda key, default=None: (
            source if key == "server_source" else default
        )

    def test_dzsa_source_shows_mod_filter(
        self,
        qapp: Any,
        mock_prefs: Any,
        mock_server_mgr_svc: MagicMock,
    ) -> None:
        self._set_source(mock_prefs, "dayz_sa_launcher")
        widget = ServerFiltersWidget(mock_prefs, mock_server_mgr_svc)
        assert widget._mod_filter_available is True
        assert widget._mod_filter_label.isHidden() is False
        assert widget.mod_search_edit.isHidden() is False
        widget.deleteLater()

    def test_battlemetrics_source_shows_mod_filter(
        self,
        qapp: Any,
        mock_prefs: Any,
        mock_server_mgr_svc: MagicMock,
    ) -> None:
        self._set_source(mock_prefs, "battlemetrics")
        widget = ServerFiltersWidget(mock_prefs, mock_server_mgr_svc)
        assert widget._mod_filter_available is True
        widget.deleteLater()

    def test_steam_source_hides_mod_filter_and_suppresses_value(
        self,
        qapp: Any,
        mock_prefs: Any,
        mock_server_mgr_svc: MagicMock,
    ) -> None:
        self._set_source(mock_prefs, "steam_api")
        widget = ServerFiltersWidget(mock_prefs, mock_server_mgr_svc)
        assert widget._mod_filter_available is False
        assert widget._mod_filter_label.isHidden() is True
        assert widget.mod_search_edit.isHidden() is True
        widget.mod_search_edit.setText("some_mod")
        assert widget.get_current_filters()["mod_filter"] == ""
        widget.deleteLater()

    def test_availability_updates_on_source_change(
        self, widget: ServerFiltersWidget, mock_prefs: Any
    ) -> None:
        """update_mod_filter_availability reacts to pref changes."""
        assert widget._mod_filter_available is True
        mock_prefs.get = lambda key, default=None: (
            "steam_api" if key == "server_source" else default
        )
        widget.update_mod_filter_availability()
        assert widget._mod_filter_available is False
        assert widget.mod_search_edit.isHidden() is True
