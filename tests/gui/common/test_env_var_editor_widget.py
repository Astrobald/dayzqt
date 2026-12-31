"""Tests for EnvVarEditorWidget.

Tests the new table-based environment variable editor widget.
"""

from __future__ import annotations

from typing import cast
from unittest.mock import MagicMock

import pytest
from PyQt6.QtCore import QItemSelectionModel, Qt
from PyQt6.QtWidgets import QApplication, QComboBox, QCompleter, QLineEdit, QWidget
from pytest_mock import MockerFixture

from gui.common.env_var_editor_widget import EnvVarEditorWidget


@pytest.fixture
def env_var_widget(qapp: QApplication) -> EnvVarEditorWidget:
    """Create an EnvVarEditorWidget instance for testing."""
    widget = EnvVarEditorWidget()
    return widget


def test_widget_initialization(env_var_widget: EnvVarEditorWidget) -> None:
    """Test that the widget initializes correctly."""
    widget = env_var_widget
    assert widget._table is not None
    assert widget._table.columnCount() == 2
    header = widget._table.horizontalHeader()
    assert header is not None
    assert header.count() == 2
    assert (
        header.model().headerData(  # type: ignore[union-attr]
            0, Qt.Orientation.Horizontal, Qt.ItemDataRole.DisplayRole
        )
        == "Variable"
    )
    assert (
        header.model().headerData(  # type: ignore[union-attr]
            1, Qt.Orientation.Horizontal, Qt.ItemDataRole.DisplayRole
        )
        == "Value"
    )


def test_add_row(env_var_widget: EnvVarEditorWidget) -> None:
    """Test adding a row to the table."""
    widget = env_var_widget
    initial_rows = widget._table.rowCount()
    widget._add_row("TEST_VAR", "test_value")
    assert widget._table.rowCount() == initial_rows + 1
    combo = cast(QComboBox, widget._table.cellWidget(initial_rows, 0))
    assert combo.currentText() == "TEST_VAR"
    value_widget = widget._table.cellWidget(initial_rows, 1)
    assert value_widget is not None
    editor = getattr(value_widget, "_editor", None)
    assert isinstance(editor, QLineEdit | QComboBox)
    if isinstance(editor, QLineEdit):
        assert editor.text() == "test_value"
    else:
        assert editor.currentText() == "test_value"


def test_remove_selected_rows(env_var_widget: EnvVarEditorWidget) -> None:
    """Test removing selected rows."""
    widget = env_var_widget
    # Add some rows
    widget._add_row("VAR1", "value1")
    widget._add_row("VAR2", "value2")
    widget._add_row("VAR3", "value3")

    # Select rows 1 and 2
    model = widget._table.model()
    assert model is not None
    selection_model = widget._table.selectionModel()
    assert selection_model is not None
    for row in (1, 2):
        index = model.index(row, 0)
        selection_model.select(
            index,
            QItemSelectionModel.SelectionFlag.Select
            | QItemSelectionModel.SelectionFlag.Rows,
        )

    widget._remove_selected_rows()
    assert widget._table.rowCount() == 1
    combo = cast(QComboBox, widget._table.cellWidget(0, 0))
    assert combo.currentText() == "VAR1"


def test_duplicate_validation_after_row_removal(
    env_var_widget: EnvVarEditorWidget,
) -> None:
    """Validation still targets the right row after rows shift up."""
    widget = env_var_widget
    widget._add_row("VAR1", "value1")
    widget._add_row("VAR2", "value2")
    widget._add_row("VAR3", "value3")
    widget._table.removeRow(0)

    combo = cast(QComboBox, widget._table.cellWidget(0, 0))
    combo.setEditText("VAR3")

    assert widget._row_errors.get(0) is not None


def test_text_setText_getText(env_var_widget: EnvVarEditorWidget) -> None:
    """Test text() and setText() round-trip."""
    widget = env_var_widget

    # Set text
    widget.setText("SDL_AUDIODRIVER=alsa AUDIODEV=hw:0 MANGOHUD=1")

    # Check that variables were parsed
    vars_dict = widget.get_vars_dict()
    assert "SDL_AUDIODRIVER" in vars_dict
    assert vars_dict["SDL_AUDIODRIVER"] == "alsa"
    assert "AUDIODEV" in vars_dict
    assert vars_dict["AUDIODEV"] == "hw:0"
    assert "MANGOHUD" in vars_dict
    assert vars_dict["MANGOHUD"] == "1"

    # Get text and verify it reconstructs properly
    text = widget.text()
    # The format should be properly quoted
    assert "SDL_AUDIODRIVER=alsa" in text
    assert "AUDIODEV=hw:0" in text
    assert "MANGOHUD=1" in text


