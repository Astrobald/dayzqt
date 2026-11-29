"""Selected server components: display, refresh, distance, mod query, launch, favorites, preferences."""

from __future__ import annotations

from abc import abstractmethod
from typing import TYPE_CHECKING, Any, Protocol

from PyQt6.QtCore import QObject, Qt, pyqtSignal
from PyQt6.QtWidgets import QDialog, QMessageBox, QWidget

from core.config.app_config import TimeoutConfig
from core.i18n import _, ngettext
from core.interfaces.infrastructure_interfaces import (
    IPreferencesController,
)
from core.interfaces.steam_interfaces import ISteamIntegrationService
from core.utils.safe_logging import get_safe_logger
from gui.common.dialog_factory import (  # pylint: disable=ungrouped-imports
    CustomMessageDialog,
    DialogFactory,
)

from ..input_validator import InputValidator

if TYPE_CHECKING:
    from core.interfaces.server_interfaces import (
        IAsyncA2SQueryService as A2SQueryService,
    )
    from core.types.a2s_data_classes import ServerInfo

# Create a module-level logger
logger = get_safe_logger(__name__)


class IServerModQueryService(Protocol):
    """Interface for querying server mods."""

    @abstractmethod
    def query_and_store_server_mods(
        self, server: dict[str, Any], force_refresh: bool = False
    ) -> dict[str, Any]:
        """Query server mods via A2S and store in server data."""

    # Signal emitted when server is detected as offline
    server_offline_signal: pyqtSignal

    # Signal emitted for progress updates during mod query
    mod_query_progress_signal: pyqtSignal = pyqtSignal(str, str)


