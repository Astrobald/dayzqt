"""Server Mods List Widget - Mod Display and Management Interface.

This module owns the main widget after refactoring:
- UI initialization
- theme handling
- mod fetching coordination
- slot wiring between sections
"""

from __future__ import annotations

import asyncio
import contextlib
from collections.abc import Callable
from typing import TYPE_CHECKING, Any, cast

from PyQt6.QtCore import QThread, QTimer
from PyQt6.QtCore import pyqtSignal as Signal
from PyQt6.QtGui import QCloseEvent
from PyQt6.QtWidgets import (
    QApplication,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMessageBox,
    QProgressBar,
    QPushButton,
    QTableWidget,
    QVBoxLayout,
    QWidget,
)

from core.i18n import _, ngettext
from core.interfaces.infrastructure_interfaces import (
    IAsyncRuntime,
    IPreferencesController,
)
from core.interfaces.mod_interfaces import IModMetadataProvider
from core.interfaces.mod_management_interface import IModManagementController
from core.interfaces.steam_interfaces import ISteamIntegrationService
from core.types.mod_operation_result import InstalledModsTracker, ModOperationResult
from core.types.mod_status import ModStatus
from core.utils.async_helpers import safe_create_task
from core.utils.cache_events import CacheEvents
from core.utils.cancellation import CancellationToken
from core.utils.mod_state import (
    compute_overall_mod_status,
    filter_mods_by_text,
    get_mod_timestamp,
    get_mods_needing,
    has_version_warnings,
)
from core.utils.safe_logging import get_safe_logger
from core.utils.server_details import details_of
from gui.common.background_tasks import background_tasks
from gui.common.gui_thread_safe import marshal_to_gui_thread
from gui.common.mod_info_manager import ModInfoManager
from gui.common.progress_bar_style import apply_primary_progress_colors
from gui.common.progress_manager import ProgressManager
from gui.common.required_mods_summary import (
    build_summary_message,
    compute_server_mods_summary,
)
from gui.common.toast_notification import ToastLevel, show_toast
from gui.server_browser.server_mods_list_widget.empty_state import EmptyStateMixin
from gui.server_browser.server_mods_list_widget.events import (
    InvalidateEvent,
    RefreshEvent,
)
from gui.server_browser.server_mods_list_widget.message_boxes import (
    MessageBoxesMixin,
)
from gui.server_browser.server_mods_list_widget.mod_operations import (
    ModOperations,
)
from gui.server_browser.server_mods_list_widget.mod_table import ModTableBuilder
from gui.server_browser.server_mods_list_widget.progress_handlers import (
    ProgressHandlers,
)
from gui.server_browser.server_mods_list_widget.row_actions import RowActionsMixin
from gui.server_browser.server_mods_list_widget.workshop_flow import (
    WorkshopFlowMixin,
)
from gui.theme.colors import ThemePalette, current_palette, theme_primary_color
from gui.theming.theme_manager import IThemeManager

if TYPE_CHECKING:
    from core.interfaces.mod_interfaces import (
        IModLockService,
        IWorkshopModDisplayService,
    )

logger = get_safe_logger(__name__)
_WidgetEvent = RefreshEvent | InvalidateEvent


