"""Tests for ServerTableModel.update_servers_incremental."""

from __future__ import annotations

from typing import Any, cast
from unittest.mock import MagicMock

import pytest
from PyQt6.QtCore import QModelIndex

from core.services.geolocation.country_resolver import CountryResolver
from gui.server_browser.view.server_table_model import ServerTableModel


@pytest.fixture
def resolver() -> CountryResolver:
    CountryResolver._instance = None
    instance = CountryResolver.get_instance()
    instance.clear()
    return instance


@pytest.fixture
def model(resolver: CountryResolver) -> ServerTableModel:
    m = ServerTableModel(
        server_manager_service=MagicMock(),
        headers=["Name", "Country", "Players"],
        country_resolver=resolver,
    )
    return m


def _server(server_id: str, name: str, players: int = 10) -> dict[str, object]:
    return {
        "id": server_id,
        "ip": f"1.2.3.{int(server_id[1:])}",
        "port": 2302,
        "name": name,
        "players": players,
        "maxPlayers": 50,
    }


def test_incremental_keeps_row_count_on_same_identities(
    model: ServerTableModel,
) -> None:
    """Same servers, same order, in-place update."""
    servers = [_server("s1", "Alpha"), _server("s2", "Beta")]
    model.set_servers(servers)
    assert model.rowCount() == 2

    # Same identities, updated names
    new_servers = [_server("s1", "Alpha (updated)"), _server("s2", "Beta")]

    data_changed: list[tuple[QModelIndex, QModelIndex]] = []
    model.dataChanged.connect(lambda tl, br, _roles: data_changed.append((tl, br)))

    model.update_servers_incremental(new_servers)
    assert model.rowCount() == 2
    assert cast(dict[str, Any], model.get_server(0))["name"] == "Alpha (updated)"
    # dataChanged should have fired once for the full range
    assert len(data_changed) == 1
    tl, br = data_changed[0]
    assert tl.row() == 0
    assert br.row() == 1


def test_incremental_skips_when_nothing_changed(
    model: ServerTableModel,
) -> None:
    servers = [_server("s1", "Alpha")]
    model.set_servers(servers)

    fired: list[object] = []
    model.dataChanged.connect(lambda tl, br, _roles: fired.append(tl))
    model.modelReset.connect(lambda: fired.append("reset"))

    model.update_servers_incremental(servers)
    assert fired == []


def test_incremental_falls_back_to_reset_on_different_identities(
    model: ServerTableModel,
) -> None:
    """If identities change (e.g. different page), use full reset."""
    servers = [_server("s1", "Alpha"), _server("s2", "Beta")]
    model.set_servers(servers)

    new_servers = [
        _server("s1", "Alpha"),
        _server("s2", "Beta"),
        _server("s3", "Gamma"),
    ]
    reset_count = 0
    model.modelReset.connect(lambda: None)  # ensure signal exists

    def _on_reset() -> None:
        nonlocal reset_count
        reset_count += 1

    model.modelReset.connect(_on_reset)

    model.update_servers_incremental(new_servers)
    assert model.rowCount() == 3
    # Different identities -> modelReset fired
    assert reset_count >= 1


def test_incremental_preserves_selection_state(
    model: ServerTableModel,
) -> None:
    """In-place update must not call beginResetModel (preserves view state)."""
    servers = [_server("s1", "Alpha"), _server("s2", "Beta")]
    model.set_servers(servers)

    reset_count = 0

    def _on_reset() -> None:
        nonlocal reset_count
        reset_count += 1

    model.modelReset.connect(_on_reset)

    # Same identities, attribute change
    new_servers = [
        _server("s1", "Alpha (new)"),
        _server("s2", "Beta (new)"),
    ]
    model.update_servers_incremental(new_servers)
    # NO modelReset for in-place update
    assert reset_count == 0
    assert cast(dict[str, Any], model.get_server(0))["name"] == "Alpha (new)"


def test_incremental_falls_back_to_ip_port_when_no_id(
    model: ServerTableModel,
) -> None:
    """Servers without ``id`` are matched by ``ip:port``."""
    s1 = {"ip": "1.2.3.4", "port": 2302, "name": "Alpha"}
    s2 = {"ip": "5.6.7.8", "port": 2302, "name": "Beta"}
    model.set_servers([s1, s2])

    new_servers = [
        {"ip": "1.2.3.4", "port": 2302, "name": "Alpha (updated)"},
        {"ip": "5.6.7.8", "port": 2302, "name": "Beta"},
    ]
    model.update_servers_incremental(new_servers)
    # In-place update preserves row count
    assert model.rowCount() == 2
    assert cast(dict[str, Any], model.get_server(0))["name"] == "Alpha (updated)"


def test_incremental_on_empty_initial(
    model: ServerTableModel,
) -> None:
    """First call with non-empty list behaves like set_servers."""
    servers = [_server("s1", "Alpha")]
    model.update_servers_incremental(servers)
    assert model.rowCount() == 1
    assert cast(dict[str, Any], model.get_server(0))["name"] == "Alpha"
