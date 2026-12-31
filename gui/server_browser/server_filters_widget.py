"""Server filters widget for the DayZ server browser."""

from __future__ import annotations

import logging
from collections.abc import Sequence
from typing import Any, ClassVar

from PyQt6.QtCore import QStringListModel, Qt, QTimer
from PyQt6.QtCore import pyqtSignal as Signal
from PyQt6.QtCore import pyqtSlot as Slot
from PyQt6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QCompleter,
    QGroupBox,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPushButton,
    QSpinBox,
    QVBoxLayout,
    QWidget,
)

from core.config.default_config import DefaultConfig
from core.i18n import _
from core.interfaces.infrastructure_interfaces import (
    IPreferencesController,
    IServerManagerService,
)
from core.types.server_filters import ServerFilters

from ..common.base_filters_widget import BaseFiltersWidget
from ..common.input_validator import InputValidator

logger = logging.getLogger(__name__)


class ServerFiltersWidget(BaseFiltersWidget):
    """Multi-criteria filter widget for the DayZ server browser."""

    # Signals emitted when filters change
    filters_changed = Signal(dict)  # Emits filter dictionary
    clear_filters_requested = Signal()

    _MOD_FILTER_SOURCES: ClassVar[frozenset[str]] = frozenset(
        {"dayz_sa_launcher", "battlemetrics"}
    )

    def __init__(
        self,
        preferences_controller: IPreferencesController,
        server_manager_service: IServerManagerService,
        parent: QWidget | None = None,
        map_filter_service: Any | None = None,
        mod_filter_service: Any | None = None,
    ) -> None:
        """Initialize the ServerFiltersWidget.

        Args:
            preferences_controller: Source of user preferences.
            server_manager_service: Service providing favorite-server data.
            parent: Optional parent widget.
            map_filter_service: Optional map filter service; map filtering
                is degraded when omitted.
            mod_filter_service: Optional mod filter service; mod filtering
                is degraded when omitted.

        """
        self.preferences_controller = preferences_controller
        self.server_manager_service = server_manager_service
        self.map_filter_service = map_filter_service
        self.mod_filter_service = mod_filter_service
        super().__init__(parent)
        self._save_timer = QTimer(self)
        self._save_timer.setSingleShot(True)
        self._save_timer.timeout.connect(self.save_filters)

        # Debounce timer for text search (300ms)
        self._filter_timer = QTimer(self)
        self._filter_timer.setSingleShot(True)
        self._filter_timer.timeout.connect(self._emit_filters)

    def _setup_specific_filters(self, filters_layout: QVBoxLayout) -> None:
        """Set up specific filters for server filtering."""
        # Search filter (Modified layout)
        filters_layout.addWidget(QLabel(_("Filter by name:")))
        self.search_edit = QLineEdit()
        self.search_edit.setPlaceholderText(_("Enter keywords..."))
        self.search_edit.setToolTip(
            _(
                "Search servers by name, IP address, IP:port or keywords.\n"
                "Partial matches are supported (e.g., 'DayZ' finds all DayZ servers).\n"
                "Leave empty to show all servers.\n"
                "Filtering is debounced: results update ~300 ms after you stop typing."
            )
        )
        self.search_edit.textChanged.connect(self._on_search_text_changed)
        filters_layout.addWidget(self.search_edit)

        # Country filter
        country_layout = QHBoxLayout()
        country_layout.addWidget(QLabel(_("Country:")))
        self.country_combo = QComboBox()
        self.country_combo.addItem(_("All Countries"), "")
        self.country_combo.setToolTip(
            _(
                "Filter servers by country (resolved from the server IP).\n"
                "Exact match only — 'US' does not match 'USA'.\n"
                "Servers without resolved location data are hidden\n"
                "when a country is selected.\n"
                "Leave as 'All Countries' to show servers from everywhere."
            )
        )
        self.country_combo.currentIndexChanged.connect(self._on_filters_changed)
        country_layout.addWidget(self.country_combo)
        filters_layout.addLayout(country_layout)

        # Map filter
        map_layout = QHBoxLayout()
        map_layout.addWidget(QLabel(_("Map:")))
        self.map_combo = QComboBox()
        self.map_combo.setEditable(True)
        self.map_combo.setInsertPolicy(QComboBox.InsertPolicy.NoInsert)

        # Add filter options from the service when available
        filter_options = (
            self.map_filter_service.get_filter_options()
            if self.map_filter_service is not None
            else []
        )
        for display_name, internal_value in filter_options:
            self.map_combo.addItem(display_name, internal_value)

        map_line_edit = self.map_combo.lineEdit()
        if map_line_edit is not None:
            map_line_edit.setPlaceholderText(_("Type to search maps..."))
            map_line_edit.editingFinished.connect(self._resolve_map_edit_text)

        self._map_completion_model = QStringListModel(self)
        self._map_completer = QCompleter(self._map_completion_model, self.map_combo)
        self._map_completer.setCaseSensitivity(Qt.CaseSensitivity.CaseInsensitive)
        self._map_completer.setFilterMode(Qt.MatchFlag.MatchContains)
        self._map_completer.setCompletionMode(QCompleter.CompletionMode.PopupCompletion)
        self.map_combo.setCompleter(self._map_completer)
        self._map_completer.activated[str].connect(self._on_map_completion_activated)
        self._refresh_map_completions()

        self.map_combo.setToolTip(
            _(
                "Filter servers by map.\n"
                "The list shows maps present in the loaded servers —\n"
                "type to search or pick from the completion list.\n"
                "Map names are normalized across sources\n"
                "(e.g. 'nasdara' displays as 'Badlands').\n"
                "Development/test maps are excluded.\n"
                "Leave as 'All Maps' to show servers on any map."
            )
        )
        self.map_combo.currentIndexChanged.connect(self._on_filters_changed)
        map_layout.addWidget(self.map_combo)
        filters_layout.addLayout(map_layout)

        # Mod filter
        mod_layout = QHBoxLayout()
        self._mod_filter_label = QLabel(_("Mod:"))
        mod_layout.addWidget(self._mod_filter_label)
        self.mod_search_edit = QLineEdit()
        self.mod_search_edit.setPlaceholderText(_("Enter mod name or Workshop ID..."))
        self.mod_search_edit.setToolTip(self._mod_filter_tooltip())
        self.mod_search_edit.textChanged.connect(self._on_search_text_changed)
        mod_layout.addWidget(self.mod_search_edit)
        filters_layout.addLayout(mod_layout)
        self.update_mod_filter_availability()

        # Perspective filter (Steam-specific)
        perspective_layout = QHBoxLayout()
        perspective_layout.addWidget(QLabel(_("Perspective:")))
        self.perspective_combo = QComboBox()
        self.perspective_combo.addItem(_("Any"), "")
        self.perspective_combo.addItem(_("1PP Only"), "1PP")
        self.perspective_combo.addItem(_("3PP Only"), "3PP")
        self.perspective_combo.setToolTip(
            _(
                "Filter by camera perspective.\n"
                "1PP = First Person, 3PP = Third Person\n"
                "Any = all perspectives.\n"
                "Steam only: DZSA has no perspective,\n"
                "so 1PP/3PP return no results."
            )
        )
        self.perspective_combo.currentIndexChanged.connect(self._on_filters_changed)
        perspective_layout.addWidget(self.perspective_combo)
        filters_layout.addLayout(perspective_layout)

        # Server type filter (Steam-specific)
        type_layout = QHBoxLayout()
        type_layout.addWidget(QLabel(_("Server Type:")))
        self.type_combo = QComboBox()
        self.type_combo.addItem(_("Any"), "")
        self.type_combo.addItem(_("Official"), "Official")
        self.type_combo.addItem(_("Community"), "Community")
        self.type_combo.setToolTip(
            _(
                "Filter by server type.\n"
                "Official = Bohemia-run, Community = player-run\n"
                "Any = all types.\n"
                "Steam only: DZSA has no type, so\n"
                "Official/Community return no results."
            )
        )
        self.type_combo.currentIndexChanged.connect(self._on_filters_changed)
        type_layout.addWidget(self.type_combo)

        filters_layout.addLayout(type_layout)

        # Players filters
        players_group = QGroupBox(_("Player Count"))
        players_layout = QVBoxLayout(players_group)

        min_players_layout = QHBoxLayout()
        min_players_layout.addWidget(QLabel(_("Min Players:")))
        self.min_players_spin = QSpinBox()
        self.min_players_spin.setRange(0, 500)
        self.min_players_spin.setValue(0)
        self.min_players_spin.setSpecialValueText(_("Any"))
        self.min_players_spin.setToolTip(
            _(
                "Show only servers with at least this many players.\n"
                "Set to 0 or 'Any' for no minimum.\n"
                "Combine with Max Players to target a player range."
            )
        )
        self.min_players_spin.valueChanged.connect(self._on_filters_changed)
        min_players_layout.addWidget(self.min_players_spin)
        players_layout.addLayout(min_players_layout)

        max_players_layout = QHBoxLayout()
        max_players_layout.addWidget(QLabel(_("Max Players:")))
        self.max_players_spin = QSpinBox()
        self.max_players_spin.setRange(0, 500)
        self.max_players_spin.setValue(0)
        self.max_players_spin.setSpecialValueText(_("Any"))
        self.max_players_spin.setToolTip(
            _(
                "Show only servers with at most this many players.\n"
                "Set to 0 or 'Any' for no maximum.\n"
                "Combine with Min Players to target a player range."
            )
        )
        self.max_players_spin.valueChanged.connect(self._on_filters_changed)
        max_players_layout.addWidget(self.max_players_spin)
        players_layout.addLayout(max_players_layout)

        filters_layout.addWidget(players_group)

        # Modded servers filter
        self.hide_modded_checkbox = QCheckBox(_("Hide Modded Servers"))
        self.hide_modded_checkbox.setToolTip(
            _(
                "Hide servers confirmed as modded.\n"
                "Vanilla, unknown and not-yet-probed servers\n"
                "remain visible — only servers with a positive\n"
                "modded flag are hidden."
            )
        )
        self.hide_modded_checkbox.setChecked(False)  # Tous affichés par défaut
        self.hide_modded_checkbox.toggled.connect(self._on_filters_changed)

        # Favorites filter
        self.favorites_only_checkbox = QCheckBox(_("Show Favorite Only"))
        self.favorites_only_checkbox.setToolTip(
            _(
                "Show only your favorite servers.\n"
                "Combines with the other active filters."
            )
        )
        self.favorites_only_checkbox.toggled.connect(self._on_filters_changed)
        filters_layout.addWidget(self.hide_modded_checkbox)
        filters_layout.addWidget(self.favorites_only_checkbox)

        # Recently viewed filter
        self.recent_only_checkbox = QCheckBox(_("Show Recent Only"))
        self.recent_only_checkbox.setToolTip(
            _(
                "Show only servers you recently viewed.\n"
                "Combines with the other active filters."
            )
        )
        self.recent_only_checkbox.toggled.connect(self._on_filters_changed)
        filters_layout.addWidget(self.recent_only_checkbox)

        # Clear filters button
        self.clear_filters_button = QPushButton(_("\U0001f9f9 Clear Filters"))
        self.clear_filters_button.setToolTip(
            _(
                "Reset every filter to its default: search text, country,\n"
                "map, mod, perspective, server type, player counts,\n"
                "hide-modded, favorites-only and recent-only."
            )
        )
        self.clear_filters_button.clicked.connect(self.clear_filters_requested.emit)
        filters_layout.addWidget(self.clear_filters_button)

        # Add stretch to push everything to the top
        filters_layout.addStretch()

    @Slot()
    def _on_filters_changed(self) -> None:
        """Debounce non-text filter changes (300ms).

        Rapid successive adjustments (e.g. country then map then players)
        are coalesced into a single filter application instead of running
        the full filter chain once per control change.
        """
        min_players = self.min_players_spin.value()
        max_players = self.max_players_spin.value()
        if min_players > 0 and max_players > 0 and min_players > max_players:
            from gui.common.toast_notification import ToastLevel, show_toast

            show_toast(
                _("Min players cannot exceed Max players."),
                ToastLevel.WARNING,
            )
            sender = self.sender()
            if sender is self.min_players_spin and max_players > 0:
                self.max_players_spin.setValue(min_players)
            elif sender is self.max_players_spin and min_players > 0:
                self.min_players_spin.setValue(max_players)
            return
        self._save_timer.start(300)
        self._filter_timer.start(300)

    def _on_search_text_changed(self) -> None:
        """Debounce text search changes (300ms)."""
        self._save_timer.start(300)
        self._filter_timer.start(300)

    def _sanitize_search_fields(self) -> None:
        """Rewrite search edits in place when their content is invalid."""
        sanitized_search, search_valid = InputValidator.validate_search_input(
            self.search_edit.text()
        )
        if not search_valid or sanitized_search != self.search_edit.text():
            self.search_edit.setText(sanitized_search)

        mod_search_text = self.mod_search_edit.text()
        sanitized_mod_search, mod_valid = InputValidator.validate_search_input(
            mod_search_text
        )
        if not mod_valid or sanitized_mod_search != mod_search_text:
            self.mod_search_edit.setText(sanitized_mod_search)

    def _emit_filters(self) -> None:
        """Emit filters after debounce delay."""
        self._sanitize_search_fields()
        filters = self.get_current_filters()
        self.filters_changed.emit(filters.to_dict())

    def get_current_filters(self) -> ServerFilters:
        """Get the current filter settings."""
        search_text = self.search_edit.text()
        sanitized_search, _search_valid = InputValidator.validate_search_input(
            search_text
        )

        mod_search_text = self.mod_search_edit.text()
        sanitized_mod_search, _mod_valid = InputValidator.validate_search_input(
            mod_search_text
        )

        return ServerFilters(
            search_text=sanitized_search.lower(),
            country=self.country_combo.currentData() or "",
            map=self.map_combo.currentData() or "",
            map_filter_service=self.map_filter_service,
            mod_filter=(
                sanitized_mod_search.strip() if self._mod_filter_available else ""
            ),
            mod_filter_service=self.mod_filter_service,
            perspective=self.perspective_combo.currentData() or "",
            server_type=self.type_combo.currentData() or "",
            hide_modded=self.hide_modded_checkbox.isChecked(),
            min_players=(
                self.min_players_spin.value()
                if self.min_players_spin.value() > 0
                else 0
            ),
            max_players=(
                self.max_players_spin.value()
                if self.max_players_spin.value() > 0
                else 0
            ),
            favorites_only=self.favorites_only_checkbox.isChecked(),
            recent_only=self.recent_only_checkbox.isChecked(),
        )

    def update_mod_filter_availability(self) -> None:
        """Show the mod filter only for sources that provide mod lists."""
        source = self.preferences_controller.get(
            "server_source", DefaultConfig.SERVER_SOURCE
        )
        self._mod_filter_available = source in self._MOD_FILTER_SOURCES
        self._mod_filter_label.setVisible(self._mod_filter_available)
        self.mod_search_edit.setVisible(self._mod_filter_available)
        self.mod_search_edit.setToolTip(
            self._mod_filter_tooltip()
            if self._mod_filter_available
            else self._mod_filter_unavailable_tooltip()
        )

    @staticmethod
    def _mod_filter_tooltip() -> str:
        """Tooltip of the mod filter when the source supports it."""
        return _(
            "Filter servers by mods installed on them.\n"
            "• Partial mod name (needs DZSA/BattleMetrics data)\n"
            "• Exact Steam Workshop ID\n"
            "• Case-insensitive, partial match\n"
            "• Empty = all servers\n"
            "Steam-only lists carry no mod names; ID search\n"
            "covers A2S-probed servers only."
        )

    @staticmethod
    def _mod_filter_unavailable_tooltip() -> str:
        """Tooltip of the mod filter when the source lacks mod lists."""
        return _(
            "Mod filtering requires server mod lists, which\n"
            "only the DayZ SALauncher and BattleMetrics sources\n"
            "provide. Select one of them in Settings to enable\n"
            "this filter."
        )

    def update_country_list(self, countries: list[str]) -> None:
        """Update the country filter dropdown with available countries."""
        current_country = self.country_combo.currentData()
        self.country_combo.blockSignals(True)
        self.country_combo.clear()
        self.country_combo.addItem(_("All Countries"), "")
        for country in sorted(countries):
            self.country_combo.addItem(country, country)
        index = self.country_combo.findData(current_country)
        if index != -1:
            self.country_combo.setCurrentIndex(index)
        self.country_combo.blockSignals(False)

    def update_map_list(self, all_servers: Sequence[dict[str, Any]]) -> None:
        """Refresh the map filter options from the loaded servers."""
        options = (
            self.map_filter_service.get_dynamic_filter_options(all_servers)
            if self.map_filter_service is not None
            else []
        )
        current_map = self.map_combo.currentData()
        self.map_combo.blockSignals(True)
        self.map_combo.clear()
        self.map_combo.addItem(_("All Maps"), "")
        for display_name, internal_value in options:
            self.map_combo.addItem(display_name, internal_value)
        index = self.map_combo.findData(current_map)
        if index != -1:
            self.map_combo.setCurrentIndex(index)
        self.map_combo.blockSignals(False)
        self._refresh_map_completions()

    def _refresh_map_completions(self) -> None:
        """Sync the map completer model with the current combo items."""
        self._map_completion_model.setStringList(
            [self.map_combo.itemText(i) for i in range(self.map_combo.count())]
        )

    def _find_map_item_index(self, text: str) -> int:
        """Find the combo row matching ``text``.

        Tries an exact case-insensitive match on the display name, then on
        the internal map value, then a case-insensitive substring match on
        the display name (skipping the empty-data "All Maps" row).
        """
        lowered = text.lower()
        for i in range(self.map_combo.count()):
            if self.map_combo.itemText(i).lower() == lowered:
                return i
        for i in range(self.map_combo.count()):
            data = self.map_combo.itemData(i)
            if isinstance(data, str) and data.lower() == lowered:
                return i
        for i in range(self.map_combo.count()):
            if not self.map_combo.itemData(i):
                continue
            if lowered in self.map_combo.itemText(i).lower():
                return i
        return -1

    @Slot(str)
    def _on_map_completion_activated(self, text: str) -> None:
        """Select the combo row matching an activated completion."""
        self._resolve_map_edit_text(text)

    def _resolve_map_edit_text(self, text: str | None = None) -> None:
        """Resolve typed map text to a confirmed combo selection.

        An empty field selects "All Maps"; unmatched text restores the
        previously confirmed selection.
        """
        typed = (self.map_combo.currentText() if text is None else text).strip()
        index = self._find_map_item_index(typed) if typed else 0
        if index == -1:
            current = self.map_combo.currentIndex()
            self.map_combo.setEditText(
                self.map_combo.itemText(current) if current != -1 else ""
            )
            return
        if index != self.map_combo.currentIndex():
            self.map_combo.setCurrentIndex(index)
        else:
            self.map_combo.setEditText(self.map_combo.itemText(index))

    def save_filters(self) -> None:
        """Save current filter state to preferences."""
        try:
            self.preferences_controller.set(
                "filter_search_text", self.search_edit.text()
            )
            self.preferences_controller.set(
                "filter_country", self.country_combo.currentData() or ""
            )
            self.preferences_controller.set(
                "filter_map", self.map_combo.currentData() or ""
            )
            self.preferences_controller.set(
                "filter_mod_search", self.mod_search_edit.text()
            )
            self.preferences_controller.set(
                "filter_perspective", self.perspective_combo.currentData() or ""
            )
            self.preferences_controller.set(
                "filter_server_type", self.type_combo.currentData() or ""
            )
            self.preferences_controller.set(
                "filter_hide_modded", self.hide_modded_checkbox.isChecked()
            )
            self.preferences_controller.set(
                "filter_min_players", self.min_players_spin.value()
            )
            self.preferences_controller.set(
                "filter_max_players", self.max_players_spin.value()
            )
            self.preferences_controller.set(
                "filter_favorites_only", self.favorites_only_checkbox.isChecked()
            )
            self.preferences_controller.set(
                "filter_recent_only", self.recent_only_checkbox.isChecked()
            )
            self.preferences_controller.save_config()
        except (OSError, RuntimeError) as e:
            logger.warning("Could not save filter state: %s", e)

    def restore_filters(self) -> None:
        """Restore filter state from preferences."""
        try:
            search_text = self.preferences_controller.get("filter_search_text", "")
            if search_text:
                self.search_edit.setText(search_text)

            country = self.preferences_controller.get("filter_country", "")
            if country:
                index = self.country_combo.findData(country)
                if index != -1:
                    self.country_combo.setCurrentIndex(index)

            map_filter = self.preferences_controller.get("filter_map", "")
            if map_filter:
                index = self.map_combo.findData(map_filter)
                if index != -1:
                    self.map_combo.setCurrentIndex(index)

            mod_search = self.preferences_controller.get("filter_mod_search", "")
            if mod_search:
                self.mod_search_edit.setText(mod_search)

            perspective = self.preferences_controller.get("filter_perspective", "")
            if perspective:
                index = self.perspective_combo.findData(perspective)
                if index != -1:
                    self.perspective_combo.setCurrentIndex(index)

            server_type = self.preferences_controller.get("filter_server_type", "")
            if server_type:
                index = self.type_combo.findData(server_type)
                if index != -1:
                    self.type_combo.setCurrentIndex(index)

            hide_modded = self.preferences_controller.get("filter_hide_modded", False)
            self.hide_modded_checkbox.setChecked(hide_modded)

            min_players = self.preferences_controller.get("filter_min_players", 0)
            self.min_players_spin.setValue(min_players)

            max_players = self.preferences_controller.get("filter_max_players", 0)
            self.max_players_spin.setValue(max_players)

            favorites_only = self.preferences_controller.get(
                "filter_favorites_only", False
            )
            self.favorites_only_checkbox.setChecked(favorites_only)

            recent_only = self.preferences_controller.get("filter_recent_only", False)
            self.recent_only_checkbox.setChecked(recent_only)
        except (OSError, RuntimeError) as e:
            logger.warning("Could not restore filter state: %s", e)

    def clear_all_filters(self) -> None:
        """Clear all filter settings."""
        self.search_edit.clear()
        self.country_combo.setCurrentIndex(0)
        self.map_combo.setCurrentIndex(0)
        self.mod_search_edit.clear()
        self.perspective_combo.setCurrentIndex(0)
        self.type_combo.setCurrentIndex(0)
        self.min_players_spin.setValue(0)
        self.max_players_spin.setValue(0)
        self.hide_modded_checkbox.setChecked(False)
        self.favorites_only_checkbox.setChecked(False)
        self.recent_only_checkbox.setChecked(False)

    def get_advanced_filters(self) -> dict[str, Any]:
        """Get advanced filters (min/max players) for API calls."""
        filters: dict[str, Any] = {}
        if self.min_players_spin.value() > 0:
            filters["min_players"] = self.min_players_spin.value()
        if self.max_players_spin.value() > 0:
            filters["max_players"] = self.max_players_spin.value()
        return filters
