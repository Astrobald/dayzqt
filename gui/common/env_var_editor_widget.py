"""Environment Variable Editor Widget.

A custom Qt widget for editing environment variables in a table format,
providing a better UX than a single-line QLineEdit.
"""

from __future__ import annotations

import shlex

from PyQt6.QtCore import QEvent, Qt, pyqtSignal
from PyQt6.QtGui import QWheelEvent
from PyQt6.QtWidgets import (
    QAbstractItemView,
    QComboBox,
    QCompleter,
    QFileDialog,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QPushButton,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from core.constants.env_vars import KNOWN_VALUE_SUGGESTIONS, PATH_VAR_SUFFIXES
from core.i18n import _
from core.utils.launch_options import parse_launch_options
from core.utils.safe_logging import get_safe_logger
from gui.theme.colors import current_palette

logger = get_safe_logger(__name__)


class NoAccidentalWheelComboBox(QComboBox):
    """QComboBox that ignores mouse wheel events when it does not have focus."""

    def wheelEvent(self, e: QWheelEvent | None) -> None:
        """Ignore wheel scrolls when the combo does not have focus."""
        if not self.hasFocus():
            if e is not None:
                e.ignore()
            return
        super().wheelEvent(e)


class EnvVarEditorWidget(QWidget):
    """Widget for editing environment variables in a table format.

    Provides a table with Variable/Value columns, add/remove buttons,
    and autocomplete for variable names. Maintains API compatibility
    with QLineEdit for existing code.
    """

    textChanged = pyqtSignal()

    def __init__(
        self,
        parent: QWidget | None = None,
        placeholder_text: str = "",
        suggestions: tuple[str, ...] | None = None,
    ) -> None:
        """Initialize the environment variable editor widget.

        Args:
            parent: Parent widget.
            placeholder_text: Placeholder text for the widget.
            suggestions: Tuple of variable suggestions for autocomplete.
        """
        super().__init__(parent)
        self._apply_focus_style()
        self._placeholder_text = placeholder_text
        self._suggestions = suggestions or ()
        self._var_names = self._extract_var_names(self._suggestions)
        self._row_errors: dict[int, str | None] = {}
        self._setup_ui()
        selection_model = self._table.selectionModel()
        if selection_model is not None:
            selection_model.selectionChanged.connect(self._update_remove_button_state)
        self._update_remove_button_state()

    def _extract_var_names(self, suggestions: tuple[str, ...] | None) -> list[str]:
        """Extract variable names from suggestions (remove values after =)."""
        if not suggestions:
            return []
        var_names = set()
        for s in suggestions:
            var_names.add(s.split("=")[0] if "=" in s else s)
        return sorted(var_names)

    def _is_path_variable(self, var_name: str) -> bool:
        """Return True if the variable name indicates a filesystem path."""
        upper = var_name.upper()
        return upper.endswith(PATH_VAR_SUFFIXES)

    def _validate_var_name(self, var_name: str, ignore_row: int = -1) -> str | None:
        """Validate a variable name and return an error message if invalid."""
        name = var_name.strip()
        if not name:
            return _("Variable name cannot be empty")
        if " " in name:
            return _("Variable name cannot contain spaces")
        if "\t" in name:
            return _("Variable name cannot contain tabs")
        for row in range(self._table.rowCount()):
            if row == ignore_row:
                continue
            combo = self._table.cellWidget(row, 0)
            if (
                combo is not None
                and isinstance(combo, QComboBox)
                and combo.currentText().strip() == name
            ):
                return _("Variable '{}' is already defined").format(name)
        return None

    def _apply_row_validation(self, row: int) -> None:
        """Apply visual validation feedback for a row."""
        combo = self._table.cellWidget(row, 0)
        if not isinstance(combo, NoAccidentalWheelComboBox):
            return
        var_name = combo.currentText()
        previous_error = self._row_errors.get(row)
        current_error = self._validate_var_name(var_name, ignore_row=row)
        self._row_errors[row] = current_error
        if current_error != previous_error:
            if current_error is not None:
                combo.setToolTip(current_error)
                combo.setStyleSheet(
                    "NoAccidentalWheelComboBox {"
                    f" border: 1px solid {current_palette().TEXT_COLOR_RED};"
                    " }"
                )
            else:
                combo.setToolTip("")
                combo.setStyleSheet("")

    def _validate_all_rows(self) -> None:
        """Validate all rows and apply visual feedback."""
        for row in range(self._table.rowCount()):
            self._apply_row_validation(row)

    def _prune_row_errors(self) -> None:
        """Drop row keys beyond the current row count.

        Removing rows shifts the remaining rows, so ``_row_errors`` keys
        must be reindexed: keys at or above the new row count are stale.
        """
        row_count = self._table.rowCount()
        for row in [r for r in self._row_errors if r >= row_count]:
            del self._row_errors[row]

    def _setup_ui(self) -> None:
        """Set up the UI components."""
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(4)
        self._layout = layout

        self._title_label = QLabel(_("Custom Environment Variables:"))
        layout.addWidget(self._title_label)

        # Format hint shown while the table is empty so the expected
        # KEY=VALUE syntax is visible before the first row exists.
        self._placeholder_label = QLabel()
        self._placeholder_label.setWordWrap(True)
        self._placeholder_label.setVisible(False)
        layout.addWidget(self._placeholder_label)
        self._update_placeholder_style()

        # Table widget
        self._table = QTableWidget()
        self._table.setColumnCount(2)
        self._table.setHorizontalHeaderLabels([_("Variable"), _("Value")])
        self._horizontal_header = self._table.horizontalHeader()
        if self._horizontal_header is not None:
            self._horizontal_header.setSectionResizeMode(QHeaderView.ResizeMode.Stretch)
            self._horizontal_header.setSectionResizeMode(
                1, QHeaderView.ResizeMode.Stretch
            )
        self._table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self._table.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection)
        self._table.setAlternatingRowColors(True)
        self._vertical_header = self._table.verticalHeader()
        if self._vertical_header is not None:
            self._vertical_header.setVisible(False)
            self._vertical_header.setDefaultSectionSize(self._input_field_height())
        self._table.setShowGrid(True)
        self._table.itemChanged.connect(self._on_item_changed)

        layout.addWidget(self._table)

        header_layout = QHBoxLayout()
        header_layout.setContentsMargins(0, 0, 0, 0)

        header_layout.addStretch()

        self._add_button = QPushButton(_("+ Add"))
        self._add_button.setToolTip(_("Add a new environment variable"))
        self._add_button.clicked.connect(lambda _checked: self._add_row())
        header_layout.addWidget(self._add_button)

        self._remove_button = QPushButton(_("- Del"))
        self._remove_button.setToolTip(_("Remove selected environment variable(s)"))
        self._remove_button.clicked.connect(
            lambda _checked: self._remove_selected_rows()
        )
        header_layout.addWidget(self._remove_button)

        # Keep both action buttons the same width so they look balanced
        # (the "+ Add" label is naturally wider than "- Del").
        _button_width = max(
            self._add_button.sizeHint().width(),
            self._remove_button.sizeHint().width(),
        )
        self._add_button.setMinimumWidth(_button_width)
        self._remove_button.setMinimumWidth(_button_width)

        layout.addLayout(header_layout)

        self._update_height()

    def _update_remove_button_state(self) -> None:
        """Enable remove button only when at least one row is selected."""
        selection_model = self._table.selectionModel()
        selected_rows = list(selection_model.selectedRows()) if selection_model else []
        self._remove_button.setEnabled(bool(selected_rows))

    def _input_field_height(self) -> int:
        """Return the height of a standard input field."""
        return QLineEdit().sizeHint().height()

    def _update_placeholder_style(self) -> None:
        """Apply the placeholder colour from the current theme palette."""
        self._placeholder_label.setStyleSheet(
            f"color: {current_palette().PLACEHOLDER_FG};"
        )

    def changeEvent(  # pyright: ignore[reportIncompatibleMethodOverride]
        self, event: QEvent | None
    ) -> None:
        """Refresh theme-driven styles when the app palette changes."""
        if event is not None and event.type() == QEvent.Type.PaletteChange:
            self._update_placeholder_style()
            self._apply_focus_style()
        super().changeEvent(event)

    def _apply_focus_style(self) -> None:
        """Apply the focus border colour from the current theme palette."""
        self.setStyleSheet(
            "QLineEdit:focus, NoAccidentWheelComboBox:focus { border: 2px solid "
            f"{current_palette().PRIMARY}; }}"
        )

    def _update_placeholder_visibility(self) -> None:
        """Show the format hint only while the table has no rows."""
        show = not self._table.rowCount() and bool(self._placeholder_text)
        if show:
            self._placeholder_label.setText(self._placeholder_text)
        self._placeholder_label.setVisible(show)

    def _update_height(self) -> None:
        """Resize the widget to fit the current table rows."""
        vertical_header = self._vertical_header or self._table.verticalHeader()
        row_height = (
            vertical_header.defaultSectionSize() if vertical_header is not None else 20
        )
        header_height = (
            self._horizontal_header.height()
            if self._horizontal_header is not None
            and not self._horizontal_header.isHidden()
            else 0
        )
        title_height = self._title_label.sizeHint().height()
        button_height = max(
            self._add_button.sizeHint().height(),
            self._remove_button.sizeHint().height(),
        )
        row_count = max(self._table.rowCount(), 1)
        table_height = header_height + row_count * row_height
        margins = self._layout.getContentsMargins()
        spacing = self._layout.spacing()
        total_height = (
            table_height
            + title_height
            + button_height
            + margins[1]
            + margins[3]
            + spacing * 2
        )
        max_rows = 8
        max_height = (
            header_height
            + max_rows * row_height
            + title_height
            + button_height
            + margins[1]
            + margins[3]
            + spacing * 2
        )
        self.setMinimumHeight(total_height)
        self.setMaximumHeight(max_height)
        self._update_placeholder_visibility()

    def _focus_new_row(self, row: int) -> None:
        """Focus the variable editor of the newly added row."""
        self._table.selectRow(row)
        combo = self._table.cellWidget(row, 0)
        if isinstance(combo, QComboBox):
            combo.showPopup()
            combo.setFocus(Qt.FocusReason.OtherFocusReason)

    def _create_value_widget(self, var_name: str = "", value: str = "") -> QWidget:
        """Create the value editor widget with optional dropdown or folder picker."""
        suggestions = (
            KNOWN_VALUE_SUGGESTIONS.get(var_name.upper(), ()) if var_name else ()
        )
        container = QWidget()
        layout = QHBoxLayout(container)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)

        editor: QLineEdit | NoAccidentalWheelComboBox
        if suggestions:
            editor = NoAccidentalWheelComboBox()
            editor.setEditable(True)
            editor.addItems(suggestions)
            editor.setInsertPolicy(QComboBox.InsertPolicy.NoInsert)
            if value:
                editor.setEditText(value)
            elif suggestions:
                editor.setCurrentIndex(0)
            completer = QCompleter(suggestions, editor)
            completer.setCaseSensitivity(Qt.CaseSensitivity.CaseInsensitive)
            completer.setCompletionMode(QCompleter.CompletionMode.PopupCompletion)
            editor.setCompleter(completer)
        else:
            editor = QLineEdit(value)

        layout.addWidget(editor, 1)

        if self._is_path_variable(var_name):
            browse = QPushButton("...")
            browse.setToolTip(_("Choose directory"))
            browse.setFixedWidth(28)
            browse.clicked.connect(
                lambda _checked=False, edit=editor: self._pick_folder(edit)
            )
            layout.addWidget(browse, 0)

        container.setFocusProxy(editor)
        container._editor = editor  # type: ignore[attr-defined]
        return container

    def _pick_folder(self, line_edit: QLineEdit) -> None:
        """Open a directory picker and update the line edit."""
        folder = QFileDialog.getExistingDirectory(self, _("Select directory"))
        if folder:
            line_edit.setText(folder)

    def _create_var_combo(
        self, var_name: str = "", row: int = -1
    ) -> NoAccidentalWheelComboBox:
        """Create a QComboBox with QCompleter for variable name selection."""
        combo = NoAccidentalWheelComboBox()
        combo.setEditable(True)
        combo.addItems(self._var_names)
        combo.setInsertPolicy(QComboBox.InsertPolicy.NoInsert)

        completer = QCompleter(self._var_names, combo)
        completer.setCaseSensitivity(Qt.CaseSensitivity.CaseInsensitive)
        completer.setCompletionMode(QCompleter.CompletionMode.PopupCompletion)
        combo.setCompleter(completer)

        if var_name:
            combo.setEditText(var_name)
        elif self._var_names:
            combo.setCurrentIndex(0)
        else:
            combo.setEditText("")

        combo.currentTextChanged.connect(self._on_variable_changed)
        if row >= 0:
            combo.currentTextChanged.connect(self._on_variable_change_validate)

        return combo

    def _on_variable_change_validate(self, _text: str) -> None:
        """Re-validate the row of the combo that emitted the change."""
        sender = self.sender()
        for row in range(self._table.rowCount()):
            if self._table.cellWidget(row, 0) is sender:
                self._apply_row_validation(row)
                return

    def _on_variable_changed(self, _text: str) -> None:
        """Refresh value widget when the variable name changes."""
        self._table.blockSignals(True)
        try:
            for row in range(self._table.rowCount()):
                combo = self._table.cellWidget(row, 0)
                if isinstance(combo, NoAccidentalWheelComboBox) and combo.hasFocus():
                    var_name = combo.currentText().strip()
                    current_value = self._value_from_widget(
                        self._table.cellWidget(row, 1)
                    )
                    value_widget = self._create_value_widget(var_name, current_value)
                    self._table.setCellWidget(row, 1, value_widget)
                    editor = getattr(value_widget, "_editor", None)
                    if isinstance(editor, QLineEdit):
                        editor.setFocus()
                    elif isinstance(editor, QComboBox):
                        editor.showPopup()
                        editor.setFocus(Qt.FocusReason.OtherFocusReason)
                    break
        finally:
            self._table.blockSignals(False)
        self.textChanged.emit()

    def _add_row(
        self, var_name: str = "", value: str = "", focus_new: bool = True
    ) -> int:
        """Add a new row to the table.

        Args:
            var_name: Initial variable name (optional).
            value: Initial value (optional).
            focus_new: Whether to focus the new row and open its combo popup.
                Set to False for programmatic repopulation to avoid stealing
                focus and popping up the dropdown unexpectedly.

        Returns:
            The row index of the added row.
        """
        row = self._table.rowCount()
        self._table.insertRow(row)

        # Variable column - QComboBox with completer
        var_combo = self._create_var_combo(var_name, row)
        self._table.setCellWidget(row, 0, var_combo)

        # Value column - editable widget with optional dropdown/folder picker
        value_widget = self._create_value_widget(var_name, value)
        self._table.setCellWidget(row, 1, value_widget)
        editor = getattr(value_widget, "_editor", None)
        if isinstance(editor, QLineEdit):
            editor.textChanged.connect(self._on_value_changed)
        elif isinstance(editor, QComboBox):
            editor.currentTextChanged.connect(self._on_value_changed)

        self.textChanged.emit()
        if focus_new:
            self._focus_new_row(row)
        self._update_height()
        self._validate_all_rows()
        return row

    def _on_value_changed(self, _text: str) -> None:
        """Emit textChanged when a value editor changes."""
        self.textChanged.emit()

    def _remove_selected_rows(self) -> None:
        """Remove all selected rows from the table."""
        selection_model = self._table.selectionModel()
        selected_rows = (
            [index.row() for index in selection_model.selectedRows()]
            if selection_model
            else []
        )

        for row in sorted(selected_rows, reverse=True):
            self._table.removeRow(row)

        if selected_rows:
            self.textChanged.emit()
        self._prune_row_errors()

        self._update_remove_button_state()
        self._update_height()
        self._validate_all_rows()

    def _on_item_changed(self, item: QTableWidgetItem) -> None:
        """Handle item changes in the table."""
        if item.column() == 1:  # Value column
            self.textChanged.emit()

    def _value_from_widget(self, widget: QWidget | None) -> str:
        """Extract text from a value widget, whether QComboBox or QLineEdit."""
        if widget is None:
            return ""
        editor = getattr(widget, "_editor", None)
        if isinstance(editor, QComboBox):
            return editor.currentText().strip()
        if isinstance(editor, QLineEdit):
            return editor.text().strip()
        return ""

    def _get_vars_dict(self) -> dict[str, str]:
        """Get all variables as a dictionary.

        Returns:
            Dictionary mapping variable names to values.
        """
        vars_dict: dict[str, str] = {}
        for row in range(self._table.rowCount()):
            var_widget = self._table.cellWidget(row, 0)
            value_widget = self._table.cellWidget(row, 1)

            if var_widget is not None and isinstance(var_widget, QComboBox):
                var_name = var_widget.currentText().strip()
                # Rows failing name validation are excluded: serializing an
                # invalid name (e.g. containing spaces) would corrupt the
                # KEY=VALUE format for downstream parsers.
                if var_name and not self._row_errors.get(row):
                    vars_dict[var_name] = self._value_from_widget(value_widget)
        return vars_dict

    def validation_errors(self) -> list[str]:
        """Return user-facing validation errors for invalid rows.

        Returns:
            List of "NAME: reason" messages, empty when all rows are valid.
        """
        errors: list[str] = []
        for row in range(self._table.rowCount()):
            message = self._row_errors.get(row)
            if not message:
                continue
            combo = self._table.cellWidget(row, 0)
            name = combo.currentText().strip() if isinstance(combo, QComboBox) else ""
            errors.append(f"{name}: {message}" if name else message)
        return errors

    def _set_vars_dict(self, vars_dict: dict[str, str]) -> None:
        """Set variables from a dictionary.

        Args:
            vars_dict: Dictionary mapping variable names to values.
        """
        self._table.blockSignals(True)
        try:
            self._table.setRowCount(0)
            for var_name, value in vars_dict.items():
                self._add_row(var_name, value, focus_new=False)
        finally:
            self._table.blockSignals(False)

    # Public API compatible with QLineEdit

    def text(self) -> str:
        """Return the variables as a space-separated string.

        Returns:
            String in format "KEY=VALUE KEY2=VALUE2".
        """
        vars_dict = self._get_vars_dict()
        parts = []
        for key, value in vars_dict.items():
            if not value:
                parts.append(f'{key}=""')
            else:
                parts.append(f"{key}={shlex.quote(value)}")
        return " ".join(parts)

    def setText(self, text: str) -> None:
        """Parse a space-separated string and populate the table.

        Args:
            text: String in format "KEY=VALUE KEY2=VALUE2".
        """
        if not text or not text.strip():
            self._table.blockSignals(True)
            try:
                self._table.setRowCount(0)
            finally:
                self._table.blockSignals(False)
            self._update_height()
            self._validate_all_rows()
            self.textChanged.emit()
            return

        # Use parse_launch_options for robust parsing
        try:
            env_vars, _error = parse_launch_options(text)
            self._set_vars_dict(env_vars)
        except Exception as e:
            logger.warning("Failed to parse launch options: %s", e)
            self._table.blockSignals(True)
            try:
                self._table.setRowCount(0)
            finally:
                self._table.blockSignals(False)
        self._update_height()
        self._validate_all_rows()
        self.textChanged.emit()

    def clear(self) -> None:
        """Clear all variables from the table."""
        self._table.blockSignals(True)
        try:
            self._table.setRowCount(0)
        finally:
            self._table.blockSignals(False)
        self._row_errors.clear()
        self._update_height()
        self._validate_all_rows()
        self.textChanged.emit()

    def setPlaceholderText(self, text: str) -> None:
        """Set placeholder text."""
        self._placeholder_text = text
        self._update_placeholder_visibility()

    def placeholderText(self) -> str:
        """Get placeholder text."""
        return self._placeholder_text

    def setToolTip(self, a0: str | None) -> None:
        """Set tooltip on the widget and table."""
        super().setToolTip(a0)
        if self._table:
            self._table.setToolTip(a0)

    def setCompleter(self, completer: QCompleter) -> None:
        """No-op: table mode uses per-cell completers."""
        # The table uses its own completers per cell
        pass

    def completer(self) -> QCompleter | None:
        """Always returns None: table mode has no single completer."""
        return None

    # New dict-native API

    def get_vars_dict(self) -> dict[str, str]:
        """Get all variables as a dictionary.

        Returns:
            Dictionary mapping variable names to values.
        """
        return self._get_vars_dict()

    def set_vars_dict(self, vars_dict: dict[str, str]) -> None:
        """Set variables from a dictionary.

        Args:
            vars_dict: Dictionary mapping variable names to values.
        """
        self._set_vars_dict(vars_dict)
        self._validate_all_rows()
        self.textChanged.emit()

    def remove_var(self, key: str) -> bool:
        """Remove a variable by key.

        Args:
            key: Variable name to remove.

        Returns:
            True if the variable was found and removed, False otherwise.
        """
        for row in range(self._table.rowCount()):
            var_widget = self._table.cellWidget(row, 0)
            if (
                var_widget is not None
                and isinstance(var_widget, QComboBox)
                and var_widget.currentText().strip() == key
            ):
                self._table.blockSignals(True)
                try:
                    self._table.removeRow(row)
                finally:
                    self._table.blockSignals(False)
                self._prune_row_errors()
                self._update_height()
                self._validate_all_rows()
                self.textChanged.emit()
                return True
        return False

    def set_var(self, key: str, value: str) -> None:
        """Set or update a variable.

        Args:
            key: Variable name.
            value: Variable value.
        """
        for row in range(self._table.rowCount()):
            var_widget = self._table.cellWidget(row, 0)
            if (
                var_widget is not None
                and isinstance(var_widget, QComboBox)
                and var_widget.currentText().strip() == key
            ):
                value_widget = self._table.cellWidget(row, 1)
                editor = getattr(value_widget, "_editor", None)
                if isinstance(editor, QComboBox):
                    editor.setEditText(value)
                elif isinstance(editor, QLineEdit):
                    editor.setText(value)
                self._validate_all_rows()
                self.textChanged.emit()
                return
        # Not found, add new row
        self._add_row(key, value, focus_new=False)

    def get_var(self, key: str) -> str | None:
        """Get a variable value by key.

        Args:
            key: Variable name.

        Returns:
            Variable value or None if not found.
        """
        for row in range(self._table.rowCount()):
            var_widget = self._table.cellWidget(row, 0)
            if (
                var_widget is not None
                and isinstance(var_widget, QComboBox)
                and var_widget.currentText().strip() == key
            ):
                value_widget = self._table.cellWidget(row, 1)
                return self._value_from_widget(value_widget) or None
        return None
