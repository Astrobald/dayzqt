"""ACF repair state machine.

``AcfRepairState`` drives the automatic ACF repair pipeline without
blocking the Qt thread: it computes which ACF entries are ghost mods
(installed, missing from disk, and not required by favorite servers,
dependencies excluded), asks for confirmation, closes Steam if needed,
then removes the entries from the ACF files only.
"""

from __future__ import annotations

import asyncio
from collections.abc import Callable, Coroutine
from concurrent.futures import Future
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from PyQt6.QtCore import QObject
from PyQt6.QtCore import pyqtSignal as Signal
from PyQt6.QtWidgets import QMessageBox

from core.i18n import _, ngettext
from core.utils.async_helpers import FutureCancelledError, unwrap_future_result
from core.utils.safe_logging import get_safe_logger
from gui.common.dialog_factory import DialogFactory

logger = get_safe_logger(__name__)


@dataclass
class _PrepareResult:
    """Outcome of the ghost-mod computation step."""

    to_remove: list[str] = field(default_factory=list)
    installed_count: int = 0
    required_count: int = 0
    steam_running: bool = False
    dayz_running: bool = False
    no_favorites: bool = False
    incomplete: bool = False
    error: str | None = None


@dataclass
class _ExecuteResult:
    """Outcome of the ACF removal step."""

    report: Any = None
    unsubscribed: int = 0
    unsubscribe_failed: int = 0
    unsubscribe_skipped: int = 0


