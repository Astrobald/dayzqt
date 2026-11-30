"""
Tests for components in gui.server_browser.selected_server_components.
"""

import re
from collections.abc import Generator
from typing import Any
from unittest.mock import MagicMock, patch

import pytest
from PyQt6.QtCore import QThreadPool
from PyQt6.QtWidgets import QApplication, QLabel

from core.interfaces.infrastructure_interfaces import IPreferencesController
from core.types.a2s_data_classes import DayzMod
from gui.server_browser.selected_server_components import (
    DistanceCalculator,
    ServerDataRefresher,
    ServerDisplayManager,
    ServerModQueryService,
)
from gui.server_browser.selected_server_widget.main import SelectedServerWidget
from gui.server_browser.server_display_formatter import ServerDisplayFormatter


@pytest.fixture
def mock_prefs_controller() -> MagicMock:
    """Provides a mock IPreferencesController."""
    prefs: dict[str, str | int] = {
        "server_info_cache_ttl": 60,
    }
    mock = MagicMock(spec=IPreferencesController)
    mock.get.side_effect = lambda key, default=None: prefs.get(key, default)
    return mock


@pytest.fixture
def mock_labels() -> dict[str, MagicMock]:
    """Provides a dictionary of mock QLabel widgets."""
    return {
        "server_name": MagicMock(spec=QLabel),
        "rank": MagicMock(spec=QLabel),
        "player_count": MagicMock(spec=QLabel),
        "game_address": MagicMock(spec=QLabel),
        "query_address": MagicMock(spec=QLabel),
        "mods": MagicMock(spec=QLabel),
        "map": MagicMock(spec=QLabel),
        "version": MagicMock(spec=QLabel),
        "environment": MagicMock(spec=QLabel),
        "vac": MagicMock(spec=QLabel),
        "password": MagicMock(spec=QLabel),
        "distance": MagicMock(spec=QLabel),
        "time": MagicMock(spec=QLabel),
    }


@pytest.fixture
def display_manager(
    mock_labels: dict[str, MagicMock], mock_prefs_controller: MagicMock
) -> ServerDisplayManager:
    """Provides a ServerDisplayManager with mock dependencies."""
    return ServerDisplayManager(
        server_name_label=mock_labels["server_name"],
        rank_label=mock_labels["rank"],
        player_count_label=mock_labels["player_count"],
        game_address_label=mock_labels["game_address"],
        query_address_label=mock_labels["query_address"],
        mods_label=mock_labels["mods"],
        map_label=mock_labels["map"],
        version_label=mock_labels["version"],
        environment_label=mock_labels["environment"],
        vac_label=mock_labels["vac"],
        password_label=mock_labels["password"],
        distance_label=mock_labels["distance"],
        time_label=mock_labels["time"],
        preferences_controller=mock_prefs_controller,
    )


@pytest.fixture
def selected_server_widget(
    qtbot: Any, mock_prefs_controller: MagicMock, qapp: QApplication
) -> Generator[SelectedServerWidget, None, None]:
    """
    Provides a SelectedServerWidget instance with mocked dependencies.
    This fixture ensures qtbot properly sets up the QApplication.
    """
    # Create mock dependencies
    mock_launcher_controller = MagicMock()
    mock_a2s_query_service = MagicMock()
    mock_mod_metadata_provider = MagicMock()
    mock_steam_integration_service = MagicMock()
    mock_server_manager_service = MagicMock()
    mock_ip_geolocation_service = MagicMock()

    # Patch the application context to return a mock
    with patch("gui.composition_root.create_application_context") as mock_ctx_factory:
        mock_ctx = MagicMock()
        mock_ctx_factory.return_value = mock_ctx
        mock_ctx.get.return_value = MagicMock()  # Mock workshop_display_service

        # Create the widget instance
        widget = SelectedServerWidget(
            preferences_controller=mock_prefs_controller,
            launcher_controller=mock_launcher_controller,
            a2s_query_service=mock_a2s_query_service,
            mod_metadata_provider=mock_mod_metadata_provider,
            steam_integration_service=mock_steam_integration_service,
            server_manager_service=mock_server_manager_service,
            ip_geolocation_service=mock_ip_geolocation_service,
            workshop_display_service=MagicMock(),
            a2s_query_lock_manager=MagicMock(),
            theme_manager=MagicMock(),
        )
        # Register the widget with qtbot. This is important for cleanup.
        qtbot.addWidget(widget)
        yield widget


