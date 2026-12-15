"""Geolocation manager component.

Handles country lookup batching for the server browser.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any, Protocol

from PyQt6.QtCore import Qt, QThreadPool

from core.i18n import _
from core.types.server import Server
from core.utils.safe_logging import get_safe_logger
from gui.common.background_worker import Worker

if TYPE_CHECKING:
    from core.interfaces.infrastructure_interfaces import IPreferencesController
    from core.interfaces.server_interfaces import IServerSource
    from gui.server_browser.components.server_filter_applier import (
        ServerFilterApplier,
    )
    from gui.server_browser.server_browser_controller.signals import (
        ControllerSignals,
    )
    from gui.server_browser.server_manager import ServerManager

logger = get_safe_logger(__name__)


class _GeolocationController(Protocol):
    """Controller surface used by :class:`GeolocationManager`.

    Declares only the members the manager actually reads, writes, or
    calls; ``ServerBrowserController`` satisfies it structurally.
    """

    preferences_controller: IPreferencesController
    server_manager: ServerManager
    server_source: IServerSource
    signals: ControllerSignals
    geolocation_threadpool: QThreadPool | None
    _filter_applier: ServerFilterApplier
    _filtered_servers: list[Server]
    _all_servers: list[Server]
    _current_page: int
    _page_size: int
    _geolocation_in_progress: bool
    _geolocation_page: int
    _geolocation_cancelled: bool


def _connect_geolocation_finished(worker: Worker, callback: Any) -> None:
    """Connect ``worker.signals.finished`` to ``callback`` idempotently.

    ``UniqueConnection`` raises ``TypeError`` when the slot is already
    connected; that end state is exactly what we want, so it is tolerated.
    """
    try:
        worker.signals.finished.connect(
            callback, Qt.ConnectionType.UniqueConnection  # type: ignore[call-arg]
        )
    except TypeError:
        logger.debug("Geolocation finished handler already connected")


class GeolocationManager:
    """Handles country lookup batching.

    Responsible for geolocation of server IPs.
    """

    def __init__(self, controller: _GeolocationController) -> None:
        """Initialize with reference to the main controller for state access."""
        self._controller = controller

    def _geo_enabled(self) -> bool:
        """Return True when enhanced or online geolocation is enabled."""
        controller = self._controller
        use_enhanced_geo = controller.preferences_controller.get(
            "use_enhanced_geolocation", True
        )
        use_online_geo = controller.preferences_controller.get(
            "use_online_geolocation", False
        )
        return bool(use_enhanced_geo or use_online_geo)

    def start_for_page(self) -> None:
        """Start geolocation processing for the current page range."""
        controller = self._controller
        if not self._geo_enabled():
            return

        if not controller.server_manager.ip_geolocation_service:
            return

        # Prevent duplicate geolocation tasks for the same page
        if (
            controller._geolocation_in_progress
            and controller._geolocation_page == controller._current_page
        ):
            return

        # Calculate the range for current page
        start_idx = controller._current_page * controller._page_size
        end_idx = start_idx + controller._page_size

        # Get servers in current page range that need geolocation
        page_servers = controller._filtered_servers[start_idx:end_idx]
        servers_needing_geolocation = [
            server
            for server in page_servers
            if server.get("ip") and not server.get("country")
        ]

        if not servers_needing_geolocation:
            return

        if not controller.server_manager.ip_geolocation_service:
            logger.warning("Geolocation service not available, skipping geolocation")
            return

        if controller.geolocation_threadpool is None:
            logger.debug("Geolocation thread pool unavailable, skipping")
            return

        logger.info(
            f"Starting geolocation for page {controller._current_page + 1} "
            f"({len(servers_needing_geolocation)} servers)"
        )
        controller.signals.status_updated.emit(
            _("Geolocating {} servers...").format(len(servers_needing_geolocation))
        )

        # Mark geolocation as in progress
        controller._geolocation_in_progress = True
        controller._geolocation_page = controller._current_page

        # Process geolocation for this page range using a worker
        worker = Worker(
            self.process_batch,
            servers_to_process=servers_needing_geolocation,
            name="Geolocate Server Page",
        )
        _connect_geolocation_finished(worker, self.on_finished)
        controller.geolocation_threadpool.start(worker)

    def start_bulk(self) -> None:
        """Start bulk geolocation for all loaded servers needing a country.

        Resolves IPs in bulk at load/refresh time instead of page by page,
        populating the persistent geolocation cache for the whole list.
        """
        controller = self._controller
        if not self._geo_enabled():
            return

        if not controller.server_manager.ip_geolocation_service:
            return
        if controller.geolocation_threadpool is None:
            logger.debug("Geolocation thread pool unavailable, skipping")
            return

        if controller._geolocation_in_progress:
            return

        servers_needing_geolocation = self.collect_servers_missing_country()

        if not servers_needing_geolocation:
            return

        logger.info(
            f"Starting bulk geolocation for {len(servers_needing_geolocation)} servers"
        )
        controller.signals.status_updated.emit(
            _("Geolocating {} servers...").format(len(servers_needing_geolocation))
        )

        controller._geolocation_in_progress = True
        controller._geolocation_page = -1

        worker = Worker(
            self.process_batch,
            servers_to_process=servers_needing_geolocation,
            name="Geolocate Servers Bulk",
        )
        _connect_geolocation_finished(worker, self.on_finished)
        controller.geolocation_threadpool.start(worker)

    def collect_servers_missing_country(self) -> list[dict[str, Any]]:
        """Return deduplicated servers lacking a resolved country.

        The SQLite filter path rebuilds ``_filtered_servers`` from cache
        dicts that are distinct objects from ``_all_servers``; scanning
        only ``_all_servers`` would leave most displayed rows without a
        country. Both lists are scanned (displayed dicts first so they get
        ``country`` set directly) and deduplicated by server id — the
        CountryResolver bridges twin dicts sharing the same identity.
        """
        controller = self._controller
        resolver = getattr(
            getattr(controller, "server_manager", None), "country_resolver", None
        )
        seen: set[str] = set()
        result: list[dict[str, Any]] = []
        for server in [*controller._filtered_servers, *controller._all_servers]:
            country = (
                resolver.get_country(server)
                if resolver is not None
                else server.get("country")
            )
            if not server.get("ip") or country:
                continue
            key = str(server.get("id") or f"{server.get('ip')}:{server.get('port')}")
            if key in seen:
                continue
            seen.add(key)
            result.append(server)
        return result

    def on_finished(self) -> None:
        """Handle geolocation task completion."""
        controller = self._controller
        controller.signals.status_updated.emit(_("Geolocation complete."))
        controller._geolocation_in_progress = False
        # Country data has been resolved for loaded servers; refresh the
        # country filter so it lists every country present in the list.
        controller._filter_applier.update_country_list()

    def process_batch(self, **kwargs: Any) -> None:
        """Process geolocation for a batch of servers."""
        import time

        import psutil

        controller = self._controller
        servers_to_process = kwargs.get("servers_to_process", [])

        if not servers_to_process:
            return

        _start = time.perf_counter()

        if not controller.server_manager.ip_geolocation_service:
            return

        # Extract IPs for batch processing
        ips_to_fetch = [server["ip"] for server in servers_to_process]

        data_changed = False

        def is_cancelled() -> bool:
            return bool(controller._geolocation_cancelled)

        # Check if operation is cancelled before processing
        if is_cancelled():
            return

        # Batch country estimation for the collected IPs
        countries = (
            controller.server_manager.ip_geolocation_service.estimate_countries_batch(
                ips_to_fetch
            )
        )

        if controller._geolocation_cancelled:
            return

        # Keep the geolocated country in the stable resolver so it survives
        # later dict copies/merges.
        resolver = getattr(
            getattr(controller, "server_manager", None), "country_resolver", None
        )

        for server in servers_to_process:
            ip = server.get("ip")
            if ip in countries:
                country_code = countries[ip]
                if country_code and server.get("country") != country_code:
                    if isinstance(server, Server):
                        server.country = country_code
                    else:
                        server["country"] = country_code
                    data_changed = True
                    server_id = server.get("id")
                    if server_id:
                        controller.signals.geolocation_updated.emit(
                            server_id, country_code
                        )
                    if resolver is not None:
                        resolver.set_country(server, country_code)

        if data_changed and not controller._geolocation_cancelled:
            controller.server_source.update_servers_with_geolocation(
                controller._all_servers
            )

        logger.info(
            "Geolocation batch processed %d servers in %.1f ms (rss=%d KB)",
            len(servers_to_process),
            (time.perf_counter() - _start) * 1000,
            psutil.Process().memory_info().rss // 1024,
        )