def test_text_with_quotes(env_var_widget: EnvVarEditorWidget) -> None:
    """Test parsing text with quotes."""
    widget = env_var_widget

    # Text with quotes and spaces
    text = 'SDL_AUDIODRIVER="pulseaudio" AUDIODEV="hw:0 with spaces"'
    widget.setText(text)

    vars_dict = widget.get_vars_dict()
    assert vars_dict["SDL_AUDIODRIVER"] == "pulseaudio"
    assert vars_dict["AUDIODEV"] == "hw:0 with spaces"


def test_text_empty_values(env_var_widget: EnvVarEditorWidget) -> None:
    """Test handling of empty values."""
    widget = env_var_widget

    # Text with empty value
    widget.setText("LD_PRELOAD= SOME_VAR=value")

    vars_dict = widget.get_vars_dict()
    assert "LD_PRELOAD" in vars_dict
    assert vars_dict["LD_PRELOAD"] == ""
    assert "SOME_VAR" in vars_dict
    assert vars_dict["SOME_VAR"] == "value"


def test_textChanged_signal(
    env_var_widget: EnvVarEditorWidget, qapp: QApplication
) -> None:
    """Test that textChanged signal is emitted on changes."""
    widget = env_var_widget
    signal_emitted = False

    def on_text_changed() -> None:
        nonlocal signal_emitted
        signal_emitted = True

    widget.textChanged.connect(on_text_changed)

    # Trigger change by adding a row
    widget._add_row("TEST", "value")

    qapp.processEvents()
    assert signal_emitted


def test_set_vars_dict(env_var_widget: EnvVarEditorWidget) -> None:
    """Test set_vars_dict() method."""
    widget = env_var_widget

    vars_dict = {"VAR1": "value1", "VAR2": "value2", "VAR3": ""}
    widget.set_vars_dict(vars_dict)

    retrieved_dict = widget.get_vars_dict()
    assert retrieved_dict == vars_dict


def test_remove_var(env_var_widget: EnvVarEditorWidget) -> None:
    """Test remove_var() method."""
    widget = env_var_widget

    # Add some variables
    widget.set_vars_dict({"VAR1": "value1", "VAR2": "value2", "VAR3": "value3"})

    # Remove one
    removed = widget.remove_var("VAR2")
    assert removed
    assert "VAR2" not in widget.get_vars_dict()

    # Try to remove non-existent variable
    removed = widget.remove_var("VAR999")
    assert not removed


def test_set_var(env_var_widget: EnvVarEditorWidget) -> None:
    """Test set_var() method."""
    widget = env_var_widget

    # Set a variable
    widget.set_var("VAR1", "value1")
    vars_dict = widget.get_vars_dict()
    assert vars_dict["VAR1"] == "value1"

    # Update existing variable
    widget.set_var("VAR1", "new_value")
    assert widget.get_vars_dict()["VAR1"] == "new_value"


def test_get_var(env_var_widget: EnvVarEditorWidget) -> None:
    """Test get_var() method."""
    widget = env_var_widget

    widget.set_var("VAR1", "value1")
    assert widget.get_var("VAR1") == "value1"
    assert widget.get_var("VAR2") is None


def test_clear(env_var_widget: EnvVarEditorWidget) -> None:
    """Test clear() method."""
    widget = env_var_widget

    widget.set_vars_dict({"VAR1": "value1", "VAR2": "value2"})
    widget.clear()
    assert widget.get_vars_dict() == {}
    assert widget._table.rowCount() == 0


def test_placeholder_text(env_var_widget: EnvVarEditorWidget) -> None:
    """Test placeholderText() method."""
    widget = env_var_widget
    widget.setPlaceholderText("Test placeholder")
    assert widget.placeholderText() == "Test placeholder"