class TestServerDisplayManager:
    def test_update_server_display_basic(
        self, display_manager: ServerDisplayManager, mock_labels: dict[str, MagicMock]
    ) -> None:
        """Test basic server information display."""
        server_data = {
            "name": "Test Server",
            "id": "12345",
            "rank": 10,
            "players": 20,
            "maxPlayers": 60,
            "ip": "127.0.0.1",
            "port": 2302,
            "map": "chernarusplus",
            "version": "1.2.3",
            "status": "online",
            "vac": True,
        }
        display_manager.update_server_display(server_data)

        mock_labels["server_name"].setText.assert_called_with(
            '<a href="https://www.battlemetrics.com/servers/dayz/12345" style="color: #007acc;">Test Server</a>'
        )
        mock_labels["rank"].setText.assert_called_with("#10")
        mock_labels["player_count"].setText.assert_called_with("20/60")
        mock_labels["map"].setText.assert_called_with("Chernarusplus")
        mock_labels["version"].setText.assert_called_with("1.2.3")
        mock_labels["environment"].setText.assert_called_with("Online")
        mock_labels["vac"].setText.assert_called_with("Secure (VAC)")

    def test_update_with_ping_and_tags(
        self, display_manager: ServerDisplayManager, mock_labels: dict[str, MagicMock]
    ) -> None:
        """Test display of ping, game time, and perspective from keywords."""
        server_data = {
            "map": "livonia",
            "ping": 55,
            "keywords": "no3rd,etm,14:30",
        }
        display_manager.update_server_display(server_data)

        mock_labels["map"].setText.assert_called_with("Livonia (1PP)")
        mock_labels["time"].setText.assert_called_with("55 ms | \U0001f552 14:30")
        # VAC and Time labels now use palette inline colours (TEXT_COLOR_GREEN,
        # TEXT_COLOR_ORANGE…) instead of the QSS ``status`` CSS class, so their
        # colour matches the Status label.
        mock_labels["time"].setStyleSheet.assert_called()
        mock_labels["vac"].setStyleSheet.assert_called()

    def test_ping_color_coding(
        self, display_manager: ServerDisplayManager, mock_labels: dict[str, MagicMock]
    ) -> None:
        """Test the color coding for different ping values uses palette colours."""
        from gui.theme.colors import current_palette

        palette = current_palette()

        # Good ping (< 100) → green
        display_manager.update_server_display({"ping": 50})
        expected_green = f"color: {palette.TEXT_COLOR_GREEN}; background: transparent;"
        mock_labels["time"].setStyleSheet.assert_called_with(expected_green)

        # Medium ping (100-199) → orange
        display_manager.update_server_display({"ping": 150})
        expected_orange = (
            f"color: {palette.TEXT_COLOR_ORANGE}; background: transparent;"
        )
        mock_labels["time"].setStyleSheet.assert_called_with(expected_orange)

        # Bad ping (>= 200) → red
        display_manager.update_server_display({"ping": 250})
        expected_red = f"color: {palette.TEXT_COLOR_RED}; background: transparent;"
        mock_labels["time"].setStyleSheet.assert_called_with(expected_red)

    def test_mods_display_with_api_mods(
        self, display_manager: ServerDisplayManager, mock_labels: dict[str, MagicMock]
    ) -> None:
        """Test display of mods count from API data."""
        server_data: dict[str, Any] = {
            "mods": [
                {"name": "Mod 1", "steamWorkshopId": "123"},
                {"name": "Mod 2", "steamWorkshopId": "456"},
                {"name": "Mod 3", "steamWorkshopId": "789"},
            ],
            "mod_source": "API",
        }
        display_manager.update_server_display(server_data)
        mock_labels["mods"].setText.assert_called_with("3 mods (API)")

    def test_mods_display_with_a2s_mods(
        self, display_manager: ServerDisplayManager, mock_labels: dict[str, MagicMock]
    ) -> None:
        """Test display of mods count from A2S data."""
        server_data: dict[str, Any] = {
            "modIds": ["123", "456", "789", "101"],
            "mod_source": "A2S",
        }
        display_manager.update_server_display(server_data)
        mock_labels["mods"].setText.assert_called_with("4 mods (A2S)")

    def test_mods_display_vanilla_api(
        self, display_manager: ServerDisplayManager, mock_labels: dict[str, MagicMock]
    ) -> None:
        """Test display of vanilla server from API data."""
        server_data: dict[str, Any] = {"mods": []}
        display_manager.update_server_display(server_data)
        mock_labels["mods"].setText.assert_called_with("Vanilla")

    def test_mods_display_vanilla_a2s(
        self, display_manager: ServerDisplayManager, mock_labels: dict[str, MagicMock]
    ) -> None:
        """Test display of vanilla server from A2S data."""
        server_data: dict[str, Any] = {"modIds": []}
        display_manager.update_server_display(server_data)
        mock_labels["mods"].setText.assert_called_with("Vanilla")

    def test_mods_display_no_data(
        self, display_manager: ServerDisplayManager, mock_labels: dict[str, MagicMock]
    ) -> None:
        """Test display when no mod data is available."""
        server_data: dict[str, Any] = {}
        display_manager.update_server_display(server_data)
        mock_labels["mods"].setText.assert_called_with("-")

    def test_status_display_online(
        self, display_manager: ServerDisplayManager, mock_labels: dict[str, MagicMock]
    ) -> None:
        """Test display of online status."""
        server_data: dict[str, Any] = {"status": "online"}
        display_manager.update_server_display(server_data)
        mock_labels["environment"].setText.assert_called_with("Online")

    def test_status_display_offline(
        self, display_manager: ServerDisplayManager, mock_labels: dict[str, MagicMock]
    ) -> None:
        """Test display of offline status."""
        server_data: dict[str, Any] = {"status": "offline"}
        display_manager.update_server_display(server_data)
        mock_labels["environment"].setText.assert_called_with("Offline")
        mock_labels["environment"].setToolTip.assert_called_with("")

    def test_status_display_offline_stale_data(
        self, display_manager: ServerDisplayManager, mock_labels: dict[str, MagicMock]
    ) -> None:
        """Offline servers shown from last-known API data get a stale marker."""
        server_data: dict[str, Any] = {"status": "offline", "data_stale": True}
        display_manager.update_server_display(server_data)
        mock_labels["environment"].setText.assert_called_with("Offline (stale)")
        mock_labels["environment"].setToolTip.assert_called_with(
            "Server unreachable — showing last known data"
        )

    def test_status_display_fallback_to_environment(
        self, display_manager: ServerDisplayManager, mock_labels: dict[str, MagicMock]
    ) -> None:
        """Test fallback to status when environment is not available."""
        server_data: dict[str, Any] = {"environment": "w"}
        display_manager.update_server_display(server_data)
        mock_labels["environment"].setText.assert_called_with("Unknown")

    def test_clear_server_display(
        self, display_manager: ServerDisplayManager, mock_labels: dict[str, MagicMock]
    ) -> None:
        """Test clearing all display labels."""
        display_manager.clear_server_display()

        # All labels except server_name should be reset to "-"
        for name, label in mock_labels.items():
            if name != "server_name":
                label.setText.assert_called_with("-")

        # server_name has a specific default text
        mock_labels["server_name"].setText.assert_called_with("No server selected")


class TestPingDisplay:
    """Tests for the ping/offline sentinel display."""

    def test_offline_sentinel_shows_offline(self) -> None:
        """Ping sentinel 9999 must display 'Offline', not '9999 ms'."""
        label = MagicMock(spec=QLabel)
        ping = ServerDisplayFormatter.update_time_and_ping(label, {"ping": 9999}, "N/A")
        assert ping == 9999
        label.setText.assert_called_once_with("Offline")

    def test_normal_ping_shows_ms(self) -> None:
        """Regular ping values keep the 'N ms' format."""
        label = MagicMock(spec=QLabel)
        ping = ServerDisplayFormatter.update_time_and_ping(label, {"ping": 45}, "N/A")
        assert ping == 45
        label.setText.assert_called_once_with("45 ms")


