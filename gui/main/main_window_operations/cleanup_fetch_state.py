"""MainWindow operations handlers - extracted from MainWindow for better organization.

This module contains the handler classes that manage specific operations
in the main window, reducing its complexity and improving maintainability.

Classes:
    ModOperationsHandler: Handles mod-related menu actions (force update, clean unused)
    AcfManagementHandler: Handles ACF file management operations
    SettingsApplier: Applies settings changes in real-time
    ServerSourceHandler: Handles server source configuration changes
"""

from __future__ import annotations

from concurrent.futures import Future
from typing import TYPE_CHECKING, Any

from PyQt6.QtCore import QObject

from core.i18n import _
from core.interfaces.infrastructure_interfaces import IAsyncRuntime
from core.utils.safe_logging import get_safe_logger
from gui.main.cleanup_unused_mods_dialog import CleanupFetchSignals

if TYPE_CHECKING:
    from gui.main.main_window_operations.mod_operations_handler import (
        ModOperationsHandler,
    )

logger = get_safe_logger(__name__)


class CleanupFetchState(QObject):  # pyright: ignore[reportUnusedClass]
    """Chain the cleanup fetch off the Qt thread via done callbacks.

    Opens immediately (dialog shows a loading state), then submits
    ``get_installed_mods`` / ``get_required_mods_report`` /
    ``get_workshop_mod_details`` to ``AsyncRuntime``. Each ``Future``
    completion is marshalled back to the Qt thread through
    ``CleanupFetchSignals`` (queued), so no ``.result()`` blocks the UI.
    """

    def __init__(
        self,
        handler: ModOperationsHandler,
        parent: Any,
        retry_count: int,
        facade: Any,
        metadata_provider: Any,
        dialog: Any,
        async_runtime: IAsyncRuntime,
    ) -> None:
        """Initialize the fetch state."""
        super().__init__()
        self._handler = handler
        self.parent_widget = parent
        self.retry_count = retry_count
        self._facade = facade
        self._metadata_provider = metadata_provider
        self.dialog = dialog
        self._async_runtime = async_runtime
        self._cancelled = False
        self._steam_running = False
        self._steam_check_done = (
            getattr(handler, "_steam_integration_service", None) is None
        )
        self._pending_emit: tuple[Any, ...] | None = None
        self.signals = CleanupFetchSignals()
        self.signals.fetch_ready.connect(self._on_fetch_ready)
        self.signals.fetch_failed.connect(self._on_fetch_failed)

    def start_fetch(self) -> None:
        """Submit the installed-mods fetch to AsyncRuntime."""
        try:
            future: Future[set[str]] = self._async_runtime.submit_coroutine(
                self._facade.get_installed_mods()
            )
            future.add_done_callback(self._on_installed_done)
        except RuntimeError as e:
            self._fail(_("AsyncRuntime not available: {}").format(e))
            return
        self._start_steam_check()

    def _start_steam_check(self) -> None:
        """Detect the Steam client state in parallel with the mod scan."""
        steam_integration = self._handler._steam_integration_service
        if steam_integration is None:
            self._steam_check_done = True
            return
        try:
            steam_future: Future[Any] = self._async_runtime.submit_coroutine(
                steam_integration.is_steam_running()
            )
        except RuntimeError as e:
            logger.debug("Steam state check skipped: %s", e)
            self._steam_check_done = True
            return
        steam_future.add_done_callback(self._on_steam_state_done)

    def _on_steam_state_done(self, future: Future[Any]) -> None:
        """Record whether the Steam client was running at fetch time."""
        if self._cancelled:
            return
        try:
            if future.cancelled():
                self._steam_check_done = True
                self._try_emit()
                return
            if future.exception() is not None:
                self._steam_check_done = True
                self._try_emit()
                return
            self._steam_running = bool(future.result())
        except (AttributeError, RuntimeError, OSError, ValueError, TypeError):
            self._steam_running = False
        self._steam_check_done = True
        self._try_emit()

    def cancel(self) -> None:
        """Mark the fetch as cancelled (dialog closed before completion)."""
        self._cancelled = True

    def _on_installed_done(self, future: Future[Any]) -> None:
        """Chain the required-mods report fetch after installed mods."""
        if self._cancelled:
            return
        try:
            if future.cancelled():
                self._fail(_("Mod scan cancelled"))
                return
            exc = future.exception()
            if exc is not None:
                self._fail(str(exc))
                return
            installed = future.result()
        except (AttributeError, RuntimeError, OSError, ValueError, TypeError) as e:
            self._fail(str(e))
            return
        try:
            report_future: Future[Any] = self._async_runtime.submit_coroutine(
                self._facade.get_required_mods_report()
            )
        except RuntimeError as e:
            self._fail(_("AsyncRuntime not available: {}").format(e))
            return
        report_future.add_done_callback(
            lambda report_fut: self._on_report_done(report_fut, installed)
        )

    def _on_report_done(self, report_fut: Future[Any], installed: Any) -> None:
        """Fetch workshop details after the required-mods report."""
        if self._cancelled:
            return
        try:
            if report_fut.cancelled():
                self._fail(_("Mod scan cancelled"))
                return
            report_exc = report_fut.exception()
            if report_exc is not None:
                self._fail(str(report_exc))
                return
            report = report_fut.result()
        except (
            AttributeError,
            RuntimeError,
            OSError,
            ValueError,
            TypeError,
            KeyError,
        ) as e:
            self._fail(str(e))
            return
        self._fetch_details(installed, report)

    def _fetch_details(self, installed: set[str], report: Any) -> None:
        """Fetch workshop details, then marshal the payload to Qt thread."""
        if self._cancelled:
            return
        try:
            required = report.mod_ids
        except AttributeError as e:
            self._fail(str(e))
            return
        unused = installed - required
        if not unused or self._metadata_provider is None:
            self._emit_ready(installed, report, {})
            return
        try:
            details_future: Future[Any] = self._async_runtime.submit_coroutine(
                self._metadata_provider.get_workshop_mod_details(
                    list(unused), force_refresh=False
                )
            )
        except RuntimeError as e:
            self._fail(_("AsyncRuntime not available: {}").format(e))
            return
        details_future.add_done_callback(
            lambda details_fut: self._on_details_done(details_fut, installed, report)
        )

    def _on_details_done(
        self, details_fut: Future[Any], installed: set[str], report: Any
    ) -> None:
        """Marshal workshop details to the Qt thread."""
        if self._cancelled:
            return
        try:
            if details_fut.cancelled():
                self._fail(_("Mod scan cancelled"))
                return
            details_exc = details_fut.exception()
            if details_exc is not None:
                self._fail(str(details_exc))
                return
            details = details_fut.result()
        except (
            AttributeError,
            RuntimeError,
            OSError,
            ValueError,
            TypeError,
            KeyError,
        ) as e:
            self._fail(str(e))
            return
        if not isinstance(details, dict):
            details = {}
        self._emit_ready(installed, report, details)

    def _emit_ready(
        self, installed: set[str], report: Any, details: dict[str, Any]
    ) -> None:
        """Marshal fetch results to the Qt thread.

        ``pyqtSignal.emit`` is thread-safe: cross-thread emissions are
        queued automatically, same-thread emissions are direct.

        Deferred until the Steam-state check has completed so the dialog
        offers the shutdown option based on the real Steam state.
        """
        self._pending_emit = (installed, report, details)
        self._try_emit()

    def _try_emit(self) -> None:
        """Emit the pending fetch result once Steam state is known."""
        if self._cancelled or self._pending_emit is None:
            return
        if not self._steam_check_done:
            return
        installed, report, details = self._pending_emit
        self._pending_emit = None
        self.signals.fetch_ready.emit(
            {
                "installed": installed,
                "report": report,
                "details": details,
                "steam_running": self._steam_running,
            }
        )

    def _fail(self, message: str) -> None:
        """Marshal a fetch failure to the Qt thread."""
        self.signals.fetch_failed.emit(message)

    def _on_fetch_ready(self, payload: dict[str, Any]) -> None:
        """Populate the dialog (runs on the Qt thread)."""
        if self._cancelled:
            return
        installed = payload.get("installed", set())
        report = payload.get("report")
        details = payload.get("details", {})
        steam_running = bool(payload.get("steam_running", False))
        if report is None or not isinstance(installed, set):
            self._on_fetch_failed(_("Invalid fetch result"))
            return
        if not isinstance(details, dict):
            details = {}
        self._handler._finalize_cleanup_fetch(
            self, installed, report, details, steam_running
        )

    def _on_fetch_failed(self, message: str) -> None:
        """Show the fetch error (runs on the Qt thread)."""
        if self._cancelled:
            return
        logger.error("Failed to get unused mods: %s", message)
        self._handler._fail_cleanup_fetch(self, message)