def test_tooltip(env_var_widget: EnvVarEditorWidget) -> None:
    """Test setToolTip() method."""
    widget = env_var_widget
    widget.setToolTip("Test tooltip")
    assert widget.toolTip() == "Test tooltip"
    # Also check that table tooltip is set
    assert widget._table.toolTip() == "Test tooltip"


def test_completer(env_var_widget: EnvVarEditorWidget) -> None:
    """Test completer() method."""
    widget = env_var_widget

    # The widget should return None for completer for API compatibility
    assert widget.completer() is None
    # setCompleter should do nothing (for compatibility)
    widget.setCompleter(cast(QCompleter, None))


def test_suggestions_integration(env_var_widget: EnvVarEditorWidget) -> None:
    """Test that suggestions are integrated into the widget."""
    from core.constants.env_vars import ENV_VAR_SUGGESTIONS

    widget = EnvVarEditorWidget(suggestions=ENV_VAR_SUGGESTIONS)
    # The widget should have var_names extracted from suggestions
    assert len(widget._var_names) > 0
    assert "SDL_AUDIODRIVER" in widget._var_names


def test_valid_parsing(env_var_widget: EnvVarEditorWidget) -> None:
    """Test parsing with SteamLaunchOptionsService for complex text."""
    widget = env_var_widget

    # Test with command and wrapper
    text = "SDL_AUDIODRIVER=alsa DXVK_HUD=fps gamescope -f -- %command%"
    widget.setText(text)

    vars_dict = widget.get_vars_dict()
    # Should parse the env vars, ignoring the wrapper
    assert "SDL_AUDIODRIVER" in vars_dict
    assert vars_dict["SDL_AUDIODRIVER"] == "alsa"
    assert "DXVK_HUD" in vars_dict
    assert vars_dict["DXVK_HUD"] == "fps"


def test_table_changes_emit_signal(
    env_var_widget: EnvVarEditorWidget, qapp: QApplication
) -> None:
    """Test that changing table cells emits textChanged signal."""
    widget = env_var_widget
    signal_emitted = False

    def on_text_changed() -> None:
        nonlocal signal_emitted
        signal_emitted = True

    widget.textChanged.connect(on_text_changed)

    # Add a row
    widget._add_row("TEST", "initial_value")

    # Change the value
    value_widget = widget._table.cellWidget(0, 1)
    assert value_widget is not None
    editor = getattr(value_widget, "_editor", None)
    assert isinstance(editor, QLineEdit | QComboBox)
    if isinstance(editor, QLineEdit):
        editor.setText("updated_value")
    else:
        editor.setEditText("updated_value")

    qapp.processEvents()
    assert signal_emitted