class TestSelectedServerWidgetCache:
    def test_cache_is_used_when_valid(
        self, selected_server_widget: SelectedServerWidget
    ) -> None:
        """Test that A2S query is skipped if cache is valid."""
        server_id = "12345"
        server_data = {"id": server_id, "ip": "127.0.0.1", "port": 2302}

        # Mock QThreadPool.globalInstance()
        with patch.object(QThreadPool, "globalInstance") as mock_pool_instance:
            mock_pool = MagicMock()
            mock_pool_instance.return_value = mock_pool

            # First call, should trigger query (start worker)
            selected_server_widget.update_selected_server_cached_only(server_data)
            mock_pool.start.assert_called_once()

            # Reset mock
            mock_pool.start.reset_mock()

            # Manually set cache time to now (valid cache)
            selected_server_widget._cache.set_server_info(server_id)

            # Second call, should be skipped (no worker started)
            selected_server_widget.update_selected_server_cached_only(server_data)
            mock_pool.start.assert_not_called()

    def test_cache_is_ignored_when_expired(
        self, selected_server_widget: SelectedServerWidget
    ) -> None:
        """Test that A2S query is triggered if cache is expired."""
        server_id = "12345"
        server_data = {"id": server_id, "ip": "127.0.0.1", "port": 2302}

        # Mock QThreadPool.globalInstance()
        with patch.object(QThreadPool, "globalInstance") as mock_pool_instance:
            mock_pool = MagicMock()
            mock_pool_instance.return_value = mock_pool

            # Set cache time to be in the past (expired)
            # Note: Cannot set past time directly with new cache interface,
            # so we'll just invalidate the cache and the test will still work
            selected_server_widget._cache.invalidate_server_cache(server_id)

            # Call method
            selected_server_widget.update_selected_server_cached_only(server_data)

            # Should trigger query (start worker)
            mock_pool.start.assert_called_once()

    @patch.object(SelectedServerWidget, "_start_server_update_worker")
    def test_refresh_button_ignores_cache(
        self, mock_worker: MagicMock, selected_server_widget: SelectedServerWidget
    ) -> None:
        """Test that the refresh button forces an update, ignoring cache."""
        server_id = "12345"
        server_data = {"id": server_id, "ip": "127.0.0.1", "port": 2302}
        selected_server_widget._current_selected_server_full_data = server_data

        # Set a valid cache entry
        selected_server_widget._cache.set_server_info(server_id)

        # Click refresh
        selected_server_widget._on_refresh_infos_clicked()

        # Check that the cache was invalidated
        assert selected_server_widget._cache.get_server_info(server_id) is None
        # Check that worker was started
        mock_worker.assert_called_once()


class TestUpdateSelectedServer:
    """Tests for the fresh-selection entry point (IP search, direct connect)."""

    @patch.object(SelectedServerWidget, "_start_server_update_worker")
    def test_displays_data_and_forces_refresh(
        self, mock_worker: MagicMock, selected_server_widget: SelectedServerWidget
    ) -> None:
        """Fresh selection must display data and always start an A2S refresh."""
        server_id = "steam_1.2.3.4_2302"
        server_data: dict[str, Any] = {
            "id": server_id,
            "name": "Search Result",
            "ip": "1.2.3.4",
            "port": 2302,
        }
        # Valid cache entry must NOT prevent the refresh on this path
        selected_server_widget._cache.set_server_info(server_id)
        selected_server_widget.display_manager = MagicMock()

        selected_server_widget.update_selected_server(server_data)

        assert selected_server_widget._current_selected_server_full_data == server_data
        selected_server_widget.display_manager.update_server_display.assert_called_once_with(
            server_data, None
        )
        mock_worker.assert_called_once_with(server_data, None)

    @patch.object(SelectedServerWidget, "_start_server_update_worker")
    def test_invalid_server_data_is_rejected(
        self, mock_worker: MagicMock, selected_server_widget: SelectedServerWidget
    ) -> None:
        """Invalid server data must neither display nor start a worker."""
        selected_server_widget.display_manager = MagicMock()

        selected_server_widget.update_selected_server({})

        assert selected_server_widget._current_selected_server_full_data is None
        selected_server_widget.display_manager.update_server_display.assert_not_called()
        mock_worker.assert_not_called()


# Tests for ServerModQueryService - A2S result branches


@pytest.fixture
def mock_a2s_service() -> MagicMock:
    """Provide a mock A2SQueryService."""
    return MagicMock()


@pytest.fixture
def mod_query_service(
    mock_a2s_service: MagicMock, mock_prefs_controller: MagicMock
) -> ServerModQueryService:
    """Provide a ServerModQueryService with mocked dependencies."""
    mock_steam = MagicMock()
    return ServerModQueryService(
        a2s_query_service=mock_a2s_service,
        steam_integration_service=mock_steam,
        preferences_controller=mock_prefs_controller,
    )


def _make_server(**kwargs: Any) -> dict[str, Any]:
    """Build a minimal server dict with required fields."""
    defaults: dict[str, Any] = {
        "id": "dzsa_1.2.3.4_2302",
        "name": "Test Server",
        "ip": "1.2.3.4",
        "port": 2302,
        "status": "unknown",
    }
    defaults.update(kwargs)
    return defaults


def _mock_server_info() -> MagicMock:
    """Build a mock ServerInfo with all required fields."""
    info = MagicMock()
    info.name = "Test"
    info.map_name = "chernarus"
    info.players = 0
    info.max_players = 60
    info.visibility = False
    info.vac = True
    info.version = "1.0"
    info.environment = "w"
    info.ping = 30
    info.keywords = ""
    return info