class AcfRepairState(QObject):  # pyright: ignore[reportUnusedClass]
    """Drive the ACF repair pipeline without blocking the Qt thread."""

    advance = Signal(str, object)
    failed = Signal(str)

    def __init__(
        self,
        parent: Any,
        acf_manager: Any,
        mod_business_logic_service: Any,
        steam_integration_service: Any | None,
        launcher_controller: Any | None,
        async_runtime: Any,
        mod_lock_service: Any,
        append_log: Callable[[str], None],
        theme_manager: Any | None,
        preferences_controller: Any | None,
        get_workshop_client: Callable[[], Any] | None = None,
        on_finished: Callable[[], None] | None = None,
    ) -> None:
        """Initialize the repair state with its own dependencies.

        The state no longer reaches into the handler's private attributes;
        every service it needs is injected explicitly.
        """
        super().__init__()
        self.parent_widget = parent
        self._acf_manager = acf_manager
        self._mod_business_logic_service = mod_business_logic_service
        self._steam_integration_service = steam_integration_service
        self._launcher_controller = launcher_controller
        self._async_runtime = async_runtime
        self._mod_lock_service = mod_lock_service
        self._append_log = append_log
        self._theme_manager = theme_manager
        self._preferences_controller = preferences_controller
        self._get_workshop_client = get_workshop_client
        self._on_finished = on_finished
        self._finished = False
        self._to_remove: list[str] = []
        self.advance.connect(self._on_advance)
        self.failed.connect(self._on_failed)

    # -- pipeline -----------------------------------------------------

    def start(self) -> None:
        """Submit the ghost-mod computation step."""
        self._submit(self._prepare_factory(), self._on_prepare_done)

    def _submit(
        self,
        factory: Callable[[], Coroutine[Any, Any, Any]],
        on_done: Callable[[Future[Any]], None],
    ) -> None:
        """Submit a coroutine factory and chain its completion callback."""
        try:
            future: Future[Any] = self._async_runtime.submit_coroutine(factory)
        except Exception as e:  # pylint: disable=broad-exception-caught
            self._emit_failed(_("AsyncRuntime not available: {}").format(e))
            return
        future.add_done_callback(on_done)

    @staticmethod
    def _unwrap(future: Future[Any]) -> Any:
        """Return the future result, raising on cancellation or error."""
        try:
            return unwrap_future_result(future)
        except FutureCancelledError as e:
            raise RuntimeError("repair step cancelled") from e

    # -- step factories (executed inside the AsyncRuntime loop) --------

    def _prepare_factory(self) -> Callable[[], Coroutine[Any, Any, _PrepareResult]]:
        acf_manager = self._acf_manager
        logic = self._mod_business_logic_service

        async def _run() -> _PrepareResult:
            if acf_manager is None:
                return _PrepareResult(error=_("ACF manager is not available"))
            if logic is None:
                return _PrepareResult(
                    error=_("Mod business logic service is not available")
                )

            installed = await asyncio.to_thread(acf_manager.get_installed_mod_ids)
            report = await logic.get_required_mods_report()

            if not report.total_servers:
                return _PrepareResult(installed_count=len(installed), no_favorites=True)
            if not report.is_complete:
                return _PrepareResult(installed_count=len(installed), incomplete=True)

            required = set(report.mod_ids)
            candidates = installed - required

            steam_running = False
            steam = self._steam_integration_service
            if steam is not None:
                try:
                    steam_running = bool(
                        await asyncio.wait_for(steam.is_steam_running(), timeout=10)
                    )
                except Exception as e:  # pylint: disable=broad-exception-caught
                    logger.warning("Could not check whether Steam is running: %s", e)
                    steam_running = False

            try:
                to_remove = await self._filter_disk_present(candidates)
            except RuntimeError as e:
                return _PrepareResult(
                    installed_count=len(installed),
                    required_count=len(required),
                    error=str(e),
                )

            dayz_running = False
            launcher = self._launcher_controller
            if launcher is not None:
                try:
                    dayz_running = bool(
                        await asyncio.to_thread(launcher.is_dayz_running)
                    )
                except Exception as e:  # pylint: disable=broad-exception-caught
                    logger.warning("Could not check whether DayZ is running: %s", e)
                    dayz_running = False

            return _PrepareResult(
                to_remove=to_remove,
                installed_count=len(installed),
                required_count=len(required),
                steam_running=steam_running,
                dayz_running=dayz_running,
            )

        return _run

    async def _filter_disk_present(self, candidates: set[str]) -> list[str]:
        """Drop candidates whose mod folder still exists on disk.

        Only ACF entries of mods missing from disk are repairable ghosts:
        removing the entry of a mod whose files are present would leave
        Steam tracking an installation that no longer matches the disk.

        Args:
            candidates: Mod IDs installed in the ACF but not required.

        Returns:
            Sorted list of candidate IDs absent from every library.

        """
        if not candidates:
            return []
        acf_manager = self._acf_manager
        steam = self._steam_integration_service
        if steam is None:
            steam = getattr(acf_manager, "steam_integration", None)
        if acf_manager is None or steam is None:
            raise RuntimeError(
                _(
                    "Cannot check mod folders on disk: Steam integration "
                    "is unavailable"
                )
            )
        try:
            library_paths = await asyncio.wait_for(
                steam.get_steam_library_paths(), timeout=10
            )
        except Exception as e:  # pylint: disable=broad-exception-caught
            logger.warning("Could not get Steam library paths: %s", e)
            raise RuntimeError(_("Could not inspect the Steam workshop folders")) from e
        on_disk = await asyncio.to_thread(
            acf_manager.get_mods_on_disk,
            sorted(candidates),
            [Path(p) for p in library_paths],
        )
        kept = candidates - on_disk
        if on_disk:
            logger.info(
                "Keeping %d ACF entries for mods still present on disk",
                len(on_disk),
            )
        return sorted(kept)

    def _shutdown_factory(self, steam: Any) -> Callable[[], Coroutine[Any, Any, bool]]:
        async def _run() -> bool:
            try:
                return bool(
                    await asyncio.wait_for(steam.shutdown_steam_client(), timeout=60)
                )
            except Exception as e:  # pylint: disable=broad-exception-caught
                logger.error("Could not close Steam: %s", e)
                return False

        return _run

    def _steam_running_decision(
        self, parent: Any, dayz_running: bool | None = None
    ) -> str:
        """Handle the Steam-running prompt before an ACF repair.

        Args:
            parent: Parent widget for dialogs.
            dayz_running: Precomputed DayZ process state.

        Returns:
            ``"shutdown"`` when the user agreed to close Steam,
            ``"abort"`` when the repair must stop.

        """
        launcher = self._launcher_controller
        if dayz_running is None:
            dayz_running = launcher is not None and launcher.is_dayz_running()
        if dayz_running:
            DialogFactory.warning(
                parent,
                self._theme_manager,
                self._preferences_controller,
                _("DayZ Is Running"),
                _("DayZ is running. Quit DayZ before repairing the ACF file."),
            )
            return "abort"

        reply = DialogFactory.question(
            parent,
            self._theme_manager,
            self._preferences_controller,
            _("Steam Is Running"),
            _(
                "Steam is running. It will overwrite the ACF change on exit.\n\n"
                "Close Steam now to complete the repair?"
            ),
        )
        if reply != int(QMessageBox.StandardButton.Yes):
            return "abort"

        logger.info("Closing Steam to complete the ACF repair...")
        return "shutdown"

    def _execute_factory(
        self, to_remove: list[str]
    ) -> Callable[[], Coroutine[Any, Any, _ExecuteResult]]:
        acf_manager = self._acf_manager
        get_workshop_client = self._get_workshop_client

        async def _run() -> _ExecuteResult:
            if acf_manager is None:
                raise RuntimeError("ACF manager is not available")

            unsubscribed = 0
            unsubscribe_failed = 0
            unsubscribe_skipped = 0
            client = get_workshop_client() if get_workshop_client else None
            if client is not None:
                try:
                    unsub_report = await asyncio.wait_for(
                        client.unsubscribe_mods(list(to_remove)), timeout=30
                    )
                except Exception as e:  # pylint: disable=broad-exception-caught
                    logger.warning("Could not unsubscribe ghost mods from Steam: %s", e)
                    unsubscribe_failed = len(to_remove)
                else:
                    if isinstance(unsub_report, dict):
                        unsubscribed = len(unsub_report.get("unsubscribed") or [])
                        unsubscribe_failed = len(unsub_report.get("failed") or {})
                        unsubscribe_skipped = len(unsub_report.get("skipped") or [])
                    if unsubscribe_failed or unsubscribe_skipped:
                        logger.warning(
                            "Steam unsubscribe incomplete for ghost mods: "
                            "%d unsubscribed, %d failed, %d skipped",
                            unsubscribed,
                            unsubscribe_failed,
                            unsubscribe_skipped,
                        )

            report = await asyncio.to_thread(acf_manager.repair_acf_file, to_remove)

            return _ExecuteResult(
                report=report,
                unsubscribed=unsubscribed,
                unsubscribe_failed=unsubscribe_failed,
                unsubscribe_skipped=unsubscribe_skipped,
            )

        return _run

    # -- future callbacks (run on the AsyncRuntime thread) ------------

    def _on_prepare_done(self, future: Future[Any]) -> None:
        try:
            result = self._unwrap(future)
        except Exception as e:  # pylint: disable=broad-exception-caught
            self._emit_failed(str(e))
            return
        self.advance.emit("prepared", result)

    def _on_shutdown_done(self, future: Future[Any]) -> None:
        try:
            stopped = bool(self._unwrap(future))
        except Exception:  # pylint: disable=broad-exception-caught
            stopped = False
        self.advance.emit("steam_shutdown", stopped)

    def _on_execute_done(self, future: Future[Any]) -> None:
        try:
            report = self._unwrap(future)
        except Exception as e:  # pylint: disable=broad-exception-caught
            self._emit_failed(str(e))
            return
        self.advance.emit("done", report)

    # -- GUI-thread steps ----------------------------------------------

    def _on_advance(self, step: str, payload: Any) -> None:
        """Dispatch a completed step (runs on the GUI thread)."""
        if self._finished:
            return
        if step == "prepared":
            self._on_prepared(payload)
        elif step == "steam_shutdown":
            self._on_steam_shutdown(payload)
        elif step == "done":
            self._finish(payload)

    def _on_prepared(self, result: _PrepareResult) -> None:
        """Handle the ghost-mod computation result (GUI thread)."""
        if result.error:
            self._emit_failed(result.error)
            return
        if result.no_favorites:
            DialogFactory.information(
                self.parent_widget,
                self._theme_manager,
                self._preferences_controller,
                _("Repair ACF File"),
                _(
                    "No favorite servers are configured, so no mod can be "
                    "identified as a ghost. Add favorite servers first."
                ),
            )
            self._abort()
            return
        if result.incomplete:
            DialogFactory.warning(
                self.parent_widget,
                self._theme_manager,
                self._preferences_controller,
                _("Repair ACF File"),
                _(
                    "Some favorite servers could not be resolved. Their mods "
                    "are not counted as required, so the ACF was left untouched."
                ),
            )
            self._abort()
            return
        if not result.to_remove:
            DialogFactory.information(
                self.parent_widget,
                self._theme_manager,
                self._preferences_controller,
                _("Repair ACF File"),
                _("The ACF file is already clean: no ghost entries found."),
            )
            self._abort()
            return

        if result.dayz_running:
            DialogFactory.warning(
                self.parent_widget,
                self._theme_manager,
                self._preferences_controller,
                _("DayZ Is Running"),
                _("DayZ is running. Quit DayZ before repairing the ACF file."),
            )
            self._abort()
            return

        reply = DialogFactory.question(
            self.parent_widget,
            self._theme_manager,
            self._preferences_controller,
            _("Repair ACF File"),
            _(
                "{} ghost entries (mods missing from disk and not required "
                "by your favorite servers) will be removed from the ACF "
                "file. Dependencies of required mods are preserved.\n\n"
                "Continue?"
            ).format(len(result.to_remove)),
        )
        if reply != int(QMessageBox.StandardButton.Yes):
            self._abort()
            return

        if result.steam_running:
            decision = self._steam_running_decision(
                self.parent_widget, dayz_running=False
            )
            if decision == "shutdown":
                self._to_remove = list(result.to_remove)
                steam = self._steam_integration_service
                self._submit(self._shutdown_factory(steam), self._on_shutdown_done)
            else:
                self._abort()
            return

        self._begin_execute(result.to_remove)

    def _on_steam_shutdown(self, stopped: bool) -> None:
        """Proceed when Steam closed, warn and abort otherwise."""
        if stopped:
            logger.info("Steam closed, proceeding with the ACF repair")
            self._begin_execute(self._to_remove)
            return
        DialogFactory.warning(
            self.parent_widget,
            self._theme_manager,
            self._preferences_controller,
            _("Steam Still Running"),
            _("Steam could not be closed. Close it manually, then retry."),
        )
        self._abort()

    def _begin_execute(self, to_remove: list[str]) -> None:
        """Submit the ACF repair step."""
        self._to_remove = to_remove
        self._submit(self._execute_factory(to_remove), self._on_execute_done)

    def _finish(self, result: _ExecuteResult) -> None:
        """Show the repair result and release the lock (GUI thread)."""
        report = result.report
        removed = list(getattr(report, "removed_mod_ids", []) or [])
        ok = bool(getattr(report, "ok", False))
        error = getattr(report, "error", None)
        if ok:
            if removed:
                self._append_log(
                    _("Removed {} ghost entries from ACF file").format(len(removed))
                )
                self._invalidate_installed_mods()
            message = _("Removed {} ghost entries from the ACF file.").format(
                len(removed)
            )
            DialogFactory.information(
                self.parent_widget,
                self._theme_manager,
                self._preferences_controller,
                _("Repair ACF File"),
                message,
            )
            self._warn_unsubscribed(result)
        else:
            DialogFactory.warning(
                self.parent_widget,
                self._theme_manager,
                self._preferences_controller,
                _("Repair ACF File"),
                _("ACF repair failed: {}").format(error or _("unknown error")),
            )
        self._release_lock()
        self._finished = True
        if self._on_finished is not None:
            self._on_finished()

    def _invalidate_installed_mods(self) -> None:
        """Bust the installed-mods caches after ACF entries were removed."""
        logic = self._mod_business_logic_service
        if logic is None:
            return
        try:
            logic.invalidate_required_mods_cache()
        except Exception as e:  # pylint: disable=broad-exception-caught
            logger.warning("Could not invalidate required mods cache: %s", e)
        display = getattr(logic, "workshop_display_service", None)
        if display is not None:
            try:
                display.invalidate_installed_mods_cache()
            except Exception as e:  # pylint: disable=broad-exception-caught
                logger.warning("Could not invalidate installed mods cache: %s", e)

    def _warn_unsubscribed(self, result: _ExecuteResult) -> None:
        """Warn when some ghost mods stayed subscribed on Steam."""
        count = result.unsubscribe_failed + result.unsubscribe_skipped
        if not count:
            return
        DialogFactory.warning(
            self.parent_widget,
            self._theme_manager,
            self._preferences_controller,
            _("Repair ACF File"),
            ngettext(
                "{} mod could not be unsubscribed from Steam (missing API "
                "key or API error). Steam may restore its ACF entry on "
                "next launch.",
                "{} mods could not be unsubscribed from Steam (missing API "
                "key or API error). Steam may restore their ACF entries on "
                "next launch.",
                count,
            ).format(count),
        )

    def _abort(self) -> None:
        """Release the lock after a user-declined or skipped step."""
        self._release_lock()
        self._finished = True
        if self._on_finished is not None:
            self._on_finished()

    def _release_lock(self) -> None:
        """Release the repair_acf lock when still held."""
        lock = self._mod_lock_service
        if lock.is_operation_in_progress():
            lock.release_operation_lock("repair_acf")

    def _emit_failed(self, message: str) -> None:
        """Marshal a pipeline failure to the GUI thread."""
        self.failed.emit(message)

    def _on_failed(self, message: str) -> None:
        """Show the failure dialog and release the lock (GUI thread)."""
        if self._finished:
            return
        logger.error("Failed to repair ACF file: %s", message)
        self._append_log(_("Failed to repair ACF file: {}").format(message))
        DialogFactory.critical(
            self.parent_widget,
            self._theme_manager,
            self._preferences_controller,
            _("Error"),
            _("Failed to repair the ACF file: {}").format(message),
        )
        self._release_lock()
        self._finished = True
        if self._on_finished is not None:
            self._on_finished()
