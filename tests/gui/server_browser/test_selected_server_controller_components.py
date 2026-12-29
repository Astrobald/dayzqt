"""Tests for SelectedServerController.

Tests cover the controller at gui/server_browser/selected_server_components/selected_server_controller.py.
"""

from typing import Any

import pytest

from gui.server_browser.selected_server_components.selected_server_controller import (
    SelectedServerController,
)

SERVER_DATA: dict[str, Any] = {
    "id": "s1",
    "ip": "1.1.1.1",
    "port": 2302,
    "name": "Test Server",
}


@pytest.fixture
def controller() -> SelectedServerController:
    return SelectedServerController()


class TestInit:
    """Tests for controller initialization."""

    def test_init_state(self, controller: SelectedServerController) -> None:
        assert controller.current_selected_server_full_data is None
        assert controller._current_server is None
        assert controller._final_mod_ids is None


class TestSelectServer:
    """Tests for select_server."""

    def test_select_server_valid(self, controller: SelectedServerController) -> None:
        emitted: list[dict[str, Any]] = []
        controller.server_selected.connect(lambda s: emitted.append(s))

        controller.select_server(SERVER_DATA)

        assert controller._current_server is SERVER_DATA
        assert controller.current_selected_server_full_data is SERVER_DATA
        assert emitted == [SERVER_DATA]

    def test_select_server_invalid(self, controller: SelectedServerController) -> None:
        emitted: list[dict[str, Any]] = []
        controller.server_selected.connect(lambda s: emitted.append(s))

        controller.select_server({"id": "s1"})

        assert controller._current_server is None
        assert controller.current_selected_server_full_data is None
        assert emitted == []


class TestRequestSave:
    """Tests for request_save."""

    def test_request_save_with_server(
        self, controller: SelectedServerController
    ) -> None:
        emitted: list[Any] = []
        controller.server_save_requested.connect(lambda s: emitted.append(s))

        controller._current_server = SERVER_DATA
        controller.request_save()
        assert emitted == [SERVER_DATA]

    def test_request_save_without_server(
        self, controller: SelectedServerController
    ) -> None:
        emitted: list[Any] = []
        controller.server_save_requested.connect(lambda s: emitted.append(s))

        controller.request_save()
        assert emitted == []

    def test_request_save_prefers_full_data(
        self, controller: SelectedServerController
    ) -> None:
        emitted: list[Any] = []
        controller.server_save_requested.connect(lambda s: emitted.append(s))

        full_data = dict(SERVER_DATA, name="Full Data")
        controller._current_server = SERVER_DATA
        controller._current_selected_server_full_data = full_data
        controller.request_save()
        assert emitted == [full_data]


class TestRequestLaunchSteam:
    def test_request_launch_steam_emits(
        self, controller: SelectedServerController
    ) -> None:
        emitted: list[Any] = []
        controller.launch_steam_requested.connect(lambda: emitted.append(True))
        controller.request_launch_steam()
        assert emitted == [True]


class TestRequestExternalLink:
    def test_request_external_link_emits(
        self, controller: SelectedServerController
    ) -> None:
        emitted: list[Any] = []
        controller.external_link_requested.connect(lambda url: emitted.append(url))
        controller.request_external_link("https://example.com")
        assert emitted == ["https://example.com"]


class TestFinalModIds:
    def test_final_mod_ids_default_none(
        self, controller: SelectedServerController
    ) -> None:
        assert controller._final_mod_ids is None

    def test_final_mod_ids_settable(self, controller: SelectedServerController) -> None:
        controller._final_mod_ids = ["m1", "m2"]
        assert controller._final_mod_ids == ["m1", "m2"]