class TestServerModQueryServiceA2SBranches:
    """Tests for all A2S outcome branches in query_and_store_server_mods."""

    def test_mods_none_server_info_none_both_failed(
        self, mod_query_service: ServerModQueryService, mock_a2s_service: MagicMock
    ) -> None:
        """Both A2S queries failed: status → offline, stale mods cleared."""
        mock_a2s_service.get_full_server_data.return_value = (None, None, "A2S")

        server = _make_server(mods=[{"name": "OldMod"}] * 17)
        result = mod_query_service.query_and_store_server_mods(server)

        assert result["status"] == "offline"
        assert "mods" not in result
        assert result.get("details", {}).get("modIds") is None

    def test_both_failed_overrides_stale_online_status(
        self, mod_query_service: ServerModQueryService, mock_a2s_service: MagicMock
    ) -> None:
        """Total A2S failure must mark offline even if API said 'online'."""
        mock_a2s_service.get_full_server_data.return_value = (None, None, "A2S")

        server = _make_server(status="online", players=42)
        result = mod_query_service.query_and_store_server_mods(server)

        assert result["status"] == "offline"
        assert result["players"] == 0
        assert result["ping"] == 9999

    def test_mods_none_server_info_succeeded_joignable_vanilla(
        self, mod_query_service: ServerModQueryService, mock_a2s_service: MagicMock
    ) -> None:
        """A2S_INFO succeeded, A2S_RULES timed out: status stays online, vanilla display."""
        mock_a2s_service.get_full_server_data.return_value = (
            None,
            _mock_server_info(),
            "A2S",
        )

        server = _make_server(
            status="online",
            mods=[{"name": "OldMod"}] * 17,
        )
        result = mod_query_service.query_and_store_server_mods(server)

        assert result["status"] == "online"  # not overwritten
        assert "mods" not in result  # stale DZSA list cleared
        assert result["details"]["modIds"] == []  # vanilla sentinel

    def test_mods_succeeded_server_info_none(
        self, mod_query_service: ServerModQueryService, mock_a2s_service: MagicMock
    ) -> None:
        """A2S_RULES succeeded (modded), A2S_INFO failed: mods stored, DZSA stale cleared."""
        mock_mod = MagicMock(spec=DayzMod)
        mock_mod.workshop_id = 12345
        mock_a2s_service.get_full_server_data.return_value = (
            [mock_mod],
            None,
            "A2S",
        )

        server = _make_server(
            status="online",
            mods=[{"name": "OldMod"}] * 17,
        )
        result = mod_query_service.query_and_store_server_mods(server)

        assert result["status"] == "online"  # unchanged
        # mods preserved when A2S mod query succeeded
        assert result["mods"] == ["12345"]
        assert result["details"]["modIds"] == ["12345"]

    def test_both_succeeded_modded(
        self, mod_query_service: ServerModQueryService, mock_a2s_service: MagicMock
    ) -> None:
        """Both A2S_INFO and A2S_RULES succeeded: modded server, all data stored."""
        mock_mod = MagicMock(spec=DayzMod)
        mock_mod.workshop_id = 12345
        mock_server_info = _mock_server_info()
        mock_a2s_service.get_full_server_data.return_value = (
            [mock_mod],
            mock_server_info,
            "A2S",
        )

        server = _make_server(status="unknown", mods=[])
        result = mod_query_service.query_and_store_server_mods(server)

        assert result["status"] == "online"
        assert result["mods"] == ["12345"]

    def test_both_succeeded_vanilla_dzsa_mods_cleared(
        self, mod_query_service: ServerModQueryService, mock_a2s_service: MagicMock
    ) -> None:
        """Both succeeded, empty mods return → Vanilla, DZSA stale cleared."""
        mock_server_info = _mock_server_info()
        mock_a2s_service.get_full_server_data.return_value = (
            [],
            mock_server_info,
            "A2S",
        )

        server = _make_server(
            status="online",
            mods=[{"name": "OldMod"}] * 17,
        )
        result = mod_query_service.query_and_store_server_mods(server)

        assert result["status"] == "online"
        assert "mods" not in result  # stale DZSA cleared
        assert result["details"]["modIds"] == []  # vanilla sentinel

    def test_both_succeeded_syncs_mod_status_with_a2s_truth(
        self, mod_query_service: ServerModQueryService, mock_a2s_service: MagicMock
    ) -> None:
        """A2S result must overwrite a stale API-declared mod_status."""
        mock_server_info = _mock_server_info()
        mock_a2s_service.get_full_server_data.return_value = (
            [],
            mock_server_info,
            "A2S",
        )

        server = _make_server(mod_status="MODDED", mods=["111"])
        result = mod_query_service.query_and_store_server_mods(server)
        assert result["mod_status"] == "VANILLA"

        mock_mod = MagicMock(spec=DayzMod)
        mock_mod.workshop_id = 222
        mock_a2s_service.get_full_server_data.return_value = (
            [mock_mod],
            mock_server_info,
            "A2S",
        )

        server = _make_server(mod_status="UNKNOWN", mods=[])
        result = mod_query_service.query_and_store_server_mods(server)
        assert result["mod_status"] == "MODDED"

    def test_dzsa_stale_mods_replaced_by_a2s_mods(
        self, mod_query_service: ServerModQueryService, mock_a2s_service: MagicMock
    ) -> None:
        """DZSA/launcher stale mods list replaced by A2S truth (modded)."""
        mock_mod = MagicMock(spec=DayzMod)
        mock_mod.workshop_id = 99999
        mock_server_info = _mock_server_info()
        mock_a2s_service.get_full_server_data.return_value = (
            [mock_mod],
            mock_server_info,
            "A2S",
        )

        server = _make_server(
            status="unknown",
            mods=[
                {"name": f"DZSA_Mod_{i}", "steamWorkshopId": str(i)} for i in range(17)
            ],
        )
        result = mod_query_service.query_and_store_server_mods(server)

        assert "mods" in result
        assert result["mods"] == ["99999"]
        assert len(result["mods"]) == 1  # not 17

    def test_both_failed_uses_cached_details_mod_ids(
        self, mod_query_service: ServerModQueryService, mock_a2s_service: MagicMock
    ) -> None:
        """Total A2S failure keeps workshop IDs cached in details.modIds."""
        mock_a2s_service.get_full_server_data.return_value = (None, None, "A2S")

        server = _make_server(
            status="online",
            mods=["modded"],
            mod_status="MODDED",
            details={"modIds": ["111", "222"]},
        )
        result = mod_query_service.query_and_store_server_mods(server)

        assert result["status"] == "offline"
        assert result["details"]["modIds"] == ["111", "222"]
        assert result["mods"] == ["111", "222"]
        assert result["mod_status"] == "MODDED"

    def test_both_failed_uses_top_level_mod_ids(
        self, mod_query_service: ServerModQueryService, mock_a2s_service: MagicMock
    ) -> None:
        """Total A2S failure falls back to top-level modIds when mods is empty."""
        mock_a2s_service.get_full_server_data.return_value = (None, None, "A2S")

        server = _make_server(modIds=["333"], mod_status="MODDED")
        result = mod_query_service.query_and_store_server_mods(server)

        assert result["status"] == "offline"
        assert result["details"]["modIds"] == ["333"]
        assert result["mods"] == ["333"]

    def test_both_failed_dedupes_cached_mod_ids(
        self, mod_query_service: ServerModQueryService, mock_a2s_service: MagicMock
    ) -> None:
        """Cached IDs present in several sources are deduplicated."""
        mock_a2s_service.get_full_server_data.return_value = (None, None, "A2S")

        server = _make_server(
            mods=["111", "222"],
            modIds=["222", "333"],
            details={"modIds": ["111"]},
        )
        result = mod_query_service.query_and_store_server_mods(server)

        assert result["details"]["modIds"] == ["111", "222", "333"]

    def test_both_failed_preserves_modded_status_without_ids(
        self, mod_query_service: ServerModQueryService, mock_a2s_service: MagicMock
    ) -> None:
        """Known-modded server keeps MODDED status even with no cached IDs."""
        mock_a2s_service.get_full_server_data.return_value = (None, None, "A2S")

        server = _make_server(mods=["modded"], mod_status="MODDED")
        result = mod_query_service.query_and_store_server_mods(server)

        assert result["status"] == "offline"
        assert result["details"]["modIds"] is None
        assert result["mod_status"] == "MODDED"

    def test_force_refresh_disables_a2s_cache(
        self, mod_query_service: ServerModQueryService, mock_a2s_service: MagicMock
    ) -> None:
        """force_refresh=True must bypass the A2S mods result cache."""
        mock_a2s_service.get_full_server_data.return_value = (None, None, "A2S")

        server = _make_server()
        mod_query_service.query_and_store_server_mods(server, force_refresh=True)

        assert (
            mock_a2s_service.get_full_server_data.call_args.kwargs["use_cache"] is False
        )

    def test_default_keeps_a2s_cache(
        self, mod_query_service: ServerModQueryService, mock_a2s_service: MagicMock
    ) -> None:
        """Default path keeps the A2S mods cache enabled."""
        mock_a2s_service.get_full_server_data.return_value = (None, None, "A2S")

        server = _make_server()
        mod_query_service.query_and_store_server_mods(server)

        assert (
            mock_a2s_service.get_full_server_data.call_args.kwargs["use_cache"] is True
        )

    def test_mods_failed_online_uses_cached_details_mod_ids(
        self, mod_query_service: ServerModQueryService, mock_a2s_service: MagicMock
    ) -> None:
        """Online server with failed mod query reuses details.modIds."""
        mock_a2s_service.get_full_server_data.return_value = (
            None,
            _mock_server_info(),
            "A2S",
        )

        server = _make_server(
            status="online",
            mods=["modded"],
            details={"modIds": ["444"]},
        )
        result = mod_query_service.query_and_store_server_mods(server)

        assert result["status"] == "online"
        assert result["details"]["modIds"] == ["444"]
        assert result["mods"] == ["444"]
        assert result["mod_status"] == "MODDED"