class ServerModQueryService(QObject):
    """Handles querying server mods using A2S protocol."""

    # Signal emitted when server is detected as offline
    server_offline_signal = pyqtSignal(str)

    # Signal emitted for progress updates during mod query
    mod_query_progress_signal = pyqtSignal(str, str)

    def __init__(
        self,
        a2s_query_service: A2SQueryService,
        steam_integration_service: ISteamIntegrationService,
        preferences_controller: IPreferencesController,
    ):
        """Initialize the ServerModQueryService."""
        super().__init__()
        self.a2s_query_service = a2s_query_service
        self.steam_integration_service = steam_integration_service
        self.preferences_controller = preferences_controller

    def query_and_store_server_mods(
        self, server: dict[str, Any], force_refresh: bool = False
    ) -> dict[str, Any]:
        """Query server mods via A2S and store in server data."""
        server_ip = server.get("ip")
        server_port_raw = server.get("port")
        server_id = server.get("id")

        if not (server_ip and server_port_raw and server_id):
            return server

        try:
            server_port = InputValidator.safe_int_conversion(
                server_port_raw, 0, "server_port_raw"
            )
            # Use the query port from the server data, which might have been updated
            # by a successful reachability check on the game port.
            server_query_port_raw = server.get("portQuery", server_port_raw)
            server_query_port = InputValidator.safe_int_conversion(
                server_query_port_raw, 0, "server_query_port_raw"
            )

            logger.info(
                "Refreshing server data for ID: %s to get latest query port", server_id
            )

            # Use the stored query port for the A2S query
            logger.info("Using query port: %s (from stored data)", server_query_port)

            from core.types.a2s_data_classes import ModStatus

            # Emit progress: starting A2S query
            self.mod_query_progress_signal.emit("querying", _("Querying via A2S..."))

            # OPTIMIZED: Single unified query executed in PARALLEL
            a2s_timeout = TimeoutConfig.A2S_QUERY_TIMEOUT
            if self.preferences_controller:
                a2s_timeout = self.preferences_controller.get(
                    "A2S_QUERY_TIMEOUT", TimeoutConfig.A2S_QUERY_TIMEOUT
                )

            if server.get("mod_status") == ModStatus.VANILLA.name:
                # Vanilla servers skip the mods query but still get a live
                # INFO refresh: players/ping/map would otherwise stay frozen
                # at the API snapshot and "Refresh Infos" would be a no-op.
                if "details" not in server:
                    server["details"] = {}
                server["details"]["modIds"] = []
                server.pop("mods", None)
                server_info = self.a2s_query_service.get_server_info(
                    server_ip, server_query_port, timeout=a2s_timeout
                )
                if server_info:
                    self._apply_server_info(server, server_info)
                    logger.info("Updated vanilla server info via A2S for %s", server_id)
                else:
                    previous_status = server.get("status", "unknown")
                    server["status"] = "offline"
                    server["players"] = 0
                    server["ping"] = 9999
                    logger.warning(
                        f"Vanilla server {server_id} is unreachable via A2S "
                        f"(was '{previous_status}'): marking offline"
                    )
                    self.server_offline_signal.emit(server_id)
                return server

            mod_ids, server_info, mod_source = (
                self.a2s_query_service.get_full_server_data(
                    server_ip,
                    server_port,
                    server_query_port,
                    timeout=a2s_timeout,
                    use_cache=not force_refresh,
                    server_name=server.get("name"),
                )
            )

            # Handle A2S failure and BattleMetrics fallback
            if mod_ids is None and server_info is None:
                # A2S failed completely - try BattleMetrics fallback
                self.mod_query_progress_signal.emit(
                    "fallback",
                    _("A2S query failed, trying BattleMetrics API fallback..."),
                )

            if mod_ids is not None:
                server["mod_source"] = mod_source
                if "details" not in server:
                    server["details"] = {}
                workshop_ids = (
                    [
                        str(mod.workshop_id)
                        for mod in mod_ids
                        if getattr(mod, "workshop_id", 0)
                    ]
                    if mod_ids
                    else []
                )
                server["details"]["modIds"] = workshop_ids
                server["details"]["modMetadataAvailable"] = (
                    len(workshop_ids) == len(mod_ids) if mod_ids else True
                )
                if mod_ids and not workshop_ids:
                    server["details"]["modMetadataUnavailable"] = True
                # Keep mod_status in sync with the A2S truth: an empty mod
                # list is a confirmed vanilla server, a non-empty one is
                # modded. Without this, a stale API-declared status would
                # keep hiding the server from "hide modded" filters and
                # bypass the vanilla fast-path on the next selection.
                server["mod_status"] = (
                    ModStatus.MODDED.name if mod_ids else ModStatus.VANILLA.name
                )
                # Always keep server["mods"] in sync with A2S truth so
                # stale API/launcher mods (e.g. 19 mods in the DZSA mapping)
                # do not override the A2S result in the display formula.
                if workshop_ids:
                    server["mods"] = workshop_ids
                else:
                    # Vanilla or mods-query-failed → clear the stale API mods list
                    server.pop("mods", None)
                logger.info(
                    "Successfully stored %s mod IDs for server %s (source: %s)",
                    len(workshop_ids),
                    server_id,
                    mod_source,
                )

            if server_info:
                self._apply_server_info(server, server_info)

            # Unified failure handling
            if mod_ids is None and server_info is None:
                # Both queries failed - reuse any cached workshop IDs
                # (mods list, details.modIds, top-level modIds) before
                # marking the server offline.
                cached_mod_ids = self._collect_cached_mod_ids(server)
                if cached_mod_ids:
                    logger.info(
                        "Server %s A2S failed but cached mods available (%d mods)",
                        server_id,
                        len(cached_mod_ids),
                    )
                    if "details" not in server:
                        server["details"] = {}
                    server["details"]["modIds"] = cached_mod_ids
                    server["mods"] = cached_mod_ids
                    server["mod_status"] = ModStatus.MODDED.name
                    # A2S failure means the server is unreachable: mark
                    # offline while preserving cached mod data.
                    server["status"] = "offline"
                    server["players"] = 0
                    server["ping"] = 9999
                    self.server_offline_signal.emit(server_id)
                    self.mod_query_progress_signal.emit(
                        "success",
                        ngettext(
                            "Retrieved %d mod via cached data (server offline)",
                            "Retrieved %d mods via cached data (server offline)",
                            len(cached_mod_ids),
                        )
                        % len(cached_mod_ids),
                    )
                else:
                    # No cached mods available - server is actually offline.
                    # A total A2S failure (info + mods) means the
                    # server is unreachable: always reflect the real status.
                    previous_status = server.get("status", "unknown")
                    server["status"] = "offline"
                    server["players"] = 0
                    server["ping"] = 9999  # Sentinel for offline displays
                    logger.warning(
                        f"Server {server_id} is unreachable via A2S "
                        f"(was '{previous_status}'): marking offline, "
                        f"displaying last known API data"
                    )
                    self.server_offline_signal.emit(server_id)
                    # Clear stale DZSA/API mods list
                    server.pop("mods", None)
                    if "details" not in server:
                        server["details"] = {}
                    server["details"]["modIds"] = None
                    # Preserve a known-modded flag: the server may be
                    # modded even when no workshop IDs are cached.
                    server["mod_status"] = (
                        ModStatus.MODDED.name
                        if server.get("mod_status") == ModStatus.MODDED.name
                        else ModStatus.UNKNOWN.name
                    )
            elif server_info is None:
                # server_info failed but mods succeeded ([] or list).
                # Server is reachable (mods responded); use current DZSA status.
                # Preserve mod_ids from API fallback if available
                if "details" not in server:
                    server["details"] = {}
                # Don't clear mod_ids if we got them from API fallback
                if mod_ids:
                    server["details"]["modIds"] = [
                        str(m.workshop_id)
                        for m in mod_ids
                        if getattr(m, "workshop_id", 0)
                    ]
                    server["mod_status"] = ModStatus.MODDED.name
                else:
                    # Only clear mods if we didn't get any from API
                    server.pop("mods", None)
                    server["details"]["modIds"] = []
                    server["mod_status"] = ModStatus.VANILLA.name
            elif mod_ids is None:
                # Server is online (server_info succeeded) but mod query failed.
                # Try fallback to cached workshop IDs if available.
                cached_mod_ids = self._collect_cached_mod_ids(server)
                if cached_mod_ids:
                    # Use cached mods as fallback
                    server["mod_source"] = "cache"
                    logger.info(
                        f"Using cached mods as fallback for {server_id} "
                        f"({len(cached_mod_ids)} mods)"
                    )
                    if "details" not in server:
                        server["details"] = {}
                    server["details"]["modIds"] = cached_mod_ids
                    server["mods"] = cached_mod_ids
                    server["mod_status"] = ModStatus.MODDED.name
                elif server.get("mod_status") != ModStatus.MODDED.name:
                    # No API mods available, mark as vanilla
                    if "details" not in server:
                        server["details"] = {}
                    server["details"]["modIds"] = []
                    server["mod_status"] = ModStatus.VANILLA.name
                    # Clear the stale DZSA API mods list
                    server.pop("mods", None)
                    logger.info(
                        f"Server {server_id} is online but mod query failed - "
                        f"treating as vanilla"
                    )
                else:
                    # Known modded server but A2S mod query timed out.
                    # Keep existing mod list from cached sources if available.
                    logger.warning(
                        f"Server {server_id} mod query timed out - "
                        f"keeping existing mod metadata"
                    )
                    server["mod_status"] = ModStatus.MODDED.name
                    cached_mod_ids = self._collect_cached_mod_ids(server)
                    if cached_mod_ids:
                        if "details" not in server:
                            server["details"] = {}
                        server["details"]["modIds"] = cached_mod_ids

        except (OSError, ConnectionError, TimeoutError, ValueError) as e:
            logger.warning(
                "Failed to query A2S data for server %s: %s",
                server_id,
                str(e) or type(e).__name__,
            )

            # A total A2S failure means the server is unreachable:
            # always reflect the real status in the displayed data.
            previous_status = server.get("status", "unknown")
            server["status"] = "offline"
            server["players"] = 0
            server["ping"] = 9999  # Sentinel for offline displays
            logger.warning(
                f"Server {server_id} is unreachable via A2S "
                f"(was '{previous_status}'): marking offline"
            )

            # M3: On the except path, sync API mods to details.modIds so the
            # panel counter stays consistent with the mods list widget.
            api_mods = server.get("mods", [])
            if isinstance(api_mods, list) and any(
                isinstance(m, (str, int)) and str(m).isdigit() for m in api_mods
            ):
                if "details" not in server:
                    server["details"] = {}
                server["details"]["modIds"] = [
                    str(m)
                    for m in api_mods
                    if isinstance(m, (str, int)) and str(m).isdigit()
                ]

            # Emit signal instead of showing dialog directly
            self.server_offline_signal.emit(server_id)

        return server

    def _apply_server_info(
        self, server: dict[str, Any], server_info: ServerInfo
    ) -> None:
        """Merge a live A2S INFO response into the server dict."""
        server_id = server.get("id")
        server["name"] = server_info.name
        server["map"] = server_info.map_name
        server["players"] = server_info.players
        server["maxPlayers"] = server_info.max_players
        server["password"] = server_info.visibility
        server["vac"] = server_info.vac
        server["version"] = server_info.version
        server["environment"] = server_info.environment
        server["ping"] = server_info.ping
        server["keywords"] = server_info.keywords
        server["modded"] = bool(server.get("mods", []))

        current_status = server.get("status", "").lower()
        if current_status in ["offline", "unknown"]:
            server["status"] = "online"
            logger.info(
                f"Updated server {server_id} status to 'online' after successful A2S query"
            )

        logger.info("Updated server info via A2S for %s", server_id)

    @staticmethod
    def _collect_cached_mod_ids(server: dict[str, Any]) -> list[str]:
        """Collect valid workshop IDs from all cached mod sources.

        Checks ``server["mods"]``, ``server["details"]["modIds"]`` and the
        top-level ``server["modIds"]``, keeping only numeric IDs and
        preserving first-seen order without duplicates.
        """
        candidates: list[Any] = []
        mods = server.get("mods")
        if isinstance(mods, list):
            candidates.extend(mods)
        details = server.get("details")
        if isinstance(details, dict):
            detail_ids = details.get("modIds")
            if isinstance(detail_ids, list):
                candidates.extend(detail_ids)
        top_ids = server.get("modIds")
        if isinstance(top_ids, list):
            candidates.extend(top_ids)

        seen: set[str] = set()
        result: list[str] = []
        for mod in candidates:
            if isinstance(mod, (str, int)) and str(mod).isdigit():
                mod_id = str(mod)
                if mod_id not in seen:
                    seen.add(mod_id)
                    result.append(mod_id)
        return result

    @staticmethod
    def show_offline_server_dialog(
        server_id: str,
        parent: QWidget | None = None,
        theme_manager: Any | None = None,
        preferences_controller: Any | None = None,
    ) -> None:
        """Show dialog to inform user that server is likely offline."""
        max_retries = TimeoutConfig.A2S_MAX_RETRIES
        message = (
            _(
                "The server {} did not respond to A2S queries after {} attempt(s)."
            ).format(server_id, max_retries)
            + "\n\n"
            + _(
                "This likely means the server is offline or experiencing technical issues."
            )
            + "\n"
            + _("The server status has been updated to 'Offline'.")
        )
        title = _("Server Status")
        text = _("Server appears to be offline") + "\n\n" + message
        try:
            dialog: QDialog
            if DialogFactory.should_use_custom_dialogs(preferences_controller):
                dialog = CustomMessageDialog(
                    theme_manager=theme_manager,
                    icon=QMessageBox.Icon.Information,
                    title=title,
                    text=text,
                    buttons=QMessageBox.StandardButton.Ok,
                    parent=parent,
                    preferences_controller=preferences_controller,
                )
            else:
                try:
                    msg_box = QMessageBox(parent)
                except TypeError:
                    msg_box = QMessageBox(None)
                msg_box.setIcon(QMessageBox.Icon.Information)
                msg_box.setWindowTitle(title)
                msg_box.setText(_("Server appears to be offline"))
                msg_box.setInformativeText(message)
                msg_box.setStandardButtons(QMessageBox.StandardButton.Ok)
                dialog = msg_box
            dialog.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
            dialog.open()
        except (AttributeError, RuntimeError, OSError, ValueError) as e:
            logger.error("Failed to show offline server dialog: %s", e)