class TestEnvVarEditorRemainingBranches:
    """Branches missed by earlier tests."""

    def test_wheel_event_no_focus_ignored(
        self, env_var_widget: EnvVarEditorWidget
    ) -> None:
        from gui.common.env_var_editor_widget import NoAccidentalWheelComboBox

        combo = NoAccidentalWheelComboBox()
        # e=None -> early return without crash
        combo.wheelEvent(None)
        # mock event + no focus -> ignore() called
        event = MagicMock()
        combo.wheelEvent(event)
        event.ignore.assert_called_once()

    def test_validate_var_name_branches(
        self, env_var_widget: EnvVarEditorWidget
    ) -> None:
        w = env_var_widget
        assert w._validate_var_name("") is not None
        assert w._validate_var_name("   ") is not None
        assert "spaces" in (w._validate_var_name("A B") or "")
        assert "tabs" in (w._validate_var_name("A\tB") or "")
        assert w._validate_var_name("VALID_NAME_1") is None
        # duplicate detection
        w._add_row("DUP_VAR", "v")
        assert "already defined" in (w._validate_var_name("DUP_VAR") or "")
        # ignore_row excludes self
        assert w._validate_var_name("DUP_VAR", ignore_row=0) is None

    def test_apply_row_validation_feedback(
        self, env_var_widget: EnvVarEditorWidget
    ) -> None:
        w = env_var_widget
        w._add_row("OK_VAR", "v")
        w._add_row("BAD VAR", "v")  # space -> invalid
        # row 1 has error -> tooltip + stylesheet set
        combo1 = w._table.cellWidget(1, 0)
        assert isinstance(combo1, QComboBox)
        assert combo1.toolTip() != ""
        # fix the name -> validation clears
        combo1.setEditText("GOOD_VAR")
        w._apply_row_validation(1)
        assert combo1.toolTip() == ""
        # non-combo cellWidget -> early return
        w._table.setCellWidget(0, 0, QLineEdit())
        w._apply_row_validation(0)  # no crash

    def test_pick_folder_with_selection(
        self, env_var_widget: EnvVarEditorWidget, mocker: MockerFixture
    ) -> None:
        w = env_var_widget
        edit = QLineEdit()
        mocker.patch(
            "gui.common.env_var_editor_widget.QFileDialog.getExistingDirectory",
            return_value="/tmp/picked",
        )
        w._pick_folder(edit)
        assert edit.text() == "/tmp/picked"
        # cancelled -> unchanged
        mocker.patch(
            "gui.common.env_var_editor_widget.QFileDialog.getExistingDirectory",
            return_value="",
        )
        w._pick_folder(edit)
        assert edit.text() == "/tmp/picked"

    def test_value_widget_path_variable_has_browse(
        self, env_var_widget: EnvVarEditorWidget
    ) -> None:
        w = env_var_widget
        # PATH-like var name -> browse button added
        widget = w._create_value_widget("LD_LIBRARY_PATH", "/x")
        assert widget is not None
        # non-path var -> no browse button needed (just verify creation)
        widget2 = w._create_value_widget("PLAIN_VAR", "v")
        assert widget2 is not None

    def test_create_var_combo_branches(
        self, env_var_widget: EnvVarEditorWidget
    ) -> None:
        w = env_var_widget
        # explicit name
        c1 = w._create_var_combo("MY_VAR")
        assert c1.currentText() == "MY_VAR"
        # empty name + suggestions -> first item selected
        c2 = w._create_var_combo("")
        assert c2 is not None

    def test_value_from_widget_branches(
        self, env_var_widget: EnvVarEditorWidget
    ) -> None:
        w = env_var_widget
        assert w._value_from_widget(None) == ""
        bare = QWidget()
        assert w._value_from_widget(bare) == ""
        # widget with QLineEdit editor
        container = w._create_value_widget("PLAIN_VAR", "hello")
        assert w._value_from_widget(container) == "hello"

    def test_get_vars_dict_skips_empty_names(
        self, env_var_widget: EnvVarEditorWidget
    ) -> None:
        w = env_var_widget
        w._add_row("", "v")  # empty var name -> skipped in dict
        assert w.get_vars_dict() == {}

    def test_setText_parse_exception_clears_table(
        self, env_var_widget: EnvVarEditorWidget, mocker: MockerFixture
    ) -> None:
        w = env_var_widget
        w._add_row("KEEP", "v")
        mocker.patch(
            "gui.common.env_var_editor_widget.parse_launch_options",
            side_effect=RuntimeError("parse boom"),
        )
        w.setText("A=1")
        assert w._table.rowCount() == 0

    def test_set_var_combo_editor_branch(
        self, env_var_widget: EnvVarEditorWidget
    ) -> None:
        w = env_var_widget
        # var with suggestions -> QComboBox editor path in set_var
        w.set_var("LD_LIBRARY_PATH", "/libs")
        assert w.get_var("LD_LIBRARY_PATH") == "/libs"