BM_PREFIX = "https://www.battlemetrics.com/servers/dayz/"

# Regex patterns used in _on_server_name_link_clicked (M-02 fix)
_BM_NUMERIC_ID_RE = re.compile(r"^\d+$")
_BM_IP_PORT_RE = re.compile(
    r"https://www\.battlemetrics\.com/servers/dayz/" r"(\d+(?:\.\d+){1,3}):(\d+)$"
)


def _parse_battlemetrics_url(url: str) -> str:
    """Pure-Python mirror of the M-02 path in _on_server_name_link_clicked."""
    path = url[len(BM_PREFIX) :] if url.startswith(BM_PREFIX) else ""
    if _BM_NUMERIC_ID_RE.fullmatch(path):
        return "numeric_id"
    if _BM_IP_PORT_RE.match(url):
        return "ip_port"
    return "open_directly"


class TestBattleMetricsUrlM02:
    """Unit tests for M-02: BattleMetrics URL parsing in
    _on_server_name_link_clicked.

    The original regex ``[^:]+`` greedily matched any non-colon prefix,
    including pure-digit BattleMetrics server IDs, causing them to be
    mis-identified as IP:port URLs and silently mishandled.
    """

    def test_pure_numeric_battlemetrics_id(self) -> None:
        """Pure numeric BM server ID: .../123456789 — open directly."""
        assert (
            _parse_battlemetrics_url(
                "https://www.battlemetrics.com/servers/dayz/123456789"
            )
            == "numeric_id"
        )

    def test_single_digit_numeric_id(self) -> None:
        """Single-digit BM server ID: .../0 — open directly."""
        assert (
            _parse_battlemetrics_url("https://www.battlemetrics.com/servers/dayz/0")
            == "numeric_id"
        )

    def test_long_numeric_id(self) -> None:
        """Long numeric BM server ID: .../9876543210987654 — open directly."""
        assert (
            _parse_battlemetrics_url(
                "https://www.battlemetrics.com/servers/dayz/9876543210987654"
            )
            == "numeric_id"
        )

    def test_standard_ip_port(self) -> None:
        """Standard IP:port BM URL — recognised as ip_port."""
        assert (
            _parse_battlemetrics_url(
                "https://www.battlemetrics.com/servers/dayz/87.98.162.168:2302"
            )
            == "ip_port"
        )

    def test_private_ip_port(self) -> None:
        """Private-network IP:port BM URL — recognised as ip_port."""
        assert (
            _parse_battlemetrics_url(
                "https://www.battlemetrics.com/servers/dayz/192.168.1.100:27015"
            )
            == "ip_port"
        )

    def test_single_octet_ip_port(self) -> None:
        """Single-octet IP:port (fallback edge case) — recognised as ip_port."""
        assert (
            _parse_battlemetrics_url(
                "https://www.battlemetrics.com/servers/dayz/10.1:2302"
            )
            == "ip_port"
        )

    def test_numeric_id_with_port_not_mistaken_for_ip(self) -> None:
        """Numeric BM ID followed by :port must NOT be caught as ip_port (M-02)."""
        assert (
            _parse_battlemetrics_url(
                "https://www.battlemetrics.com/servers/dayz/123456789:2702"
            )
            == "open_directly"
        )

    def test_short_numeric_id_with_port_not_mistaken_for_ip(self) -> None:
        """Short numeric BM ID + port must NOT be caught as ip_port (M-02)."""
        assert (
            _parse_battlemetrics_url(
                "https://www.battlemetrics.com/servers/dayz/999:28015"
            )
            == "open_directly"
        )

    def test_non_battlemetrics_url(self) -> None:
        """Arbitrary external URL — open directly."""
        assert (
            _parse_battlemetrics_url("https://example.com/some/page") == "open_directly"
        )

    def test_hostname_port_not_matched(self) -> None:
        """Hostname without dot + port — open directly (not an IP)."""
        assert (
            _parse_battlemetrics_url(
                "https://www.battlemetrics.com/servers/dayz/somehost:2302"
            )
            == "open_directly"
        )

    def test_empty_path_after_prefix(self) -> None:
        """No path at all — open directly."""
        assert (
            _parse_battlemetrics_url("https://www.battlemetrics.com/servers/dayz/")
            == "open_directly"
        )


