"""Tests for ServerDisplayFormatter."""

from typing import Any
from unittest.mock import MagicMock

from PyQt6.QtWidgets import QLabel

from gui.server_browser.server_display_formatter import ServerDisplayFormatter


class TestUpdateServerName:
    """Tests for update_server_name (lines 28-57)."""

    def test_with_battlemetrics_id(self) -> None:
        """battlemetrics_id branch (lines 37-38)."""
        label = MagicMock(spec=QLabel)
        server: dict[str, Any] = {
            "name": "Test Server",
            "battlemetrics_id": "12345",
        }
        ServerDisplayFormatter.update_server_name(label, server)
        label.setText.assert_called_once_with(
            '<a href="https://www.battlemetrics.com/servers/dayz/12345" style="color: #007acc;">Test Server</a>'
        )

    def test_with_steam_id_and_ip_port(self) -> None:
        """steam_/dzsa_ id with ip and port (lines 44-48)."""
        label = MagicMock(spec=QLabel)
        server: dict[str, Any] = {
            "name": "Test Server",
            "id": "steam_12345",
            "ip": "192.168.1.1",
            "port": 2302,
        }
        ServerDisplayFormatter.update_server_name(label, server)
        label.setText.assert_called_once_with(
            '<a href="192.168.1.1:2302" style="color: #007acc;">Test Server</a>'
        )

    def test_with_direct_connect_id_uses_ip_port_url(self) -> None:
        """direct_ ids link to the ip:port placeholder, not a BattleMetrics URL."""
        label = MagicMock(spec=QLabel)
        server: dict[str, Any] = {
            "name": "Test Server",
            "id": "direct_192.168.1.1_2302",
            "ip": "192.168.1.1",
            "port": 2302,
        }
        ServerDisplayFormatter.update_server_name(label, server)
        label.setText.assert_called_once_with(
            '<a href="192.168.1.1:2302" style="color: #007acc;">Test Server</a>'
        )

    def test_with_steam_id_no_ip_port(self) -> None:
        """steam_/dzsa_ id without ip/port (lines 49-50)."""
        label = MagicMock(spec=QLabel)
        server: dict[str, Any] = {
            "name": "Test Server",
            "id": "dzsa_12345",
        }
        ServerDisplayFormatter.update_server_name(label, server)
        label.setText.assert_called_once_with("Test Server")

    def test_with_regular_server_id(self) -> None:
        """server_id that is not steam_/dzsa_ (lines 51-53)."""
        label = MagicMock(spec=QLabel)
        server: dict[str, Any] = {
            "name": "Test Server",
            "id": "12345",
        }
        ServerDisplayFormatter.update_server_name(label, server)
        label.setText.assert_called_once_with(
            '<a href="https://www.battlemetrics.com/servers/dayz/12345" style="color: #007acc;">Test Server</a>'
        )

    def test_with_no_id(self) -> None:
        """No id or battlemetrics_id → plain name (line 55)."""
        label = MagicMock(spec=QLabel)
        server: dict[str, Any] = {
            "name": "Test Server",
        }
        ServerDisplayFormatter.update_server_name(label, server)
        label.setText.assert_called_once_with("Test Server")

    def test_url_fields_are_html_escaped(self) -> None:
        """Remote-controlled URL fields cannot break out of the href attribute."""
        label = MagicMock(spec=QLabel)
        server: dict[str, Any] = {
            "name": "Test Server",
            "battlemetrics_id": '1"><img src=x onerror=alert(1)>',
        }
        ServerDisplayFormatter.update_server_name(label, server)
        label.setText.assert_called_once_with(
            '<a href="https://www.battlemetrics.com/servers/dayz/'
            '1&quot;&gt;&lt;img src=x onerror=alert(1)&gt;" style="color: #007acc;">Test Server</a>'
        )

    def test_ip_port_url_fields_are_html_escaped(self) -> None:
        """ip/port interpolated into the URL are attribute-escaped."""
        label = MagicMock(spec=QLabel)
        server: dict[str, Any] = {
            "name": "Test Server",
            "id": "steam_1",
            "ip": '1.2.3.4"><svg onload=alert(1)>',
            "port": "2302",
        }
        ServerDisplayFormatter.update_server_name(label, server)
        label.setText.assert_called_once_with(
            '<a href="1.2.3.4&quot;&gt;&lt;svg onload=alert(1)&gt;:2302" style="color: #007acc;">'
            "Test Server</a>"
        )

    def test_unknown_server(self) -> None:
        """Server with no name defaults to 'Unknown'."""
        label = MagicMock(spec=QLabel)
        ServerDisplayFormatter.update_server_name(label, {})
        label.setText.assert_called_once_with("Unknown")


