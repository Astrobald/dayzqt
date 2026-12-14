"""Launch mixin for SelectedServerWidget."""

from __future__ import annotations

from typing import Any

from PyQt6.QtCore import pyqtSlot as Slot
from PyQt6.QtWidgets import QMessageBox

from core.i18n import _
from core.utils.safe_logging import get_safe_logger
from gui.common.dialog_factory import DialogFactory
from gui.server_browser.selected_server_widget.url_helpers import URLHelpers

from .base_mixin import SelectedServerWidgetBase

logger = get_safe_logger(__name__)


__all__ = ["LaunchMixin"]


class LaunchMixin(SelectedServerWidgetBase):
    """Launch and URL handling methods extracted from SelectedServerWidget."""

    @Slot()
    def _on_launch_steam_clicked(self) -> None:
        """Handle Launch Steam click by delegating to controller."""
        self._controller.request_launch_steam()

    @Slot()
    def _on_save_server_clicked(self) -> None:
        """Handle save server click by delegating to controller."""
        self._controller.request_save()

    @Slot(str)
    def _on_server_name_link_clicked(self, url: str) -> None:
        """Handle server name link click."""
        if URLHelpers.is_battlemetrics_ip_port_url(url):
            self._url_helpers.resolve_and_open_battlemetrics_url(url)
        else:
            self._controller.request_external_link(url)

    @Slot(str)
    def _on_motd_link_clicked(self, url: str) -> None:
        """Open a link embedded in the server MOTD.

        ``_linkify_motd`` only produces http(s) URLs, so the scheme is
        already constrained; route through the generic external-link
        service instead of the BattleMetrics-gated opener used for
        provider-supplied server links.
        """
        if self._external_link_service is not None:
            self._external_link_service.open_url(url)

    def request_launch_preparation(self) -> None:
        """Start launch preparation for the currently selected server."""
        server = self._current_selected_server_full_data
        if not server:
            # Terminal signal for the already-armed panel launch flow;
            # returning silently would leave it stuck in PREPARING.
            self.launch_manager.fail_preparation(_("No Server"))
            return

        # Always work on a copy: the preparation may store a password on the
        # dict, which must not leak into the live selection / catalogue. The
        # nested details and mod list are copied too, so refresh workers
        # mutating the live selection cannot alter the prepared launch.
        server = dict(server)
        details = server.get("details")
        if isinstance(details, dict):
            server["details"] = dict(details)
        if self._final_mod_ids is not None:
            server["final_mod_ids"] = list(self._final_mod_ids)

        # Prepare launch and start the final launch automatically once ready
        force_check = bool(
            self.preferences_controller.get("force_mod_verification", False)
        )
        self._maybe_prompt_add_favorite(server)
        self.launch_manager.launch_dayz_preparation(server, force_check=force_check)

    def _maybe_prompt_add_favorite(self, server: dict[str, Any]) -> None:
        """Ask to favorite the server when it is not one yet.

        Runs before launch preparation so the choice does not interrupt the
        mod download phase. A successful add stays silent: the favorite
        star and list badge refresh through the usual signals.
        """
        if not server.get("ip") or server.get("port") is None:
            return
        if self.favorites_manager.is_server_favorited(server):
            return
        # The UI_-prefixed key wins; the legacy lowercase key is the
        # fallback for configs written before the rename.
        if not self.preferences_controller.get(
            "UI_PROMPT_ADD_FAVORITE",
            self.preferences_controller.get("prompt_add_favorite", True),
        ):
            return
        server_name = server.get("name") or server.get("ip", "")
        answer, dont_ask_again = DialogFactory.question_with_checkbox(
            self,
            self.theme_manager,
            self.preferences_controller,
            _("Add to favorites?"),
            _("Add '{name}' to your favorites?").format(name=server_name),
            checkbox_text=_("Don't ask again"),
            checkbox_tooltip=_(
                "When checked, this question is no longer asked before "
                "launching a server."
            ),
        )
        if dont_ask_again:
            self.preferences_controller.set("UI_PROMPT_ADD_FAVORITE", False)
            # Drop the legacy key so unsetting the new one cannot
            # resurrect an old opt-out through the fallback above.
            self.preferences_controller.unset("prompt_add_favorite")
            self.preferences_controller.save_config()
        if answer != int(QMessageBox.StandardButton.Yes):
            return
        try:
            self.server_manager_service.add_favorite_server(server)
        except (OSError, RuntimeError, ValueError) as exc:
            logger.warning("Could not add server to favorites: %s", exc)
            return
        self._update_favorite_button(server)

    def request_final_connect(self) -> None:
        """Execute the final game launch (started automatically after preparation)."""
        self.launch_manager.execute_final_connect(
            self._current_selected_server_full_data
        )

    def cancel_launch_preparation(self) -> None:
        """Cancel the launch preparation in progress, if any."""
        self.launch_manager.cancel_current_preparation()

    def request_cancel_after_current_download(self) -> None:
        """Stop the preparation once the current mod download finishes."""
        self.launch_manager.request_cancel_after_current_download()

    @Slot(object)
    def _on_battlemetrics_url_resolved(self, resolved_url: str) -> None:
        """Open the resolved BattleMetrics URL on the main thread."""
        self._url_helpers.on_battlemetrics_url_resolved(resolved_url)

    @Slot(tuple)
    def _on_battlemetrics_url_resolve_error(
        self, error_tuple: tuple[type, BaseException, Any]
    ) -> None:
        """Log BattleMetrics resolution failures without disrupting the UI."""
        self._url_helpers.on_battlemetrics_url_resolve_error(error_tuple)

    def _open_url_external(self, url: str) -> None:
        """Open URL in the system browser (_runs on main thread)."""
        self._url_helpers.open_url_external(url)
