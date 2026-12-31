"""Custom dialog for cleaning unused mods.

Provides a single dialog that handles:
- Display of mods to be removed with details
- Confirmation/ cancellation
- Progress indication during cleanup
- Final status reporting
"""

import contextlib
from collections.abc import Callable, Coroutine
from concurrent.futures import Future
from typing import TYPE_CHECKING, Any

from PyQt6.QtCore import (
    Q_ARG,
    QMetaObject,
    QObject,
    Qt,
    pyqtSignal,
    pyqtSlot,
)
from PyQt6.QtGui import QKeyEvent, QKeySequence
from PyQt6.QtWidgets import (
    QApplication,
    QCheckBox,
    QDialogButtonBox,
    QLabel,
    QListWidget,
    QListWidgetItem,
    QMenu,
    QProgressBar,
    QVBoxLayout,
    QWidget,
)

from core.async_runtime import AsyncRuntime
from core.config.default_config import DefaultConfig
from core.i18n import _, ngettext
from core.utils.safe_logging import get_safe_logger, sanitize_error_message
from gui.common.base_dialog import BaseDialog
from gui.common.gui_thread_safe import single_shot

if TYPE_CHECKING:
    from gui.theming.theme_manager import IThemeManager


class CleanupFetchSignals(QObject):
    """Thread-safe signals for the async mod-data fetch phase.

    ``MainWindowOperations`` submits the installed / required / details
    coroutines to ``AsyncRuntime`` (background thread) and marshals the
    outcome back to the Qt thread through these signals, following the
    same pattern as ``CleanupResultSignal``.
    """

    fetch_ready = pyqtSignal(dict)
    fetch_failed = pyqtSignal(str)

    @pyqtSlot(dict)
    def emit_fetch_ready(self, payload: dict[str, Any]) -> None:
        """Emit fetch_ready safely from any thread."""
        self.fetch_ready.emit(payload)

    @pyqtSlot(str)
    def emit_fetch_failed(self, message: str) -> None:
        """Emit fetch_failed safely from any thread."""
        self.fetch_failed.emit(message)


class CleanupResultSignal(QObject):
    """Signal emitter for cleanup results and progress (thread-safe)."""

    result_ready = pyqtSignal(dict)
    progress_ready = pyqtSignal(int)

    @pyqtSlot(dict)
    def emit_result_ready(self, result: dict[str, Any]) -> None:
        """Emit result_ready signal safely from any thread.

        This method is designed to be invoked via QMetaObject.invokeMethod
        with QueuedConnection, ensuring the signal is emitted from the
        Qt main thread even when called from a thread pool thread.
        """
        self.result_ready.emit(result)

    @pyqtSlot(int)
    def emit_progress_ready(self, percent: int) -> None:
        """Emit progress_ready safely from any thread."""
        self.progress_ready.emit(percent)


class ModListWidget(QListWidget):
    """Mod list whose rows can be copied with Ctrl+C.

    Each row holds a ``QLabel`` with ``TextSelectableByMouse``, so a plain
    Ctrl+C would otherwise do nothing: this widget routes the shortcut to the
    dialog's copy helpers.
    """

    def keyPressEvent(  # pyright: ignore[reportIncompatibleMethodOverride]
        self, event: QKeyEvent | None
    ) -> None:
        """Copy the current row on Ctrl+C/Ctrl+Insert.

        Args:
            event: Key event to handle.
        """
        if event is None:
            super().keyPressEvent(event)
            return
        dialog = self.window()
        if event.matches(QKeySequence.StandardKey.Copy):
            copied = False
            for handler in (
                getattr(dialog, "_copy_selected_text", None),
                getattr(dialog, "_copy_mod_id", None),
            ):
                if callable(handler) and handler():
                    copied = True
                    break
            if copied:
                event.accept()
                return
        super().keyPressEvent(event)