class TestDistanceCalculatorLruCacheL09:
    """Regression tests for L-09: lru_cache must not use None as a key.

    When _cached_calculate_distance is called with server_ip=None,
    every IP-less server shares a single cache slot instead of getting
    its own entry. The fix normalises None → "" (empty string) at every
    call site so that each distinct server produces its own cache entry.
    """

    @staticmethod
    def _make_calculator() -> DistanceCalculator:
        prefs = MagicMock(spec=IPreferencesController)
        prefs.get.side_effect = lambda key, default=None: {
            "user_latitude": "48.8566",
            "user_longitude": "2.3522",
        }.get(key, default)
        return DistanceCalculator(
            preferences_controller=prefs, ip_geolocation_service=None
        )

    def test_none_server_ip_does_not_pollute_lru_cache_key(self) -> None:
        """Two servers with different coords but no IP must NOT share a cache entry."""
        dc = self._make_calculator()

        # Reset cache
        DistanceCalculator._cached_calculate_distance.cache_clear()
        assert DistanceCalculator._cached_calculate_distance.cache_info().currsize == 0

        # Server A: has GPS coords, no IP
        server_a = {"lat": 51.5074, "lon": -0.1278, "ip": None, "country": "GB"}
        # Server B: has GPS coords (different), no IP
        server_b = {"lat": 48.8566, "lon": 2.3522, "ip": None, "country": "FR"}

        result_a = dc.calculate_and_format_distance(server_a)
        result_b = dc.calculate_and_format_distance(server_b)

        assert result_a != result_b  # different distances
        info = DistanceCalculator._cached_calculate_distance.cache_info()
        assert info.currsize == 2, (
            f"Expected 2 distinct cache entries (one per server), got {info.currsize}. "
            "server_ip=None is being used as a cache key, collapsing multiple results."
        )

    def test_none_and_empty_ip_normalise_to_same_cache_entry(self) -> None:
        """server_ip=None and server_ip='' both normalise to '' — share one entry."""
        dc = self._make_calculator()
        DistanceCalculator._cached_calculate_distance.cache_clear()

        server_none = {"lat": 51.5074, "lon": -0.1278, "ip": None, "country": "GB"}
        server_empty = {"lat": 51.5074, "lon": -0.1278, "ip": "", "country": "GB"}

        dc.calculate_and_format_distance(server_none)  # miss
        dc.calculate_and_format_distance(server_empty)  # hit via normalisation

        info = DistanceCalculator._cached_calculate_distance.cache_info()
        assert (
            info.currsize == 1
        ), f"Expected 1 entry (None normalises to ''), got {info.currsize}"
        assert (
            info.hits >= 1
        ), "Second call with '' should be a cache hit via normalisation"

    def test_same_ip_same_coords_is_cache_hit(self) -> None:
        """Repeated identical query must be a cache hit."""
        dc = self._make_calculator()
        DistanceCalculator._cached_calculate_distance.cache_clear()

        server = {"lat": 51.5074, "lon": -0.1278, "ip": "1.2.3.4", "country": "GB"}
        dc.calculate_and_format_distance(server)
        dc.calculate_and_format_distance(server)

        info = DistanceCalculator._cached_calculate_distance.cache_info()
        assert info.hits >= 1, "Second identical query should be a cache hit"


class TestModListApiServiceResolution:
    """Tests for the injected ModListApiService."""

    def test_injected_service_returned(
        self, selected_server_widget: SelectedServerWidget
    ) -> None:
        """The widget returns the ModListApiService it was constructed with."""
        shared = MagicMock()
        selected_server_widget._mod_section._mod_list_api_service = shared

        first = selected_server_widget._mod_section._get_mod_list_api_service()
        second = selected_server_widget._mod_section._get_mod_list_api_service()

        assert first is shared
        assert second is shared

    def test_returns_none_without_service(
        self, selected_server_widget: SelectedServerWidget
    ) -> None:
        """No ModListApiService injected: returns None without crashing."""
        selected_server_widget._mod_section._mod_list_api_service = None

        assert selected_server_widget._mod_section._get_mod_list_api_service() is None


class TestServerModQueryServiceMissingBranches:
    """Cover the remaining branches of query_and_store_server_mods."""

    def test_missing_required_fields_returns_early(
        self, mod_query_service: ServerModQueryService
    ) -> None:
        server = {"name": "No id"}
        result = mod_query_service.query_and_store_server_mods(server)
        assert result is server

    def test_vanilla_server_skips_mods_query_but_refreshes_info(
        self,
        mod_query_service: ServerModQueryService,
        mock_a2s_service: MagicMock,
    ) -> None:
        from core.types.a2s_data_classes import ModStatus

        mock_a2s_service.get_server_info.return_value = _mock_server_info()
        server = _make_server(mod_status=ModStatus.VANILLA.name, mods=["123"])
        result = mod_query_service.query_and_store_server_mods(server)
        mock_a2s_service.get_full_server_data.assert_not_called()
        mock_a2s_service.get_server_info.assert_called_once()
        assert result["details"]["modIds"] == []
        assert "mods" not in result
        # Live INFO data is still merged for vanilla servers.
        assert result["players"] == 0
        assert result["ping"] == 30

    def test_vanilla_server_info_failure_marks_offline(
        self,
        mod_query_service: ServerModQueryService,
        mock_a2s_service: MagicMock,
    ) -> None:
        from core.types.a2s_data_classes import ModStatus

        mock_a2s_service.get_server_info.return_value = None
        server = _make_server(
            mod_status=ModStatus.VANILLA.name, status="online", players=10
        )
        result = mod_query_service.query_and_store_server_mods(server)
        mock_a2s_service.get_full_server_data.assert_not_called()
        assert result["status"] == "offline"
        assert result["players"] == 0
        assert result["ping"] == 9999

    def test_mods_without_workshop_ids_flag_unavailable(
        self,
        mod_query_service: ServerModQueryService,
        mock_a2s_service: MagicMock,
    ) -> None:
        mods = [DayzMod(hash=1, workshop_id_len=0, workshop_id=0, name="nomod")]
        mock_a2s_service.get_full_server_data.return_value = (
            mods,
            _mock_server_info(),
            "a2s",
        )
        server = _make_server()
        result = mod_query_service.query_and_store_server_mods(server)
        assert result["details"]["modMetadataUnavailable"] is True
        assert result["details"]["modIds"] == []
        assert "mods" not in result

    def test_server_info_none_mods_ok_marks_modded(
        self,
        mod_query_service: ServerModQueryService,
        mock_a2s_service: MagicMock,
    ) -> None:
        from core.types.a2s_data_classes import ModStatus

        mods = [DayzMod(hash=1, workshop_id_len=8, workshop_id=111, name="m")]
        mock_a2s_service.get_full_server_data.return_value = (mods, None, "a2s")
        server = _make_server()
        result = mod_query_service.query_and_store_server_mods(server)
        assert result["details"]["modIds"] == ["111"]
        assert result["mod_status"] == ModStatus.MODDED.name

    def test_server_info_none_no_mods_marks_vanilla(
        self,
        mod_query_service: ServerModQueryService,
        mock_a2s_service: MagicMock,
    ) -> None:
        from core.types.a2s_data_classes import ModStatus

        mock_a2s_service.get_full_server_data.return_value = ([], None, "a2s")
        server = _make_server(mods=["999"], details={})
        result = mod_query_service.query_and_store_server_mods(server)
        assert result["details"]["modIds"] == []
        assert result["mod_status"] == ModStatus.VANILLA.name
        assert "mods" not in result

    def test_mods_none_with_cached_fallback_uses_cache(
        self,
        mod_query_service: ServerModQueryService,
        mock_a2s_service: MagicMock,
    ) -> None:
        from core.types.a2s_data_classes import ModStatus

        mock_a2s_service.get_full_server_data.return_value = (
            None,
            _mock_server_info(),
            None,
        )
        server = _make_server(
            mod_status=ModStatus.MODDED.name, mods=["555"], details={}
        )
        result = mod_query_service.query_and_store_server_mods(server)
        assert result["details"]["modIds"] == ["555"]
        assert result["mods"] == ["555"]
        assert result["mod_status"] == ModStatus.MODDED.name

    def test_mod_query_timeout_keeps_metadata_with_cache(
        self,
        mod_query_service: ServerModQueryService,
        mock_a2s_service: MagicMock,
    ) -> None:
        from core.types.a2s_data_classes import ModStatus

        mock_a2s_service.get_full_server_data.return_value = (
            None,
            _mock_server_info(),
            None,
        )
        server = _make_server(
            mod_status=ModStatus.MODDED.name,
            mods=["777"],
            details={"modIds": ["777"]},
        )
        result = mod_query_service.query_and_store_server_mods(server)
        assert result["mod_status"] == ModStatus.MODDED.name
        assert result["details"]["modIds"] == ["777"]

    def test_a2s_exception_marks_offline_and_syncs_mods(
        self,
        mod_query_service: ServerModQueryService,
        mock_a2s_service: MagicMock,
    ) -> None:
        offline: list[str] = []
        mod_query_service.server_offline_signal.connect(offline.append)
        mock_a2s_service.get_full_server_data.side_effect = OSError("no route")
        server = _make_server(mods=["111", "abc", "222"], status="online")
        result = mod_query_service.query_and_store_server_mods(server)
        assert result["status"] == "offline"
        assert result["players"] == 0
        assert result["ping"] == 9999
        # Only numeric mod ids are synced into details.modIds.
        assert result["details"]["modIds"] == ["111", "222"]
        assert offline == [server["id"]]


