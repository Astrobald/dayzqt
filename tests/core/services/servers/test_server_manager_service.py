"""
Tests for ServerManagerService.
Verifies the orchestration of favorites, canonical IDs, and data merging.
"""

from typing import Any
from unittest.mock import MagicMock, patch

import pytest

from core.interfaces.server_interfaces import IFavoritesStore, IServerSource
from core.services.servers.server_manager_service import ServerManagerService


@pytest.fixture
def mock_store() -> MagicMock:
    return MagicMock(spec=IFavoritesStore)


@pytest.fixture
def mock_source() -> MagicMock:
    return MagicMock(spec=IServerSource)


@pytest.fixture
def service(mock_store: MagicMock, mock_source: MagicMock) -> ServerManagerService:
    return ServerManagerService(mock_store, mock_source)


class TestServerManagerService:
    def test_canonical_id_generation(self, service: ServerManagerService) -> None:
        """Test ID generation logic."""
        server = {"ip": "127.0.0.1", "port": 2302}
        assert service._get_canonical_id(server) == "127.0.0.1:2302"

    def test_add_favorite_server(
        self, service: ServerManagerService, mock_store: MagicMock
    ) -> None:
        """Test adding a server delegates to store."""
        server = {"ip": "1.1.1.1", "port": 2302, "name": "Test"}

        service.add_favorite_server(server)

        mock_store.add_favorite.assert_called_once_with(server)

    def test_add_favorite_skips_when_only_id_scheme_differs(
        self, service: ServerManagerService, mock_store: MagicMock
    ) -> None:
        """A non-canonical incoming id must not defeat the equality check."""
        stored = {
            "id": "1.1.1.1:2302",
            "ip": "1.1.1.1",
            "port": 2302,
            "name": "Test",
        }
        incoming = {
            "id": "steam_1.1.1.1_2302",
            "ip": "1.1.1.1",
            "port": 2302,
            "name": "Test",
        }
        mock_store.is_favorite.return_value = True
        mock_store.load_favorite_servers.return_value = [stored]

        result = service.add_favorite_server(incoming)

        assert result is False
        mock_store.add_favorite.assert_not_called()

    def test_remove_favorite_server_by_canonical_id(
        self, service: ServerManagerService, mock_store: MagicMock
    ) -> None:
        """
        Test removing a server uses canonical ID, even if input has a different ID.
        """
        # Input has a BattleMetrics ID
        server_input = {"ip": "1.1.1.1", "port": 2302, "id": "123456"}

        service.remove_favorite_server(server_input)

        # Should remove by canonical ID
        mock_store.remove_favorite.assert_called_once_with("1.1.1.1:2302")

    def test_is_favorite_by_canonical_id(
        self, service: ServerManagerService, mock_store: MagicMock
    ) -> None:
        """
        Test checking favorite status uses canonical ID.
        """
        server_input = {"ip": "1.1.1.1", "port": 2302, "id": "steam_1.1.1.1_2302"}
        mock_store.is_favorite.return_value = True

        result = service.is_favorite(server_input)

        assert result is True
        mock_store.is_favorite.assert_called_once_with("1.1.1.1:2302")

    def test_get_favorite_servers_merging(
        self,
        service: ServerManagerService,
        mock_store: MagicMock,
        mock_source: MagicMock,
    ) -> None:
        """
        Test that get_favorite_servers returns stored data, and fetches missing data from API.
        """
        # Setup:
        # 1. Store has 2 favorites (IDs only or stale data)
        mock_store.get_favorite_server_ids.return_value = [
            "1.1.1.1:2302",
            "2.2.2.2:2402",
        ]

        # 2. Fallback store has stale data for Server 1, but NOTHING for Server 2
        # This simulates a case where Server 2 was tagged but its data was lost/not saved in fallback
        mock_store.load_favorite_servers.return_value = [
            {"ip": "1.1.1.1", "port": 2302, "name": "Stale Name 1"}
        ]

        # 3. API Source finds fresh data for Server 2 (the missing one)
        def get_by_ip_port(ip: str, port: int) -> dict[str, Any] | None:
            if ip == "2.2.2.2":
                return {"ip": "2.2.2.2", "port": 2402, "name": "Recovered Name 2"}
            return None

        mock_source.get_server_by_ip_port.side_effect = get_by_ip_port

        # Execute
        results = service.get_favorite_servers()

        # Verify
        assert len(results) == 2

        # Server 1 should be the stored data (even if stale - refreshing is done elsewhere)
        s1 = next(s for s in results if s["ip"] == "1.1.1.1")
        assert s1["name"] == "Stale Name 1"

        # Server 2 should be the recovered data from API
        s2 = next(s for s in results if s["ip"] == "2.2.2.2")
        assert s2["name"] == "Recovered Name 2"

    def test_get_favorite_servers_handles_missing_fallback(
        self,
        service: ServerManagerService,
        mock_store: MagicMock,
        mock_source: MagicMock,
    ) -> None:
        """
        Test handling of a favorite that is tagged but missing from fallback store.
        """
        # Tagged but not in fallback
        mock_store.get_favorite_server_ids.return_value = ["1.1.1.1:2302"]
        mock_store.load_favorite_servers.return_value = []

        # API finds it
        mock_source.get_server_by_ip_port.return_value = {
            "ip": "1.1.1.1",
            "port": 2302,
            "name": "Recovered Server",
        }

        results = service.get_favorite_servers()

        assert len(results) == 1
        assert results[0]["name"] == "Recovered Server"

    def test_get_favorite_servers_filters_zombies(
        self,
        service: ServerManagerService,
        mock_store: MagicMock,
    ) -> None:
        """
        Test that servers in fallback store but NOT in favorite_ids (zombies) are filtered out.
        """
        # Only Server 1 is tagged as favorite
        mock_store.get_favorite_server_ids.return_value = ["1.1.1.1:2302"]

        # Fallback store has both Server 1 AND a zombie Server 2
        mock_store.load_favorite_servers.return_value = [
            {"ip": "1.1.1.1", "port": 2302, "name": "Real Favorite"},
            {"ip": "2.2.2.2", "port": 2402, "name": "Zombie Server"},
        ]

        results = service.get_favorite_servers()

        # Should only return the real favorite
        assert len(results) == 1
        assert results[0]["ip"] == "1.1.1.1"
        assert results[0]["name"] == "Real Favorite"


