"""Progress handlers for ServerModsListWidget.

This module owns:
- controller update finished completion handling
- download completion messages
- progress manager callback wrappers
"""

from __future__ import annotations

import contextlib
import html
import time
from typing import TYPE_CHECKING

from PyQt6.QtCore import Qt
from PyQt6.QtGui import QColor
from PyQt6.QtWidgets import QMessageBox

from core.i18n import _, ngettext
from core.types.mod_download_status import (
    ModDownloadStatus,
    translate_download_status,
)
from core.types.mod_operation_result import ModOperationResult
from core.utils.safe_logging import get_safe_logger
from gui.common.gui_thread_safe import single_shot
from gui.common.toast_notification import ToastLevel, show_toast
from gui.theme.colors import current_palette

if TYPE_CHECKING:
    from gui.server_browser.server_mods_list_widget.main import ServerModsListWidget

from gui.server_browser.server_mods_list_widget.progress_cell_widget import (
    ProgressCellWidget,
)
from gui.server_browser.server_mods_list_widget.progress_model import (
    DownloadProgressModel,
)

logger = get_safe_logger(__name__)

# A 99 % download whose byte count has not moved for this many seconds is
# reported as "Finalizing..." instead of looking frozen.
_FINALIZING_STALL_SECONDS = 3.0


def _tooltip_has_mod_id(tooltip: str, mod_id: str) -> bool:
    """Check ``tooltip`` contains ``Workshop ID: {mod_id}`` as a whole token.

    A bare substring match would let "123" match the row of "1234"
    (prefix collision on numeric workshop IDs).
    """
    marker = f"Workshop ID: {mod_id}"
    start = 0
    while True:
        idx = tooltip.find(marker, start)
        if idx == -1:
            return False
        end = idx + len(marker)
        if end >= len(tooltip) or not tooltip[end].isalnum():
            return True
        start = idx + 1