class TestUpdateRank:
    """Tests for update_rank (lines 59-74)."""

    def test_rank_from_display_rank(self) -> None:
        label = MagicMock(spec=QLabel)
        server: dict[str, Any] = {"name": "Test"}
        ServerDisplayFormatter.update_rank(label, server, display_rank=42)
        label.setText.assert_called_once_with("#42")

    def test_rank_from_server_dict(self) -> None:
        label = MagicMock(spec=QLabel)
        server: dict[str, Any] = {"name": "Test", "rank": 5}
        ServerDisplayFormatter.update_rank(label, server, display_rank=None)
        label.setText.assert_called_once_with("#5")

    def test_rank_none_shows_na(self) -> None:
        label = MagicMock(spec=QLabel)
        server: dict[str, Any] = {"name": "Test"}
        ServerDisplayFormatter.update_rank(label, server, display_rank=None)
        label.setText.assert_called_once_with("N/A")

    def test_rank_float_display_rank_becomes_none(self) -> None:
        label = MagicMock(spec=QLabel)
        server: dict[str, Any] = {"name": "Test"}
        ServerDisplayFormatter.update_rank(label, server, display_rank=3.5)  # type: ignore[arg-type]
        label.setText.assert_called_once_with("N/A")


class TestUpdatePlayerCount:
    """Tests for update_player_count (lines 76-85)."""

    def test_normal_counts(self) -> None:
        label = MagicMock(spec=QLabel)
        server: dict[str, Any] = {"players": 10, "maxPlayers": 50}
        ServerDisplayFormatter.update_player_count(label, server)
        label.setText.assert_called_once_with("10/50")

    def test_none_counts_default_to_zero(self) -> None:
        label = MagicMock(spec=QLabel)
        server: dict[str, Any] = {}
        ServerDisplayFormatter.update_player_count(label, server)
        label.setText.assert_called_once_with("0/0")

    def test_invalid_counts_default_to_zero(self) -> None:
        label = MagicMock(spec=QLabel)
        server: dict[str, Any] = {"players": "abc", "maxPlayers": "xyz"}
        ServerDisplayFormatter.update_player_count(label, server)
        label.setText.assert_called_once_with("0/0")


class TestUpdateAddresses:
    """Tests for update_addresses (game + query ip:port labels)."""

    def test_both_addresses(self) -> None:
        game_label = MagicMock(spec=QLabel)
        query_label = MagicMock(spec=QLabel)
        server: dict[str, Any] = {
            "ip": "192.168.1.1",
            "port": 2302,
            "portQuery": 2303,
        }
        ServerDisplayFormatter.update_addresses(game_label, query_label, server)
        game_label.setText.assert_called_once_with("192.168.1.1:2302")
        query_label.setText.assert_called_once_with("192.168.1.1:2303")

    def test_query_port_falls_back_to_game_port(self) -> None:
        """No portQuery key → query address uses the game port."""
        game_label = MagicMock(spec=QLabel)
        query_label = MagicMock(spec=QLabel)
        server: dict[str, Any] = {"ip": "192.168.1.1", "port": 2302}
        ServerDisplayFormatter.update_addresses(game_label, query_label, server)
        game_label.setText.assert_called_once_with("192.168.1.1:2302")
        query_label.setText.assert_called_once_with("192.168.1.1:2302")

    def test_none_query_port_falls_back_to_game_port(self) -> None:
        """An explicit portQuery=None also falls back to the game port."""
        game_label = MagicMock(spec=QLabel)
        query_label = MagicMock(spec=QLabel)
        server: dict[str, Any] = {
            "ip": "192.168.1.1",
            "port": 2302,
            "portQuery": None,
        }
        ServerDisplayFormatter.update_addresses(game_label, query_label, server)
        game_label.setText.assert_called_once_with("192.168.1.1:2302")
        query_label.setText.assert_called_once_with("192.168.1.1:2302")

    def test_ip_without_port(self) -> None:
        game_label = MagicMock(spec=QLabel)
        query_label = MagicMock(spec=QLabel)
        server: dict[str, Any] = {"ip": "192.168.1.1"}
        ServerDisplayFormatter.update_addresses(game_label, query_label, server)
        game_label.setText.assert_called_once_with("192.168.1.1")
        query_label.setText.assert_called_once_with("192.168.1.1")

    def test_missing_data_shows_dash(self) -> None:
        game_label = MagicMock(spec=QLabel)
        query_label = MagicMock(spec=QLabel)
        ServerDisplayFormatter.update_addresses(game_label, query_label, {})
        game_label.setText.assert_called_once_with("-")
        query_label.setText.assert_called_once_with("-")


