"""Server display formatting utilities.

Updates QLabel widgets with server name, rank, players, address, mods,
map, version, status, VAC, distance, and time.
"""

from __future__ import annotations

import html
import re
from typing import TYPE_CHECKING, Any

from PyQt6.QtWidgets import QLabel

from core.i18n import _
from core.interfaces.infrastructure_interfaces import IPreferencesController
from core.utils.server_perspective import resolve_perspective
from gui.theme.colors import ThemePalette, action_button_color, current_palette

from .input_validator import InputValidator
from .server_flags import is_server_passworded
from .theme_color_manager import ServerThemeColorManager

if TYPE_CHECKING:
    from core.interfaces.server_interfaces import IAsyncA2SQueryService


class ServerDisplayFormatter:
    """Static formatting helpers for server display labels."""

    _MOTD_URL_RE = re.compile(r"https?://[^\s<>\"']+", re.IGNORECASE)

    @staticmethod
    def update_server_name(label: QLabel, server: dict[str, Any]) -> None:
        """Update server name label with BattleMetrics link if available."""
        server_name = html.escape(str(server.get("name", _("Unknown"))))
        server_id = server.get("id")
        battlemetrics_id = server.get("battlemetrics_id")

        # Use battlemetrics_id if available, otherwise fall back to server_id
        if battlemetrics_id:
            url = html.escape(
                f"https://www.battlemetrics.com/servers/dayz/{battlemetrics_id}",
                quote=True,
            )
            link_text = f'<a href="{url}" style="color: {action_button_color()};">{server_name}</a>'
        elif server_id:
            if str(server_id).startswith("steam_") or str(server_id).startswith(
                "dzsa_"
            ):
                # For Steam and DZSA servers, use IP:port as link - the click handler will resolve to BattleMetrics ID
                server_ip = server.get("ip")
                server_port = server.get("port")
                if server_ip and server_port:
                    url = html.escape(
                        "https://www.battlemetrics.com/servers/dayz/"
                        f"{server_ip}:{server_port}",
                        quote=True,
                    )
                    link_text = f'<a href="{url}" style="color: {action_button_color()};">{server_name}</a>'
                else:
                    link_text = server_name
            else:
                url = html.escape(
                    f"https://www.battlemetrics.com/servers/dayz/{server_id}",
                    quote=True,
                )
                link_text = f'<a href="{url}" style="color: {action_button_color()};">{server_name}</a>'
        else:
            link_text = server_name

        label.setText(link_text)

    @staticmethod
    def update_rank(
        label: QLabel, server: dict[str, Any], display_rank: int | None = None
    ) -> None:
        """Update server rank display label."""
        # Normalise display_rank to enforce Optional[int] contract
        from gui.server_browser.input_validator import InputValidator

        normalized_rank = InputValidator.normalize_display_rank(display_rank)
        rank_to_display = (
            normalized_rank if normalized_rank is not None else server.get("rank")
        )
        if rank_to_display is None:
            label.setText(_("N/A"))
            return
        label.setText(f"#{rank_to_display}")

    @staticmethod
    def update_player_count(label: QLabel, server: dict[str, Any]) -> None:
        """Update player count display."""
        players = InputValidator.safe_int_conversion(
            server.get("players"), 0, "players"
        )
        max_players = InputValidator.safe_int_conversion(
            server.get("maxPlayers"), 0, "maxPlayers"
        )
        label.setText(f"{players}/{max_players}")

    @staticmethod
    def update_addresses(
        game_address_label: QLabel,
        query_address_label: QLabel,
        server: dict[str, Any],
    ) -> None:
        """Update game and query address labels (``ip:port`` each).

        ``portQuery`` falls back to ``port`` when absent, matching the
        previous combined-address behaviour.
        """
        server_ip = server.get("ip")
        game_port = server.get("port")
        query_port = server.get("portQuery", game_port)

        def _format(ip: Any, port: Any) -> str:
            if ip and port:
                return f"{ip}:{port}"
            if ip:
                return str(ip)
            return "-"

        game_address_label.setText(_format(server_ip, game_port))
        query_address_label.setText(_format(server_ip, query_port))

    @staticmethod
    def update_mods_count(label: QLabel, server: dict[str, Any]) -> None:
        """Update mods count display correctly handling both API and A2S sources.

        Priority:
        1. server["mods"]     - mods list from A2S (set by query_and_store_server_mods)
        2. server["modIds"]   - top-level mod IDs from A2S
        3. server["details"]["modIds"] - A2S mod IDs from detail dict
        Always displays A2S truth when available; stale DZSA/launcher mods
        are no longer written to server["mods"] after an A2S refresh.
        """
        from gui.server_browser.mod_count_utils import (
            extract_mod_count,
            format_mod_count_label,
        )

        mod_count = extract_mod_count(server)
        mod_source = server.get("mod_source", "A2S")
        label.setText(format_mod_count_label(mod_count, mod_source))

    @staticmethod
    def update_map(label: QLabel, server: dict[str, Any]) -> str:
        """Update map display and return extracted game time."""
        keywords = server.get("keywords", "") or ""
        tags = [tag.strip().lower() for tag in keywords.split(",") if tag.strip()]

        game_time = "N/A"
        for tag in tags:
            if re.match(r"^\d{1,2}:\d{2}$", tag):
                game_time = tag

        perspective = ServerDisplayFormatter._map_perspective_suffix(
            server, tags, keywords
        )
        map_name = server.get("map", _("Unknown")).capitalize()
        label.setText(f"{map_name} {perspective}" if perspective else map_name)
        game_time_str: str = game_time
        return game_time_str

    @staticmethod
    def _map_perspective_suffix(
        server: dict[str, Any], tags: list[str], keywords: str
    ) -> str:
        """Return the "(1PP)"/"(3PP)" suffix for the map label, if known."""
        perspective = server.get("perspective")
        if perspective in ("1PP", "3PP"):
            return f"({perspective})"
        if "no3rd" not in tags and "3rd" not in tags:
            return ""
        version = server.get("version")
        version_str = version if isinstance(version, str) else ""
        return f"({resolve_perspective(keywords, version_str)})"

    @staticmethod
    def update_version(label: QLabel, server: dict[str, Any]) -> None:
        """Update server version display."""
        version = server.get("version", "Unknown")
        label.setText(version)

    @staticmethod
    def update_motd(
        caption_label: QLabel, motd_label: QLabel, server: dict[str, Any]
    ) -> None:
        """Show the server MOTD row only when the server exposes one.

        The text comes from the A2S rules description (remote data): it is
        HTML-escaped before display, with http(s) URLs turned into links so
        announcements can point at wikis or community pages. Anything else
        in the text can never become markup.
        """
        motd = str(server.get("motd") or "").strip()
        motd_label.setText(ServerDisplayFormatter._linkify_motd(motd))
        motd_label.setVisible(bool(motd))
        caption_label.setVisible(bool(motd))

    @staticmethod
    def _linkify_motd(text: str) -> str:
        """Escape MOTD text as HTML, wrapping http(s) URLs in anchors.

        Trailing sentence punctuation and unbalanced closing brackets stay
        outside the link. Newlines become line breaks.
        """
        if not text:
            return ""
        parts: list[str] = []
        pos = 0
        for match in ServerDisplayFormatter._MOTD_URL_RE.finditer(text):
            url = match.group(0)
            while url and url[-1] in ".,;:!?":
                url = url[:-1]
            while url.endswith(")") and url.count(")") > url.count("("):
                url = url[:-1]
            parts.append(html.escape(text[pos : match.start()]).replace("\n", "<br/>"))
            safe_url = html.escape(url, quote=True)
            parts.append(f'<a href="{safe_url}">{safe_url}</a>')
            pos = match.start() + len(url)
        parts.append(html.escape(text[pos:]).replace("\n", "<br/>"))
        return "".join(parts)

    @staticmethod
    def update_status(
        palette: ThemePalette,
        label: QLabel,
        server: dict[str, Any],
        a2s_query_service: IAsyncA2SQueryService | None = None,
    ) -> str:
        """Update server status display and return status value.

        Args:
            palette: Theme to take the status colour from.
            label: Label to repaint.
            server: Server payload.
            a2s_query_service: Optional live query service.

        Returns:
            The normalized status string.

        """
        status_raw = server.get("status", "")
        status = str(status_raw).lower() if status_raw is not None else ""
        data_stale = bool(server.get("data_stale"))

        if status == "online":
            label.setText(_("Online"))
        elif status == "offline":
            label.setText(_("Offline (stale)") if data_stale else _("Offline"))
        else:
            label.setText(_("Unknown"))

        ServerThemeColorManager.update_status_color(palette, label, status)

        if server.get("data_stale"):
            label.setToolTip(_("Server unreachable — showing last known data"))
        else:
            label.setToolTip("")

        return status

    @staticmethod
    def update_vac(
        label: QLabel, server: dict[str, Any], palette: ThemePalette | None = None
    ) -> bool | None:
        """Update VAC status display and return vac value.

        Uses the theme palette's semantic green/red rather than the QSS
        ``status`` class, so the VAC colour matches the Status label that
        :meth:`update_status` paints with the same palette.

        Args:
            label: Label to update.
            server: Server payload.
            palette: Theme palette for colour resolution. Defaults to the
                current palette when not supplied.

        """
        vac_status = server.get("vac")

        if palette is None:
            palette = current_palette()

        if vac_status:
            label.setText(_("Secure (VAC)"))
        elif vac_status is False:
            label.setText(_("Insecure"))
        else:
            label.setText(_("Unknown"))

        ServerThemeColorManager.update_vac_color(palette, label, vac_status)

        return vac_status

    @staticmethod
    def update_password(
        label: QLabel, server: dict[str, Any], palette: ThemePalette | None = None
    ) -> bool | None:
        """Update password-protection display and return the flag.

        Args:
            label: Label to update.
            server: Server payload.
            palette: Theme palette for colour resolution. Defaults to the
                current palette when not supplied.

        Returns:
            True when the server is flagged as password-protected, False
            when explicitly unprotected, None when unknown.

        """
        if palette is None:
            palette = current_palette()

        raw = server.get("password")
        if is_server_passworded(server):
            label.setText(_("\U0001f512 Passworded"))
            passworded: bool | None = True
        elif raw is False:
            label.setText(_("No"))
            passworded = False
        else:
            label.setText("-")
            passworded = None

        ServerThemeColorManager.update_password_color(palette, label, passworded)

        return passworded

    @staticmethod
    def update_time_and_ping(
        label: QLabel,
        server: dict[str, Any],
        game_time: str,
        palette: ThemePalette | None = None,
    ) -> int:
        """Update time and ping display with palette-consistent color coding.

        Uses the theme palette's semantic green/orange/red via
        :class:`ServerThemeColorManager` rather than the QSS ``status`` class,
        ensuring the Time/Ping colour matches the Status and VAC labels.

        Args:
            label: Label to update.
            server: Server payload.
            game_time: Game time string from map update.
            palette: Theme palette for colour resolution. Defaults to the
                current palette when not supplied.

        Returns:
            The ping value as an integer.

        """
        if palette is None:
            palette = current_palette()

        ping = server.get("ping")
        ping_int = InputValidator.safe_int_conversion(ping, 0, "ping")

        # 9999 is the sentinel set when the server is unreachable via A2S
        if ping_int == 9999:
            label.setText(_("Offline"))
            ServerThemeColorManager.update_ping_color(palette, label, ping_int)
            return ping_int

        ping_text = _("{} ms").format(ping_int)

        if game_time != "N/A":
            label.setText(_("{} | \U0001f552 {}").format(ping_text, game_time))
        else:
            label.setText(ping_text)

        ServerThemeColorManager.update_ping_color(palette, label, ping_int)

        return ping_int

    @staticmethod
    def save_server_preferences(
        preferences: IPreferencesController,
        server: dict[str, Any],
        vac_status: bool | None,
        password_status: bool | None,
        ping: int | None,
        status: str,
    ) -> None:
        """Save server state to preferences for theme updates.

        Optimized: only saves on actual value changes to avoid disk I/O.
        """
        server_id = server.get("id")

        # Skip save if same server is already selected
        current_id = preferences.get("server_id")
        if current_id == server_id:
            return

        preferences.set("server_id", server_id)
        preferences.set("server_name", server.get("name"))
        preferences.set("server_ip", server.get("ip"))
        preferences.set("server_port", server.get("port"))
        preferences.set("server_vac", vac_status)
        preferences.set("server_passworded", password_status)
        preferences.set("server_ping", ping)
        preferences.set("server_status", status)