class TestAddFavoriteBranches:
    """add_favorite_server guard and logging branches."""

    def test_empty_data_returns_false(self, service: ServerManagerService) -> None:
        assert service.add_favorite_server({}) is False

    def test_missing_ip_returns_false(self, service: ServerManagerService) -> None:
        assert service.add_favorite_server({"port": 2302}) is False

    def test_missing_port_returns_false(self, service: ServerManagerService) -> None:
        assert service.add_favorite_server({"ip": "1.2.3.4"}) is False

    def test_name_match_different_id_logs_ip_change(
        self, service: ServerManagerService, mock_store: MagicMock
    ) -> None:
        server = {"ip": "1.2.3.4", "port": 2302, "name": "My Server"}
        mock_store.is_favorite.return_value = False
        mock_store.get_favorites.return_value = [
            {"id": "9.9.9.9:2302", "name": "my server", "ip": "9.9.9.9", "port": 2302}
        ]
        mock_store.add_favorite.return_value = True
        assert service.add_favorite_server(server) is True
        mock_store.add_favorite.assert_called_once_with(server)

    def test_favorite_with_null_name_does_not_crash(
        self, service: ServerManagerService, mock_store: MagicMock
    ) -> None:
        """A favorite whose name is None must not break the duplicate scan."""
        server = {"ip": "1.2.3.4", "port": 2302, "name": "My Server"}
        mock_store.is_favorite.return_value = False
        mock_store.get_favorites.return_value = [
            {"id": "9.9.9.9:2302", "name": None, "ip": "9.9.9.9", "port": 2302}
        ]
        mock_store.add_favorite.return_value = True
        assert service.add_favorite_server(server) is True
        mock_store.add_favorite.assert_called_once_with(server)

    def test_no_name_match_logs_new_favorite(
        self, service: ServerManagerService, mock_store: MagicMock
    ) -> None:
        server = {"ip": "1.2.3.4", "port": 2302, "name": "Fresh"}
        mock_store.is_favorite.return_value = False
        mock_store.get_favorites.return_value = []
        mock_store.add_favorite.return_value = True
        assert service.add_favorite_server(server) is True

    def test_same_name_same_id_still_adds(
        self, service: ServerManagerService, mock_store: MagicMock
    ) -> None:
        """Same name AND same canonical id -> loop finds fav but ids equal -> no break."""
        server = {"ip": "1.2.3.4", "port": 2302, "name": "Same"}
        mock_store.is_favorite.return_value = False
        mock_store.get_favorites.return_value = [
            {"id": "1.2.3.4:2302", "name": "Same", "ip": "1.2.3.4", "port": 2302}
        ]
        mock_store.add_favorite.return_value = True
        assert service.add_favorite_server(server) is True

    def test_unnamed_server_logs_unknown(
        self, service: ServerManagerService, mock_store: MagicMock
    ) -> None:
        server = {"ip": "1.2.3.4", "port": 2302}
        mock_store.is_favorite.return_value = False
        mock_store.add_favorite.return_value = True
        assert service.add_favorite_server(server) is True


