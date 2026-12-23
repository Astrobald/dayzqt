"""ACF removal state machine - extracted from acf_management_handler.

``AcfRemovalState`` drives the asynchronous ACF entry removal pipeline:
each step submits a coroutine to ``AsyncRuntime`` and chains the next
step from the ``Future`` done callback, marshalling results back to the
GUI thread through the ``advance``/``failed`` signals.
"""

from __future__ import annotations

import asyncio
from collections.abc import Callable, Coroutine
from concurrent.futures import Future
from typing import TYPE_CHECKING, Any

from PyQt6.QtCore import QObject
from PyQt6.QtCore import pyqtSignal as Signal

from core.i18n import _
from core.utils.async_helpers import FutureCancelledError, unwrap_future_result
from core.utils.safe_logging import get_safe_logger
from gui.common.dialog_factory import DialogFactory

if TYPE_CHECKING:
    from gui.main.main_window_operations.acf_management_handler import (
        AcfManagementHandler,
    )

logger = get_safe_logger(__name__)


class AcfRemovalState(QObject):  # pyright: ignore[reportUnusedClass]
    """Drive the ACF removal pipeline without blocking the Qt thread.

    Each step submits a coroutine to ``AsyncRuntime`` and chains the next
    step from the ``Future`` done callback. Results are marshalled back to
    the GUI thread through the ``advance``/``failed`` signals (queued
    delivery), so no ``.result()`` ever blocks the UI.
    """

    advance = Signal(str, object)
    failed = Signal(str)

    def __init__(self, handler: AcfManagementHandler, parent: Any, mod_id: str) -> None:
        """Initialize the removal state for one mod ID."""
        super().__init__()
        self._handler = handler
        self.parent_widget = parent
        self.mod_id = mod_id
        self.is_required = False
        self.mod_name = mod_id
        self._pending_is_required = False
        self._finished = False
        self.advance.connect(self._on_advance)
        self.failed.connect(self._on_failed)

    # -- pipeline -----------------------------------------------------

    def start(self) -> None:
        """Submit the first step (required-mod check)."""
        service = self._handler._mod_business_logic_service
        if service is None:
            self._submit_name_step(False)
            return
        self._submit(self._required_factory(service), self._on_required_done)

    def _submit(
        self,
        factory: Callable[[], Coroutine[Any, Any, Any]],
        on_done: Callable[[Future[Any]], None],
    ) -> None:
        """Submit a coroutine factory and chain its completion callback."""
        try:
            future: Future[Any] = self._handler._async_runtime.submit_coroutine(factory)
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
            raise RuntimeError("removal step cancelled") from e

    # -- step factories (executed inside the AsyncRuntime loop) --------

    def _required_factory(
        self, service: Any
    ) -> Callable[[], Coroutine[Any, Any, bool]]:
        mod_id = self.mod_id

        async def _run() -> bool:
            return bool(
                await asyncio.wait_for(
                    service.is_mod_required_by_favorites(mod_id), timeout=5
                )
            )

        return _run

    def _name_factory(self, provider: Any) -> Callable[[], Coroutine[Any, Any, str]]:
        mod_id = self.mod_id

        async def _run() -> str:
            name = await asyncio.wait_for(provider.get_mod_name(mod_id), timeout=5)
            return name or mod_id

        return _run

    def _size_factory(self) -> Callable[[], Coroutine[Any, Any, int | None]]:
        handler = self._handler
        mod_id = self.mod_id

        async def _run() -> int | None:
            return await asyncio.to_thread(handler._remove_folder_size, mod_id)

        return _run

    def _steam_check_factory(
        self, steam: Any
    ) -> Callable[[], Coroutine[Any, Any, bool]]:
        async def _run() -> bool:
            return bool(await asyncio.wait_for(steam.is_steam_running(), timeout=10))

        return _run

    def _dayz_check_factory(
        self,
    ) -> Callable[[], Coroutine[Any, Any, bool]]:
        handler = self._handler

        async def _run() -> bool:
            launcher = handler._launcher_controller
            if launcher is None:
                return False
            return bool(await asyncio.to_thread(launcher.is_dayz_running))

        return _run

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

    def _unsubscribe_factory(
        self, client: Any
    ) -> Callable[[], Coroutine[Any, Any, Any]]:
        mod_id = self.mod_id

        async def _run() -> Any:
            try:
                report = await asyncio.wait_for(
                    client.unsubscribe_mods([mod_id]), timeout=30
                )
            except Exception as e:  # pylint: disable=broad-exception-caught
                logger.warning("Could not unsubscribe mod %s from Steam: %s", mod_id, e)
                return None
            if isinstance(report, dict) and report.get("unsubscribed"):
                logger.info("Unsubscribed mod %s from Steam", mod_id)
            else:
                logger.warning(
                    "Mod %s was not unsubscribed from Steam; "
                    "it may be re-downloaded",
                    mod_id,
                )
            return report

        return _run

    def _facade_delete_factory(
        self, facade: Any
    ) -> Callable[[], Coroutine[Any, Any, Any]]:
        mod_id = self.mod_id

        async def _run() -> Any:
            return await asyncio.wait_for(facade.delete_mod_folder(mod_id), timeout=30)

        return _run

    def _direct_factory(
        self,
    ) -> Callable[[], Coroutine[Any, Any, tuple[bool, bool, str | None]]]:
        handler = self._handler
        mod_id = self.mod_id

        async def _run() -> tuple[bool, bool, str | None]:
            acf_manager = handler._acf_manager
            steam = handler._steam_integration_service
            if acf_manager is None or steam is None:
                raise RuntimeError(
                    "acf_manager and steam_integration_service "
                    "must be provided for ACF removal"
                )
            if (
                handler._mod_business_logic_service is None
                or handler._mod_metadata_provider is None
            ):
                raise RuntimeError(
                    "mod_business_logic_service and mod_metadata_provider "
                    "must be provided for ACF removal"
                )
            try:
                library_paths = await asyncio.wait_for(
                    steam.get_steam_library_paths(), timeout=10
                )
                folder_deleted = await asyncio.wait_for(
                    asyncio.to_thread(
                        handler._delete_mod_folders, library_paths, mod_id
                    ),
                    timeout=30,
                )
                remove_ok = await asyncio.wait_for(
                    asyncio.to_thread(
                        acf_manager.remove_mods_from_acf_only,
                        [mod_id],
                        library_paths,
                    ),
                    timeout=30,
                )
                return remove_ok, folder_deleted, None
            except TimeoutError:
                return False, False, _("ACF removal timed out")
            except (OSError, PermissionError, FileNotFoundError) as e:
                return False, False, str(e)

        return _run

    # -- future callbacks (run on the AsyncRuntime thread) ------------

    def _on_required_done(self, future: Future[Any]) -> None:
        """Chain the mod-name fetch after the required check."""
        try:
            is_required = bool(self._unwrap(future))
        except Exception as e:  # pylint: disable=broad-exception-caught
            logger.warning("Failed to check mod requirement for %s: %s", self.mod_id, e)
            is_required = False
        self._submit_name_step(is_required)

    def _submit_name_step(self, is_required: bool) -> None:
        provider = self._handler._mod_metadata_provider
        if provider is None:
            self.advance.emit("info", (is_required, self.mod_id))
            return
        self._pending_is_required = is_required
        self._submit(self._name_factory(provider), self._on_name_done)

    def _on_name_done(self, future: Future[Any]) -> None:
        """Emit the gathered mod info to the GUI thread."""
        try:
            name = self._unwrap(future) or self.mod_id
        except Exception as e:  # pylint: disable=broad-exception-caught
            logger.warning("Failed to fetch mod name for %s: %s", self.mod_id, e)
            name = self.mod_id
        self.advance.emit("info", (self._pending_is_required, name))

    def _on_size_done(self, future: Future[Any]) -> None:
        """Emit the measured folder size (None when unavailable)."""
        try:
            size = self._unwrap(future)
        except Exception as e:  # pylint: disable=broad-exception-caught
            logger.debug("Could not measure mod folder size: %s", e)
            size = None
        self.advance.emit("size", size)

    def _on_steam_check_done(self, future: Future[Any]) -> None:
        """Emit the Steam state; a failed check proceeds like 'not running'."""
        try:
            running = bool(self._unwrap(future))
        except Exception as e:  # pylint: disable=broad-exception-caught
            logger.warning("Could not check whether Steam is running: %s", e)
            running = False
        self.advance.emit("steam_state", running)

    def _on_dayz_check_done(self, future: Future[Any]) -> None:
        """Emit the DayZ running state; a failed check proceeds as 'not running'."""
        try:
            running = bool(self._unwrap(future))
        except Exception as e:  # pylint: disable=broad-exception-caught
            logger.warning("Could not check whether DayZ is running: %s", e)
            running = False
        self.advance.emit("dayz_state", running)

    def _on_shutdown_done(self, future: Future[Any]) -> None:
        """Emit whether Steam was successfully closed."""
        try:
            stopped = bool(self._unwrap(future))
        except Exception:  # pylint: disable=broad-exception-caught
            stopped = False
        self.advance.emit("steam_shutdown", stopped)

    def _on_unsub_done(self, future: Future[Any]) -> None:
        """Proceed to the deletion step after the Steam unsubscription.

        The factory swallows Steam API errors into its report dict, so a
        refused unsubscribe arrives as a *successful* future whose report
        lacks this mod under ``unsubscribed`` — the dominant failure mode.
        Inspect the report (failed/skipped detail when present) so the GUI
        thread can warn the user instead of staying silent; deletion still
        proceeds either way.
        """
        try:
            report = self._unwrap(future)
        except Exception as e:  # pylint: disable=broad-exception-caught
            logger.warning(
                "Could not unsubscribe mod %s from Steam: %s", self.mod_id, e
            )
            error: str | None = str(e) or type(e).__name__
        else:
            error = None
            if not (
                isinstance(report, dict)
                and self.mod_id in (report.get("unsubscribed") or [])
            ):
                detail = "not confirmed by Steam API"
                if isinstance(report, dict):
                    failed = report.get("failed")
                    skipped = report.get("skipped")
                    if isinstance(failed, dict) and self.mod_id in failed:
                        detail = str(failed[self.mod_id])
                    elif isinstance(skipped, (list, tuple, set)) and (
                        self.mod_id in skipped
                    ):
                        detail = "skipped by Steam API"
                logger.warning(
                    "Steam unsubscribe not confirmed for mod %s: %s",
                    self.mod_id,
                    detail,
                )
                error = detail
        self.advance.emit("unsubscribed", error)

    def _on_facade_done(self, future: Future[Any]) -> None:
        """Finish on complete facade deletion, else fall back to direct path."""
        try:
            result = self._unwrap(future)
        except Exception as e:  # pylint: disable=broad-exception-caught
            logger.warning(
                "Facade deletion failed for %s, falling back to direct path: %s",
                self.mod_id,
                e,
            )
            self._begin_direct()
            return
        if isinstance(result, tuple) and len(result) == 2 and result[0] and result[1]:
            self.advance.emit("done", (bool(result[0]), bool(result[1]), None))
            return
        logger.info(
            "Facade deletion incomplete for %s; removing the ACF entry directly",
            self.mod_id,
        )
        self._begin_direct()

    def _on_direct_done(self, future: Future[Any]) -> None:
        """Emit the direct-path removal result to the GUI thread."""
        try:
            payload = self._unwrap(future)
        except Exception as e:  # pylint: disable=broad-exception-caught
            self._emit_failed(str(e))
            return
        self.advance.emit("done", payload)

    # -- GUI-thread steps ----------------------------------------------

    def _on_advance(self, step: str, payload: Any) -> None:
        """Dispatch a completed step (runs on the GUI thread)."""
        if self._finished:
            return
        if step == "info":
            self.is_required, self.mod_name = payload
            if self.is_required:
                self._confirm_and_continue(folder_size=None)
            else:
                self._submit(self._size_factory(), self._on_size_done)
        elif step == "size":
            self._confirm_and_continue(folder_size=payload)
        elif step == "steam_state":
            self._on_steam_state(payload)
        elif step == "dayz_state":
            self._on_dayz_state(payload)
        elif step == "steam_shutdown":
            self._on_shutdown_result(payload)
        elif step == "unsubscribed":
            if payload:
                self._handler._append_log(
                    _(
                        "\u26a0\ufe0f Could not unsubscribe mod {} from Steam: {} "
                        "(Steam may restore its ACF entry on next launch.)"
                    ).format(self.mod_id, payload)
                )
            self._begin_delete()
        elif step == "done":
            self._finish(payload)

    def _confirm_and_continue(self, folder_size: int | None) -> None:
        """Show the confirmation dialog, then check Steam state."""
        if self._handler._remove_confirm(
            self.parent_widget,
            self.mod_id,
            self.mod_name,
            self.is_required,
            folder_size,
        ):
            self._start_steam_check()
        else:
            self._abort()

    def _start_steam_check(self) -> None:
        """Submit the Steam-running check."""
        steam = self._handler._steam_integration_service
        if steam is None:
            self._begin_execute()
            return
        self._submit(self._steam_check_factory(steam), self._on_steam_check_done)

    def _on_steam_state(self, running: bool) -> None:
        """Handle the Steam state once known (GUI thread)."""
        if not running:
            self._begin_execute()
            return
        # Defer the blocking process check to the AsyncRuntime loop.
        self._submit(self._dayz_check_factory(), self._on_dayz_check_done)

    def _on_dayz_state(self, dayz_running: bool) -> None:
        """Continue the Steam-running prompt once the DayZ check resolves."""
        decision = self._handler._steam_running_decision(
            self.parent_widget, dayz_running=dayz_running
        )
        if decision == "shutdown":
            steam = self._handler._steam_integration_service
            self._submit(self._shutdown_factory(steam), self._on_shutdown_done)
        else:
            self._abort()

    def _on_shutdown_result(self, stopped: bool) -> None:
        """Proceed when Steam closed, warn and abort otherwise."""
        if stopped:
            logger.info("Steam closed, proceeding with the ACF entry removal")
            self._begin_execute()
            return
        DialogFactory.warning(
            self.parent_widget,
            self._handler._theme_manager,
            self._handler._preferences_controller,
            _("Steam Still Running"),
            _("Steam could not be closed. Close it manually, then retry."),
        )
        self._abort()

    def _begin_execute(self) -> None:
        """Start the removal: Steam unsubscribe first, then deletion."""
        client = self._handler._remove_get_workshop_client()
        if client is None:
            self._begin_delete()
            return
        self._submit(self._unsubscribe_factory(client), self._on_unsub_done)

    def _begin_delete(self) -> None:
        """Choose the facade or direct deletion path."""
        facade = self._handler._mod_management_facade
        if facade is not None:
            self._submit(self._facade_delete_factory(facade), self._on_facade_done)
        else:
            self._begin_direct()

    def _begin_direct(self) -> None:
        """Submit the direct ACFManager deletion path."""
        self._submit(self._direct_factory(), self._on_direct_done)

    def _finish(self, payload: tuple[bool, bool, str | None]) -> None:
        """Show the removal result and release the lock (GUI thread)."""
        remove_ok, folder_deleted, folder_error = payload
        if folder_error:
            self._handler._append_log(
                _("\u26a0\ufe0f Could not delete mod folder for {}: {}").format(
                    self.mod_id, folder_error
                )
            )
        self._handler._remove_show_result(
            self.parent_widget, self.mod_id, self.mod_name, remove_ok, folder_deleted
        )
        self._release_lock()
        self._finished = True
        self._handler._removal_state = None

    def _abort(self) -> None:
        """Release the lock after a user-declined step."""
        self._release_lock()
        self._finished = True
        self._handler._removal_state = None

    def _release_lock(self) -> None:
        """Release the remove_acf lock when still held."""
        lock = self._handler._mod_lock_service
        if lock.is_operation_in_progress():
            lock.release_operation_lock("remove_acf")

    def _emit_failed(self, message: str) -> None:
        """Marshal a pipeline failure to the GUI thread."""
        self.failed.emit(message)

    def _on_failed(self, message: str) -> None:
        """Show the failure dialog and release the lock (GUI thread)."""
        if self._finished:
            return
        logger.error("Failed to remove ACF entry: %s", message)
        self._handler._append_log(
            _("\u274c Failed to remove ACF entry: {}").format(message)
        )
        DialogFactory.critical(
            self.parent_widget,
            self._handler._theme_manager,
            self._handler._preferences_controller,
            _("Error"),
            _("Failed to remove mod from ACF file: {}").format(message),
        )
        self._release_lock()
        self._finished = True
        self._handler._removal_state = None