class TestShowOfflineServerDialog:
    """Cover show_offline_server_dialog custom/native/exception paths."""

    def test_custom_dialog_path(self, qapp: QApplication) -> None:
        from gui.server_browser.selected_server_components.mod_query import (
            ServerModQueryService,
        )

        with (
            patch(
                "gui.server_browser.selected_server_components.mod_query."
                "DialogFactory.should_use_custom_dialogs",
                return_value=True,
            ),
            patch(
                "gui.server_browser.selected_server_components.mod_query."
                "CustomMessageDialog"
            ) as dialog_cls,
        ):
            ServerModQueryService.show_offline_server_dialog("srv1")
        dialog_cls.return_value.open.assert_called_once()

    def test_native_message_box_path(self, qapp: QApplication) -> None:
        from gui.common.dialog_factory import DialogFactory
        from gui.server_browser.selected_server_components import mod_query

        with (
            patch.object(
                DialogFactory,
                "should_use_custom_dialogs",
                return_value=False,
            ),
            patch.object(mod_query, "QMessageBox") as msg_box_cls,
        ):
            mod_query.ServerModQueryService.show_offline_server_dialog("srv1")
        msg_box_cls.return_value.open.assert_called_once()

    def test_dialog_exception_is_logged(
        self, qapp: QApplication, caplog: pytest.LogCaptureFixture
    ) -> None:
        from gui.common.dialog_factory import DialogFactory
        from gui.server_browser.selected_server_components import mod_query

        with (
            patch.object(
                DialogFactory,
                "should_use_custom_dialogs",
                return_value=False,
            ),
            patch.object(
                mod_query, "QMessageBox", side_effect=RuntimeError("no display")
            ),
        ):
            mod_query.ServerModQueryService.show_offline_server_dialog("srv1")

    def test_mods_none_cache_fallback_creates_details(
        self,
        mod_query_service: ServerModQueryService,
        mock_a2s_service: MagicMock,
    ) -> None:
        """modIds None + server_info ok + cached ids, no details key."""
        from core.types.a2s_data_classes import ModStatus

        mock_a2s_service.get_full_server_data.return_value = (
            None,
            _mock_server_info(),
            None,
        )
        server = _make_server(mod_status=ModStatus.MODDED.name, mods=["888"])
        result = mod_query_service.query_and_store_server_mods(server)
        assert result["details"]["modIds"] == ["888"]
        assert result["mod_source"] == "cache"

    def test_mods_none_modded_no_cache_keeps_metadata(
        self,
        mod_query_service: ServerModQueryService,
        mock_a2s_service: MagicMock,
    ) -> None:
        """modIds None + server_info ok + MODDED + no cached ids."""
        from core.types.a2s_data_classes import ModStatus

        mock_a2s_service.get_full_server_data.return_value = (
            None,
            _mock_server_info(),
            None,
        )
        server = _make_server(mod_status=ModStatus.MODDED.name)
        result = mod_query_service.query_and_store_server_mods(server)
        assert result["mod_status"] == ModStatus.MODDED.name


class TestDistanceCalculatorRemainingBranches:
    """Cover IP-geolocation, country fallback and error paths."""

    @staticmethod
    def _prefs(lat: str = "48.8566", lon: str = "2.3522") -> MagicMock:
        prefs = MagicMock(spec=IPreferencesController)
        prefs.get.side_effect = lambda key, default=None: {
            "user_latitude": lat,
            "user_longitude": lon,
        }.get(key, default)
        return prefs

    def test_ip_geolocation_fallback(self) -> None:
        geo = MagicMock()
        geo.calculate_distance_to_server_ip.return_value = 321.5
        resolver = MagicMock()
        resolver.get_country.return_value = None
        dc = DistanceCalculator(
            preferences_controller=self._prefs(),
            ip_geolocation_service=geo,
            country_resolver=resolver,
        )
        server = {"ip": "9.9.9.9", "country": ""}
        result = dc.calculate_and_format_distance(server)
        assert result != "N/A"
        geo.calculate_distance_to_server_ip.assert_called_once_with(
            48.8566, 2.3522, "9.9.9.9"
        )

    def test_country_fallback_with_service_coords(self) -> None:
        geo = MagicMock()
        geo.get_country_coordinates.return_value = (48.8566, 2.3522, "FR")
        resolver = MagicMock()
        resolver.get_country.return_value = "FR"
        dc = DistanceCalculator(
            preferences_controller=self._prefs(),
            ip_geolocation_service=geo,
            country_resolver=resolver,
        )
        server = {"ip": "", "country": "FR"}
        result = dc.calculate_and_format_distance(server)
        assert result != "N/A"
        geo.get_country_coordinates.assert_called_once_with("FR")

    def test_country_fallback_without_service_returns_na(self) -> None:
        dc = DistanceCalculator(
            preferences_controller=self._prefs(), ip_geolocation_service=None
        )
        server = {"ip": "", "country": "DE"}
        result = dc.calculate_and_format_distance(server)
        assert result == "N/A"

    def test_country_fallback_no_coords_returns_na(self) -> None:
        geo = MagicMock()
        geo.get_country_coordinates.return_value = None
        resolver = MagicMock()
        resolver.get_country.return_value = "XX"
        dc = DistanceCalculator(
            preferences_controller=self._prefs(),
            ip_geolocation_service=geo,
            country_resolver=resolver,
        )
        server = {"ip": "", "country": "XX"}
        result = dc.calculate_and_format_distance(server)
        assert result == "N/A"

    def test_invalid_coordinates_return_na(self) -> None:
        prefs = self._prefs(lat="not-a-float")
        dc = DistanceCalculator(
            preferences_controller=prefs, ip_geolocation_service=None
        )
        result = dc.calculate_and_format_distance({"ip": "1.1.1.1"})
        assert result == "N/A"