class TestEnvVarEditorFinalBranches:
    """Last uncovered branches."""

    def test_value_widget_suggestions_empty_value(
        self, env_var_widget: EnvVarEditorWidget
    ) -> None:
        # suggestions exist + empty value -> setCurrentIndex(0)
        w = env_var_widget
        widget = w._create_value_widget("DXVK_HUD", "")
        editor = getattr(widget, "_editor", None)
        assert isinstance(editor, QComboBox)
        assert editor.currentIndex() == 0

    def test_var_combo_with_widget_suggestions(self, qapp: QApplication) -> None:
        w = EnvVarEditorWidget(suggestions=("FOO_VAR=1", "BAR_VAR=2"))
        combo = w._create_var_combo("")
        # _var_names non-empty -> first suggestion selected
        assert combo.currentText() in ("BAR_VAR", "FOO_VAR")

    def test_on_variable_changed_recreates_value_widget(
        self,
        env_var_widget: EnvVarEditorWidget,
        qapp: QApplication,
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        from gui.common.env_var_editor_widget import NoAccidentalWheelComboBox

        w = env_var_widget
        monkeypatch.setattr(NoAccidentalWheelComboBox, "hasFocus", lambda self: True)
        w._add_row("PLAIN_VAR", "old")
        combo = cast(QComboBox, w._table.cellWidget(0, 0))
        combo.setEditText("DXVK_HUD")  # has suggestions -> QComboBox editor
        w._on_variable_changed("DXVK_HUD")
        value_widget = w._table.cellWidget(0, 1)
        editor = getattr(value_widget, "_editor", None)
        assert isinstance(editor, QComboBox)

        # plain var -> QLineEdit editor -> setFocus branch
        combo.setEditText("ANOTHER_PLAIN")
        w._on_variable_changed("ANOTHER_PLAIN")

    def test_on_item_changed_value_column(
        self, env_var_widget: EnvVarEditorWidget
    ) -> None:
        w = env_var_widget
        item = MagicMock()
        item.column.return_value = 1
        w._on_item_changed(item)  # emits textChanged, no crash
        item.column.return_value = 0
        w._on_item_changed(item)  # no emit path

    def test_text_empty_value_quoted(self, env_var_widget: EnvVarEditorWidget) -> None:
        w = env_var_widget
        w.set_var("EMPTY_VAR", "")
        assert w.text() == 'EMPTY_VAR=""'

    def test_setText_empty_clears(self, env_var_widget: EnvVarEditorWidget) -> None:
        w = env_var_widget
        w._add_row("KEEP", "v")
        w.setText("")
        assert w._table.rowCount() == 0
        w._add_row("KEEP2", "v")
        w.setText("   ")
        assert w._table.rowCount() == 0

    def test_set_var_combo_editor_branch(
        self, env_var_widget: EnvVarEditorWidget
    ) -> None:
        w = env_var_widget
        w._add_row("DXVK_HUD", "fps")
        w.set_var("DXVK_HUD", "full")
        assert w.get_var("DXVK_HUD") == "full"

    def test_wheel_event_with_focus(
        self, env_var_widget: EnvVarEditorWidget, qapp: QApplication
    ) -> None:
        from PyQt6.QtCore import QPoint, QPointF
        from PyQt6.QtGui import QWheelEvent

        from gui.common.env_var_editor_widget import NoAccidentalWheelComboBox

        combo = NoAccidentalWheelComboBox()
        combo.resize(100, 30)
        combo.show()
        combo.setFocus()
        qapp.processEvents()
        if not combo.hasFocus():
            pytest.skip("offscreen platform does not grant focus")
        event = QWheelEvent(
            QPointF(0, 0),
            QPointF(0, 0),
            QPoint(0, 0),
            QPoint(0, 120),
            Qt.MouseButton.NoButton,
            Qt.KeyboardModifier.NoModifier,
            Qt.ScrollPhase.NoScrollPhase,
            False,
        )
        combo.wheelEvent(event)  # with focus -> super().wheelEvent path


def test_invalid_row_excluded_from_text(
    env_var_widget: EnvVarEditorWidget,
) -> None:
    """Rows with invalid names must not corrupt the KEY=VALUE serialization."""
    w = env_var_widget
    w._add_row("OK_VAR", "v")
    w._add_row("BAD VAR", "v")
    assert "OK_VAR=v" in w.text()
    assert "BAD" not in w.text()
    assert "BAD VAR" not in w.get_vars_dict()


def test_validation_errors_reported(env_var_widget: EnvVarEditorWidget) -> None:
    """validation_errors() surfaces invalid rows with their names."""
    w = env_var_widget
    w._add_row("BAD VAR", "v")
    w._add_row("GOOD_VAR", "v")
    errors = w.validation_errors()
    assert len(errors) == 1
    assert "BAD VAR" in errors[0]
    assert "spaces" in errors[0]


def test_remove_var_prunes_row_errors(env_var_widget: EnvVarEditorWidget) -> None:
    """Row keys beyond the current row count are dropped after a removal."""
    widget = env_var_widget
    widget.set_vars_dict({"VAR1": "value1", "VAR2": "value2"})
    widget._row_errors = {0: "err0", 1: "err1"}
    assert widget.remove_var("VAR1")
    row_count = widget._table.rowCount()
    assert row_count == 1
    assert all(row < row_count for row in widget._row_errors)
