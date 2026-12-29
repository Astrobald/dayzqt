"""Application composition root (GUI layer).

Builds the business application context via :mod:`core.composition_root`,
then registers the GUI-specific services (theme, bridge, shutdown) on top.
It is the single source of truth for GUI service wiring.

Examples:
    >>> from gui.composition_root import create_application_context
    >>> ctx = create_application_context()
    >>> prefs = ctx.get("preferences_controller")

Notes:
    - Business services are resolved lazily on first access.
    - Critical services (cache, preferences) are eagerly initialized by the
      core composition root.
    - The ApplicationContext is NOT a singleton; create one at startup.

"""

from __future__ import annotations

from typing import Any

from core.application_context import ApplicationContext
from core.composition_root import (
    create_application_context as _create_core_context,
)
from core.composition_root import get_startup_service_errors
from core.i18n import _
from core.utils.safe_logging import get_safe_logger
from gui.common.gui_thread_safe import marshal_to_gui_thread

logger = get_safe_logger(__name__)


def _create_shutdown_service(ctx: ApplicationContext) -> Any:
    from PyQt6.QtCore import QThreadPool

    from core.services.shutdown_service import ShutdownService
    from core.utils.signal_manager import SignalManager

    return ShutdownService(ctx, SignalManager(), QThreadPool.globalInstance())


def _create_theme_manager(ctx: ApplicationContext) -> Any:
    from gui.theming.theme_manager import ThemeManager

    return ThemeManager(ctx.get("preferences_controller"))


def _create_gui_bridge(ctx: ApplicationContext) -> Any:
    from gui.common.gui_bridge_service import GUIBridgeService

    return GUIBridgeService(
        theme_manager=ctx.get("theme_manager"),
        preferences_controller=ctx.get("preferences_controller"),
    )


def create_application_context() -> ApplicationContext:
    """Create and return the application context with all services registered.

    Business services come from :func:`core.composition_root`; GUI services
    (theme, bridge, shutdown) are registered on top.

    Returns:
        Configured ApplicationContext ready for use.

    """
    ctx = _create_core_context(signal_marshal=marshal_to_gui_thread)

    ctx.register("shutdown_service", _create_shutdown_service)
    ctx.register("theme_manager", _create_theme_manager)
    ctx.register("gui_bridge_service", _create_gui_bridge)

    logger.info(
        f"Service Container initialized ({len(ctx.get_service_names())} services)"
    )
    return ctx


def notify_startup_service_errors(
    parent: Any = None, ctx: ApplicationContext | None = None
) -> None:
    """Show a toast listing critical services that failed to initialize.

    Called once the main window is shown; does nothing when every critical
    service initialized successfully.
    """
    if ctx is None:
        return
    errors = get_startup_service_errors(ctx)
    if not errors:
        return
    from gui.common.toast_notification import ToastLevel, show_toast

    labels = {
        "servers_cache_service": _("server list cache"),
        "mods_cache_service": _("mods cache"),
        "config_store": _("configuration store"),
        "preferences_controller": _("preferences"),
    }
    names = ", ".join(labels.get(name, name) for name in errors)
    show_toast(
        _(
            "Some services failed to initialize ({}). "
            "Some features may not work correctly."
        ).format(names),
        ToastLevel.ERROR,
        parent=parent,
    )