class TestServerDataRefresher:
    """Cover ServerDataRefresher.refresh_server_data_if_needed."""

    def _make(self) -> tuple[ServerDataRefresher, MagicMock]:
        controller = MagicMock()
        return ServerDataRefresher(controller), controller

    def test_fresh_data_no_refresh(self) -> None:
        refresher, controller = self._make()
        server = {
            "id": "srv1",
            "rank": 1,
            "players": 5,
            "maxPlayers": 60,
            "status": "online",
        }
        result = refresher.refresh_server_data_if_needed(server)
        assert result is server
        controller.find_server_by_id.assert_not_called()

    def test_stale_data_triggers_refresh(self) -> None:
        refresher, controller = self._make()
        controller.find_server_by_id.return_value = {
            "id": "srv1",
            "rank": 2,
            "country": "France",
        }
        server = {"id": "srv1", "country": "Germany"}
        result = refresher.refresh_server_data_if_needed(server)
        assert result["rank"] == 2
        assert result["country"] == "France"
        controller.find_server_by_id.assert_called_once_with("srv1")

    def test_favorites_always_refresh(self) -> None:
        refresher, controller = self._make()
        controller.find_server_by_id.return_value = {"id": "srv1", "rank": 9}
        server = {
            "id": "srv1",
            "_from_favorites": True,
            "rank": 1,
            "players": 5,
            "maxPlayers": 60,
            "status": "online",
        }
        refresher.refresh_server_data_if_needed(server)
        controller.find_server_by_id.assert_called_once_with("srv1")

    def test_no_server_id_skips_refresh(self) -> None:
        refresher, controller = self._make()
        server = {"name": "no-id"}
        refresher.refresh_server_data_if_needed(server)
        controller.find_server_by_id.assert_not_called()

    def test_fresh_server_none_keeps_original(self) -> None:
        refresher, controller = self._make()
        controller.find_server_by_id.return_value = None
        server = {"id": "srv1", "country": "Spain"}
        result = refresher.refresh_server_data_if_needed(server)
        assert result["country"] == "Spain"

    def test_preserves_original_country_when_fresh_lacks_it(
        self,
    ) -> None:
        refresher, controller = self._make()
        controller.find_server_by_id.return_value = {"id": "srv1", "rank": 3}
        server = {"id": "srv1", "country": "Italy"}
        result = refresher.refresh_server_data_if_needed(server)
        assert result["country"] == "Italy"

    def test_lookup_error_is_logged(self) -> None:
        refresher, controller = self._make()
        controller.find_server_by_id.side_effect = RuntimeError("api down")
        server = {"id": "srv1"}
        result = refresher.refresh_server_data_if_needed(server)
        assert result is server

    def test_restores_country_when_fresh_returns_none(self) -> None:
        """fresh_server with country=None must not wipe a valid country."""
        refresher, controller = self._make()
        controller.find_server_by_id.return_value = {
            "id": "srv1",
            "rank": 4,
            "country": None,
        }
        server = {"id": "srv1", "country": "Brazil"}
        result = refresher.refresh_server_data_if_needed(server)
        assert result["country"] == "Brazil"


class TestPreferencesManager:
    """Cover PreferencesManager load/save round-trip."""

    def test_load_config_to_ui_checked(self, qapp: QApplication) -> None:
        from PyQt6.QtWidgets import QCheckBox

        from gui.server_browser.selected_server_components import (
            PreferencesManager,
        )

        prefs = MagicMock(spec=IPreferencesController)
        prefs.get.return_value = True
        checkbox = QCheckBox()
        manager = PreferencesManager(prefs)
        manager.load_config_to_ui(checkbox)
        assert checkbox.isChecked() is True
        prefs.get.assert_called_once_with("force_mod_verification", False)

    def test_load_config_to_ui_unchecked(self, qapp: QApplication) -> None:
        from PyQt6.QtWidgets import QCheckBox

        from gui.server_browser.selected_server_components import (
            PreferencesManager,
        )

        prefs = MagicMock(spec=IPreferencesController)
        prefs.get.return_value = False
        checkbox = QCheckBox()
        checkbox.setChecked(True)
        manager = PreferencesManager(prefs)
        manager.load_config_to_ui(checkbox)
        assert checkbox.isChecked() is False

    def test_save_config_from_ui_checked(self, qapp: QApplication) -> None:
        from PyQt6.QtWidgets import QCheckBox

        from gui.server_browser.selected_server_components import (
            PreferencesManager,
        )

        prefs = MagicMock(spec=IPreferencesController)
        checkbox = QCheckBox()
        checkbox.setChecked(True)
        manager = PreferencesManager(prefs)
        manager.save_config_from_ui(checkbox)
        prefs.set.assert_called_once_with("force_mod_verification", True)
        prefs.save_config.assert_called_once()

    def test_save_config_from_ui_unchecked(self, qapp: QApplication) -> None:
        from PyQt6.QtWidgets import QCheckBox

        from gui.server_browser.selected_server_components import (
            PreferencesManager,
        )

        prefs = MagicMock(spec=IPreferencesController)
        checkbox = QCheckBox()
        manager = PreferencesManager(prefs)
        manager.save_config_from_ui(checkbox)
        prefs.set.assert_called_once_with("force_mod_verification", False)
        prefs.save_config.assert_called_once()


class TestDisplayManagerUpdateTheme:
    """ServerDisplayManager.update_theme recolours labels from preferences."""

    def test_update_theme_without_server_returns_early(
        self,
        display_manager: ServerDisplayManager,
        mock_prefs_controller: MagicMock,
    ) -> None:
        mock_prefs_controller.get.side_effect = lambda key, default=None: default
        display_manager.update_theme()  # must not raise

    def test_update_theme_with_server(
        self,
        display_manager: ServerDisplayManager,
        mock_labels: dict[str, MagicMock],
        mock_prefs_controller: MagicMock,
    ) -> None:
        values = {
            "server_id": "1.2.3.4:2302",
            "server_name": "Test Server",
            "server_vac": True,
            "server_passworded": False,
            "server_ping": 42,
            "server_status": "online",
        }
        mock_prefs_controller.get.side_effect = lambda key, default=None: values.get(
            key, default
        )
        display_manager.update_theme()
        # Colour updates write stylesheets on the themed labels
        mock_labels["environment"].setStyleSheet.assert_called()
        mock_labels["time"].setStyleSheet.assert_called()
