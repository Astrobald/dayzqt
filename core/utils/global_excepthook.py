"""Global exception hooks for DayZQt.

Catches otherwise-silent exceptions from three sources:
    * ``sys.excepthook``  — uncaught exceptions in the main thread
    * ``threading.excepthook`` (Python 3.8+) — uncaught exceptions in workers
    * ``asyncio.loop.set_exception_handler`` — uncaught exceptions in async tasks

Strategy:
    * Always log via :func:`safe_error_log` so paths/keys are sanitized.
    * If a Qt ``QApplication`` is alive and we're on the main thread, surface a
      modal ``QMessageBox`` so the user sees something instead of a frozen UI
      with no feedback. The dialog is non-blocking (we ``.show()`` it and let
      the event loop process it) so the hook itself never raises.
    * Always call the previous hook (so pytest, coverage, etc. still see it).

Public surface:
    * :func:`install_global_excepthooks` — wire everything up
    * :func:`uninstall_global_excepthooks` — restore previous hooks
    * :func:`handle_exception` — shared log + dialog handler
    * :func:`sys_excepthook`, :func:`threading_excepthook`,
      :func:`asyncio_exception_handler` — the installed hooks
    * :func:`format_traceback`, :func:`is_main_thread`,
      :func:`show_user_dialog`, :class:`HookState` — helpers exposed for tests
"""

from __future__ import annotations

import asyncio
import contextlib
import logging
import sys
import threading
import traceback
from collections.abc import Callable
from types import TracebackType
from typing import Any

from core.i18n import _

from .safe_logging import safe_error_log

__all__ = [
    "HookState",
    "asyncio_exception_handler",
    "format_traceback",
    "handle_exception",
    "install_global_excepthooks",
    "is_main_thread",
    "show_user_dialog",
    "sys_excepthook",
    "threading_excepthook",
    "uninstall_global_excepthooks",
]

logger = logging.getLogger("DayZQt.global_excepthook")

# Fallback references for parentless error dialogs: without a parent or a
# kept reference the wrapper is garbage-collected right after show() and the
# user never sees the message.
_orphan_dialogs: list[Any] = []


def format_traceback(
    exc_type: type[BaseException],
    exc_value: BaseException,
    exc_tb: TracebackType | None,
) -> str:
    """Return a sanitized traceback string."""
    try:
        return "".join(traceback.format_exception(exc_type, exc_value, exc_tb))
    except (
        Exception
    ):  # pylint: disable=broad-exception-caught  # Must never raise from the global exception hook
        return f"{exc_type.__name__}: {exc_value}"


def is_main_thread() -> bool:
    """Return True if the current thread is the Qt main thread."""
    return threading.current_thread() is threading.main_thread()


def _drop_orphan_dialog(box: Any) -> None:
    """Release the fallback reference of a closed error dialog."""
    with contextlib.suppress(ValueError):
        _orphan_dialogs.remove(box)


def show_user_dialog(
    title: str,
    message: str,
    details: str,
) -> None:
    """Surface a non-blocking ``QMessageBox`` so the user is informed.

    Uses ``QMessageBox.show()`` instead of ``exec()`` because we are inside an
    exception hook and must never raise. If Qt is not importable / not yet
    initialized, the message is just logged.
    """
    try:
        from PyQt6.QtCore import QCoreApplication, Qt
        from PyQt6.QtWidgets import QApplication, QMessageBox
    except ImportError:  # pragma: no cover — headless test env
        logger.error("[%s] %s\n%s", title, message, details)
        return

    if QCoreApplication.instance() is None:  # pragma: no cover
        logger.error("[%s] %s\n%s", title, message, details)
        return

    if not isinstance(QCoreApplication.instance(), QApplication):
        logger.error("[%s] %s\n%s", title, message, details)
        return

    box = QMessageBox()
    box.setIcon(QMessageBox.Icon.Critical)
    box.setWindowTitle(title)
    box.setText(message)
    box.setDetailedText(details)
    box.setStandardButtons(QMessageBox.StandardButton.Ok)
    box.setWindowModality(Qt.WindowModality.NonModal)

    # Keep the dialog alive: a parentless top-level widget is owned by
    # Python and would be destroyed as soon as this function returns.
    parent = QApplication.activeWindow()
    if parent is not None:
        box.setParent(parent)
    else:
        _orphan_dialogs.append(box)
        box.finished.connect(lambda *_args: _drop_orphan_dialog(box))

    try:
        box.show()
    except (
        Exception
    ):  # pylint: disable=broad-exception-caught  # Must never raise from the global exception hook
        logger.error("[%s] %s\n%s", title, message, details)


