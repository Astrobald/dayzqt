"""MainWindow operations handlers - extracted from MainWindow for better organization.

This module contains the handler classes that manage specific operations
in the main window, reducing its complexity and improving maintainability.

Classes:
    ConnectivityHandler: Runs connectivity diagnostics and surfaces degraded-state
        feedback (Steam / Workshop / A2S) to the user via themed toasts.
"""

from __future__ import annotations

import asyncio
from collections.abc import Callable, Coroutine
from typing import Any

from core.i18n import _
from core.services.infra.connectivity_diagnostics import (
    ConnectivityDiagnosis,
    ConnectivityDiagnostics,
    ConnectivityIssueType,
    ConnectivityOrigin,
)
from core.utils.safe_logging import get_safe_logger
from gui.common.background_tasks import schedule_and_track
from gui.common.toast_notification import ToastLevel, show_toast

logger = get_safe_logger(__name__)


class ConnectivityHandler:
    """Runs connectivity diagnostics and surfaces degraded-state feedback.

    Encapsulates the diagnostic flow (Steam / Workshop checks) and the
    toast notifications with retry actions, keeping ``MainWindow`` lean.

    Args:
        diagnostics: The :class:`ConnectivityDiagnostics` instance.
        parent: Parent widget used to anchor toasts (typically the main window).

    """

    def __init__(
        self,
        diagnostics: ConnectivityDiagnostics,
        parent: Any,
    ) -> None:
        """Initialize the ConnectivityHandler."""
        self._diagnostics = diagnostics
        self._parent = parent
        self._diagnostics_running = False

    @staticmethod
    def _log_task_failure(task: asyncio.Task[Any]) -> None:
        """Log the exception of a failed background task, if any."""
        if task.cancelled():
            return
        exc = task.exception()
        if exc is not None:
            logger.error(
                "Background connectivity task failed: %s",
                exc,
                exc_info=(type(exc), exc, exc.__traceback__),
            )

    def _schedule(self, coro: Coroutine[Any, Any, Any], name: str) -> None:
        """Schedule ``coro``, closing it when no event loop is running."""
        try:
            task = schedule_and_track(coro, name=name)
        except RuntimeError:
            coro.close()
            logger.debug("No running event loop; skipping %s", name)
            return
        task.add_done_callback(self._log_task_failure)

    def run_diagnostics_and_notify(self) -> None:
        """Run connectivity diagnostics and show detailed toast notifications."""
        if self._diagnostics_running:
            return

        async def _run_diagnostics() -> None:
            try:
                steam_diag, workshop_diag = await asyncio.gather(
                    self._diagnostics.check_steam_connectivity(),
                    self._diagnostics.check_workshop_connectivity(),
                )

                # Show Steam diagnosis
                if steam_diag.issue_type is not ConnectivityIssueType.OK:
                    self.show_diagnostic_toast(steam_diag)

                # Show Workshop diagnosis if different from Steam
                if (
                    workshop_diag.issue_type is not ConnectivityIssueType.OK
                    and workshop_diag.issue_type != steam_diag.issue_type
                ):
                    self.show_diagnostic_toast(workshop_diag)
            except Exception:
                logger.exception("Connectivity diagnostics failed")
            finally:
                self._diagnostics_running = False

        coro = _run_diagnostics()
        self._diagnostics_running = True
        try:
            task = schedule_and_track(coro, name="connectivity_diagnostics")
        except RuntimeError:
            coro.close()
            self._diagnostics_running = False
            logger.debug("No running event loop; skipping connectivity diagnostics")
            return
        task.add_done_callback(self._log_task_failure)

    def show_diagnostic_toast(self, diagnosis: ConnectivityDiagnosis) -> None:
        """Show a toast notification for a connectivity diagnosis with retry action."""
        level_map: dict[ConnectivityIssueType, ToastLevel] = {
            ConnectivityIssueType.STEAM_OFFLINE: ToastLevel.ERROR,
            ConnectivityIssueType.WORKSHOP_RATE_LIMIT: ToastLevel.ERROR,
            ConnectivityIssueType.FIREWALL_BLOCK: ToastLevel.ERROR,
            ConnectivityIssueType.WORKSHOP_UNAVAILABLE: ToastLevel.WARNING,
            ConnectivityIssueType.DNS_FAILURE: ToastLevel.WARNING,
            ConnectivityIssueType.GENERIC_NETWORK: ToastLevel.WARNING,
        }
        toast_level = level_map.get(diagnosis.issue_type, ToastLevel.INFO)
        message = diagnosis.message

        # Create retry callback based on diagnosis
        retry_callback: Callable[[], None] | None = None
        if diagnosis.retry_action:

            def make_retry_callback(diag: ConnectivityDiagnosis) -> Callable[[], None]:
                def _retry() -> None:
                    async def _run_retry() -> None:
                        # Re-run the check matching the diagnosis origin
                        if diag.origin is ConnectivityOrigin.WORKSHOP:
                            new_diag = (
                                await self._diagnostics.check_workshop_connectivity()
                            )
                        else:
                            new_diag = (
                                await self._diagnostics.check_steam_connectivity()
                            )

                        # If resolved, show success toast
                        if new_diag.issue_type is ConnectivityIssueType.OK:
                            show_toast(
                                _("Connection restored"),
                                ToastLevel.SUCCESS,
                                parent=self._parent,
                            )
                        else:
                            # Still failing, show updated diagnosis
                            self.show_diagnostic_toast(new_diag)

                    self._schedule(_run_retry(), name="connectivity_retry")

                return _retry

            retry_callback = make_retry_callback(diagnosis)

        show_toast(
            message,
            toast_level,
            duration_ms=8000,  # Longer duration for diagnostic toasts
            parent=self._parent,
            action_text=diagnosis.retry_action if retry_callback else None,
            action_callback=retry_callback,
        )