class TestUpdateModsCount:
    """Tests for update_mods_count (lines 102-120)."""

    def test_with_mods_in_details(self) -> None:
        label = MagicMock(spec=QLabel)
        server: dict[str, Any] = {
            "details": {"modIds": ["mod1", "mod2"]},
        }
        ServerDisplayFormatter.update_mods_count(label, server)
        label.setText.assert_called_once()

    def test_with_top_level_mod_ids(self) -> None:
        label = MagicMock(spec=QLabel)
        server: dict[str, Any] = {"modIds": [1, 2, 3]}
        ServerDisplayFormatter.update_mods_count(label, server)
        label.setText.assert_called_once()

    def test_with_no_mods(self) -> None:
        label = MagicMock(spec=QLabel)
        server: dict[str, Any] = {}
        ServerDisplayFormatter.update_mods_count(label, server)
        label.setText.assert_called_once()


class TestUpdateMap:
    """Tests for update_map (lines 122-142)."""

    def test_with_game_time_and_perspective(self) -> None:
        """Tags with time and no3rd are parsed (line 137)."""
        label = MagicMock(spec=QLabel)
        server: dict[str, Any] = {
            "keywords": "08:30,no3rd",
            "map": "chernarus",
        }
        result = ServerDisplayFormatter.update_map(label, server)
        assert result == "08:30"
        label.setText.assert_called_once_with("Chernarus (1PP)")

    def test_with_no_keywords(self) -> None:
        label = MagicMock(spec=QLabel)
        server: dict[str, Any] = {"map": "chernarus"}
        result = ServerDisplayFormatter.update_map(label, server)
        assert result == "N/A"
        label.setText.assert_called_once_with("Chernarus")

    def test_with_only_3rd_perspective(self) -> None:
        label = MagicMock(spec=QLabel)
        server: dict[str, Any] = {"keywords": "3rd", "map": "livonia"}
        result = ServerDisplayFormatter.update_map(label, server)
        assert result == "N/A"
        label.setText.assert_called_once_with("Livonia (3PP)")

    def test_perspective_metadata_takes_precedence(self) -> None:
        """server['perspective'] wins over keyword parsing."""
        label = MagicMock(spec=QLabel)
        server: dict[str, Any] = {
            "keywords": "no3rd",
            "map": "livonia",
            "version": "1.30.164289",
            "perspective": "3PP",
        }
        ServerDisplayFormatter.update_map(label, server)
        label.setText.assert_called_once_with("Livonia (3PP)")

    def test_no3rd_inverted_on_dayz_1_30(self) -> None:
        """On 1.30+, no3rd means third person is enabled."""
        label = MagicMock(spec=QLabel)
        server: dict[str, Any] = {
            "keywords": "battleye,no3rd,external,mod,13:32",
            "map": "namalsk",
            "version": "1.30.164289",
        }
        ServerDisplayFormatter.update_map(label, server)
        label.setText.assert_called_once_with("Namalsk (3PP)")

    def test_no3rd_legacy_on_dayz_1_29(self) -> None:
        label = MagicMock(spec=QLabel)
        server: dict[str, Any] = {
            "keywords": "battleye,no3rd,external,mod,13:32",
            "map": "namalsk",
            "version": "1.29.168204",
        }
        ServerDisplayFormatter.update_map(label, server)
        label.setText.assert_called_once_with("Namalsk (1PP)")