class TestRemoveFavoriteBranches:
    """remove_favorite_server / by_id branches."""

    def test_remove_without_canonical_warns(
        self, service: ServerManagerService, mock_store: MagicMock
    ) -> None:
        service.remove_favorite_server({"name": "NoAddr"})
        mock_store.remove_favorite.assert_not_called()

    def test_remove_by_id_delegates(
        self, service: ServerManagerService, mock_store: MagicMock
    ) -> None:
        service.remove_favorite_server_by_id("1.2.3.4:2302")
        mock_store.remove_favorite.assert_called_once_with("1.2.3.4:2302")

    def test_is_favorite_without_canonical_false(
        self, service: ServerManagerService
    ) -> None:
        assert service.is_favorite({"name": "NoAddr"}) is False


class TestGetFavoriteServersFetchBranches:
    """Missing-id fetch loop: minimal object, bad id, source error."""

    def _service_with_missing(
        self, mock_store: MagicMock, mock_source: MagicMock
    ) -> ServerManagerService:
        mock_store.get_favorite_server_ids.return_value = ["10.0.0.1:2302"]
        mock_store.load_favorite_servers.return_value = []
        return ServerManagerService(mock_store, mock_source)

    def test_missing_id_fetch_returns_server(
        self, mock_store: MagicMock, mock_source: MagicMock
    ) -> None:
        svc = self._service_with_missing(mock_store, mock_source)
        mock_source.get_server_by_ip_port.return_value = {
            "ip": "10.0.0.1",
            "port": 2302,
            "name": "Fetched",
        }
        result = svc.get_favorite_servers()
        assert len(result) == 1
        assert result[0]["name"] == "Fetched"

    def test_missing_id_not_found_creates_minimal(
        self, mock_store: MagicMock, mock_source: MagicMock
    ) -> None:
        svc = self._service_with_missing(mock_store, mock_source)
        mock_source.get_server_by_ip_port.return_value = None
        result = svc.get_favorite_servers()
        assert len(result) == 1
        assert result[0]["name"] == "Favorite 10.0.0.1:2302"
        assert result[0]["ip"] == "10.0.0.1"

    def test_missing_id_ipv6_creates_minimal(
        self, mock_store: MagicMock, mock_source: MagicMock
    ) -> None:
        """IPv6 canonical ids contain extra colons; port is the last part."""
        mock_store.get_favorite_server_ids.return_value = ["::1:2302"]
        mock_store.load_favorite_servers.return_value = []
        svc = ServerManagerService(mock_store, mock_source)
        mock_source.get_server_by_ip_port.return_value = None
        result = svc.get_favorite_servers()
        assert len(result) == 1
        assert result[0]["ip"] == "::1"
        assert result[0]["port"] == 2302
        mock_source.get_server_by_ip_port.assert_called_once_with("::1", 2302)

    def test_invalid_canonical_id_warns(
        self, mock_store: MagicMock, mock_source: MagicMock
    ) -> None:
        mock_store.get_favorite_server_ids.return_value = ["badid-no-colon"]
        mock_store.load_favorite_servers.return_value = []
        svc = ServerManagerService(mock_store, mock_source)
        result = svc.get_favorite_servers()
        assert result == []

    def test_source_error_logged_and_skipped(
        self, mock_store: MagicMock, mock_source: MagicMock
    ) -> None:
        svc = self._service_with_missing(mock_store, mock_source)
        mock_source.get_server_by_ip_port.side_effect = OSError("net down")
        result = svc.get_favorite_servers()
        assert result == []


class TestFinalBranches:
    """Signal properties and rare add/get branches."""

    def test_signal_properties_delegate(
        self, service: ServerManagerService, mock_store: MagicMock
    ) -> None:
        _ = service.favorite_added
        _ = service.favorite_removed

    def test_add_favorite_name_without_canonical(
        self, service: ServerManagerService, mock_store: MagicMock
    ) -> None:
        """canonical_id None + name set -> elif branch."""
        server = {"ip": "1.2.3.4", "port": 2302, "name": "Named"}
        mock_store.is_favorite.return_value = False
        mock_store.add_favorite.return_value = True
        with patch.object(ServerManagerService, "_get_canonical_id", return_value=None):
            assert service.add_favorite_server(server) is True

    # The previous two-pass ("populated during lock") scenario no longer applies:
    # get_favorite_servers now performs a single pass entirely under the lock.