class CleanupUnusedModsDialog(BaseDialog):
    """Dialog for cleaning up unused mods.

    Shows a list of mods to be removed, handles confirmation,
    displays progress during cleanup, and shows final results.
    """

    def __init__(
        self,
        theme_manager: "IThemeManager",
        preferences_controller: Any | None = None,
        parent: "QWidget | None" = None,
    ) -> None:
        """Initialize the CleanupUnusedModsDialog."""
        super().__init__(
            theme_manager=theme_manager,
            preferences_controller=preferences_controller,
            title=_("Clean Unused Mods"),
            parent=parent,
            force_custom_title_bar=True,
        )
        self.resize(
            DefaultConfig.CLEANUP_UNUSED_MODS_DIALOG_WIDTH,
            DefaultConfig.CLEANUP_UNUSED_MODS_DIALOG_HEIGHT,
        )

        self._logger = get_safe_logger(__name__)

        self._unused_mods: set[str] = set()
        self._mod_details: dict[str, Any] = {}
        self._cleanup_task: (
            Callable[[Callable[[int, int], None]], Coroutine[Any, Any, Any]] | None
        ) = None
        self._is_cleaning: bool = False
        self._is_loading: bool = False
        self._lock_release_func: Callable[[], None] | None = None

        self._result_signal = CleanupResultSignal()
        self._result_signal.result_ready.connect(self._on_cleanup_finished)
        self._result_signal.progress_ready.connect(self._on_cleanup_progress)

    def keyPressEvent(  # pyright: ignore[reportIncompatibleMethodOverride]
        self, event: QKeyEvent | None
    ) -> None:
        """Ignore Escape while the cleanup is running."""
        if self._is_cleaning and event is not None and event.key() == Qt.Key.Key_Escape:
            event.ignore()
            return
        super().keyPressEvent(event)

    def closeEvent(  # pyright: ignore[reportIncompatibleMethodOverride]
        self, a0: Any
    ) -> None:
        """Ignore the window close request while the cleanup is running."""
        if self._is_cleaning and a0 is not None:
            a0.ignore()
            return
        super().closeEvent(a0)

    @pyqtSlot(int)
    def _on_cleanup_progress(self, percent: int) -> None:
        """Update the progress bar during the cleanup (Qt main thread).

        Args:
            percent: Completion percentage, 0 to 100.
        """
        if not self._is_cleaning:
            return
        self._progress_bar.setRange(0, 100)
        self._progress_bar.setValue(max(0, min(100, percent)))

    def _setup_content(self, main_layout: "QVBoxLayout") -> None:
        """Set up the dialog content. Overrides BaseDialog._setup_content().

        Args:
            main_layout: Layout to add widgets to

        """
        self._title_label = QLabel(f"<b>{_('Clean Unused Mods')}</b>")
        self._title_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        main_layout.addWidget(self._title_label)

        self._info_label = QLabel()
        self._info_label.setWordWrap(True)
        main_layout.addWidget(self._info_label)

        self._kept_label = QLabel()
        self._kept_label.setWordWrap(True)
        self._kept_label.setVisible(False)
        main_layout.addWidget(self._kept_label)

        self._list_widget = ModListWidget()
        self._list_widget.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self._list_widget.customContextMenuRequested.connect(self._show_copy_menu)
        main_layout.addWidget(self._list_widget)

        self._steam_shutdown_checkbox = QCheckBox(
            _("Close Steam to finish the local cleanup")
        )
        self._steam_shutdown_checkbox.setToolTip(
            _(
                "Steam overwrites the ACF file on exit, so the local cleanup can only\n"
                "run while Steam is closed. Checking this asks Steam to quit first,\n"
                "then removes the ACF entries and folders, then restarts Steam."
            )
        )
        self._steam_shutdown_checkbox.setChecked(True)
        self._steam_shutdown_checkbox.setVisible(False)
        self._steam_shutdown_offered = False
        main_layout.addWidget(self._steam_shutdown_checkbox)

        self._status_label = QLabel()
        self._status_label.setWordWrap(True)
        main_layout.addWidget(self._status_label)

        self._progress_bar = QProgressBar()
        self._progress_bar.setVisible(False)
        main_layout.addWidget(self._progress_bar)

        self.button_box = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel
        )
        main_layout.addWidget(self.button_box)

        self.button_box.rejected.connect(self.reject)

    def set_unused_mods(self, mod_ids: set[str], mod_details: dict[str, Any]) -> None:
        """Set the list of unused mods to display."""
        self._kept_label.clear()
        self._kept_label.setVisible(False)
        self._steam_shutdown_checkbox.setChecked(True)
        self._steam_shutdown_checkbox.setVisible(False)
        self._steam_shutdown_offered = False
        self._is_loading = False
        self._progress_bar.setVisible(False)
        self._progress_bar.setRange(0, 100)
        self._progress_bar.setValue(0)
        self._status_label.setText("")
        ok_btn = self.button_box.button(QDialogButtonBox.StandardButton.Ok)
        if ok_btn:
            ok_btn.setEnabled(True)
        logger = get_safe_logger(__name__)

        logger.debug(
            f"Setting unused mods: {len(mod_ids)} unused mod IDs, {len(mod_details)} mod details"
        )
        logger.debug(f"Unused mod IDs: {sorted(list(mod_ids))}")
        logger.debug(f"Mod detail keys: {sorted(list(mod_details.keys()))}")

        # Keep only valid mod IDs (numeric strings) - normalize all to strings
        valid_mod_ids = {str(mid) for mid in mod_ids if str(mid).isdigit()}
        self._unused_mods = valid_mod_ids

        # Normalize keys to strings to handle type mismatches between services
        self._mod_details = {
            str(mid): details
            for mid, details in mod_details.items()
            if str(mid).isdigit()
        }

        self._mod_details = {
            mod_id: details
            for mod_id, details in self._mod_details.items()
            if mod_id in valid_mod_ids
        }

        logger.debug(
            f"After filtering: {len(self._unused_mods)} unused mods, {len(self._mod_details)} with details"
        )

        self._update_display()

    def show_steam_shutdown_option(self) -> None:
        """Offer to close Steam so the local cleanup can run in one pass.

        Called when the Steam client is detected as running, which is the only
        case where the local ACF edit has to be skipped. The option is checked
        by default: closing Steam is the recommended path to a complete
        cleanup, and the user stays free to uncheck it.
        """
        self._steam_shutdown_checkbox.setChecked(True)
        self._steam_shutdown_checkbox.setVisible(True)
        self._steam_shutdown_offered = True

    @property
    def steam_shutdown_requested(self) -> bool:
        """Report whether the user asked to close Steam before the cleanup."""
        return (
            self._steam_shutdown_offered and self._steam_shutdown_checkbox.isChecked()
        )

    def set_kept_mods(self, mod_ids: set[str], mod_details: dict[str, Any]) -> None:
        """Show mods kept because a favorite server still requires them.

        Args:
            mod_ids: Installed mod IDs required by favorite servers.
            mod_details: Workshop details keyed by mod ID, used for labels.

        """
        kept = sorted(str(mod_id) for mod_id in mod_ids if str(mod_id).isdigit())
        if not kept:
            self._kept_label.clear()
            self._kept_label.setVisible(False)
            return

        names = []
        for mod_id in kept:
            details = mod_details.get(mod_id)
            title = None
            if isinstance(details, dict):
                title = details.get("title") or details.get("name")
            names.append(f"{title} ({mod_id})" if title else mod_id)

        self._kept_label.setText(
            _("Kept: {} mod(s) required by your favorite servers \u2014 ").format(
                len(kept)
            )
            + ", ".join(names)
        )
        self._kept_label.setVisible(True)

    def _add_selectable_mod_item(self, mod_id: str, name: str, size_kb: float) -> None:
        """Add a mod row whose text can be selected with the mouse.

        A plain ``QListWidgetItem`` renders text that can only be selected as a
        whole row, so each row uses a ``QLabel`` with
        ``TextSelectableByMouse``: the user can drag over the mod ID to
        highlight it, then copy it.

        Args:
            mod_id: Workshop mod ID displayed first on the row.
            name: Mod display name.
            size_kb: Mod size in kilobytes.
        """
        item = QListWidgetItem()
        self._list_widget.addItem(item)
        label = QLabel(_("{}: {} ({:.0f} KB)").format(mod_id, name, size_kb))
        label.setTextInteractionFlags(
            Qt.TextInteractionFlag.TextSelectableByMouse
            | Qt.TextInteractionFlag.TextSelectableByKeyboard
        )
        label.setCursor(Qt.CursorShape.IBeamCursor)
        label.setToolTip(
            _(
                "Workshop link: {}\n"
                "Drag over the ID to select it, then Ctrl+C (or right-click) to copy."
            ).format(f"https://steamcommunity.com/sharedfiles/filedetails/?id={mod_id}")
        )
        label.setContentsMargins(4, 2, 4, 2)
        item.setSizeHint(label.sizeHint())
        self._list_widget.setItemWidget(item, label)

    def _row_label(self, row: int) -> QLabel | None:
        """Return the label widget of a list row, if it has one."""
        item = self._list_widget.item(row)
        if item is None:
            return None
        label = self._list_widget.itemWidget(item)
        return label if isinstance(label, QLabel) else None

    def _current_mod_id(self) -> str | None:
        """Return the mod ID of the row the mouse is on, if any."""
        label = self._row_label(self._list_widget.currentRow())
        if label is None:
            return None
        text = label.text()
        mod_id = text.split(":", 1)[0].strip()
        return mod_id if mod_id.isdigit() else None

    def _copy_to_clipboard(self, text: str, description: str) -> None:
        """Copy text to the clipboard and report it in the status label.

        Args:
            text: Text to copy.
            description: What was copied, for the status message.
        """
        clipboard = QApplication.clipboard()
        if clipboard is None:
            return
        clipboard.setText(text)
        self._status_label.setText(_("Copied {} to clipboard").format(description))

    def _copy_selected_text(self) -> bool:
        """Copy the text the user selected with the mouse.

        Returns:
            True when a non-empty selection was copied.
        """
        label = self._row_label(self._list_widget.currentRow())
        if label is not None:
            selected = label.selectedText()
            if selected:
                self._copy_to_clipboard(selected, _("selection"))
                return True
        return False

    def _copy_mod_id(self) -> bool:
        """Copy the mod ID of the current row.

        Returns:
            True when a mod ID was copied.
        """
        mod_id = self._current_mod_id()
        if mod_id is None:
            return False
        self._copy_to_clipboard(mod_id, _("mod ID {}").format(mod_id))
        return True

    def _copy_all_ids(self) -> None:
        """Copy every unused mod ID, one per line."""
        ids = sorted(str(mid) for mid in self._unused_mods if str(mid).isdigit())
        if not ids:
            return
        self._copy_to_clipboard(
            "\n".join(ids),
            ngettext("{} mod ID", "{} mod IDs", len(ids)).format(len(ids)),
        )

    def _show_copy_menu(self, position: Any) -> None:
        """Show the right-click copy menu for the mod list.

        Args:
            position: Menu position in the list widget coordinates.
        """
        index = self._list_widget.indexAt(position)
        if not index.isValid():
            return
        self._list_widget.setCurrentRow(index.row())

        menu = QMenu(self)
        menu.addAction(
            _("Copy mod ID"),
            lambda: self._copy_mod_id() or self._copy_selected_text(),
        )
        menu.addAction(_("Copy selection"), self._copy_selected_text)
        menu.addAction(
            _("Copy all {} IDs").format(len(self._unused_mods)),
            self._copy_all_ids,
        )
        viewport = self._list_widget.viewport()
        if viewport is None:
            return
        menu.exec(viewport.mapToGlobal(position))

    def _update_display(self) -> None:
        """Update the display with the list of mods."""
        logger = get_safe_logger(__name__)

        logger.debug(
            f"_update_display called: {len(self._unused_mods)} unused mods, {len(self._mod_details)} with details"
        )

        total_size = 0
        for mod_id in self._unused_mods:
            details = self._mod_details.get(mod_id)
            if isinstance(details, dict):
                total_size += int(details.get("file_size", 0))
        size_mb = total_size / (1024 * 1024)
        size_str = f"{size_mb:.1f}"
        self._info_label.setText(
            ngettext(
                "{} mod not used ({} MB) by your favorite servers.",
                "{} mods not used ({} MB) by your favorite servers.",
                len(self._unused_mods),
            ).format(len(self._unused_mods), size_str)
        )

        self._list_widget.clear()

        if not self._unused_mods:
            logger.debug("No unused mods found, showing empty message")
            ok_btn = self.button_box.button(QDialogButtonBox.StandardButton.Ok)
            if ok_btn:
                ok_btn.setEnabled(False)
            cancel_btn = self.button_box.button(QDialogButtonBox.StandardButton.Cancel)
            if cancel_btn:
                cancel_btn.setText(_("Close"))
            item = QListWidgetItem(
                _(
                    "No unused mods found - all installed mods are required by "
                    "your favorite servers."
                )
            )
            item.setFlags(
                item.flags() & ~Qt.ItemFlag.ItemIsEnabled
            )  # Make it non-selectable
            self._list_widget.addItem(item)
            return

        logger.debug(f"Adding {len(self._unused_mods)} unused mods to list")

        for mod_id in sorted(self._unused_mods):
            details = self._mod_details.get(mod_id, {})
            logger.debug(f"Processing mod {mod_id}, details: {bool(details)}")
            name = details.get("title", _("Unknown"))
            size_bytes = int(details.get("file_size", 0))
            size_kb = size_bytes / 1024
            self._add_selectable_mod_item(mod_id, name, size_kb)
            logger.debug(f"Added item for mod {mod_id}")

        logger.debug(f"Final list widget count: {self._list_widget.count()}")

        if len(self._unused_mods) > 0 and not self._list_widget.count():
            logger.debug("Warning: Unused mods found but none appear in list")
            item = QListWidgetItem(
                _("Warning: Unused mods found but details are unavailable.")
            )
            item.setFlags(
                item.flags() & ~Qt.ItemFlag.ItemIsEnabled
            )  # Make it non-selectable
            self._list_widget.addItem(item)

    def set_cleanup_task(
        self, task: Callable[[Callable[[int, int], None]], Coroutine[Any, Any, Any]]
    ) -> None:
        """Set the cleanup task to run.

        Args:
            task: Coroutine factory that receives a progress callback
                invoked as (done, total).
        """
        self._cleanup_task = task

    def set_lock_release_func(self, func: Callable[[], None]) -> None:
        """Set the function to call to release the operation lock."""
        self._lock_release_func = func

    def show_loading(self, message: str) -> None:
        """Switch the dialog to the loading state while mod data is fetched."""
        self._is_loading = True
        self._info_label.setText(message)
        self._status_label.setText(_("Fetching mod data..."))
        self._list_widget.clear()
        self._progress_bar.setVisible(True)
        self._progress_bar.setRange(0, 0)
        ok_btn = self.button_box.button(QDialogButtonBox.StandardButton.Ok)
        if ok_btn:
            ok_btn.setEnabled(False)

    def show_fetch_error(self, message: str) -> None:
        """Display a fetch error and leave only dismissal buttons enabled."""
        self._is_loading = False
        self._progress_bar.setVisible(False)
        self._status_label.setText(_("Failed to fetch mod data: {}").format(message))
        ok_btn = self.button_box.button(QDialogButtonBox.StandardButton.Ok)
        if ok_btn:
            ok_btn.setEnabled(False)

    def _on_confirm_clicked(self) -> None:
        """Handle confirmation button click."""
        if self._is_cleaning or self._is_loading:
            return

        if self._cleanup_task is None:
            return

        self._is_cleaning = True
        self._progress_bar.setVisible(True)
        self._progress_bar.setRange(0, 100)
        self._status_label.setText(_("Cleaning up mods..."))

        ok_btn = self.button_box.button(QDialogButtonBox.StandardButton.Ok)
        cancel_btn = self.button_box.button(QDialogButtonBox.StandardButton.Cancel)
        if ok_btn:
            ok_btn.setEnabled(False)
        if cancel_btn:
            cancel_btn.setEnabled(False)

        single_shot(0, self._run_cleanup)

    def _make_progress_callback(self) -> Callable[[int, int], None]:
        """Build a progress callback that updates the bar from any thread.

        The cleanup runs on the AsyncRuntime loop, so the callback marshals
        the value to the Qt main thread instead of touching the widget.

        Returns:
            Callable invoked as (done, total).
        """

        def report(done: int, total: int) -> None:
            if total <= 0:
                return
            percent = int(done * 100 / total)
            QMetaObject.invokeMethod(
                self._result_signal,
                "emit_progress_ready",
                Qt.ConnectionType.QueuedConnection,
                Q_ARG(int, percent),
            )

        return report

    def _run_cleanup(self) -> None:
        """Run the cleanup task."""
        cleanup_task = self._cleanup_task
        if cleanup_task is None:
            return

        try:
            # Factory form: submit_coroutine creates the coroutine inside
            # the runtime only after its started check passes, so a refusal
            # cannot leak a never-awaited coroutine.
            future: Future[Any] = AsyncRuntime().submit_coroutine(
                lambda: cleanup_task(self._make_progress_callback())
            )

            def on_future_done(fut: Future[Any]) -> None:
                try:
                    if fut.cancelled():
                        result: dict[str, Any] = {
                            "error": _("Operation cancelled"),
                            "total_cleaned": 0,
                        }
                    else:
                        exc = fut.exception()
                        if exc is not None:
                            result = {
                                "error": sanitize_error_message(str(exc)),
                                "total_cleaned": 0,
                            }
                        else:
                            result = fut.result()
                except (
                    Exception
                ) as e:  # pylint: disable=broad-exception-caught  # Future boundary: any coroutine error must reach the result signal
                    result = {
                        "error": sanitize_error_message(str(e)),
                        "total_cleaned": 0,
                    }
                    self._logger.error(
                        f"Error in future completion: {e}", exc_info=True
                    )

                QMetaObject.invokeMethod(
                    self._result_signal,
                    "emit_result_ready",
                    Qt.ConnectionType.QueuedConnection,
                    Q_ARG(dict, result),
                )

            future.add_done_callback(on_future_done)
        except RuntimeError as e:
            self._logger.error(f"RuntimeError in cleanup: {e}", exc_info=True)
            self._is_cleaning = False
            self._status_label.setText(_("Cleanup failed: AsyncRuntime not available"))
            self._progress_bar.setValue(0)
            self.button_box.setStandardButtons(
                QDialogButtonBox.StandardButton.Ok
                | QDialogButtonBox.StandardButton.Cancel
            )
            ok_btn = self.button_box.button(QDialogButtonBox.StandardButton.Ok)
            cancel_btn = self.button_box.button(QDialogButtonBox.StandardButton.Cancel)
            if ok_btn:
                ok_btn.setEnabled(True)
                ok_btn.clicked.connect(self.accept)
            if cancel_btn:
                cancel_btn.setEnabled(True)
            if self._lock_release_func:
                self._lock_release_func()

    def _on_cleanup_finished(self, results: dict[str, Any]) -> None:
        """Handle cleanup completion (called from signal slot in main thread)."""
        error = results.get("error")
        total_cleaned = results.get("total_cleaned", 0)
        failed_deletions = results.get("failed_deletions", [])
        unsubscribed = results.get("unsubscribed", [])
        unsubscribe_failed = results.get("unsubscribe_failed", {})
        steam_running = results.get("steam_running", False)

        if error:
            self._logger.error(f"Cleanup failed: {error}")
            self._status_label.setText(_("Cleanup failed: {}").format(error))
            self._progress_bar.setValue(0)
        elif failed_deletions:
            self._logger.warning(
                f"Cleanup incomplete. {total_cleaned} mods cleaned, {len(failed_deletions)} failed."
            )
            self._status_label.setText(
                ngettext(
                    "Cleanup incomplete. {} mod cleaned, {} failed.",
                    "Cleanup incomplete. {} mods cleaned, {} failed.",
                    total_cleaned,
                ).format(total_cleaned, len(failed_deletions))
            )
            self._progress_bar.setValue(100)
        elif steam_running:
            self._logger.warning(
                "Steam is running: local ACF edit skipped for this run."
            )
            self._status_label.setText(
                _(
                    "Steam is running, so only the Steam-side unsubscription "
                    "was applied ({} mod(s)). Close Steam and "
                    "run Clean Unused Mods again to finish the local cleanup."
                ).format(len(unsubscribed))
            )
            self._progress_bar.setValue(100)
        else:
            self._logger.info(f"Cleanup complete. {total_cleaned} mods removed.")
            message = ngettext(
                "Cleanup complete. {} mod removed.",
                "Cleanup complete. {} mods removed.",
                total_cleaned,
            ).format(total_cleaned)
            if unsubscribed:
                message += " " + ngettext(
                    "{} mod unsubscribed from Steam "
                    "(no download on next verification).",
                    "{} mods unsubscribed from Steam "
                    "(no download on next verification).",
                    len(unsubscribed),
                ).format(len(unsubscribed))
            if unsubscribe_failed:
                message += " " + ngettext(
                    "{} mod could not be unsubscribed: "
                    "configure a Steam Web API key.",
                    "{} mods could not be unsubscribed: "
                    "configure a Steam Web API key.",
                    len(unsubscribe_failed),
                ).format(len(unsubscribe_failed))
            if results.get("steam_closed_by_app"):
                message += " " + _("Steam was closed for the cleanup and restarted.")
            self._status_label.setText(message)
            self._progress_bar.setValue(100)

        # Remove cleaned mods from the displayed list so the dialog
        # reflects the post-cleanup state instead of stale entries.
        cleaned_ids: set[str] = set()
        if not error and not steam_running:
            cleaned_mods = results.get("cleaned_mods", [])
            if cleaned_mods:
                cleaned_ids = {str(m) for m in cleaned_mods}
            elif unsubscribed:
                cleaned_ids = {str(m) for m in unsubscribed}
            if not cleaned_ids and total_cleaned > 0:
                # Fallback: remove all currently listed unused mods
                cleaned_ids = set(self._unused_mods)
            if cleaned_ids:
                self._unused_mods -= cleaned_ids
                for mid in cleaned_ids:
                    self._mod_details.pop(mid, None)
                self._update_display()

        if self._lock_release_func:
            self._lock_release_func()

        self.button_box.setStandardButtons(QDialogButtonBox.StandardButton.Ok)
        ok_btn = self.button_box.button(QDialogButtonBox.StandardButton.Ok)
        cancel_btn = self.button_box.button(QDialogButtonBox.StandardButton.Cancel)
        if ok_btn:
            ok_btn.setText(_("Done"))
            ok_btn.setEnabled(True)
            ok_btn.clicked.connect(self.accept)
        if cancel_btn:
            cancel_btn.setEnabled(True)

    def exec(self) -> int:
        """Show the dialog and return the result."""
        ok_btn = self.button_box.button(QDialogButtonBox.StandardButton.Ok)
        if ok_btn:
            ok_btn.clicked.connect(self._on_confirm_clicked)
        return super().exec()

    def __del__(self) -> None:
        """Clean up resources when dialog is destroyed."""
        if hasattr(self, "_result_signal"):
            with contextlib.suppress(TypeError, RuntimeError):
                self._result_signal.result_ready.disconnect(self._on_cleanup_finished)