class TestUpdateVersion:
    """Tests for update_version (lines 144-148)."""

    def test_with_version(self) -> None:
        label = MagicMock(spec=QLabel)
        server: dict[str, Any] = {"version": "1.23.145678"}
        ServerDisplayFormatter.update_version(label, server)
        label.setText.assert_called_once_with("1.23.145678")

    def test_without_version(self) -> None:
        label = MagicMock(spec=QLabel)
        ServerDisplayFormatter.update_version(label, {})
        label.setText.assert_called_once_with("Unknown")


class TestUpdateMotd:
    """Tests for update_motd (row visibility follows MOTD presence)."""

    def test_motd_present_shows_row(self) -> None:
        caption = MagicMock(spec=QLabel)
        label = MagicMock(spec=QLabel)
        ServerDisplayFormatter.update_motd(
            caption, label, {"motd": "  Welcome traders!  "}
        )
        label.setText.assert_called_once_with("Welcome traders!")
        label.setVisible.assert_called_once_with(True)
        caption.setVisible.assert_called_once_with(True)

    def test_motd_absent_hides_row(self) -> None:
        caption = MagicMock(spec=QLabel)
        label = MagicMock(spec=QLabel)
        ServerDisplayFormatter.update_motd(caption, label, {})
        label.setText.assert_called_once_with("")
        label.setVisible.assert_called_once_with(False)
        caption.setVisible.assert_called_once_with(False)

    def test_linkify_wraps_urls_and_escapes_rest(self) -> None:
        """URLs become anchors; surrounding text is HTML-escaped."""
        html_text = ServerDisplayFormatter._linkify_motd(
            "Join https://discord.gg/dayz now! <b>now</b>"
        )
        assert '<a href="https://discord.gg/dayz">' in html_text
        assert "&lt;b&gt;now&lt;/b&gt;" in html_text
        assert "<b>now</b>" not in html_text

    def test_linkify_keeps_trailing_punctuation_outside_link(self) -> None:
        """Sentence punctuation after a URL is not part of the link."""
        html_text = ServerDisplayFormatter._linkify_motd(
            "Rules at https://example.com/rules."
        )
        assert '<a href="https://example.com/rules">' in html_text
        assert html_text.endswith("</a>.")

    def test_linkify_escapes_ampersand_in_url(self) -> None:
        """Query ampersands are attribute-escaped inside the href."""
        html_text = ServerDisplayFormatter._linkify_motd(
            "See https://example.com/?a=1&b=2 today"
        )
        assert '<a href="https://example.com/?a=1&amp;b=2">' in html_text

    def test_linkify_newlines_become_breaks(self) -> None:
        """MOTD line breaks render as breaks in the rich-text label."""
        html_text = ServerDisplayFormatter._linkify_motd("line1\nline2")
        assert html_text == "line1<br/>line2"


class TestUpdateVac:
    """Tests for update_vac (lines 171-191)."""

    def test_vac_true(self) -> None:
        label = MagicMock(spec=QLabel)
        server: dict[str, Any] = {"vac": True}
        result = ServerDisplayFormatter.update_vac(label, server)
        assert result is True
        label.setText.assert_called_once_with("Secure (VAC)")

    def test_vac_false(self) -> None:
        label = MagicMock(spec=QLabel)
        server: dict[str, Any] = {"vac": False}
        result = ServerDisplayFormatter.update_vac(label, server)
        assert result is False
        label.setText.assert_called_once_with("Insecure")

    def test_vac_none_shows_unknown(self) -> None:
        """vac_status is None → Unknown (lines 180-181)."""
        label = MagicMock(spec=QLabel)
        server: dict[str, Any] = {}
        result = ServerDisplayFormatter.update_vac(label, server)
        label.setText.assert_called_once_with("Unknown")
        assert result is None


