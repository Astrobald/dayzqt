"""Console Widget - Application Log Display Interface.

Dedicated widget for displaying DayZQt's console output and
application logs. Provides real-time monitoring for debugging and troubleshooting.

Key Features:
- Real-time log display with automatic scrolling
- HTML-formatted messages for enhanced readability
- Dark theme optimized for console-style output
- External link support for embedded URLs
- Signal-slot integration with QtLogHandler
- Thread-safe handling for background operations
"""

import re

from PyQt6.QtCore import QCoreApplication, QTimer
from PyQt6.QtCore import pyqtSlot as Slot
from PyQt6.QtGui import QColor, QTextCursor
from PyQt6.QtWidgets import (
    QCheckBox,
    QLineEdit,
    QPushButton,
    QTextBrowser,
    QToolBar,
    QVBoxLayout,
    QWidget,
)

from core.i18n import _
from gui.colored_logging import HTMLColors
from gui.theme.colors import ThemePalette, current_palette

#: Matches the inline color of a rendered log line, e.g.
#: ``<span style="color: #ffca28">``.
_LEVEL_COLOR_RE = re.compile(r"(color:\s*)(#[0-9a-fA-F]{6})")

_HTML_TAG_RE = re.compile(r"<[^>]+>")


class ConsoleWidget(QWidget):
    """Console Widget for Application Log Display.

    Provides a dedicated interface for viewing application logs and console output
    with real-time updates, automatic scrolling, and rich text formatting support.

    The widget is optimized for continuous log monitoring and integrates seamlessly
    with the application's logging infrastructure through Qt signals and slots.
    """

    def __init__(
        self, parent: QWidget | None = None, palette: ThemePalette | None = None
    ) -> None:
        """Initialize the ConsoleWidget.

        Args:
            parent: Parent widget.
            palette: Theme to render with. Defaults to the installed one and
                is refreshed by :meth:`update_theme`, so the widget never
                reaches into global state to decide its colours.

        """
        super().__init__(parent)
        self._palette = palette if palette is not None else current_palette()
        self._all_logs: list[str] = []
        self._paused_logs: list[str] = []
        # Bound the stored lines so long sessions do not grow memory
        # without limit; the text browser is capped to match.
        self._max_stored_logs = 10000
        self._trim_batch = 1000
        self._resume_timer: QTimer | None = None
        self._pending_resume_logs: list[str] = []
        self._selection_timer: QTimer | None = None
        self._filter_timer: QTimer | None = None
        # Palette the stored HTML was painted with, as ``level -> hex``. Kept
        # so a theme switch can recolor the lines already on screen.
        self._rendered_level_colors = self._current_level_colors()
        self._setup_ui()

    def _setup_ui(self) -> None:
        """Set up the console widget UI."""
        layout = QVBoxLayout(self)
        layout.setContentsMargins(10, 10, 10, 10)

        toolbar = QToolBar()
        toolbar.setMovable(False)

        self.pause_button = QPushButton(_("Pause"))
        self.pause_button.setCheckable(True)
        self.pause_button.setToolTip(
            _(
                "<div><b>Pause / Resume</b><br>"
                "Buffer new console lines and show them again on resume.</div>"
            )
        )
        self.pause_button.toggled.connect(self._on_pause_toggled)
        toolbar.addWidget(self.pause_button)

        self.filter_input = QLineEdit()
        self.filter_input.setPlaceholderText(_("Filter logs..."))
        self.filter_input.setToolTip(
            _(
                "<div><b>Filter logs</b><br>"
                "Show only lines containing the entered text.</div>"
            )
        )
        self.filter_input.textChanged.connect(self._on_filter_input_changed)
        toolbar.addWidget(self.filter_input)

        copy_action = toolbar.addAction(_("Copy"))
        if copy_action is not None:
            copy_action.setToolTip(
                _("<div><b>Copy</b><br>Copy selected text to the clipboard.</div>")
            )
            copy_action.triggered.connect(self._copy_selection)

        clear_action = toolbar.addAction(_("Clear"))
        if clear_action is not None:
            clear_action.setToolTip(
                _("<div><b>Clear</b><br>Clear the console output.</div>")
            )
            clear_action.triggered.connect(self._clear_console)

        self.autoscroll_checkbox = QCheckBox(_("Auto-scroll"))
        self.autoscroll_checkbox.setChecked(True)
        self.autoscroll_checkbox.setToolTip(
            _(
                "<div><b>Auto-scroll</b><br>"
                "Automatically scroll to the bottom when new logs arrive.</div>"
            )
        )
        toolbar.addWidget(self.autoscroll_checkbox)

        layout.addWidget(toolbar)

        self.terminal = QTextBrowser()
        self.terminal.setReadOnly(True)
        self.terminal.setOpenExternalLinks(True)
        self.terminal.setExtraSelections([])
        self.terminal.selectionChanged.connect(self._on_selection_changed)

        # Apply initial theme
        self._update_console_style()

        layout.addWidget(self.terminal)

    @property
    def _is_native_theme(self) -> bool:
        """Check if currently using native theme (no custom console colors)."""
        palette = self._palette
        return (
            palette.CONSOLE_BG is None
            or palette.CONSOLE_FG is None
            or palette.CONSOLE_BORDER is None
        )

    def _update_console_style(self) -> None:
        """Update the console widget style based on theme colors."""
        # Set theme style for the console with dynamic font

        palette = self._palette
        if (
            palette.CONSOLE_BG
            and palette.CONSOLE_FG
            and palette.CONSOLE_BORDER
            and not self._is_native_theme
        ):
            # Use theme colors
            self.terminal.setProperty("class", "console-themed")
        else:
            # Use high-contrast system colors for native theme
            self.terminal.setProperty("class", "console-native")

        # Force style update
        style = self.terminal.style()
        if style is not None:
            style.unpolish(self.terminal)
            style.polish(self.terminal)

        self._refresh_highlight_color()

    def _highlight_color(self) -> QColor:
        """Return a highlight color adapted to the current theme."""
        return QColor(self._palette.HIGHLIGHT)

    def _highlight_text_color(self) -> QColor:
        """Return the text color adapted to the current theme."""
        return QColor(self._palette.TEXT)

    def _refresh_highlight_color(self) -> None:
        """Re-apply the current selection highlight with the theme-aware color."""
        extra_selections = self.terminal.extraSelections()
        if not extra_selections:
            return
        background = self._highlight_color()
        foreground = self._highlight_text_color()
        for selection in extra_selections:
            selection.format.setBackground(background)
            selection.format.setForeground(foreground)
        self.terminal.setExtraSelections(extra_selections)

    def update_theme(self) -> None:
        """Update the console widget when theme changes.

        This method should be called when the application theme is updated.
        """
        self._palette = current_palette()
        self._recolor_stored_logs()
        self._update_console_style()
        self._rebuild_visible_logs(self.filter_input.text())

    def _trim_stored_logs(self) -> None:
        """Drop oldest stored lines once a cap is exceeded.

        ``_paused_logs`` is a suffix of ``_all_logs`` while the console is
        paused. When it overflows, the same count is removed from the
        front of both lists so the suffix invariant is preserved; the
        ``_all_logs`` trim never cuts into that suffix.
        """
        max_logs = self._max_stored_logs
        paused_cut = max(0, len(self._paused_logs) - max_logs)
        if paused_cut:
            del self._paused_logs[:paused_cut]
            del self._all_logs[:paused_cut]
        if len(self._all_logs) <= max_logs:
            return
        target = max_logs - self._trim_batch
        trimmable = len(self._all_logs) - len(self._paused_logs)
        cut = min(len(self._all_logs) - target, trimmable)
        if cut > 0:
            del self._all_logs[:cut]

    def _enforce_terminal_cap(self) -> None:
        """Trim the rendered document once it exceeds the stored cap.

        Tied to the document's own block count so it stays correct under
        an active filter or while paused, where rendered lines do not map
        1:1 onto ``_all_logs``.
        """
        document = self.terminal.document()
        if document is None:
            return
        overflow = document.blockCount() - (self._max_stored_logs + self._trim_batch)
        if overflow <= 0:
            return
        cursor = QTextCursor(document)
        cursor.movePosition(QTextCursor.MoveOperation.Start)
        cursor.movePosition(
            QTextCursor.MoveOperation.NextBlock,
            QTextCursor.MoveMode.KeepAnchor,
            self._trim_batch,
        )
        cursor.removeSelectedText()

    @staticmethod
    def _line_matches(line: str, needle: str) -> bool:
        """Return True when ``needle`` appears in the line's visible text.

        Log lines carry inline HTML markup (``<span style=...>``); matching
        against the raw markup would make markup words ("span", "color")
        match every line, so tags are stripped before comparing.
        """
        return needle in _HTML_TAG_RE.sub("", line).lower()

    @Slot(str)
    def append_log(self, msg: str) -> None:
        """Append a pre-formatted HTML log message to the console.

        This method is a public slot and can be connected to signals.
        """
        self._all_logs.append(msg)
        is_paused = (
            getattr(self, "pause_button", None) is not None
            and self.pause_button.isChecked()
        )
        # While a resume drain is in flight, new lines must queue behind
        # the buffered backlog instead of rendering ahead of it, or the
        # console chronology breaks (newer lines above older ones).
        is_draining = bool(getattr(self, "_pending_resume_logs", []))
        if is_paused or is_draining:
            self._paused_logs.append(msg)
        self._trim_stored_logs()
        if is_paused or is_draining:
            return
        if getattr(self, "filter_input", None) is not None:
            filter_text = self.filter_input.text().strip().lower()
            if filter_text and not self._line_matches(msg, filter_text):
                return
        self.terminal.append(msg)
        self._enforce_terminal_cap()
        # Ensure the view scrolls to the bottom
        scrollbar = self.terminal.verticalScrollBar()
        if (
            scrollbar
            and getattr(self, "autoscroll_checkbox", None) is not None
            and self.autoscroll_checkbox.isChecked()
        ):
            scrollbar.setValue(scrollbar.maximum())

    def _clear_console(self) -> None:
        """Clear the console output."""
        if self._resume_timer is not None:
            self._resume_timer.stop()
        self._pending_resume_logs = []
        self.terminal.clear()
        self._all_logs.clear()
        self._paused_logs.clear()

    def _on_pause_toggled(self, checked: bool) -> None:
        """Handle pause toggle."""
        self.pause_button.setText(_("Resume") if checked else _("Pause"))
        if not checked and (
            self._paused_logs or getattr(self, "_pending_resume_logs", [])
        ):
            self._inject_paused_logs()

    def _inject_paused_logs(self) -> None:
        """Inject buffered logs back into the console progressively."""
        if self._resume_timer is None:
            self._resume_timer = QTimer(self)
            self._resume_timer.setInterval(5)
            self._resume_timer.timeout.connect(self._drain_paused_logs_batch)
        logs = list(getattr(self, "_pending_resume_logs", [])) + list(self._paused_logs)
        self._paused_logs.clear()
        self._pending_resume_logs = logs
        self._resume_timer.start()

    def _drain_paused_logs_batch(self) -> None:
        """Append a small batch of buffered logs to keep the UI responsive."""
        # Re-pausing mid-drain freezes rendering where it is: the pending
        # backlog stays buffered until resume re-injects it.
        if self.pause_button.isChecked():
            if self._resume_timer is not None:
                self._resume_timer.stop()
            return
        batch_size = 20
        logs = getattr(self, "_pending_resume_logs", [])
        if not logs and self._paused_logs:
            # Lines that arrived while draining were buffered as paused;
            # continue with them so chronology is preserved.
            logs = list(self._paused_logs)
            self._paused_logs.clear()
            self._pending_resume_logs = logs
        if not logs:
            if self._resume_timer is not None:
                self._resume_timer.stop()
            return
        filter_text = ""
        if getattr(self, "filter_input", None) is not None:
            filter_text = self.filter_input.text().strip().lower()
        for msg in logs[:batch_size]:
            if filter_text and not self._line_matches(msg, filter_text):
                continue
            self.terminal.append(msg)
        del logs[:batch_size]
        if not logs:
            if self._paused_logs:
                # Arrivals queued during the drain: keep the timer alive;
                # the next tick refills from the paused buffer.
                return
            if self._resume_timer is not None:
                self._resume_timer.stop()
            return
        scrollbar = self.terminal.verticalScrollBar()
        if (
            scrollbar
            and getattr(self, "autoscroll_checkbox", None) is not None
            and self.autoscroll_checkbox.isChecked()
        ):
            scrollbar.setValue(scrollbar.maximum())

    def _on_filter_input_changed(self, text: str) -> None:
        """Debounce keystrokes before rebuilding the whole console."""
        if self._filter_timer is None:
            self._filter_timer = QTimer(self)
            self._filter_timer.setSingleShot(True)
            self._filter_timer.timeout.connect(
                lambda: self._rebuild_visible_logs(self.filter_input.text())
            )
        self._filter_timer.start(200)

    def _on_filter_changed(self, text: str) -> None:
        """Filter console lines by substring."""
        self._rebuild_visible_logs(text)

    def _current_level_colors(self) -> dict[str, str]:
        """Return this widget's palette as ``level name -> hex``."""
        return dict(HTMLColors.get_level_colors(self._palette))

    def _recolor_stored_logs(self) -> None:
        """Repaint stored log lines with the palette of the current theme.

        The HTML handed to :meth:`append_log` carries inline colors resolved
        when the record was formatted, so without this the lines already on
        screen would keep the palette of the previous theme.
        """
        previous = self._rendered_level_colors
        current = self._current_level_colors()
        if not previous or previous == current:
            self._rendered_level_colors = current
            return

        mapping = {
            old_hex.lower(): current[level]
            for level, old_hex in previous.items()
            if level in current and old_hex != current[level]
        }
        if mapping:
            self._all_logs = [
                self._recolor_line(line, mapping) for line in self._all_logs
            ]
            self._paused_logs = [
                self._recolor_line(line, mapping) for line in self._paused_logs
            ]
            self._pending_resume_logs = [
                self._recolor_line(line, mapping)
                for line in getattr(self, "_pending_resume_logs", [])
            ]
        self._rendered_level_colors = current

    @staticmethod
    def _recolor_line(line: str, mapping: dict[str, str]) -> str:
        """Replace the level colors of one rendered line."""

        def substitute(match: re.Match[str]) -> str:
            return match.group(1) + mapping.get(match.group(2).lower(), match.group(2))

        return _LEVEL_COLOR_RE.sub(substitute, line)

    def _rebuild_visible_logs(self, filter_text: str = "") -> None:
        """Re-render the console from the stored lines, honouring the filter."""
        scrollbar = self.terminal.verticalScrollBar()
        previous_position = scrollbar.value() if scrollbar else 0
        needle = filter_text.strip().lower()

        # Lines buffered while paused are appended to both _all_logs and
        # _paused_logs, so they form a suffix of _all_logs. They must stay
        # hidden here: rendering them now and letting the resume drain
        # append them again would duplicate every paused line.
        paused_count = len(self._paused_logs) if self.pause_button.isChecked() else 0
        visible_logs = (
            self._all_logs[: len(self._all_logs) - paused_count]
            if paused_count
            else self._all_logs
        )

        # A rebuild already renders every stored line, including the ones a
        # resume drain would still append: cancel the drain to avoid
        # duplicates.
        if self._resume_timer is not None:
            self._resume_timer.stop()
        self._pending_resume_logs = []

        self.terminal.clear()
        rendered = False
        for line in visible_logs:
            if not needle or self._line_matches(line, needle):
                self.terminal.append(line)
                rendered = True
        if needle and not rendered:
            self.terminal.append(_("No log lines match the filter."))
        self._enforce_terminal_cap()

        if scrollbar is not None and getattr(self, "autoscroll_checkbox", None):
            if self.autoscroll_checkbox.isChecked():
                scrollbar.setValue(scrollbar.maximum())
            else:
                scrollbar.setValue(min(previous_position, scrollbar.maximum()))

    def _copy_selection(self) -> None:
        """Copy selected text from the console to the clipboard."""
        from PyQt6.QtWidgets import QApplication

        app: QCoreApplication | None = QApplication.instance()
        cursor = self.terminal.textCursor()
        if app is not None and cursor.hasSelection():
            clipboard = QApplication.clipboard()
            if clipboard is not None:
                clipboard.setText(cursor.selectedText())

    def _on_selection_changed(self) -> None:
        """Highlight all occurrences of the selected text."""
        if self._selection_timer is None:
            self._selection_timer = QTimer(self)
            self._selection_timer.setSingleShot(True)
            self._selection_timer.timeout.connect(self._highlight_selection)
        self._selection_timer.start(150)

    def _highlight_selection(self) -> None:
        """Highlight all occurrences of the selected text in the console."""
        cursor = self.terminal.textCursor()
        if not cursor.hasSelection():
            self.terminal.setExtraSelections([])
            return

        text = cursor.selectedText()
        if not text:
            self.terminal.setExtraSelections([])
            return

        extra_selections = []
        document = self.terminal.document()
        if document is None:
            return

        color = self._highlight_color()
        foreground = self._highlight_text_color()
        highlight_cursor = QTextCursor(document)
        while not highlight_cursor.isNull() and not highlight_cursor.atEnd():
            highlight_cursor = document.find(text, highlight_cursor)
            if not highlight_cursor.isNull():
                selection = QTextBrowser.ExtraSelection()
                selection.cursor = highlight_cursor
                selection.format.setBackground(color)
                selection.format.setForeground(foreground)
                extra_selections.append(selection)
            else:
                break

        self.terminal.setExtraSelections(extra_selections)
