"""End-to-end flow: "Find Mods" API query and service signal wiring.

Covers the user journey: click Find Mods -> API query worker -> result merged
into the selected server, plus the service -> widget signal wiring for
offline servers and query progress.
"""

from __future__ import annotations

from typing import Any
from unittest.mock import patch

import pytest

from gui.common.dialog_factory import DialogFactory
from gui.server_browser.selected_server_widget.main import SelectedServerWidget

_SERVER: dict[str, Any] = {
    "id": "srv-1",
    "name": "Test Server",
    "ip": "1.2.3.4",
    "port": 27015,
}


def _select_server(widget: SelectedServerWidget) -> None:
    """Put the widget in the 'server selected' state without a worker."""
    widget._current_selected_server_full_data = dict(_SERVER)
    widget._controller.select_server(dict(_SERVER))


@pytest.mark.usefixtures("qapp")
def test_find_mods_api_result_is_stored_and_emitted(
    selected_server_widget: SelectedServerWidget, qtbot: Any
) -> None:
    """Find Mods -> API result -> modIds stored, signal emitted, UI restored."""
    widget = selected_server_widget
    _select_server(widget)

    captured: dict[str, Any] = {}

    def fake_query(*args: Any, **kwargs: Any) -> None:
        captured["args"] = args
        captured["on_finished"] = args[5]
        captured["on_error"] = args[6]

    emitted: list[dict[str, Any]] = []
    widget.server_data_updated.connect(emitted.append)

    with (
        patch.object(widget._mod_section, "query_mods_from_api_source", fake_query),
        patch.object(DialogFactory, "information") as info_mock,
    ):
        widget._on_find_mods_clicked()
        assert widget.find_mods_button is not None
        assert "Querying" in widget.find_mods_button.text()

        captured["on_finished"](
            {"source": "battlemetrics", "mod_ids": ["111", "222"], "error": None}
        )
        qtbot.waitUntil(lambda: len(emitted) == 1, timeout=5000)

    server = widget._current_selected_server_full_data
    assert server is not None
    assert server["details"]["modIds"] == ["111", "222"]
    assert server["mod_source"] == "BATTLEMETRICS"
    assert widget._final_mod_ids == ["111", "222"]
    info_mock.assert_called_once()
    assert widget.find_mods_button is not None
    assert "Find Mods" in widget.find_mods_button.text()


@pytest.mark.usefixtures("qapp")
def test_stale_api_result_after_reslection_is_dropped(
    selected_server_widget: SelectedServerWidget, qtbot: Any
) -> None:
    """An API result arriving after another selection must be ignored."""
    widget = selected_server_widget
    _select_server(widget)

    callbacks: list[Any] = []

    def fake_query(*args: Any, **kwargs: Any) -> None:
        callbacks.append(args[5])

    emitted: list[dict[str, Any]] = []
    widget.server_data_updated.connect(emitted.append)

    with (
        patch.object(widget._mod_section, "query_mods_from_api_source", fake_query),
        patch.object(DialogFactory, "information"),
    ):
        widget._on_find_mods_clicked()
        assert len(callbacks) == 1

        # User selects another server before the API worker answers.
        widget._current_selected_server_full_data = {
            "id": "srv-2",
            "name": "Other",
            "ip": "5.6.7.8",
            "port": 2302,
        }
        widget._next_mod_query_seq()

        callbacks[0]({"source": "battlemetrics", "mod_ids": ["999"], "error": None})
        qtbot.wait(100)

    assert widget._final_mod_ids is None
    assert emitted == []
    other = widget._current_selected_server_full_data
    assert other is not None and "modIds" not in other.get("details", {})


@pytest.mark.usefixtures("qapp")
def test_service_signals_are_wired_to_widget_slots(
    selected_server_widget: SelectedServerWidget,
) -> None:
    """server_offline/progress signals must reach the widget handlers."""
    widget = selected_server_widget

    with (
        patch.object(widget._mod_section, "show_offline_server_dialog") as offline_mock,
        patch.object(widget._mod_section, "on_mod_query_progress") as progress_mock,
    ):
        widget.mod_query_service.server_offline_signal.emit("srv-9")
        widget.mod_query_service.mod_query_progress_signal.emit(
            "querying", "fetching mods"
        )

    offline_mock.assert_called_once()
    assert offline_mock.call_args.args[0] == "srv-9"
    progress_mock.assert_called_once_with("querying", "fetching mods")