class ServerModsListWidget(
    EmptyStateMixin,
    MessageBoxesMixin,
    WorkshopFlowMixin,
    RowActionsMixin,
    QWidget,
):
    """Widget to display server mods in a compact list view."""

    mod_table: QTableWidget
    progress_bar: QProgressBar
    empty_container: QWidget
    empty_icon: QLabel
    empty_title: QLabel
    empty_description: QLabel
    empty_hint: QLabel
    repair_button: QPushButton
    top_stretch_index: int
    empty_stretch_index: int

    mod_count_updated = Signal(int)
    mods_status_changed = Signal()
    summary_message_changed = Signal(str)
    _steam_state_checked = Signal(str, bool)
    _workshop_open_failed = Signal(str)

    _SPINNER_FRAMES: tuple[str, ...] = (
        "\u280b",
        "\u2819",
        "\u2839",
        "\u2838",
        "\u283c",
        "\u2834",
        "\u2826",
        "\u2827",
        "\u2807",
        "\u280f",
    )
    _SPINNER_INTERVAL_MS: int = 80

    def __init__(
        self,
        mod_metadata_provider: IModMetadataProvider,
        steam_integration_service: ISteamIntegrationService,
        workshop_display_service: IWorkshopModDisplayService,
        preferences_controller: IPreferencesController,
        theme_manager: IThemeManager,
        mod_management_controller: IModManagementController | None = None,
        mod_lock_service: IModLockService | None = None,
        async_runtime: IAsyncRuntime | None = None,
        on_open_workshop: Callable[[str], None] | None = None,
        on_install_update_mod: Callable[[str], None] | None = None,
        on_delete_mod: Callable[[str], None] | None = None,
        parent: QWidget | None = None,
        palette: ThemePalette | None = None,
    ) -> None:
        """Initialize the ServerModsListWidget.

        Args:
            mod_metadata_provider: Source of mod metadata.
            steam_integration_service: Steam integration for workshop actions.
            workshop_display_service: Workshop mod listing service.
            preferences_controller: Source of user preferences.
            theme_manager: Theme manager for styling integration.
            mod_management_controller: Optional mod install/remove backend.
            mod_lock_service: Optional service serializing mod operations.
            async_runtime: Optional async runtime for background tasks.
            on_open_workshop: Optional callback opening a workshop page.
            on_install_update_mod: Optional callback installing/updating a mod.
            on_delete_mod: Optional callback deleting a mod.
            parent: Parent widget.
            palette: Theme used to colour mod statuses. Defaults to the
                installed one; refreshed on theme change.

        """
        super().__init__(parent)
        self._palette = palette if palette is not None else current_palette()
        self._current_cancellation_token: CancellationToken | None = None
        self._cancellation_requested = False
        self.mod_metadata_provider = mod_metadata_provider
        self.steam_integration_service = steam_integration_service
        self.workshop_display_service = workshop_display_service
        self.preferences_controller = preferences_controller
        self.theme_manager = theme_manager
        self._mod_controller = mod_management_controller
        self._mod_lock_service = mod_lock_service
        self._async_runtime = async_runtime
        self.on_open_workshop = on_open_workshop or self._on_open_server_mod_workshop
        self.on_install_update_mod = on_install_update_mod
        self.on_delete_mod = on_delete_mod
        self._steam_state_checked.connect(self._on_steam_state_checked)
        self._workshop_open_failed.connect(self._on_workshop_open_failed)

        self.mod_info_manager = ModInfoManager(
            mod_metadata_provider,
            workshop_display_service,
            steam_integration_service,
            self._palette,
        )

        self._current_mod_ids: list[str] = []
        self._current_mods: list[dict[str, Any]] = []
        self._services_available: bool = True
        self.installed_mods_tracker: InstalledModsTracker = InstalledModsTracker()
        self._text_color: str = "gray"
        self._hint_color: str = "#666"

        self._spinner_timer: QTimer | None = None
        self._spinner_frame_index: int = 0

        # Actor pattern: a single consumer task drains the event queue and
        # is the ONLY writer to the underlying QTableWidget. This makes
        # concurrent writes structurally impossible — see
        # docs/2026-08-26_ARCHITECTURAL_ANTIPATTERNS_AUDIT.md (AP #2).
        self._event_queue: asyncio.Queue[_WidgetEvent] = asyncio.Queue()
        self._actor_task: asyncio.Task[None] | None = None
        self._actor_started: bool = False
        self._refresh_in_progress: bool = False
        self._pending_invalidate: InvalidateEvent | None = None
        self._current_search_text: str = ""
        self._all_mods: list[dict[str, Any]] = []

        self.progress_manager = ProgressManager(self)
        self._progress_handlers = ProgressHandlers(self)
        self._mod_operations = ModOperations(self)
        self._table_builder = ModTableBuilder(self)

        self._init_theme_colors()
        self._setup_ui()
        self.theme_manager.register_theme_change_callback(self._on_theme_changed)
        CacheEvents.unused_mods_cleaned.connect(self._on_unused_mods_cleaned)

    def _init_theme_colors(self) -> None:
        """Initialize theme colors from the installed palette."""
        self._text_color = theme_primary_color()
        self._hint_color = current_palette().SUBTEXT0

    def _setup_ui(self) -> None:
        """Initialize the UI components."""
        layout = QVBoxLayout(self)
        layout.setContentsMargins(5, 5, 5, 5)
        layout.setSpacing(5)

        self.setSizePolicy(
            QWidget().sizePolicy().Policy.Preferred,
            QWidget().sizePolicy().Policy.Expanding,
        )

        header_layout = QHBoxLayout()
        title_label = QLabel(_("Server Mods"))
        title_label.setStyleSheet(self._header_font_css(bold=True))
        header_layout.addWidget(title_label)
        header_layout.addStretch()
        layout.addLayout(header_layout)

        buttons_layout = QHBoxLayout()
        buttons_layout.setSpacing(5)

        self.refresh_button = QPushButton("\U0001f504 " + _("Refresh"))
        self.refresh_button.setToolTip(
            _(
                "<div><b>Refresh mod status</b><br>"
                "Re-checks the <b>displayed</b> mod list: fetches fresh metadata "
                "from the Steam Workshop (ignoring cache) and detects mods that "
                "were updated or installed outside DayZQt.<br>"
                "Does not re-query the server — use <b>Find Mods</b> in the "
                "selected-server panel for that.</div>"
            )
        )
        self.refresh_button.setEnabled(False)
        self.refresh_button.clicked.connect(self._on_refresh_mods)
        buttons_layout.addWidget(self.refresh_button)

        self.repair_button = QPushButton("\U0001f527 " + _("Repair"))
        self.repair_button.setToolTip(
            _(
                "<div><b>Repair server mods</b><br>"
                "Targets the server mods most recently updated on the Workshop "
                "(the usual cause of a version mismatch rejection): deletes their "
                "local files and Steam ACF entries, then re-downloads them to "
                "force a clean re-validation.<br>"
                "Also installs any server mods missing locally.</div>"
            )
        )
        self.repair_button.setEnabled(False)
        self.repair_button.clicked.connect(self._on_repair_recent_mods)
        buttons_layout.addWidget(self.repair_button)

        self.cancel_button = QPushButton(_("Cancel"))
        self.cancel_button.setEnabled(False)
        self.cancel_button.setToolTip(
            _(
                "<div><b>Cancel current operation</b><br>"
                "Cancels the mod operation currently running, if any.</div>"
            )
        )
        self.cancel_button.clicked.connect(self._on_cancel_clicked)
        buttons_layout.addWidget(self.cancel_button)

        self.search_input = QLineEdit()
        self.search_input.setPlaceholderText(_("Search mods..."))
        self.search_input.setToolTip(
            _("<div><b>Search mods</b><br>Filter the mod list by name or ID.</div>")
        )
        self.search_input.textChanged.connect(self._on_mod_search_changed)
        buttons_layout.addWidget(self.search_input)
        layout.addLayout(buttons_layout)

        self._table_builder.setup_ui(layout)

    def _header_font_css(self, bold: bool = False) -> str:
        """Return the CSS for the header font."""
        from gui.theming.font_utils import get_header_font_css

        return get_header_font_css(bold=bold)

    def update_mods(self, server: dict[str, Any]) -> None:
        """Update the mod list with mods from the selected server.

        The previous server's mod list is wiped immediately so it does
        not stay on screen while the new A2S query is in flight. A
        "Loading..." placeholder is shown until the refresh completes.
        """
        if "details" not in server:
            # Server selected but mods not yet queried — show loading
            # placeholder instead of falsely claiming "No mods required".
            self._show_empty_state(_("Loading mods..."))
            self._table_builder.clear_table()
            self._current_mod_ids = []
            self._current_mods = []
            self._all_mods = []
            self._publish_summary_message("")
            self.mod_count_updated.emit(0)
            self.mods_status_changed.emit()
            return

        details = details_of(server)
        mod_ids = details.get("modIds", [])
        mod_metadata_available = details.get("modMetadataAvailable", True)
        mods_without_metadata = details.get("mods_without_metadata", [])

        if not mod_ids:
            if mod_ids is None:
                self._show_empty_state(_("Mods unknown (server unreachable)"))
            elif not mod_metadata_available:
                note = (
                    f" ({len(mods_without_metadata)} "
                    + ngettext("mod", "mods", len(mods_without_metadata))
                    + ")"
                    if mods_without_metadata
                    else ""
                )
                self._show_empty_state(
                    _(
                        "Mod metadata unavailable{} (A2S did not provide workshop IDs)"
                    ).format(note)
                )
            else:
                self._show_empty_state(_("No mods required"))
            # Drop any stale rows that the previous server left behind.
            self._table_builder.clear_table()
            self._current_mod_ids = []
            self._current_mods = []
            self._all_mods = []
            self._publish_summary_message("")
            self.mod_count_updated.emit(0)
            self.mods_status_changed.emit()
            return

        mod_ids = [str(mod_id) for mod_id in mod_ids]
        self._current_mod_ids = mod_ids
        # Wipe the table NOW so the previous server's rows don't linger
        # until the new metadata fetch finishes. The actor will repopulate
        # the table once ``request_refresh`` completes.
        self._table_builder.clear_table()
        self._show_loading_state(
            ngettext("Loading {} mod…", "Loading {} mods…", len(mod_ids)).format(
                len(mod_ids)
            )
        )
        self.mod_count_updated.emit(len(mod_ids))
        self.request_refresh(mod_ids, force_refresh=False, reason="server_selected")

    def request_refresh(
        self,
        mod_ids: list[str],
        force_refresh: bool = False,
        reason: str = "",
    ) -> None:
        """Public entry point for refreshing the mod table.

        Posts a ``RefreshEvent`` to the actor queue. The actor is the sole
        writer; calls from any thread/task are safe and naturally serialised.

        ``asyncio.Queue`` is not thread-safe and must be touched only from
        its owning event-loop thread. When already on the GUI thread we
        enqueue directly; otherwise we marshal through
        :func:`marshal_to_gui_thread` so worker-thread callers are safe.
        """
        self._ensure_actor()
        event = RefreshEvent.from_list(mod_ids, force_refresh, reason)

        app = cast(QApplication | None, QApplication.instance())
        if app is not None and QThread.currentThread() == app.thread():
            # Already on the GUI thread: enqueue directly (avoids re-entering
            # the marshal helper when it is patched in tests).
            self._event_queue.put_nowait(event)
        else:
            marshal_to_gui_thread(lambda: self._event_queue.put_nowait(event))

    def request_invalidate(self, reason: str = "") -> None:
        """Invalidate the next refresh's cache without forcing an immediate fetch."""
        self._ensure_actor()
        self._pending_invalidate = InvalidateEvent(reason=reason)

    def _ensure_actor(self) -> None:
        """Start the actor task on first use. Idempotent."""
        if self._actor_started:
            return
        coro = self._run_actor()
        task = safe_create_task(coro)
        if task is None:
            # No running loop (or closed loop): keep _actor_started False so
            # the next request retries instead of queueing events forever.
            coro.close()
            logger.error("Failed to start mods actor task (no event loop)")
            return
        self._actor_started = True
        self._actor_task = task

    async def _run_actor(self) -> None:
        """Drain the event queue and serialise all writes to the table."""
        try:
            while True:
                event = await self._event_queue.get()
                if isinstance(event, InvalidateEvent):
                    self._pending_invalidate = event
                    continue
                assert isinstance(event, RefreshEvent)
                # Apply any pending cache invalidation before fetching.
                if self._pending_invalidate is not None:
                    self.mod_info_manager.invalidate_installed_mods_cache()
                    logger.debug(
                        "Applied pending invalidation (%s) before refresh (%s)",
                        self._pending_invalidate.reason,
                        event.reason,
                    )
                    self._pending_invalidate = None
                self._refresh_in_progress = True
                try:
                    await self._do_refresh(
                        list(event.mod_ids),
                        event.force_refresh,
                        event.reason,
                    )
                finally:
                    self._refresh_in_progress = False
        except asyncio.CancelledError:
            logger.debug("Actor task cancelled; exiting.")
            raise
        except (
            AttributeError,
            RuntimeError,
            OSError,
            ValueError,
            TypeError,
        ):
            logger.exception("Actor task crashed; exiting.")
            # Do not re-raise: the task must complete normally so its
            # exception is consumed; the next request_refresh starts a
            # fresh actor instead of leaving queued events undrained.
            self._actor_started = False

    async def _fetch_workshop_names(self, mod_ids: list[str]) -> dict[str, str]:
        """Fetch real workshop titles for mod IDs to avoid Mod {id} placeholders.

        Best-effort: failures are silently ignored so the fallback still
        degrades gracefully to ``Mod {id}``.

        Args:
            mod_ids: List of mod IDs to look up.

        Returns:
            Dict mapping mod_id → real workshop title (empty on failure).
        """
        if not mod_ids:
            return {}
        try:
            details = await self.mod_metadata_provider.get_workshop_mod_details(mod_ids)
            names: dict[str, str] = {}
            for mod_id, info in details.items():
                if isinstance(info, dict) and isinstance(info.get("title"), str):
                    names[str(mod_id)] = info["title"]
            return names
        except Exception:
            logger.debug("Failed to fetch workshop names for %d mods", len(mod_ids))
            return {}

    async def _do_refresh(
        self,
        mod_ids: list[str],
        force_refresh: bool,
        reason: str,
    ) -> None:
        """Single fetch + populate cycle. Runs serially inside the actor."""
        try:
            mod_data = await self.mod_info_manager.create_server_mods_data(
                mod_ids, force_refresh=force_refresh
            )
        except asyncio.CancelledError:
            logger.debug("Fetch cancelled (reason=%s); skipping populate.", reason)
            raise
        except (AttributeError, RuntimeError, OSError, KeyError, ValueError) as e:
            logger.warning("Failed to fetch mod data (%s): %s", reason, e)
            names = await self._fetch_workshop_names(mod_ids)
            self._table_builder.populate_fallback(mod_ids, names=names)
            show_toast(
                _("Metadata fetch failed; showing raw mod IDs."),
                ToastLevel.WARNING,
            )
            # Mirror the fallback rows so the search filter operates on
            # what is actually displayed instead of resurrecting the
            # previous server's ``_all_mods``.
            self._all_mods = list(self._current_mods)
            # Still need to switch from the "Loading..." placeholder
            # to the (now populated) table view.
            self._show_table_view()
            self._compute_and_display_summary()
            # Fallback rows are reported as ``not_installed``: the mod counter
            # and the action button must be notified even on failure,
            # otherwise the panel keeps its previous state (e.g. PLAY) while
            # the table shows mods that still need to be installed.
            self.mod_count_updated.emit(len(mod_ids))
            self.mods_status_changed.emit()
            return

        # Always attach preview images before populating: the tool-tip
        # gallery is core feedback, and a non-forced refresh (the usual
        # path) would otherwise never fetch them.
        await self._table_builder.fetch_preview_images(mod_data)
        displayed_mods = (
            filter_mods_by_text(mod_data, self._current_search_text)
            if self._current_search_text
            else mod_data
        )
        if self._current_search_text and not displayed_mods:
            self._show_empty_state(
                _('No mods match "{}"').format(self._current_search_text),
                keep_buttons=True,
            )
            return
        self._table_builder.populate_with_data(
            displayed_mods,
            update_model=not bool(self._current_search_text),
        )
        self._all_mods = list(mod_data)
        # ``populate_with_data`` only fills the rows; the empty/loading
        # container must be hidden here so the new data is actually
        # visible to the user.
        self._show_table_view()
        self._compute_and_display_summary()
        self.mods_status_changed.emit()
        logger.debug(
            "Refresh completed (reason=%s, force=%s, mods=%d)",
            reason,
            force_refresh,
            len(mod_data),
        )

    def _on_theme_changed(self) -> None:
        """Handle theme change events."""
        self._palette = current_palette()
        self.mod_info_manager._palette = self._palette
        self._init_theme_colors()
        self._update_empty_state_colors()
        apply_primary_progress_colors(self.progress_bar)
        self._progress_handlers.restyle_progress_widgets()
        # If the table is already populated with full mod metadata, re-render
        # it with the new theme. Skip if using fallback data (different schema).
        if self._current_mods and "mod_name" in self._current_mods[0]:
            self._table_builder.populate_with_data(self._current_mods)
        self._compute_and_display_summary()

    def _compute_and_display_summary(self) -> None:
        """Compute and display the pre-launch summary for the selected server.

        Counts are derived from ``_current_mods`` — the same resolved
        statuses shown in the table — so the summary always matches the
        selected server instead of aggregating every favorite.
        """
        mods = self._current_mods
        if not mods:
            self._publish_summary_message("")
            return

        async def _do_compute() -> None:
            try:
                summary = await compute_server_mods_summary(
                    mods,
                    self.mod_metadata_provider,
                )
                msg = build_summary_message(summary)

                def _publish() -> None:
                    # A newer refresh may have replaced ``_current_mods``
                    # while the metadata fetch was in flight; only publish
                    # when this snapshot is still the displayed one.
                    if self._current_mods is mods:
                        self._publish_summary_message(msg)

                marshal_to_gui_thread(_publish)
            except Exception as exc:
                logger.debug("Failed to compute summary: %s", exc)

        task = safe_create_task(_do_compute())
        if task is not None:
            background_tasks.add(task)
            task.add_done_callback(background_tasks.discard)

    def _publish_summary_message(self, msg: str) -> None:
        """Publish the pre-launch summary text (displayed by the main window)."""
        self.summary_message_changed.emit(msg)

    def set_current_cancellation_token(self, token: CancellationToken | None) -> None:
        """Set the token of the running cancellable operation, if any."""
        self._current_cancellation_token = token
        self._sync_cancel_button()

    def _sync_cancel_button(self) -> None:
        """Reflect the cancellable-operation state on the Cancel button."""
        if self._current_cancellation_token is None:
            self._cancellation_requested = False
        active = self._current_cancellation_token is not None
        self.cancel_button.setEnabled(active and not self._cancellation_requested)
        self.cancel_button.setText(
            _("Cancelling...") if self._cancellation_requested else _("Cancel")
        )

    def _on_cancel_clicked(self) -> None:
        """Cancel the operation currently running, if any."""
        token = self._current_cancellation_token
        if token is None:
            return
        token.cancel()
        self._cancellation_requested = True
        self._sync_cancel_button()

    def _on_mod_search_changed(self, text: str) -> None:
        """Filter the mod list by name or ID."""
        self._current_search_text = text.strip().lower()
        if not self._all_mods:
            return
        if not self._current_search_text:
            self._table_builder.populate_with_data(self._all_mods)
            return
        filtered_mods = filter_mods_by_text(self._all_mods, text)
        if not filtered_mods:
            self._show_empty_state(
                _('No mods match "{}"').format(self._current_search_text),
                keep_buttons=True,
            )
            return
        self._table_builder.populate_with_data(filtered_mods, update_model=False)

    def _on_unused_mods_cleaned(self) -> None:
        """Handle unused mods cleaned signal by enqueuing a refresh.

        We enqueue an invalidation first so the next refresh bypasses the
        cache, then the refresh itself. The actor processes them in order.

        The signal is emitted synchronously from the AsyncRuntime background
        thread (inside ``cleanup_unused_mods``). ``QTimer.singleShot`` would
        fire on that thread's event loop — which does not exist — so the
        work is marshalled back to the Qt main thread where the actor and
        qasync loop live.
        """
        marshal_to_gui_thread(self._enqueue_unused_mods_refresh)

    def _enqueue_unused_mods_refresh(self) -> None:
        """Enqueue invalidate + refresh on the Qt main thread."""
        self.request_invalidate(reason="unused_mods_cleaned")
        if self._current_mod_ids:
            self.request_refresh(
                self._current_mod_ids,
                force_refresh=True,
                reason="unused_mods_cleaned",
            )

    def closeEvent(self, a0: QCloseEvent | None) -> None:
        """Disconnect from cache events and stop the actor when destroyed."""
        with contextlib.suppress(TypeError, RuntimeError):
            CacheEvents.unused_mods_cleaned.disconnect(self._on_unused_mods_cleaned)
        if self._actor_task is not None and not self._actor_task.done():
            self._actor_task.cancel()
        super().closeEvent(a0)

    def clear(self) -> None:
        """Clear the mod list and re-sync the action button state.

        ``mods_status_changed`` is emitted in addition to
        ``mod_count_updated`` so the parent panel never keeps a stale action
        button (e.g. "Update Required Mods") once the selection is dropped.
        """
        self._show_empty_state(_("No Server Selected"))
        self._current_mods = []
        self._current_mod_ids = []
        self._all_mods = []
        self.mod_table.setRowCount(0)
        self._publish_summary_message("")
        self.mod_count_updated.emit(0)
        self.mods_status_changed.emit()

    def _mod_timestamp(self, mod: dict[str, Any]) -> int:
        """Safely extract the Workshop update timestamp from mod data."""
        return get_mod_timestamp(mod)

    def _get_mod_status(
        self, _mod_id: str, _mod_info: dict[str, Any]
    ) -> tuple[str, str, str]:
        """Return the display triplet used when mod metadata could not be fetched.

        Fallback rows are treated as ``ModStatus.NOT_INSTALLED``: the table
        sort puts them in the "action needed" group and the install/repair
        helpers return them, so the displayed label, color and tooltip use
        the same wording as the metadata-driven path
        (``ModInfoManager._determine_mod_status_display``) instead of the old
        "Not checked" placeholder, which contradicted both.
        """
        status_text = "\u2717 " + _("Not Installed")
        status_color = self._palette.TEXT_COLOR_RED
        status_tooltip = (
            _("Status: Not Installed") + "\n" + _("This mod is not installed locally")
        )
        return status_text, status_color, status_tooltip

    def _get_mod_info(self, mod_id: str) -> dict[str, Any]:
        """Get mod information from metadata provider."""
        return {"workshop_id": mod_id, "name": _("Mod {}").format(mod_id)}

    def _refresh_mod_list_after_operation(self) -> None:
        """Refresh the mod list after an external operation completes.

        Enqueues a refresh via the actor. The actor is the single writer,
        so concurrent calls to this method (from install/cleanup/etc.
        handlers) are naturally serialised — no race, no orphan windows.
        """
        if not self._current_mod_ids:
            return
        self.request_invalidate(reason="operation_completed")
        self.request_refresh(
            self._current_mod_ids,
            force_refresh=True,
            reason="operation_completed",
        )

    def _show_no_updates_message(self) -> None:
        """Show message box for no updates needed."""
        self._progress_handlers.show_no_updates_message()

    def _on_worker_error(self, error_message: str) -> None:
        """Handle worker errors."""
        self.progress_bar.setVisible(False)
        self._show_message_box(
            QMessageBox.Icon.Critical,
            _("Error"),
            _("An error occurred: {}").format(error_message),
        )

    async def _fetch_preview_images(self, mod_data: list[dict[str, Any]]) -> None:
        """Fetch preview images for the given mods."""
        await self._table_builder.fetch_preview_images(mod_data)

    async def _fetch_single_image_with_session(
        self, mod: dict[str, Any], session: Any
    ) -> None:
        """Fetch a single preview image using the given session."""
        await self._table_builder._fetch_single_image_with_session(mod, session)

    def _is_valid_preview_url(self, url: str) -> bool:
        """Return True when the given URL is a valid preview URL."""
        return ModTableBuilder.is_valid_preview_url(url)

    def _populate_table_with_data(self, mod_data: list[dict[str, Any]]) -> None:
        """Populate the table with the given mod data."""
        self._table_builder.populate_with_data(mod_data)

    def _populate_table(self, mod_ids: list[str]) -> None:
        """Populate the table with fallback data for the given mod IDs."""
        self._table_builder.populate_fallback(mod_ids)

    def _get_repair_candidates(self) -> list[dict[str, Any]]:
        """Return the mods eligible for repair."""
        return self._mod_operations.get_repair_candidates()

    def _get_missing_mods(self) -> list[dict[str, Any]]:
        """Return the currently missing mods."""
        return self._mod_operations.get_missing_mods()

    def _on_repair_recent_mods(self) -> None:
        """Trigger the repair of recently updated mods."""
        self._mod_operations.handle_repair_recent_mods()

    def _on_refresh_mods(self) -> None:
        """Trigger a manual refresh of the mod list.

        Enqueued even while another refresh runs: the actor serialises
        events, so the manual request replays after the current fetch
        instead of being silently dropped.
        """
        if self._current_mod_ids:
            self.request_refresh(
                self._current_mod_ids, force_refresh=True, reason="manual_refresh"
            )

    def setup_repair_progress(self, mod_ids: list[str]) -> None:
        """Initialize the repair progress display for the given mods."""
        self._mod_operations.setup_repair_progress(mod_ids)

    async def _async_repair_mods(
        self,
        mod_ids: list[str],
        cancellation_token: CancellationToken | None = None,
    ) -> None:
        """Repair the given mods asynchronously."""
        await self._mod_operations.async_repair_mods(mod_ids, cancellation_token)

    def _on_delete_mod(self, mod_id: str) -> None:
        """Handle the delete request for the given mod."""
        self._mod_operations.handle_delete_mod(mod_id)

    async def _async_delete_mod(self, mod_id: str) -> None:
        """Delete the given mod asynchronously."""
        await self._mod_operations.async_delete_mod(mod_id)

    def _on_install_update_mod(self, mod_id: str) -> None:
        """Handle the install/update request for the given mod."""
        self._mod_operations.handle_install_update(mod_id)

    async def _async_install_update_mod(
        self, mod_id: str, cancellation_token: CancellationToken | None = None
    ) -> None:
        """Install or update the given mod asynchronously."""
        await self._mod_operations.async_install_update(mod_id, cancellation_token)

    async def _async_on_controller_update_finished(
        self,
        result: ModOperationResult,
        requested_mod_ids: list[str] | None = None,
    ) -> None:
        """Handle controller update completion asynchronously."""
        await self._progress_handlers.async_controller_update_finished(
            result, requested_mod_ids=requested_mod_ids
        )

    def _show_completion_message(self, success: bool, message: str) -> None:
        """Display the operation completion message."""
        self._progress_handlers._show_completion_message_guarded(success, message)

    def get_mod_status(self) -> str:
        """Determine the overall mod status for the current server.

        Delegates computation to the core mod-state service. The worst action
        among all current mods wins: ``install`` > ``update`` > ``ready``.

        Returns:
            "install" if any mod requires installation,
            "update" if any mod requires an update,
            "install_and_update" if both are needed,
            "ready" otherwise.

        """
        return compute_overall_mod_status(self._current_mods)

    def has_version_warnings(self) -> bool:
        """Return ``True`` if at least one current mod has a version warning."""
        return has_version_warnings(self._current_mods)

    def get_mods_needing_install(self) -> list[str]:
        """Return mod IDs that are not installed."""
        return get_mods_needing(self._current_mods, ModStatus.NOT_INSTALLED.value)

    @property
    def has_current_mods(self) -> bool:
        """Return ``True`` when rows are loaded for the selected server."""
        return bool(self._current_mods)

    def get_mods_needing_update(self) -> list[str]:
        """Return mod IDs that need update."""
        return get_mods_needing(self._current_mods, ModStatus.NEEDS_UPDATE.value)

    def update_theme(self) -> None:
        """Update widget styling when theme changes."""
        self._on_theme_changed()