class TestUpdatePassword:
    """Tests for update_password."""

    def test_passworded_shows_lock(self) -> None:
        label = MagicMock(spec=QLabel)
        server: dict[str, Any] = {"password": True}
        result = ServerDisplayFormatter.update_password(label, server)
        assert result is True
        label.setText.assert_called_once_with("\U0001f512 Passworded")

    def test_explicitly_unprotected(self) -> None:
        label = MagicMock(spec=QLabel)
        server: dict[str, Any] = {"password": False}
        result = ServerDisplayFormatter.update_password(label, server)
        assert result is False
        label.setText.assert_called_once_with("No")

    def test_unknown_shows_dash(self) -> None:
        label = MagicMock(spec=QLabel)
        server: dict[str, Any] = {}
        result = ServerDisplayFormatter.update_password(label, server)
        assert result is None
        label.setText.assert_called_once_with("-")

    def test_string_false_is_not_passworded(self) -> None:
        label = MagicMock(spec=QLabel)
        server: dict[str, Any] = {"password": "false"}
        result = ServerDisplayFormatter.update_password(label, server)
        assert result is None
        label.setText.assert_called_once_with("-")


class TestUpdateTimeAndPing:
    """Tests for update_time_and_ping (lines 193-233)."""

    def test_offline_sentinel(self) -> None:
        label = MagicMock(spec=QLabel)
        server: dict[str, Any] = {"ping": 9999}
        result = ServerDisplayFormatter.update_time_and_ping(label, server, "N/A")
        assert result == 9999
        label.setText.assert_called_once_with("Offline")

    def test_good_ping(self) -> None:
        label = MagicMock(spec=QLabel)
        server: dict[str, Any] = {"ping": 45}
        result = ServerDisplayFormatter.update_time_and_ping(label, server, "N/A")
        assert result == 45
        label.setText.assert_called_once_with("45 ms")

    def test_good_ping_with_game_time(self) -> None:
        label = MagicMock(spec=QLabel)
        server: dict[str, Any] = {"ping": 45}
        result = ServerDisplayFormatter.update_time_and_ping(label, server, "08:30")
        assert result == 45
        label.setText.assert_called_once_with("45 ms | \U0001f552 08:30")

    def test_warning_ping(self) -> None:
        label = MagicMock(spec=QLabel)
        server: dict[str, Any] = {"ping": 150}
        result = ServerDisplayFormatter.update_time_and_ping(label, server, "N/A")
        assert result == 150

    def test_error_ping(self) -> None:
        label = MagicMock(spec=QLabel)
        server: dict[str, Any] = {"ping": 300}
        result = ServerDisplayFormatter.update_time_and_ping(label, server, "N/A")
        assert result == 300

    def test_ping_none_uses_palette_default(self) -> None:
        """ping=None → safe_int_conversion returns 0 → green via palette."""
        label = MagicMock(spec=QLabel)
        server: dict[str, Any] = {"ping": None}
        result = ServerDisplayFormatter.update_time_and_ping(label, server, "N/A")
        from gui.theme.colors import current_palette

        palette = current_palette()
        expected = f"color: {palette.TEXT_COLOR_GREEN}; background: transparent;"
        label.setStyleSheet.assert_called_with(expected)
        assert result == 0


class TestSaveServerPreferences:
    """Tests for save_server_preferences (lines 235-259)."""

    def test_saves_on_change(self) -> None:
        prefs = MagicMock()
        prefs.get.return_value = "old_id"
        server: dict[str, Any] = {
            "id": "new_id",
            "name": "Test Server",
            "ip": "192.168.1.1",
            "port": 2302,
        }
        ServerDisplayFormatter.save_server_preferences(
            prefs, server, True, None, 45, "online"
        )
        assert prefs.set.call_count == 8

    def test_skips_save_when_same_server(self) -> None:
        """When current_id == server_id, no save (line 251)."""
        prefs = MagicMock()
        prefs.get.return_value = "same_id"
        server: dict[str, Any] = {
            "id": "same_id",
            "name": "Test Server",
        }
        ServerDisplayFormatter.save_server_preferences(prefs, server, None, None, 0, "")
        prefs.set.assert_not_called()
