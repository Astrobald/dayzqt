"""End-to-end flow: server selection drives the A2S update worker.

These tests exercise the real ``update_selected_server`` -> ``Worker`` ->
``_on_server_update_finished`` chain on the global QThreadPool, with only the
service boundaries (data refresher, mod query) mocked.
"""

from __future__ import annotations

import threading
from typing import Any
from unittest.mock import patch

import pytest

from gui.server_browser.selected_server_widget.main import SelectedServerWidget


def _server(server_id: str, mod_ids: list[str]) -> dict[str, Any]:
    return {
        "id": server_id,
        "name": f"Server {server_id}",
        "ip": "1.2.3.4",
        "port": 27015,
        "details": {"modIds": mod_ids},
    }


@pytest.mark.usefixtures("qapp")
def test_select_server_emits_updated_data_with_mod_ids(
    selected_server_widget: SelectedServerWidget, qtbot: Any
) -> None:
    """Selecting a server runs the update worker and emits the result."""
    widget = selected_server_widget

    emitted: list[dict[str, Any]] = []
    widget.server_data_updated.connect(emitted.append)

    with (
        patch.object(
            widget.data_refresher,
            "refresh_server_data_if_needed",
            side_effect=lambda server: dict(server, details={"modIds": ["111", "222"]}),
        ),
        patch.object(
            widget.mod_query_service,
            "query_and_store_server_mods",
            side_effect=lambda server, **kwargs: server,
        ),
    ):
        widget.update_selected_server(_server("srv-a", []), None)

        qtbot.waitUntil(lambda: widget._final_mod_ids == ["111", "222"], timeout=5000)
        qtbot.waitUntil(lambda: len(emitted) == 1, timeout=5000)

    assert emitted[0]["details"]["modIds"] == ["111", "222"]
    current = widget._current_selected_server_full_data
    assert current is not None and current["id"] == "srv-a"


@pytest.mark.usefixtures("qapp")
def test_second_selection_discards_stale_worker_result(
    selected_server_widget: SelectedServerWidget, qtbot: Any
) -> None:
    """A slow worker for server A must not overwrite the newer selection B."""
    widget = selected_server_widget

    gate = threading.Event()
    entered = threading.Event()

    def refresh_side_effect(server: dict[str, Any]) -> dict[str, Any]:
        if server.get("id") == "srv-a":
            entered.set()
            gate.wait(timeout=10)
            return dict(server, details={"modIds": ["aaa"]})
        return dict(server, details={"modIds": ["bbb"]})

    emitted: list[dict[str, Any]] = []
    widget.server_data_updated.connect(emitted.append)

    with (
        patch.object(
            widget.data_refresher,
            "refresh_server_data_if_needed",
            side_effect=refresh_side_effect,
        ),
        patch.object(
            widget.mod_query_service,
            "query_and_store_server_mods",
            side_effect=lambda server, **kwargs: server,
        ),
    ):
        # Select A: its worker blocks inside the refresher.
        widget.update_selected_server(_server("srv-a", []), None)
        assert entered.wait(timeout=5000), "worker for server A never started"

        # Select B while A is still in flight: B's worker completes immediately.
        widget.update_selected_server(_server("srv-b", []), None)
        qtbot.waitUntil(lambda: widget._final_mod_ids == ["bbb"], timeout=5000)

        # Let A's stale worker finish: its result must be discarded.
        gate.set()
        qtbot.wait(200)

    current = widget._current_selected_server_full_data
    assert current is not None and current["id"] == "srv-b"
    assert widget._final_mod_ids == ["bbb"]
    assert all(e.get("details", {}).get("modIds") != ["aaa"] for e in emitted)