def handle_exception(
    exc_type: type[BaseException],
    exc_value: BaseException,
    exc_tb: TracebackType | None,
    source: str,
    show_dialog: bool = True,
) -> None:
    """Shared handler: log + optionally show a dialog.

    Args:
        exc_type: Exception class.
        exc_value: Exception instance.
        exc_tb: Traceback (may be None for synthesized exceptions).
        source: One of ``"main"``, ``"thread"``, ``"asyncio"`` — used in logs.
        show_dialog: If True and on the main thread, show a QMessageBox.

    """
    safe_error_log(
        logger,
        f"Uncaught exception in {source}: {exc_type.__name__}: {exc_value}",
        exc_info=exc_value,
        level=logging.ERROR,
    )

    if not show_dialog:
        return
    if not is_main_thread():
        return

    details = format_traceback(exc_type, exc_value, exc_tb)
    short = f"{exc_type.__name__}: {exc_value}"
    show_user_dialog(
        title=_("DayZQt — Unexpected error"),
        message=(
            _(
                "An unexpected error occurred. The details are below and have "
                "been written to the log.\n\n"
            )
            + f"{short}"
        ),
        details=details,
    )


class HookState:
    """Stores the previously installed hooks so we can restore them."""

    prev_sys_hook: Callable[..., Any] | None = None
    prev_thread_hook: Callable[..., Any] | None = None
    prev_loop_handler: Callable[..., Any] | None = None
    prev_loop: asyncio.AbstractEventLoop | None = None
    installed: bool = False


def sys_excepthook(
    exc_type: type[BaseException],
    exc_value: BaseException,
    exc_tb: TracebackType | None,
) -> None:
    """``sys.excepthook`` implementation: handle, then chain the previous hook."""
    handle_exception(exc_type, exc_value, exc_tb, source="main")
    if HookState.prev_sys_hook is not None:
        with contextlib.suppress(Exception):  # pragma: no cover
            HookState.prev_sys_hook(exc_type, exc_value, exc_tb)


def threading_excepthook(args: threading.ExceptHookArgs) -> None:
    """``threading.excepthook`` implementation: log only, then chain previous."""
    thread_name = args.thread.name if args.thread is not None else "unknown"
    exc_value: BaseException = args.exc_value or RuntimeError(
        f"{args.exc_type.__name__} (no exception instance)"
    )
    handle_exception(
        args.exc_type,
        exc_value,
        args.exc_traceback,
        source=f"thread[{thread_name}]",
        show_dialog=False,
    )
    if HookState.prev_thread_hook is not None:
        with contextlib.suppress(Exception):  # pragma: no cover
            HookState.prev_thread_hook(args)


def asyncio_exception_handler(
    loop: asyncio.AbstractEventLoop,
    context: dict[str, Any],
) -> None:
    """``asyncio`` loop exception handler: log task errors, then chain previous."""
    exc: BaseException | None = context.get("exception")
    if exc is not None:
        handle_exception(
            type(exc),
            exc,
            exc.__traceback__,
            source="asyncio",
            show_dialog=False,
        )
    else:
        msg = context.get("message", "unknown asyncio error")
        safe_error_log(
            logger,
            f"Asyncio error context: {msg}",
            exc_info=None,
            level=logging.ERROR,
        )
    if HookState.prev_loop_handler is not None and HookState.prev_loop is loop:
        with contextlib.suppress(Exception):  # pragma: no cover
            HookState.prev_loop_handler(loop, context)


def _wire_asyncio_handler() -> None:
    """Attach the asyncio exception handler to the current event loop.

    Safe to call when no loop exists yet (RuntimeError → no-op) or when a
    new loop replaced the previously wired one. The handler is installed on
    non-running loops too: ``set_exception_handler`` only takes effect once
    the loop runs, which is exactly the startup sequence used by the GUI.
    """
    try:
        # Python 3.12+ deprecates get_event_loop() when no loop is running;
        # use the policy explicitly to avoid DeprecationWarning / RuntimeError.
        loop = asyncio.get_event_loop_policy().get_event_loop()
    except RuntimeError:
        return
    if HookState.prev_loop is loop:
        return
    HookState.prev_loop = loop
    HookState.prev_loop_handler = loop.get_exception_handler()
    loop.set_exception_handler(asyncio_exception_handler)


def install_global_excepthooks() -> None:
    """Install the three global exception hooks.

    Idempotent for the sys/threading hooks — calling twice keeps the
    originally saved ``prev_*`` hooks. The asyncio handler wiring is retried
    on every call so a loop created after the first install still gets it.
    """
    if HookState.installed:
        _wire_asyncio_handler()
        return

    HookState.prev_sys_hook = sys.excepthook
    sys.excepthook = sys_excepthook

    HookState.prev_thread_hook = threading.excepthook
    threading.excepthook = threading_excepthook

    _wire_asyncio_handler()

    HookState.installed = True
    logger.debug("Global exception hooks installed")


def uninstall_global_excepthooks() -> None:
    """Restore the previously installed hooks (mainly for tests)."""
    if not HookState.installed:
        return

    if HookState.prev_sys_hook is not None:
        sys.excepthook = HookState.prev_sys_hook
    if HookState.prev_thread_hook is not None:
        threading.excepthook = HookState.prev_thread_hook
    if HookState.prev_loop is not None:
        with contextlib.suppress(Exception):  # pragma: no cover
            HookState.prev_loop.set_exception_handler(HookState.prev_loop_handler)

    HookState.installed = False
    HookState.prev_sys_hook = None
    HookState.prev_thread_hook = None
    HookState.prev_loop = None
    HookState.prev_loop_handler = None