class ProgressHandlers:
    """Handle progress manager callbacks and download completion."""

    def __init__(self, parent: ServerModsListWidget) -> None:
        """Initialize the ProgressHandlers."""
        self.parent = parent
        self._progress_widgets: dict[str, ProgressCellWidget] = {}
        self._model = DownloadProgressModel()

    def setup_mod_progress(self, mod_id: str) -> bool:
        """Replace the name cell with a progress widget for a specific mod.

        Args:
            mod_id: The mod ID to show progress for

        Returns:
            True if the widget was newly set up, False if it already existed.

        """
        if mod_id in self._progress_widgets:
            # Already set up: avoid recreating the widget on repeated
            # progress polls.
            return False

        parent = self.parent
        # Un nouveau lot commence quand aucun widget n'est actif : les mods
        # termines du lot precedent sont oublies, les entrees en vol sont
        # conservees pour etre rejouees sur leur cellule.
        if not self._progress_widgets:
            self._model.clear_completed()
        row = self._find_mod_row(mod_id)
        if row is None:
            logger.warning(f"Could not find row for mod {mod_id}")
            return False

        # The original name item is left in the table. A cell widget is only
        # painted on top of the cell, so removing it later reveals the item
        # again. Detaching it (takeItem/setItem) would transfer ownership to
        # Python/Qt and destroy the underlying C++ object.
        if parent.mod_table.item(row, 0) is None:
            logger.warning(
                f"ProgressHandlers: No original name item found for mod {mod_id} at row {row}"
            )

        # Create and insert progress widget
        progress_widget = ProgressCellWidget(parent)
        entry = self._model.entry(mod_id)
        if entry.reported:
            # A progress callback already arrived before this cell existed:
            # replay the latest emitted state instead of starting at 0%.
            progress_widget.update_progress(
                entry.percentage,
                entry.message,
                entry.current_size,
                entry.total_size,
            )
        else:
            progress_widget.set_indeterminate(_("Downloading..."))
        parent.mod_table.setCellWidget(row, 0, progress_widget)
        self._progress_widgets[mod_id] = progress_widget
        logger.info(
            f"ProgressHandlers: Progress widget set for mod {mod_id} at row {row}"
        )
        return True

    def update_mod_progress(
        self,
        mod_id: str,
        percentage: int,
        message: str = "",
        current_size: int = 0,
        total_size: int = 0,
    ) -> None:
        """Update the progress widget for a specific mod.

        Args:
            mod_id: The mod ID to update progress for
            percentage: Progress percentage (0-100)
            message: Optional message to display
            current_size: Current downloaded size in bytes
            total_size: Total size in bytes

        """
        # The model records every emitted update, even when the cell widget
        # does not exist yet: setup_mod_progress replays it on creation.
        # record() returns None for throttled updates. Canonical download
        # status labels arrive in English and are translated here, at the
        # display boundary.
        message = translate_download_status(message)
        entry = self._model.get(mod_id)
        if entry is not None:
            finalizing_label = translate_download_status(ModDownloadStatus.FINALIZING)
            downloading_label = translate_download_status(ModDownloadStatus.DOWNLOADING)
            if message == finalizing_label:
                entry.finalizing = True
            elif percentage != 99 or message not in ("", downloading_label):
                entry.finalizing = False
            # The last percent has not moved for a while: tell the user the
            # download is being finalized instead of leaving 99 % frozen.
            # Once shown, the label sticks until the percentage or phase
            # changes: the temp folder may still grow by a few megabytes
            # while Steam finishes writing.
            bytes_moved = current_size != entry.last_seen_size
            if percentage == 99 and (
                entry.finalizing
                or (
                    message in ("", downloading_label)
                    and not bytes_moved
                    and time.monotonic() - entry.last_size_change_time
                    > _FINALIZING_STALL_SECONDS
                )
            ):
                entry.finalizing = True
                message = finalizing_label
        if (
            self._model.record(
                mod_id,
                percentage,
                message,
                current_size,
                total_size,
            )
            is None
        ):
            return

        progress_widget = self._progress_widgets.get(mod_id)
        if progress_widget is None:
            logger.debug(
                f"ProgressHandlers: Progress recorded for mod {mod_id} "
                f"before its cell widget exists"
            )
            self._update_global_progress()
            return

        detail = f" - {message}" if message else ""
        logger.info(
            f"ProgressHandlers: Updating progress for mod {mod_id} "
            f"to {percentage}%{detail}"
        )
        if not progress_widget.progress_bar.maximum():
            # Switch from indeterminate to determinate
            progress_widget.set_determinate(100)
        progress_widget.update_progress(percentage, message, current_size, total_size)
        self._update_global_progress()

    def restore_mod_status(self, mod_id: str) -> None:
        """Remove the progress widget and reveal the original name item.

        The name item is never detached from the table: removing the cell
        widget is enough for Qt to paint it again. Calling ``setItem()`` here
        would destroy the underlying C++ item and raise
        ``RuntimeError: wrapped C/C++ object of type QTableWidgetItem has been
        deleted`` on the next access.

        Args:
            mod_id: The mod ID to restore the name cell for

        """
        # Clean up progress widget reference and release Qt resources
        widget = self._progress_widgets.pop(mod_id, None)
        if widget is not None:
            widget.deleteLater()
        self._model.clear_error(mod_id)

        parent = self.parent
        row = self._find_mod_row(mod_id)
        if row is None:
            logger.warning(f"Could not find row for mod {mod_id}")
            return

        # Remove the progress widget: the original name item is revealed again.
        parent.mod_table.setCellWidget(row, 0, None)

    def mark_mod_installed(self, mod_id: str) -> None:
        """Mark a mod as installed after its download completes.

        Updates the status cell in place (no full table rebuild, since other
        mods may still be downloading) and records the mod in the installed
        tracker.

        Args:
            mod_id: The mod ID to mark as installed

        """
        self._model.mark_completed(mod_id)
        self.parent.installed_mods_tracker.add(mod_id)
        # Clean up throttling state for this mod
        entry = self._model.get(mod_id)
        if entry is not None:
            entry.last_emitted_percentage = None
            entry.last_emitted_size = 0
        self.restore_mod_status(mod_id)

        row = self._find_mod_row(mod_id)
        if row is None:
            return

        status_item = self.parent.mod_table.item(row, 1)
        if status_item is None:
            return

        status_item.setText("\u2713 " + _("Installed"))
        status_item.setForeground(QColor(current_palette().TEXT_COLOR_GREEN))
        status_item.setToolTip(
            _("Status: Installed")
            + "\n"
            + _("The mod was just downloaded and installed")
        )
        logger.info(f"ProgressHandlers: Marked mod {mod_id} as installed at row {row}")

    def _update_global_progress(self) -> None:
        """Update the global progress bar with aggregated mod progress."""
        parent = self.parent
        if not self._progress_widgets:
            return

        progress = self._model.global_progress(self._progress_widgets)
        if progress is None:
            return

        parent.progress_bar.setVisible(True)
        parent.progress_bar.setRange(0, 100)
        parent.progress_bar.setValue(progress)
        parent.progress_bar.setFormat(_("Global: {}%").format(progress))

    def _find_mod_row(self, mod_id: str) -> int | None:
        """Find the table row for a given mod ID.

        Args:
            mod_id: The mod ID to search for

        Returns:
            The row index if found, None otherwise

        """
        parent = self.parent
        for row in range(parent.mod_table.rowCount()):
            item = parent.mod_table.item(row, 0)
            if item:
                # Prefer the ID stored on the item (robust against tooltip
                # changes); fall back to parsing the tooltip for legacy rows.
                stored_id = item.data(Qt.ItemDataRole.UserRole)
                if stored_id is not None and str(stored_id) == str(mod_id):
                    return row
                tooltip = item.toolTip()
                # Bound the match: a bare substring check would let "123"
                # match the row of "1234" (prefix collision on numeric
                # workshop IDs). The character after the ID must not be
                # alphanumeric.
                if tooltip and _tooltip_has_mod_id(tooltip, mod_id):
                    return row
        return None

    def on_progress_error(self, error_message: str) -> None:
        """Handle progress errors from the download watcher."""
        parent = self.parent
        self._finish_operation_ui()
        parent._show_message_box(
            QMessageBox.Icon.Critical,
            _("Error"),
            _("Download error: {}").format(error_message),
        )

    def on_mod_finished(self, mod_id: str) -> None:
        """Handle individual mod completion (defensive fallback).

        In the current GUI flow the controller is the authoritative source of
        truth and is awaited synchronously, so this handler is rarely called.
        It is kept as a safety net for any future flow that wires the
        progress manager back into the widget (e.g. CLI-style background
        downloads) without touching the controller.
        """
        self.parent.installed_mods_tracker.add(mod_id)
        # Update progress to 100% before restoring status
        if mod_id in self._progress_widgets:
            self.update_mod_progress(mod_id, 100, _("Completed"))
        # Restore the mod's status cell after download completes
        self.restore_mod_status(mod_id)

    def show_completion_message(self, success: bool, message: str) -> None:
        """Show completion message box on the main thread.

        Uses the authoritative ``installed_mods_tracker`` populated by the
        controller. Does NOT fall back to ``_current_mod_ids`` (which lists
        every server mod)—that previously produced a dialog claiming 20
        mods were installed when only 1 was.
        """
        parent = self.parent
        mods_installed = parent.installed_mods_tracker.as_list()

        if not success:
            self._show_partial_failure(mods_installed, message)
            return

        if not mods_installed:
            self.parent._show_message_box(
                QMessageBox.Icon.Information,
                _("No Updates Needed"),
                _("All server mods are already installed and up-to-date."),
            )
            return

        lines = [
            "<b>\u2705 "
            + ngettext(
                "Successfully installed/updated {} mod",
                "Successfully installed/updated {} mods",
                len(mods_installed),
            ).format(len(mods_installed))
            + "</b>",
            "",
            "<b>" + _("Installed/Updated Mods:") + "</b>",
        ]
        for i, mod_id in enumerate(mods_installed, 1):
            mod_name = self._lookup_mod_name(parent, mod_id)
            lines.append(
                f"{i}. {html.escape(str(mod_name))} (ID: {html.escape(str(mod_id))})"
            )

        lines.append("")
        lines.append("<i>" + _("All mods are ready to use with this server.") + "</i>")

        self._show_message_box(
            QMessageBox.Icon.Information,
            _("Update Complete"),
            "<br>".join(lines),
        )

    def _show_message_box(self, icon: QMessageBox.Icon, title: str, text: str) -> None:
        """Show a non-blocking message box."""
        self.parent._show_message_box(icon, title, text)

    def _show_partial_failure(self, mods_installed: list[str], message: str) -> None:
        """Display the partial failure dialog for failed mods."""
        parent = self.parent
        lines = [
            "<b>\u26a0\ufe0f " + _("Update Partially Failed") + "</b>",
            "",
            "<b>" + _("Some mods failed to download:") + "</b>",
            html.escape(message) if message else _("Unknown error occurred"),
            "",
            "<b>" + _("Successfully installed/updated:") + "</b>",
        ]
        if mods_installed:
            for i, mod_id in enumerate(mods_installed, 1):
                mod_name = self._lookup_mod_name(parent, mod_id)
                lines.append(
                    f"{i}. {html.escape(str(mod_name))} "
                    f"(ID: {html.escape(str(mod_id))})"
                )
        else:
            lines.append("<i>" + _("None") + "</i>")

        lines.extend(
            (
                "",
                "<i>" + _("Please check your Steam connection and try again.") + "</i>",
            )
        )

        self._show_message_box(
            QMessageBox.Icon.Warning,
            _("Update Partially Failed"),
            "<br>".join(lines),
        )

    def _show_completion_message_guarded(self, success: bool, message: str) -> None:
        """Show the completion message, then always finish the operation UI."""
        try:
            self.show_completion_message(success, message)
        except Exception:
            logger.exception("Error showing completion message")
        finally:
            self._finish_operation_ui()

    @staticmethod
    def _lookup_mod_name(parent: ServerModsListWidget, mod_id: str) -> str:
        """Return the display name for the given mod ID."""
        for mod in parent._current_mods:
            if str(mod.get("mod_id")) == mod_id:
                return str(mod.get("mod_name", f"Mod {mod_id}"))
        return f"Mod {mod_id}"

    async def async_controller_update_finished(
        self,
        result: ModOperationResult,
        requested_mod_ids: list[str] | None = None,
    ) -> None:
        """Handle completion of controller update.

        Args:
            result: Authoritative outcome from the controller—includes the
                concrete set of mods that actually succeeded.
            requested_mod_ids: Original request (only used to detect
                inconsistencies and for fallback UI).

        """
        parent = self.parent
        requested = list(requested_mod_ids) if requested_mod_ids else []

        # Structured logging—easier to aggregate / grep than ad-hoc f-strings.
        logger.debug(
            "controller_update_completed success_count=%d fail_count=%d "
            "succeeded_ids=%s error_code=%d",
            result.success_count,
            result.fail_count,
            sorted(result.succeeded_ids),
            result.error_code,
        )

        # Point 5: detect the failure mode where the controller reports success
        # but we have no mods tracked. This should be impossible if the
        # controller is the single source of truth, so log loudly.
        if result.success_count > 0 and not result.succeeded_ids:
            logger.error(
                "Inconsistent state: controller reported success_count=%d but "
                "succeeded_ids is empty. requested=%s",
                result.success_count,
                requested,
            )

        if result.is_global_error:
            parent._show_message_box(
                QMessageBox.Icon.Critical,
                _("Error"),
                _("Mod operation aborted. Check disk space and try again."),
            )
            self._finish_operation_ui()
            return

        # Record the actually installed mods from the controller's authoritative
        # succeeded_ids set. The controller is the sole source of truth.
        if result.succeeded_ids:
            parent.installed_mods_tracker.extend(result.succeeded_ids)

        if parent._current_mod_ids:

            def do_refresh() -> None:
                parent.request_invalidate(reason="controller_update_finished")
                parent.request_refresh(
                    parent._current_mod_ids,
                    force_refresh=False,
                    reason="controller_update_finished",
                )

            single_shot(100, do_refresh)

        # Build completion message and show it to the user
        message = self._build_completion_message(result, requested)

        # Show completion dialog - _finish_operation_ui is called in finally block
        parent._show_completion_message(
            not result.fail_count,
            message,
        )

        # Show toast notification for batch operations
        if not result.success_count and result.fail_count:
            toast_level = ToastLevel.ERROR
            toast_message = ngettext(
                "All {} mod failed",
                "All {} mods failed",
                result.fail_count,
            ).format(result.fail_count)
        elif result.fail_count:
            toast_level = ToastLevel.WARNING
            toast_message = _("{} succeeded, {} failed").format(
                result.success_count, result.fail_count
            )
        else:
            toast_level = ToastLevel.SUCCESS
            toast_message = message

        show_toast(toast_message, toast_level, parent=parent)

    def _build_completion_message(
        self, result: ModOperationResult, requested: list[str]
    ) -> str:
        """Build a completion message based on operation results."""
        if not result.success_count and not result.fail_count:
            return _("No mods were updated")
        if not result.fail_count:
            return ngettext(
                "Successfully installed/updated {} mod",
                "Successfully installed/updated {} mods",
                result.success_count,
            ).format(result.success_count)
        if not result.success_count:
            return ngettext(
                "All {} mod failed to install",
                "All {} mods failed to install",
                result.fail_count,
            ).format(result.fail_count)
        parts = [
            ngettext(
                "Completed: {} mod installed",
                "Completed: {} mods installed",
                result.success_count,
            ).format(result.success_count),
            ngettext(
                "Failed: {} mod",
                "Failed: {} mods",
                result.fail_count,
            ).format(result.fail_count),
        ]
        if requested:
            parts.append(
                ngettext(
                    "Requested: {} mod",
                    "Requested: {} mods",
                    len(requested),
                ).format(len(requested))
            )
        return ". ".join(parts)

    def _finish_operation_ui(self) -> None:
        """Terminate the operation progress UI.

        Resets the progress bar, re-enables buttons, and restores per-mod
        status cells.

        The ``mods_status_changed`` emission is **unconditional**: it is the
        only guarantee that the parent action button is re-synced at the end
        of every operation, including when the post-operation refresh fails or
        returns no data. Without it the button can stay stuck on
        ``\u23f3 Preparing launch...`` (disabled) forever.
        """
        parent = self.parent
        parent.progress_manager.reset_ui()

        # Cancel any pending progress widget setup timers (e.g. from 500ms delays)
        parent._mod_operations.cancel_pending_progress_timers()

        # Restore all mod status cells
        self.restore_all_mod_statuses()

        parent.mods_status_changed.emit()

    def restore_all_mod_statuses(self) -> None:
        """Restore all mod status cells to their original state."""
        self.parent.progress_bar.setVisible(False)
        for mod_id in list(self._progress_widgets.keys()):
            self.restore_mod_status(mod_id)
        self._model.clear()

    def restyle_progress_widgets(self) -> None:
        """Re-apply the current theme colors on every active progress cell."""
        for widget in self._progress_widgets.values():
            with contextlib.suppress(RuntimeError):
                widget.refresh_colors()

    def show_no_updates_message(self) -> None:
        """Show message box for no updates needed."""
        self.parent._show_message_box(
            QMessageBox.Icon.Information,
            _("No Updates Needed"),
            _("All server mods are already installed and up-to-date."),
        )
