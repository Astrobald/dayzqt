"""Targeted unit tests for SelectedServerWidget delegate slots and URL helpers.

These tests instantiate the real widget (with mocked service graph) and exercise
the View-layer coordination logic (controller delegation, URL resolution, and
safety helpers) without performing any real network or browser operations.
"""

from __future__ import annotations

from typing import Any, cast
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from PyQt6.QtCore import Qt, QThreadPool
from PyQt6.QtWidgets import QApplication, QMessageBox, QPushButton

from core.interfaces.infrastructure_interfaces import IPreferencesController
from gui.common.dialog_factory import DialogFactory
from gui.server_browser.selected_server_components import (
    ServerModQueryService,
    ServerUpdateError,
)
from gui.server_browser.selected_server_widget.main import SelectedServerWidget
from gui.server_browser.server_browser_services import ServerBrowserServices


class FakePrefs(IPreferencesController):
    """Minimal IPreferencesController with a dict backing store."""

    def __init__(self, data: dict[str, Any] | None = None) -> None:
        self._d: dict[str, Any] = data or {}

    @property
    def config_saved(self) -> Any:
        return None

    def get(self, key: str, default: Any = None) -> Any:
        return self._d.get(key, default)

    def set(self, key: str, value: Any) -> None:
        self._d[key] = value

    def save_config(self) -> bool:
        pass

        return True

    def get_config(self) -> dict[str, Any]:
        return self._d

    def is_first_run(self) -> bool:
        return False

    def mark_first_run_shown(self) -> None:
        pass


@pytest.fixture
def widget(
    qapp: QApplication, qtbot: Any
) -> Any:  # -> SelectedServerWidget; typed Any to satisfy instance patching
    """Build a real SelectedServerWidget with a fully mocked service graph."""
    mock_prefs = MagicMock()
    mock_launcher = MagicMock()
    mock_a2s = MagicMock()
    mock_mod_meta = MagicMock()
    mock_steam = MagicMock()
    mock_server_mgr = MagicMock()

    with patch("gui.composition_root.create_application_context") as ctx_factory:
        mock_ctx = MagicMock()
        ctx_factory.return_value = mock_ctx
        mock_ctx.get.return_value = MagicMock()

        w = SelectedServerWidget(
            preferences_controller=mock_prefs,
            launcher_controller=mock_launcher,
            a2s_query_service=mock_a2s,
            mod_metadata_provider=mock_mod_meta,
            steam_integration_service=mock_steam,
            server_manager_service=mock_server_mgr,
            workshop_display_service=MagicMock(),
            a2s_query_lock_manager=MagicMock(),
            theme_manager=MagicMock(),
        )
        qtbot.addWidget(w)
        return w


# Controller-delegate slots (516-579)


def test_server_selected_sets_current_data(widget: SelectedServerWidget) -> None:
    server = {"id": "1", "name": "srv"}
    widget._on_controller_server_selected(server)
    assert widget._current_selected_server_full_data == server


def test_server_save_requested(widget: SelectedServerWidget) -> None:
    server = {"id": "1", "name": "srv"}
    with (
        patch.object(widget.favorites_manager, "toggle_favorite") as tf,
        patch.object(widget.favorites_manager, "update_favorite_button_state") as up,
    ):
        widget._on_controller_server_save_requested(server)
    tf.assert_called_once_with(server)
    up.assert_called_once_with(widget.save_server_button, server)


def test_cached_selection_syncs_controller_state_for_save(
    widget: SelectedServerWidget,
) -> None:
    """Regression: cached-only selection must keep the controller's selected
    server in sync, otherwise the favorite toggle (via request_save) is a no-op.
    """
    server = {"id": "1.2.3.4:2302", "name": "srv", "ip": "1.2.3.4", "port": 2302}
    with patch.object(widget, "_should_refresh_server_cache", return_value=False):
        widget.update_selected_server_cached_only(server, None)
    assert widget._controller._current_selected_server_full_data == server

    with (
        patch.object(widget.favorites_manager, "toggle_favorite") as tf,
        patch.object(widget.favorites_manager, "update_favorite_button_state"),
    ):
        widget._on_save_server_clicked()
    tf.assert_called_once_with(server)


def test_launch_steam_requested(widget: SelectedServerWidget) -> None:
    with (
        patch(
            "gui.server_browser.selected_server_widget.main.controller_slot_mixin.safe_create_task"
        ) as safe_mock,
        patch.object(
            widget.launch_manager, "launch_steam", new_callable=AsyncMock
        ) as launch_mock,
    ):
        widget._on_controller_launch_steam_requested()
    safe_mock.assert_called_once()
    launch_mock.assert_called_once()
    coro = safe_mock.call_args.args[0]
    coro.close()  # avoid "coroutine never awaited"


def test_external_link_requested(widget: SelectedServerWidget) -> None:
    with patch.object(widget, "_open_url_external") as m:
        widget._on_controller_external_link_requested("https://example.com/page")
    m.assert_called_once_with("https://example.com/page")


# User-action slots and public API (605-659)


def test_on_refresh_infos_clicked_no_server(widget: SelectedServerWidget) -> None:
    widget._current_selected_server_full_data = None
    widget._on_refresh_infos_clicked()  # early return, no crash


def test_on_find_mods_clicked(widget: SelectedServerWidget) -> None:
    widget._current_selected_server_full_data = {
        "id": "1",
        "ip": "1.2.3.4",
        "port": 27015,
        "name": "Test Server",
    }
    with patch.object(widget._mod_section, "query_mods_from_api_source") as qmock:
        widget._on_find_mods_clicked()
    qmock.assert_called_once()


def test_on_save_server_clicked(widget: SelectedServerWidget) -> None:
    with patch.object(widget._controller, "request_save") as m:
        widget._on_save_server_clicked()
    m.assert_called_once()


def test_request_launch_preparation(widget: SelectedServerWidget) -> None:
    widget._final_mod_ids = None
    server = {"id": "1", "name": "srv"}
    widget._current_selected_server_full_data = server
    mock_prefs = cast(MagicMock, widget.preferences_controller)
    mock_prefs.get.return_value = True
    with patch.object(widget.launch_manager, "launch_dayz_preparation") as prep:
        widget.request_launch_preparation()
    prep.assert_called_once_with(server, force_check=True)
    mock_prefs.get.assert_called_once_with("force_mod_verification", False)


def test_request_launch_preparation_works_on_copy(
    widget: SelectedServerWidget,
) -> None:
    """Launch preparation must not mutate the live selected-server dict."""
    widget._final_mod_ids = ["m1"]
    server = {"id": "1", "name": "srv", "details": {"modIds": ["m1"]}}
    widget._current_selected_server_full_data = server
    with patch.object(widget.launch_manager, "launch_dayz_preparation") as prep:
        widget.request_launch_preparation()
    (prepared,), _kwargs = prep.call_args
    assert prepared is not server
    assert prepared["final_mod_ids"] == ["m1"]
    assert prepared["final_mod_ids"] is not widget._final_mod_ids
    assert "final_mod_ids" not in server
    assert prepared["details"] == server["details"]
    assert prepared["details"] is not server["details"]


def test_request_final_connect(widget: SelectedServerWidget) -> None:
    widget._current_selected_server_full_data = {"id": "1", "name": "srv"}
    with patch.object(widget.launch_manager, "execute_final_connect") as m:
        widget.request_final_connect()
    m.assert_called_once_with(widget._current_selected_server_full_data)


def test_request_final_connect_passes_fresh_server_data(
    widget: SelectedServerWidget,
) -> None:
    """The live selection (possibly refreshed since preparation) is forwarded."""
    fresh = {"id": "1", "name": "srv", "details": {"modIds": ["12345678"]}}
    widget._current_selected_server_full_data = fresh
    with patch.object(widget.launch_manager, "execute_final_connect") as m:
        widget.request_final_connect()
    m.assert_called_once_with(fresh)


def test_request_cancel_launch_preparation(widget: SelectedServerWidget) -> None:
    with patch.object(widget.launch_manager, "cancel_current_preparation") as m:
        widget.cancel_launch_preparation()
    m.assert_called_once()


def test_final_mod_ids_single_source(widget: SelectedServerWidget) -> None:
    """Tripwire for AP #8: View and Controller share one state.

    Writing through the View alias must be visible on the Controller
    and vice versa — no independent copies anymore.
    """
    widget._final_mod_ids = ["101", "102"]
    assert widget._controller._final_mod_ids == ["101", "102"]
    widget._controller._final_mod_ids = ["103"]
    assert widget._final_mod_ids == ["103"]


# Server-name link & BattleMetrics URL helpers (661-1353)


def test_on_server_name_link_clicked_non_battlemetrics(
    widget: SelectedServerWidget,
) -> None:
    with patch.object(widget._controller, "request_external_link") as m:
        widget._on_server_name_link_clicked("https://example.com")
    m.assert_called_once_with("https://example.com")


def test_on_server_name_link_clicked_battlemetrics(
    widget: SelectedServerWidget,
) -> None:
    bm_url = "https://www.battlemetrics.com/servers/dayz/1.2.3.4:27015"
    with patch.object(widget._url_helpers, "resolve_and_open_battlemetrics_url") as m:
        widget._on_server_name_link_clicked(bm_url)
    m.assert_called_once_with(bm_url)


def test_on_server_name_link_clicked_bare_ip_port(
    widget: SelectedServerWidget,
) -> None:
    """Bare ip:port hrefs (steam_/dzsa_/direct_ servers) resolve via BattleMetrics."""
    with patch.object(widget._url_helpers, "resolve_and_open_battlemetrics_url") as m:
        widget._on_server_name_link_clicked("1.2.3.4:27015")
    m.assert_called_once_with("1.2.3.4:27015")


def test_resolve_battlemetrics_url_fallback_no_resolver(
    widget: SelectedServerWidget,
) -> None:
    ext = MagicMock()
    ext.get_battlemetrics_id_for_server = None
    widget._url_helpers._external_link_service = ext
    widget._current_selected_server_full_data = {"ip": "1.2.3.4"}
    with patch.object(widget._url_helpers, "open_url_external") as m:
        widget._url_helpers.resolve_and_open_battlemetrics_url(
            "https://www.battlemetrics.com/servers/dayz/1.2.3.4:27015"
        )
    m.assert_called_once()


def test_resolve_battlemetrics_url_fallback_no_server(
    widget: SelectedServerWidget,
) -> None:
    ext = MagicMock()
    widget._url_helpers._external_link_service = ext
    widget._current_selected_server_full_data = None
    with patch.object(widget._url_helpers, "open_url_external") as m:
        widget._url_helpers.resolve_and_open_battlemetrics_url(
            "https://www.battlemetrics.com/servers/dayz/1.2.3.4:27015"
        )
    m.assert_called_once()


def test_resolve_battlemetrics_url_worker_branch(widget: SelectedServerWidget) -> None:
    ext = MagicMock()
    ext.get_battlemetrics_id_for_server = lambda *a, **k: "999999"
    widget._url_helpers._external_link_service = ext
    widget._current_selected_server_full_data = {
        "ip": "1.2.3.4",
        "name": "srv",
        "port": 27015,
    }
    pool = MagicMock()
    with (
        patch.object(QThreadPool, "globalInstance", return_value=pool),
        patch.object(widget, "_open_url_external"),
    ):
        widget._url_helpers.resolve_and_open_battlemetrics_url(
            "https://www.battlemetrics.com/servers/dayz/1.2.3.4:27015"
        )
    pool.start.assert_called_once()


def _prep_resolve_worker(
    widget: SelectedServerWidget,
    prefs: dict[str, Any],
    ext: MagicMock,
) -> dict[str, Any]:
    widget._url_helpers._preferences_controller = FakePrefs(prefs)
    widget._url_helpers._external_link_service = ext
    server: dict[str, Any] = {
        "ip": "1.2.3.4",
        "name": "srv",
        "port": 27015,
        "portQuery": 27016,
    }
    widget._current_selected_server_full_data = server
    return server


def test_resolve_worker_api_disabled(widget: SelectedServerWidget) -> None:
    ext = MagicMock()
    server = _prep_resolve_worker(widget, {"battlemetrics_api_enabled": False}, ext)
    url = widget._url_helpers.resolve_battlemetrics_url_worker(
        "https://www.battlemetrics.com/servers/dayz/1.2.3.4:27015",
        server,
    )
    assert url == "https://www.battlemetrics.com/servers/dayz?q=1.2.3.4"


def test_resolve_worker_encodes_ip_in_fallback(
    widget: SelectedServerWidget,
) -> None:
    ext = MagicMock()
    server = _prep_resolve_worker(widget, {"battlemetrics_api_enabled": False}, ext)
    server["ip"] = "1.2.3.4&admin=true#frag"
    url = widget._url_helpers.resolve_battlemetrics_url_worker(
        "https://www.battlemetrics.com/servers/dayz/1.2.3.4:27015",
        server,
    )
    assert url == (
        "https://www.battlemetrics.com/servers/dayz" "?q=1.2.3.4%26admin%3Dtrue%23frag"
    )


def test_resolve_worker_numeric_id(widget: SelectedServerWidget) -> None:
    ext = MagicMock()
    ext.get_battlemetrics_id_for_server = lambda *a, **k: "999999"
    server = _prep_resolve_worker(
        widget,
        {"battlemetrics_api_enabled": True, "battlemetrics_api_key": "KEY"},
        ext,
    )
    url = widget._url_helpers.resolve_battlemetrics_url_worker(
        "https://www.battlemetrics.com/servers/dayz/1.2.3.4:27015",
        server,
    )
    assert url == "https://www.battlemetrics.com/servers/dayz/999999"


def test_resolve_worker_fallback_no_id(widget: SelectedServerWidget) -> None:
    ext = MagicMock()
    ext.get_battlemetrics_id_for_server = lambda *a, **k: None
    server = _prep_resolve_worker(
        widget,
        {"battlemetrics_api_enabled": True, "battlemetrics_api_key": "KEY"},
        ext,
    )
    url = widget._url_helpers.resolve_battlemetrics_url_worker(
        "https://www.battlemetrics.com/servers/dayz/1.2.3.4:27015",
        server,
    )
    assert url == "https://www.battlemetrics.com/servers/dayz?q=1.2.3.4"


def test_on_battlemetrics_url_resolved(widget: SelectedServerWidget) -> None:
    with (
        patch.object(widget._url_helpers, "on_battlemetrics_url_resolved") as m,
        patch.object(widget, "_open_url_external") as open_mock,
    ):
        widget._on_battlemetrics_url_resolved("https://resolved.example.com")
    m.assert_called_once_with("https://resolved.example.com")
    open_mock.assert_not_called()


def test_on_battlemetrics_url_resolve_error(
    widget: SelectedServerWidget,
) -> None:
    error_tuple: tuple[type, BaseException, Any] = (
        ValueError,
        ValueError("boom"),
        None,
    )
    widget._on_battlemetrics_url_resolve_error(error_tuple)


def test_open_url_external_linux(widget: SelectedServerWidget) -> None:
    env = {"PATH": "/usr/bin"}
    with (
        patch.object(
            widget._url_helpers._steam_integration_service,
            "build_steam_subprocess_env",
            return_value=env,
        ),
        patch("subprocess.Popen") as popen,
    ):
        widget._open_url_external("https://www.battlemetrics.com/servers/dayz/1")
    popen.assert_called_once()
    cmd = popen.call_args.args[0]
    assert cmd[:2] == ["xdg-open", "https://www.battlemetrics.com/servers/dayz/1"]
    assert popen.call_args.kwargs.get("env") == env


def test_open_url_external_non_linux(widget: SelectedServerWidget) -> None:
    with (
        patch("platform.system", return_value="Darwin"),
        patch("webbrowser.open") as web,
    ):
        widget._open_url_external("https://www.battlemetrics.com/servers/dayz/1")
    web.assert_called_once_with("https://www.battlemetrics.com/servers/dayz/1")


def test_open_url_external_refuses_non_battlemetrics_urls(
    widget: SelectedServerWidget,
) -> None:
    """Non-BattleMetrics schemes/hosts never reach xdg-open/webbrowser."""
    with (
        patch("subprocess.Popen") as popen,
        patch("webbrowser.open") as web,
    ):
        widget._open_url_external("file:///etc/passwd")
        widget._open_url_external("https://example.com/phish")
        widget._open_url_external("steam://connect/1.2.3.4:2302")
    popen.assert_not_called()
    web.assert_not_called()


def test_motd_link_click_opens_via_external_service(
    widget: SelectedServerWidget,
) -> None:
    """MOTD links bypass the BattleMetrics gate via the generic opener.

    Announcement links (wikis, community pages) are server-authored
    http(s) URLs; they must open through the external-link service, not
    the BattleMetrics-only opener used for provider-supplied links.
    """
    external = MagicMock()
    widget._external_link_service = external
    # Anchors only activate when the label allows link access by mouse;
    # TextSelectableByMouse alone would mask that flag.
    assert (
        widget.motd_label.textInteractionFlags()
        & Qt.TextInteractionFlag.LinksAccessibleByMouse
    )
    with patch.object(widget, "_open_url_external") as gated:
        widget.motd_label.linkActivated.emit("https://dayz.fandom.com/wiki/Rules")
    external.open_url.assert_called_once_with("https://dayz.fandom.com/wiki/Rules")
    gated.assert_not_called()


def test_safe_set_enabled_runtime_error(widget: SelectedServerWidget) -> None:
    ok = QPushButton()
    SelectedServerWidget._safe_set_enabled(ok, True)
    bad = MagicMock()
    bad.setEnabled.side_effect = RuntimeError()
    SelectedServerWidget._safe_set_enabled(bad, True)


def test_safe_set_tooltip_runtime_error(widget: SelectedServerWidget) -> None:
    ok = QPushButton()
    SelectedServerWidget._safe_set_tooltip(ok, "tip")
    bad = MagicMock()
    bad.setToolTip.side_effect = RuntimeError()
    SelectedServerWidget._safe_set_tooltip(bad, "tip")


def test_show_offline_server_dialog_skips_when_locked(
    widget: SelectedServerWidget,
) -> None:
    with (
        patch.object(widget._lock_manager, "can_show_dialog", return_value=False),
        patch(
            "gui.server_browser.selected_server_components.ServerModQueryService."
            "show_offline_server_dialog"
        ) as show_mock,
    ):
        widget._show_offline_server_dialog("1")
    show_mock.assert_not_called()


def test_show_offline_server_dialog_shows(widget: SelectedServerWidget) -> None:
    with (
        patch.object(widget._lock_manager, "can_show_dialog", return_value=True),
        patch.object(ServerModQueryService, "show_offline_server_dialog") as show_mock,
    ):
        widget._show_offline_server_dialog("1")
    show_mock.assert_called_once_with(
        "1",
        parent=widget,
        theme_manager=widget.theme_manager,
        preferences_controller=widget.preferences_controller,
    )


# Mod-query sequence race (anti-pattern #2 in 2026-08-26 audit)


class TestModQuerySequenceFilter:
    """Race coverage for the mod-query dispatch in SelectedServerWidget.

    A2S and API mod queries run on the global thread pool and may finish
    in any order. The widget must ignore stale results — otherwise a slow
    A2S query finishing after a newer API query can overwrite the newer
    mod list with older data.
    """

    def test_sequence_starts_at_zero(self, widget: SelectedServerWidget) -> None:
        assert widget._mod_query_sequence == 0

    def test_next_seq_is_monotonic(self, widget: SelectedServerWidget) -> None:
        a = widget._next_mod_query_seq()
        b = widget._next_mod_query_seq()
        c = widget._next_mod_query_seq()
        assert a < b < c

    def test_is_mod_query_seq_current(self, widget: SelectedServerWidget) -> None:
        current = widget._next_mod_query_seq()
        stale = current - 1
        # Any seq equal to the latest issued one is current.
        assert widget._is_mod_query_seq_current(current)
        # Any seq strictly less than the latest is stale.
        assert not widget._is_mod_query_seq_current(stale)

    def test_filtered_callback_invokes_for_current_seq(
        self, widget: SelectedServerWidget
    ) -> None:
        captured: list[Any] = []
        seq = widget._next_mod_query_seq()
        filtered = widget._make_stale_filtered_callback(
            lambda r: captured.append(r), seq
        )
        filtered("payload")
        assert captured == ["payload"]

    def test_filtered_callback_drops_stale_seq(
        self, widget: SelectedServerWidget
    ) -> None:
        captured: list[Any] = []
        stale_seq = widget._next_mod_query_seq()
        # A newer query is dispatched, bumping the current sequence.
        widget._next_mod_query_seq()
        filtered = widget._make_stale_filtered_callback(
            lambda r: captured.append(r), stale_seq
        )
        filtered("stale-payload")
        assert captured == []

    def test_back_to_back_queries_get_distinct_sequences(
        self, widget: SelectedServerWidget
    ) -> None:
        """Queries issued back-to-back must receive distinct monotonic
        sequences so the wrapper can distinguish them.
        """
        before = widget._mod_query_sequence
        widget._next_mod_query_seq()
        widget._next_mod_query_seq()
        # Two dispatches -> two sequence bumps.
        assert widget._mod_query_sequence == before + 2

    def test_stale_a2s_result_does_not_overwrite_newer_api_state(
        self, widget: SelectedServerWidget
    ) -> None:
        """The structural race: A2S finishes AFTER a newer API query.

        The A2S callback must be dropped silently so the newer mod list
        set by the API path is preserved.
        """
        # Setup: widget has a current server, and the A2S callback would
        # overwrite modIds with stale data.
        widget._current_selected_server_full_data = {
            "id": "1",
            "details": {"modIds": ["new-via-api"]},
        }

        with (
            patch.object(widget, "_on_mods_query_finished") as a2s_cb,
            patch.object(widget, "_on_mods_api_query_finished") as api_cb,
        ):
            # A2S dispatched first (gets older seq), API dispatched second
            # (gets newer seq). Race: A2S result lands AFTER API result.
            a2s_seq = widget._next_mod_query_seq()
            api_seq = widget._next_mod_query_seq()

            # Build wrappers around the (mocked) real callbacks and
            # exercise the wrapper logic directly.
            wrapped_a2s = widget._make_stale_filtered_callback(a2s_cb, a2s_seq)
            wrapped_api = widget._make_stale_filtered_callback(api_cb, api_seq)

            # Simulate the API result landing FIRST (newer seq).
            wrapped_api({"source": "all", "mod_ids": ["new-via-api"]})
            # Now the older A2S result lands AFTER it (race condition).
            wrapped_a2s({"id": "1", "details": {"modIds": ["stale-via-a2s"]}})

        api_cb.assert_called_once()
        a2s_cb.assert_not_called()


# Initialization with ctx and service fallbacks (lines 163-201)


def test_init_with_services_theme_manager(qapp: QApplication) -> None:
    """theme_manager resolved from services when not passed directly."""
    mock_prefs = MagicMock()
    mock_launcher = MagicMock()
    mock_a2s = MagicMock()
    mock_mod_meta = MagicMock()
    mock_steam = MagicMock()
    mock_server_mgr = MagicMock()
    mock_theme = MagicMock()

    w = SelectedServerWidget(
        preferences_controller=mock_prefs,
        launcher_controller=mock_launcher,
        a2s_query_service=mock_a2s,
        mod_metadata_provider=mock_mod_meta,
        steam_integration_service=mock_steam,
        server_manager_service=mock_server_mgr,
        services=ServerBrowserServices(
            theme_manager=mock_theme,
            workshop_mod_display_service=MagicMock(),
            a2s_query_lock_manager=MagicMock(),
        ),
    )
    assert w.theme_manager is mock_theme


def test_init_services_without_theme_manager_raises(
    qapp: QApplication,
) -> None:
    """Without any theme_manager source, construction fails fast."""
    mock_prefs = MagicMock()
    mock_launcher = MagicMock()
    mock_a2s = MagicMock()
    mock_mod_meta = MagicMock()
    mock_steam = MagicMock()
    mock_server_mgr = MagicMock()

    with pytest.raises(ValueError, match="theme_manager"):
        SelectedServerWidget(
            preferences_controller=mock_prefs,
            launcher_controller=mock_launcher,
            a2s_query_service=mock_a2s,
            mod_metadata_provider=mock_mod_meta,
            steam_integration_service=mock_steam,
            server_manager_service=mock_server_mgr,
            services=ServerBrowserServices(
                workshop_mod_display_service=MagicMock(),
                a2s_query_lock_manager=MagicMock(),
            ),
        )


def test_init_no_theme_manager_anywhere_raises(qapp: QApplication) -> None:
    """No constructor arg, no services entry -> ValueError."""
    mock_prefs = MagicMock()
    mock_launcher = MagicMock()
    mock_a2s = MagicMock()
    mock_mod_meta = MagicMock()
    mock_steam = MagicMock()
    mock_server_mgr = MagicMock()

    with pytest.raises(ValueError, match="theme_manager"):
        SelectedServerWidget(
            preferences_controller=mock_prefs,
            launcher_controller=mock_launcher,
            a2s_query_service=mock_a2s,
            mod_metadata_provider=mock_mod_meta,
            steam_integration_service=mock_steam,
            server_manager_service=mock_server_mgr,
            workshop_display_service=MagicMock(),
            a2s_query_lock_manager=MagicMock(),
        )


def test_init_services_workshop_display_service(
    qapp: QApplication,
) -> None:
    """workshop_display_service resolved from services when not passed directly."""
    mock_prefs = MagicMock()
    mock_launcher = MagicMock()
    mock_a2s = MagicMock()
    mock_mod_meta = MagicMock()
    mock_steam = MagicMock()
    mock_server_mgr = MagicMock()
    mock_workshop = MagicMock()

    w = SelectedServerWidget(
        preferences_controller=mock_prefs,
        launcher_controller=mock_launcher,
        a2s_query_service=mock_a2s,
        mod_metadata_provider=mock_mod_meta,
        steam_integration_service=mock_steam,
        server_manager_service=mock_server_mgr,
        services=ServerBrowserServices(
            theme_manager=MagicMock(),
            workshop_mod_display_service=mock_workshop,
            a2s_query_lock_manager=MagicMock(),
        ),
    )
    assert w.workshop_display_service is mock_workshop


def test_init_missing_workshop_display_service_raises(
    qapp: QApplication,
) -> None:
    """Without injection, construction fails instead of instantiating a service."""
    mock_prefs = MagicMock()
    mock_launcher = MagicMock()
    mock_a2s = MagicMock()
    mock_mod_meta = MagicMock()
    mock_steam = MagicMock()
    mock_server_mgr = MagicMock()

    with pytest.raises(ValueError, match="workshop_display_service"):
        SelectedServerWidget(
            preferences_controller=mock_prefs,
            launcher_controller=mock_launcher,
            a2s_query_service=mock_a2s,
            mod_metadata_provider=mock_mod_meta,
            steam_integration_service=mock_steam,
            server_manager_service=mock_server_mgr,
            a2s_query_lock_manager=MagicMock(),
            theme_manager=MagicMock(),
        )


def test_init_services_mod_business_logic(qapp: QApplication) -> None:
    """mod_business_logic and external_link_service resolved from services."""
    mock_prefs = MagicMock()
    mock_launcher = MagicMock()
    mock_a2s = MagicMock()
    mock_mod_meta = MagicMock()
    mock_steam = MagicMock()
    mock_server_mgr = MagicMock()
    mock_mod_bl = MagicMock()
    mock_external = MagicMock()

    w = SelectedServerWidget(
        preferences_controller=mock_prefs,
        launcher_controller=mock_launcher,
        a2s_query_service=mock_a2s,
        mod_metadata_provider=mock_mod_meta,
        steam_integration_service=mock_steam,
        server_manager_service=mock_server_mgr,
        services=ServerBrowserServices(
            theme_manager=MagicMock(),
            workshop_mod_display_service=MagicMock(),
            mod_business_logic_service=mock_mod_bl,
            external_link_service=mock_external,
            a2s_query_lock_manager=MagicMock(),
        ),
    )
    assert w.mod_business_logic is mock_mod_bl
    assert w._external_link_service is mock_external


def test_init_no_ctx_no_business_logic(qapp: QApplication) -> None:
    """Without ctx, mod_business_logic is None."""
    mock_prefs = MagicMock()
    mock_launcher = MagicMock()
    mock_a2s = MagicMock()
    mock_mod_meta = MagicMock()
    mock_steam = MagicMock()
    mock_server_mgr = MagicMock()

    with patch("gui.composition_root.create_application_context") as ctx_factory:
        mock_ctx = MagicMock()
        ctx_factory.return_value = mock_ctx
        mock_ctx.get.return_value = MagicMock()
        w = SelectedServerWidget(
            preferences_controller=mock_prefs,
            launcher_controller=mock_launcher,
            a2s_query_service=mock_a2s,
            mod_metadata_provider=mock_mod_meta,
            steam_integration_service=mock_steam,
            server_manager_service=mock_server_mgr,
            workshop_display_service=MagicMock(),
            a2s_query_lock_manager=MagicMock(),
            theme_manager=MagicMock(),
        )
    assert w.mod_business_logic is None
    assert w._external_link_service is None


# Update methods (668-694)


def test_update_selected_server_invalid(widget: SelectedServerWidget) -> None:
    with patch(
        "gui.server_browser.selected_server_widget.main.server_selection_mixin.logger"
    ) as log_mock:
        widget.update_selected_server({"name": "test"}, 0)
    log_mock.warning.assert_called_once()


def test_update_selected_server_valid(widget: SelectedServerWidget) -> None:
    server = {"id": "1", "name": "srv", "ip": "1.2.3.4", "port": 27015}
    with (
        patch.object(widget._controller, "select_server"),
        patch.object(widget.display_manager, "update_server_display"),
        patch.object(widget, "_start_server_update_worker"),
        patch.object(widget, "_update_favorite_button"),
    ):
        widget.update_selected_server(server, 1)
    assert widget._current_selected_server_full_data == server


def test_update_selected_server_resets_final_mod_ids(
    widget: SelectedServerWidget,
) -> None:
    """Selecting a server clears _final_mod_ids: another server's mod
    list must never leak into the launch fallback."""
    widget._final_mod_ids = ["mod1", "mod2"]
    server = {"id": "1", "name": "srv", "ip": "1.2.3.4", "port": 27015}
    with (
        patch.object(widget._controller, "select_server"),
        patch.object(widget.display_manager, "update_server_display"),
        patch.object(widget, "_start_server_update_worker"),
        patch.object(widget, "_update_favorite_button"),
    ):
        widget.update_selected_server(server, None)
    assert widget._final_mod_ids is None


def test_update_selected_server_cached_only_invalid(
    widget: SelectedServerWidget,
) -> None:
    with patch(
        "gui.server_browser.selected_server_widget.main.server_selection_mixin.logger"
    ) as log_mock:
        widget.update_selected_server_cached_only({"name": "test"}, 0)
    log_mock.warning.assert_called_once()


def test_update_selected_server_cached_only_valid(
    widget: SelectedServerWidget,
) -> None:
    server = {"id": "1", "name": "srv", "ip": "1.2.3.4", "port": 27015}
    with (
        patch.object(widget._controller, "select_server"),
        patch.object(widget.display_manager, "update_server_display"),
        patch.object(widget, "_display_cached_server_data"),
        patch.object(widget, "_update_favorite_button"),
        patch.object(widget, "_should_refresh_server_cache", return_value=False),
        patch.object(widget, "_enable_buttons_after_update"),
    ):
        widget.update_selected_server_cached_only(server, None)


def test_update_selected_server_cached_only_should_refresh(
    widget: SelectedServerWidget,
) -> None:
    server = {"id": "1", "name": "srv", "ip": "1.2.3.4", "port": 27015}
    with (
        patch.object(widget._controller, "select_server"),
        patch.object(widget.display_manager, "update_server_display"),
        patch.object(widget, "_display_cached_server_data"),
        patch.object(widget, "_update_favorite_button"),
        patch.object(widget, "_should_refresh_server_cache", return_value=True),
        patch.object(widget, "_start_server_update_worker") as start_mock,
        patch.object(widget, "_enable_buttons_after_update"),
    ):
        widget.update_selected_server_cached_only(server, None)
    start_mock.assert_called_once()


# Cache refresh logic (754-766)


def test_should_refresh_cache_empty_id(widget: SelectedServerWidget) -> None:
    with patch.object(widget._cache, "get_server_info", return_value=0):
        assert widget._should_refresh_server_cache("") is True


def test_should_refresh_cache_valid_ttl(
    widget: SelectedServerWidget,
) -> None:
    cast(Any, widget.preferences_controller).get = MagicMock(return_value=60)
    with (
        patch.object(widget._cache, "get_server_info", return_value=9999999999),
        patch(
            "gui.server_browser.selected_server_widget.main.server_selection_mixin.time"
        ) as mock_time,
    ):
        mock_time.time.return_value = 9999999900
        assert widget._should_refresh_server_cache("1") is False


def test_should_refresh_cache_expired(widget: SelectedServerWidget) -> None:
    cast(Any, widget.preferences_controller).get = MagicMock(return_value=60)
    with (
        patch.object(widget._cache, "get_server_info", return_value=100),
        patch(
            "gui.server_browser.selected_server_widget.main.server_selection_mixin.time"
        ) as mock_time,
    ):
        mock_time.time.return_value = 200
        assert widget._should_refresh_server_cache("1") is True


def test_should_refresh_cache_no_cache(widget: SelectedServerWidget) -> None:
    cast(Any, widget.preferences_controller).get = MagicMock(return_value=60)
    with (
        patch.object(widget._cache, "get_server_info", return_value=None),
        patch(
            "gui.server_browser.selected_server_widget.main.server_selection_mixin.time"
        ) as mock_time,
    ):
        mock_time.time.return_value = 200
        assert widget._should_refresh_server_cache("1") is True


# Server update worker (768-909)


def test_start_server_update_worker(widget: SelectedServerWidget) -> None:
    pool = MagicMock()
    server = {"id": "1", "ip": "1.2.3.4", "port": 27015}
    with patch.object(QThreadPool, "globalInstance", return_value=pool):
        widget._start_server_update_worker(server, None)
    pool.start.assert_called_once()


def test_start_server_update_worker_copies_server(
    widget: SelectedServerWidget,
) -> None:
    """The worker must receive a copy: it mutates the dict (and nested
    details) on a background thread while the GUI keeps the live one."""
    pool = MagicMock()
    server = {"id": "1", "details": {"modIds": ["m1"]}}
    with (
        patch.object(QThreadPool, "globalInstance", return_value=pool),
        patch(
            "gui.server_browser.selected_server_widget.main."
            "server_selection_mixin.Worker"
        ) as worker_cls,
    ):
        widget._start_server_update_worker(server, None)
    worker_server = worker_cls.call_args.kwargs["server"]
    assert worker_server is not server
    assert worker_server["details"] is not server["details"]
    assert worker_server["details"] == server["details"]
    assert "_update_sequence" in worker_server


def test_start_server_update_worker_no_thread_pool(
    widget: SelectedServerWidget,
) -> None:
    server = {"id": "1"}
    with patch.object(QThreadPool, "globalInstance", return_value=None):
        widget._start_server_update_worker(server, None)


def test_update_server_worker_success(widget: SelectedServerWidget) -> None:
    server = {"id": "1", "name": "srv", "ip": "1.2.3.4", "port": 27015}
    updated = {"id": "1", "name": "srv", "mods": []}
    cast(Any, widget.data_refresher).refresh_server_data_if_needed = MagicMock(
        return_value=updated
    )
    cast(Any, widget.distance_calculator).calculate_and_format_distance = MagicMock(
        return_value="100km"
    )
    cast(Any, widget.mod_query_service).query_and_store_server_mods = MagicMock(
        return_value=updated
    )

    result = widget._update_server_worker(server, None)
    assert result["_distance_text"] == "100km"
    assert result["_display_rank"] is None


def test_update_server_worker_error(widget: SelectedServerWidget) -> None:
    server = {"id": "1"}
    cast(Any, widget.data_refresher).refresh_server_data_if_needed = MagicMock(
        side_effect=RuntimeError("fail")
    )
    with pytest.raises(ServerUpdateError):
        widget._update_server_worker(server, None)


def test_on_server_update_finished_no_mods(
    widget: SelectedServerWidget,
) -> None:
    server: dict[str, Any] = {"id": "1", "name": "srv"}
    server["_display_rank"] = 5
    server["_distance_text"] = "100km"
    widget._current_server_data.set(None)
    widget._on_server_update_finished(server)
    assert widget._final_mod_ids is None


def test_on_server_update_finished_with_mods(
    widget: SelectedServerWidget,
) -> None:
    server: dict[str, Any] = {
        "id": "1",
        "name": "srv",
        "details": {"modIds": ["mod1", "mod2"]},
    }
    server["_display_rank"] = 5
    server["_distance_text"] = "100km"
    widget._current_server_data.set(None)
    cast(Any, widget._cache).set_server_info = MagicMock()
    cast(Any, widget._cache).set_mods_cache = MagicMock()
    cast(Any, widget.favorites_manager).is_server_favorited = MagicMock(
        return_value=True
    )
    cast(Any, widget.server_manager_service).add_favorite_server = MagicMock()
    cast(Any, widget._cache).get_mods_cache = MagicMock(return_value={"old"})
    widget._on_server_update_finished(server)
    assert widget._final_mod_ids == ["mod1", "mod2"]


def test_on_server_update_finished_favorited_no_mod_change(
    widget: SelectedServerWidget,
) -> None:
    server: dict[str, Any] = {"id": "1", "details": {"modIds": ["mod1"]}}
    server["_display_rank"] = 5
    server["_distance_text"] = "100km"
    widget._current_server_data.set(None)
    cast(Any, widget._cache).set_server_info = MagicMock()
    cast(Any, widget._cache).set_mods_cache = MagicMock()
    cast(Any, widget._cache).get_mods_cache = MagicMock(return_value={"mod1"})
    cast(Any, widget.favorites_manager).is_server_favorited = MagicMock(
        return_value=True
    )
    widget._on_server_update_finished(server)


def test_on_server_update_finished_no_mod_business_logic(
    widget: SelectedServerWidget,
) -> None:
    server: dict[str, Any] = {"id": "1", "details": {"modIds": ["mod1"]}}
    server["_display_rank"] = 5
    server["_distance_text"] = "100km"
    widget._current_server_data.set(None)
    cast(Any, widget).mod_business_logic = None
    cast(Any, widget._cache).set_server_info = MagicMock()
    cast(Any, widget._cache).set_mods_cache = MagicMock()
    cast(Any, widget._cache).get_mods_cache = MagicMock(return_value=set())
    cast(Any, widget.favorites_manager).is_server_favorited = MagicMock(
        return_value=True
    )
    widget._on_server_update_finished(server)


def test_on_server_update_finished_offline_server(
    widget: SelectedServerWidget,
) -> None:
    server: dict[str, Any] = {"id": "1", "name": "srv", "status": "offline"}
    server["_display_rank"] = None
    server["_distance_text"] = "100km"
    widget._current_server_data.set(None)
    cast(Any, widget._cache).set_server_info = MagicMock()
    widget._on_server_update_finished(server)


def test_on_server_update_finished_fresh_data_clears_stale(
    widget: SelectedServerWidget,
) -> None:
    """Fresh A2S data clears the data_stale marker."""
    server: dict[str, Any] = {
        "id": "1",
        "name": "srv",
        "status": "online",
        "ping": 42,
        "data_stale": True,
    }
    server["_display_rank"] = None
    server["_distance_text"] = "N/A"
    widget._current_server_data.set(None)
    cast(Any, widget._cache).set_server_info = MagicMock()
    widget._on_server_update_finished(server)
    emitted = widget._current_selected_server_full_data
    assert emitted is not None
    assert emitted["data_stale"] is False


def test_on_server_update_finished_offline_status_marks_stale(
    widget: SelectedServerWidget,
) -> None:
    """An already-offline status from the list source is marked stale."""
    server: dict[str, Any] = {"id": "1", "name": "srv", "status": "offline"}
    server["_display_rank"] = None
    server["_distance_text"] = "N/A"
    widget._current_server_data.set(None)
    cast(Any, widget._cache).set_server_info = MagicMock()
    widget._on_server_update_finished(server)
    emitted = widget._current_selected_server_full_data
    assert emitted is not None
    assert emitted["data_stale"] is True


def test_on_server_update_finished_syncs_controller_holder(
    widget: SelectedServerWidget,
) -> None:
    """Refreshed data replaces the controller holder, not only the view's."""
    stale: dict[str, Any] = {
        "id": "1",
        "name": "srv",
        "status": "online",
        "ip": "1.2.3.4",
        "port": 2302,
    }
    widget._controller.select_server(stale)
    fresh: dict[str, Any] = {
        "id": "1",
        "name": "srv",
        "status": "online",
        "ip": "1.2.3.4",
        "port": 2302,
        "details": {"modIds": ["m1"]},
    }
    fresh["_distance_text"] = "N/A"
    cast(Any, widget._cache).set_server_info = MagicMock()
    widget._on_server_update_finished(fresh)
    assert widget._controller._current_selected_server_full_data is fresh


def test_on_server_update_error(widget: SelectedServerWidget) -> None:
    error_tuple = (ValueError, ValueError("boom"), None)
    with patch(
        "gui.server_browser.selected_server_widget.main.server_selection_mixin.DialogFactory.warning"
    ) as mock_warning:
        widget._on_server_update_error(error_tuple)
    assert widget.find_mods_button is not None
    assert widget.refresh_infos_button is not None
    mock_warning.assert_called_once()


def test_on_server_update_finished_renders_offline_after_ping_sentinel(
    widget: SelectedServerWidget,
) -> None:
    """Ping sentinel normalization is applied before the display is rendered."""
    server: dict[str, Any] = {
        "id": "1",
        "name": "srv",
        "status": "online",
        "ping": 9999,
    }
    server["_display_rank"] = None
    server["_distance_text"] = "N/A"
    widget._current_server_data.set(None)
    cast(Any, widget._cache).set_server_info = MagicMock()
    with patch.object(widget.display_manager, "update_server_display") as upd:
        widget._on_server_update_finished(server)
    upd.assert_called()
    rendered = upd.call_args[0][0]
    assert rendered["status"] == "offline"
    assert rendered["data_stale"] is True


def test_on_server_update_error_refreshes_display(widget: SelectedServerWidget) -> None:
    """A timeout error updates the selected-server display to offline."""
    widget._current_selected_server_full_data = {
        "id": "1",
        "name": "srv",
        "status": "online",
    }
    error_tuple = (TimeoutError, TimeoutError("timeout"), None)
    with (
        patch.object(widget.display_manager, "update_server_display") as upd,
        patch(
            "gui.server_browser.selected_server_widget.main.server_selection_mixin."
            "DialogFactory.warning"
        ),
    ):
        widget._on_server_update_error(error_tuple)
    upd.assert_called_once()


# Mod query callbacks (928-1111)


def test_on_mods_query_finished_empty_server_data(
    widget: SelectedServerWidget,
) -> None:
    widget._current_server_data.set(None)
    widget._on_mods_query_finished({"id": "1"})


def test_on_mods_query_finished_with_data(widget: SelectedServerWidget) -> None:
    server = {"id": "1", "status": "online", "details": {"modIds": ["m1"]}}
    widget._current_server_data.set({"id": "1"})
    cast(Any, widget._cache).set_server_info = MagicMock()
    with patch(
        "gui.server_browser.selected_server_widget.main.mod_query_mixin.DialogFactory.question",
        return_value=0,
    ):
        widget._on_mods_query_finished(server)
    assert widget._final_mod_ids == ["m1"]


def test_on_mods_query_finished_online_no_mods(widget: SelectedServerWidget) -> None:
    server = {"id": "1", "status": "online"}
    widget._current_server_data.set({"id": "1"})
    cast(Any, widget._cache).set_server_info = MagicMock()
    with patch(
        "gui.server_browser.selected_server_widget.main.mod_query_mixin.DialogFactory"
    ) as msg_box:
        msg_box.exec.return_value = 0
        widget._on_mods_query_finished(server)
    msg_box.information.assert_not_called()


def test_on_mods_query_finished_offline(widget: SelectedServerWidget) -> None:
    server = {"id": "1", "status": "Offline", "details": {"modIds": []}}
    widget._current_server_data.set({"id": "1"})
    cast(Any, widget._cache).set_server_info = MagicMock()
    with patch(
        "gui.server_browser.selected_server_widget.main.mod_query_mixin.DialogFactory.question",
        return_value=0,
    ):
        widget._on_mods_query_finished(server)


def test_on_mods_api_query_error(widget: SelectedServerWidget) -> None:
    error_tuple = (ValueError, ValueError("boom"), None)
    with patch(
        "gui.server_browser.selected_server_widget.main.mod_query_mixin.DialogFactory"
    ) as msg_box:
        widget._on_mods_api_query_error(error_tuple)
    msg_box.warning.assert_called_once()


def test_on_mods_api_query_finished_non_dict(widget: SelectedServerWidget) -> None:
    widget._on_mods_api_query_finished("not a dict")


def test_on_mods_api_query_finished_with_error(widget: SelectedServerWidget) -> None:
    with patch(
        "gui.server_browser.selected_server_widget.main.mod_query_mixin.DialogFactory"
    ) as msg_box:
        widget._on_mods_api_query_finished({"source": "all", "error": "fail"})
    msg_box.warning.assert_called_once()


def test_on_mods_api_query_finished_no_mod_ids(widget: SelectedServerWidget) -> None:
    with patch(
        "gui.server_browser.selected_server_widget.main.mod_query_mixin.DialogFactory"
    ) as msg_box:
        widget._on_mods_api_query_finished({"source": "all", "mod_ids": None})
    msg_box.information.assert_called_once()


def test_on_mods_api_query_finished_with_modids(widget: SelectedServerWidget) -> None:
    widget._current_selected_server_full_data = {"id": "1", "name": "srv"}
    with patch(
        "gui.server_browser.selected_server_widget.main.mod_query_mixin.DialogFactory"
    ) as msg_box:
        widget._on_mods_api_query_finished(
            {"source": "all", "mod_ids": ["mod1", "mod2"]}
        )
    msg_box.information.assert_called_once()


def test_on_mods_api_query_finished_details_not_dict(
    widget: SelectedServerWidget,
) -> None:
    """A non-dict 'details' value must not crash the modIds merge."""
    widget._current_selected_server_full_data = {
        "id": "1",
        "name": "srv",
        "details": None,
    }
    with patch(
        "gui.server_browser.selected_server_widget.main.mod_query_mixin.DialogFactory"
    ) as msg_box:
        widget._on_mods_api_query_finished({"source": "all", "mod_ids": ["mod1"]})
    server = widget._current_selected_server_full_data
    assert server["details"] == {"modIds": ["mod1"]}
    msg_box.information.assert_called_once()


def test_on_mods_api_query_finished_vanilla_no_mods(
    widget: SelectedServerWidget,
) -> None:
    widget._current_selected_server_full_data = {"id": "1", "name": "srv"}
    with patch(
        "gui.server_browser.selected_server_widget.main.mod_query_mixin.DialogFactory"
    ) as msg_box:
        widget._on_mods_api_query_finished({"source": "all", "mod_ids": []})
    msg_box.information.assert_called_once()


def test_on_mods_api_query_finished_modded(widget: SelectedServerWidget) -> None:
    widget._current_selected_server_full_data = {"id": "1", "name": "srv"}
    with patch.object(widget._mod_section, "start_mods_query_worker") as m:
        widget._on_mods_api_query_finished({"source": "all", "mod_ids": ["modded"]})
    m.assert_called_once()


def test_on_mods_api_query_finished_no_server(widget: SelectedServerWidget) -> None:
    widget._current_selected_server_full_data = None
    widget._on_mods_api_query_finished({"source": "all", "mod_ids": ["mod1"]})


# Favorites, progress, and deprecated methods (1106-1187)


def test_on_mod_query_progress(widget: SelectedServerWidget) -> None:
    widget._mod_section.on_mod_query_progress("Downloading", "50%")


# UI helper methods (789-828)


def test_update_theme(widget: SelectedServerWidget) -> None:
    widget._current_selected_server_full_data = {"id": "1"}
    widget.update_theme()
    assert widget.actions_frame is not None


def test_update_theme_no_server(widget: SelectedServerWidget) -> None:
    widget._current_selected_server_full_data = None
    widget.update_theme()


def test_display_initial_server_data(widget: SelectedServerWidget) -> None:
    server = {"id": "1", "name": "srv"}
    widget._display_initial_server_data(server, None)
    assert "Calculating..." in widget.distance_label.text()


def test_disable_buttons_during_update(widget: SelectedServerWidget) -> None:
    widget._disable_buttons_during_update()
    assert widget.save_server_button is not None
    assert widget.save_server_button.isEnabled() is False


def test_enable_buttons_after_update(widget: SelectedServerWidget) -> None:
    captured: list[bool] = []
    widget.a2s_lock_state_changed.connect(captured.append)
    widget._enable_buttons_after_update()
    assert captured == [False]
    assert widget.refresh_infos_button is not None


# Stale filtered callback (515-537)


def test_make_stale_filtered_callback_not_current(
    widget: SelectedServerWidget,
) -> None:
    """Callback wrapper drops stale results silently."""
    captured: list[Any] = []

    def callback(result: Any) -> None:
        captured.append(result)

    widget._mod_query_sequence = 5
    filtered = widget._make_stale_filtered_callback(callback, 3)
    filtered("stale payload")
    assert captured == []


def test_make_stale_filtered_callback_current(
    widget: SelectedServerWidget,
) -> None:
    """Callback wrapper forwards current results."""
    captured: list[Any] = []
    widget._mod_query_sequence = 5
    filtered = widget._make_stale_filtered_callback(lambda r: captured.append(r), 5)
    filtered("fresh payload")
    assert captured == ["fresh payload"]


# Mod query mixin edge branches


def test_on_refresh_infos_clicked_server_without_id(
    widget: SelectedServerWidget,
) -> None:
    """Refresh request without a server id is ignored."""
    widget._current_selected_server_full_data = {"name": "no id"}
    widget._on_refresh_infos_clicked()


def test_on_find_mods_clicked_no_server(widget: SelectedServerWidget) -> None:
    """Find Mods without a selected server is a no-op."""
    widget._current_selected_server_full_data = None
    widget._on_find_mods_clicked()


def test_on_find_mods_clicked_missing_ip_port(
    widget: SelectedServerWidget,
) -> None:
    """Find Mods warns and returns when ip/port are missing."""
    widget._current_selected_server_full_data = {"id": "1", "name": "srv"}
    with patch.object(widget._mod_section, "query_mods_from_api_source") as qmock:
        widget._on_find_mods_clicked()
    qmock.assert_not_called()


def test_on_mods_query_finished_fallback_accepted(
    widget: SelectedServerWidget,
) -> None:
    """Accepting the API fallback dialog triggers a new mod query."""
    from PyQt6.QtWidgets import QMessageBox

    widget._current_selected_server_full_data = {"id": "1", "ip": "1.2.3.4", "port": 1}
    widget._current_server_data.set({"id": "1"})
    server = {"id": "1", "status": "online"}
    with (
        patch.object(widget, "_on_find_mods_clicked") as fallback,
        patch(
            "gui.server_browser.selected_server_widget.main.mod_query_mixin."
            "DialogFactory.question",
            return_value=QMessageBox.StandardButton.Ok,
        ),
        patch.object(type(widget._cache), "set_server_info", create=True),
        patch.object(widget._mod_section, "_set_query_buttons_state") as set_state,
    ):
        widget._on_mods_query_finished(server)
    fallback.assert_called_once()
    set_state.assert_not_called()


def test_on_mods_query_error_shows_warning(
    widget: SelectedServerWidget,
) -> None:
    """Async mod query errors restore UI and show a sanitized warning."""
    error_tuple: tuple[type, BaseException, Any] = (
        ValueError,
        ValueError("boom"),
        None,
    )
    with patch(
        "gui.server_browser.selected_server_widget.main.mod_query_mixin."
        "DialogFactory.warning"
    ) as warn:
        widget._on_mods_query_error(error_tuple)
    warn.assert_called_once()


def test_on_mods_query_error_widget_deleted(
    widget: SelectedServerWidget,
) -> None:
    """RuntimeError from DialogFactory (deleted widget) is swallowed."""
    error_tuple: tuple[type, BaseException, Any] = (
        ValueError,
        ValueError("boom"),
        None,
    )
    with patch(
        "gui.server_browser.selected_server_widget.main.mod_query_mixin."
        "DialogFactory.warning",
        side_effect=RuntimeError("deleted"),
    ):
        widget._on_mods_query_error(error_tuple)  # must not raise


def test_on_mods_api_query_finished_vanilla_removes_mods(
    widget: SelectedServerWidget,
) -> None:
    """Vanilla API result deletes a stale 'mods' key from server data."""
    server: dict[str, Any] = {"id": "1", "mods": ["old-mod"]}
    widget._current_selected_server_full_data = server
    with patch(
        "gui.server_browser.selected_server_widget.main.mod_query_mixin."
        "DialogFactory"
    ) as msg_box:
        widget._on_mods_api_query_finished({"source": "all", "mod_ids": []})
    assert "mods" not in server
    assert server["details"]["modIds"] == []
    msg_box.information.assert_called_once()


def test_on_mod_query_progress_slot(widget: SelectedServerWidget) -> None:
    """The progress slot forwards status to the mod section."""
    with patch.object(widget._mod_section, "on_mod_query_progress") as m:
        widget._on_mod_query_progress("Downloading", "50%")
    m.assert_called_once_with("Downloading", "50%")


def test_init_direct_service_params(qapp: QApplication) -> None:
    """Constructor-injected services take priority over services/context."""
    mock_prefs = MagicMock()
    mock_theme = MagicMock()
    mock_workshop = MagicMock()
    mock_mod_bl = MagicMock()
    mock_external = MagicMock()

    w = SelectedServerWidget(
        preferences_controller=mock_prefs,
        launcher_controller=MagicMock(),
        a2s_query_service=MagicMock(),
        mod_metadata_provider=MagicMock(),
        steam_integration_service=MagicMock(),
        server_manager_service=MagicMock(),
        theme_manager=mock_theme,
        workshop_display_service=mock_workshop,
        mod_business_logic=mock_mod_bl,
        external_link_service=mock_external,
        a2s_query_lock_manager=MagicMock(),
        services=ServerBrowserServices(
            theme_manager=MagicMock(),
            workshop_mod_display_service=MagicMock(),
            mod_business_logic_service=MagicMock(),
            external_link_service=MagicMock(),
        ),
    )
    assert w.theme_manager is mock_theme
    assert w.workshop_display_service is mock_workshop
    assert w.mod_business_logic is mock_mod_bl
    assert w._external_link_service is mock_external


def test_cleanup_controller_signals(widget: SelectedServerWidget) -> None:
    """_cleanup_controller_signals disconnects all controller signals."""
    widget._cleanup_controller_signals()  # must not raise


def test_cleanup_controller_signals_no_controller(
    widget: SelectedServerWidget,
) -> None:
    """Missing controller is a no-op."""
    cast(Any, widget)._controller = None
    widget._cleanup_controller_signals()  # must not raise


def test_on_server_update_finished_stale_sequence(
    widget: SelectedServerWidget,
) -> None:
    """Updates with a stale sequence number are discarded."""
    widget._update_sequence = 5
    server: dict[str, Any] = {"id": "1", "_update_sequence": 3}
    widget._current_server_data.set(None)
    widget._on_server_update_finished(server)
    assert widget._current_selected_server_full_data is None


def test_on_server_update_finished_mods_changed_invalidates(
    widget: SelectedServerWidget,
) -> None:
    """Changed mod IDs invalidate the required-mods cache."""
    server: dict[str, Any] = {"id": "1", "details": {"modIds": ["new"]}}
    server["_display_rank"] = None
    server["_distance_text"] = "N/A"
    widget._current_server_data.set(None)
    widget.mod_business_logic = MagicMock()
    cast(Any, widget._cache).set_server_info = MagicMock()
    cast(Any, widget._cache).set_mods_cache = MagicMock()
    cast(Any, widget._cache).get_mods_cache = MagicMock(return_value={"old"})
    cast(Any, widget.favorites_manager).is_server_favorited = MagicMock(
        return_value=True
    )
    widget._on_server_update_finished(server)
    widget.mod_business_logic.invalidate_required_mods_cache.assert_called_once()


def test_on_server_update_finished_ping_sentinel_offline(
    widget: SelectedServerWidget,
) -> None:
    """Ping sentinel 9999 forces status offline even with fresh-looking data."""
    server: dict[str, Any] = {
        "id": "1",
        "name": "srv",
        "ping": 9999,
        "status": "online",
    }
    server["_display_rank"] = None
    server["_distance_text"] = "N/A"
    widget._current_server_data.set(None)
    cast(Any, widget._cache).set_server_info = MagicMock()
    widget._on_server_update_finished(server)
    emitted = widget._current_selected_server_full_data
    assert emitted is not None
    assert emitted["status"] == "offline"
    assert emitted["data_stale"] is True


def test_on_server_update_error_timeout_marks_offline(
    widget: SelectedServerWidget,
) -> None:
    """Timeout errors mark the current server offline and emit update."""
    current: dict[str, Any] = {"id": "1", "name": "srv"}
    widget._current_selected_server_full_data = current
    captured: list[Any] = []
    widget.server_data_updated.connect(captured.append)
    error_tuple: tuple[type, BaseException, Any] = (
        TimeoutError,
        TimeoutError("timed out"),
        None,
    )
    with patch(
        "gui.server_browser.selected_server_widget.main.server_selection_mixin."
        "DialogFactory.warning"
    ):
        widget._on_server_update_error(error_tuple)
    assert current["status"] == "offline"
    assert current["players"] == 0
    assert current["ping"] == 9999
    assert current["data_stale"] is True
    assert captured == [current]


def test_on_server_update_error_wrapped_timeout_marks_offline(
    widget: SelectedServerWidget,
) -> None:
    """The worker wraps failures in ServerUpdateError; unwrap its cause."""
    current: dict[str, Any] = {"id": "1", "name": "srv"}
    widget._current_selected_server_full_data = current
    captured: list[Any] = []
    widget.server_data_updated.connect(captured.append)
    try:
        raise ServerUpdateError("wrap") from TimeoutError("timed out")
    except ServerUpdateError as exc:
        error_tuple: tuple[type, BaseException, Any] = (ServerUpdateError, exc, None)
    with patch(
        "gui.server_browser.selected_server_widget.main.server_selection_mixin."
        "DialogFactory.warning"
    ):
        widget._on_server_update_error(error_tuple)
    assert current["status"] == "offline"
    assert captured == [current]


def test_on_server_update_error_widget_deleted(
    widget: SelectedServerWidget,
) -> None:
    """RuntimeError from DialogFactory (deleted widget) is swallowed."""
    error_tuple: tuple[type, BaseException, Any] = (
        ValueError,
        ValueError("boom"),
        None,
    )
    with patch(
        "gui.server_browser.selected_server_widget.main.server_selection_mixin."
        "DialogFactory.warning",
        side_effect=RuntimeError("deleted"),
    ):
        widget._on_server_update_error(error_tuple)  # must not raise


# Launch mixin / URL helpers / cache / validator edge branches


def test_on_launch_steam_clicked(widget: SelectedServerWidget) -> None:
    """Launch Steam click delegates to the controller."""
    with patch.object(widget._controller, "request_launch_steam") as m:
        widget._on_launch_steam_clicked()
    m.assert_called_once()


def test_request_launch_preparation_no_server(
    widget: SelectedServerWidget,
) -> None:
    """Launch preparation without a server is a no-op."""
    widget._current_selected_server_full_data = None
    widget.request_launch_preparation()


def test_request_launch_preparation_with_final_mods(
    widget: SelectedServerWidget,
) -> None:
    """Final mod IDs are injected into a copy of the server dict."""
    server: dict[str, Any] = {"id": "1", "name": "srv"}
    widget._current_selected_server_full_data = server
    widget._final_mod_ids = ["mod1"]
    with patch.object(widget.launch_manager, "launch_dayz_preparation") as prep:
        widget.request_launch_preparation()
    prep.assert_called_once()
    sent = prep.call_args.args[0]
    assert sent["final_mod_ids"] == ["mod1"]
    assert "final_mod_ids" not in server  # original untouched


def _launchable_server() -> dict[str, Any]:
    return {"id": "1.2.3.4:2302", "name": "srv", "ip": "1.2.3.4", "port": 2302}


def test_launch_preparation_prompts_favorite_on_yes(
    widget: SelectedServerWidget,
) -> None:
    """Answering Yes adds the server to favorites before preparation."""
    widget._final_mod_ids = None
    server = _launchable_server()
    widget._current_selected_server_full_data = server
    mgr = cast(MagicMock, widget.server_manager_service)
    mgr.is_favorite.return_value = False
    with (
        patch.object(
            DialogFactory,
            "question_with_checkbox",
            return_value=(int(QMessageBox.StandardButton.Yes), False),
        ) as question,
        patch.object(widget.launch_manager, "launch_dayz_preparation"),
        patch.object(widget, "_update_favorite_button") as update_button,
    ):
        widget.request_launch_preparation()
    question.assert_called_once()
    mgr.add_favorite_server.assert_called_once_with(server)
    update_button.assert_called_once_with(server)


def test_launch_preparation_prompts_favorite_on_no(
    widget: SelectedServerWidget,
) -> None:
    """Answering No skips the favorite but still launches."""
    widget._final_mod_ids = None
    server = _launchable_server()
    widget._current_selected_server_full_data = server
    mgr = cast(MagicMock, widget.server_manager_service)
    mgr.is_favorite.return_value = False
    with (
        patch.object(
            DialogFactory,
            "question_with_checkbox",
            return_value=(int(QMessageBox.StandardButton.No), False),
        ),
        patch.object(widget.launch_manager, "launch_dayz_preparation") as prep,
    ):
        widget.request_launch_preparation()
    mgr.add_favorite_server.assert_not_called()
    prep.assert_called_once()


def test_launch_preparation_dont_ask_again_saves_preference(
    widget: SelectedServerWidget,
) -> None:
    """Checking 'Don't ask again' persists the opt-out preference."""
    widget._final_mod_ids = None
    widget._current_selected_server_full_data = _launchable_server()
    mgr = cast(MagicMock, widget.server_manager_service)
    mgr.is_favorite.return_value = False
    prefs = cast(MagicMock, widget.preferences_controller)
    with (
        patch.object(
            DialogFactory,
            "question_with_checkbox",
            return_value=(int(QMessageBox.StandardButton.No), True),
        ),
        patch.object(widget.launch_manager, "launch_dayz_preparation"),
    ):
        widget.request_launch_preparation()
    mgr.add_favorite_server.assert_not_called()
    prefs.set.assert_called_once_with("UI_PROMPT_ADD_FAVORITE", False)
    prefs.unset.assert_called_once_with("prompt_add_favorite")
    prefs.save_config.assert_called_once()


def test_launch_preparation_skips_prompt_when_favorited(
    widget: SelectedServerWidget,
) -> None:
    """No prompt when the server is already a favorite."""
    widget._final_mod_ids = None
    widget._current_selected_server_full_data = _launchable_server()
    mgr = cast(MagicMock, widget.server_manager_service)
    mgr.is_favorite.return_value = True
    with (
        patch.object(DialogFactory, "question_with_checkbox") as question,
        patch.object(widget.launch_manager, "launch_dayz_preparation"),
    ):
        widget.request_launch_preparation()
    question.assert_not_called()
    mgr.add_favorite_server.assert_not_called()


def test_launch_preparation_skips_prompt_when_preference_disabled(
    widget: SelectedServerWidget,
) -> None:
    """The 'Don't ask again' opt-out suppresses the dialog entirely."""
    widget._final_mod_ids = None
    widget._current_selected_server_full_data = _launchable_server()
    mgr = cast(MagicMock, widget.server_manager_service)
    mgr.is_favorite.return_value = False
    prefs = cast(MagicMock, widget.preferences_controller)
    prefs.get.return_value = False
    with (
        patch.object(DialogFactory, "question_with_checkbox") as question,
        patch.object(widget.launch_manager, "launch_dayz_preparation"),
    ):
        widget.request_launch_preparation()
    question.assert_not_called()
    mgr.add_favorite_server.assert_not_called()


def test_launch_preparation_skips_prompt_without_ip_port(
    widget: SelectedServerWidget,
) -> None:
    """Servers without ip/port cannot be favorited: no prompt."""
    widget._final_mod_ids = None
    widget._current_selected_server_full_data = {"id": "1", "name": "srv"}
    with (
        patch.object(DialogFactory, "question_with_checkbox") as question,
        patch.object(widget.launch_manager, "launch_dayz_preparation"),
    ):
        widget.request_launch_preparation()
    question.assert_not_called()


def test_resolve_battlemetrics_no_thread_pool(
    widget: SelectedServerWidget,
) -> None:
    """Without a thread pool the original URL is opened directly."""
    ext = MagicMock()
    ext.get_battlemetrics_id_for_server = lambda *a, **k: "1"
    widget._url_helpers._external_link_service = ext
    widget._current_selected_server_full_data = {"ip": "1.2.3.4"}
    with (
        patch.object(QThreadPool, "globalInstance", return_value=None),
        patch.object(widget._url_helpers, "open_url_external") as m,
    ):
        widget._url_helpers.resolve_and_open_battlemetrics_url(
            "https://www.battlemetrics.com/servers/dayz/1.2.3.4:27015"
        )
    m.assert_called_once()


def test_resolve_worker_resolver_none(widget: SelectedServerWidget) -> None:
    """API enabled but no resolver returns the fallback search URL."""
    ext = MagicMock()
    ext.get_battlemetrics_id_for_server = None
    server = _prep_resolve_worker(widget, {"battlemetrics_api_enabled": True}, ext)
    url = widget._url_helpers.resolve_battlemetrics_url_worker(
        "https://www.battlemetrics.com/servers/dayz/1.2.3.4:27015", server
    )
    assert url == "https://www.battlemetrics.com/servers/dayz?q=1.2.3.4"


def test_on_battlemetrics_url_resolved_opens_url(
    widget: SelectedServerWidget,
) -> None:
    """The resolved-URL slot opens the URL externally."""
    with patch.object(widget._url_helpers, "open_url_external") as m:
        widget._url_helpers.on_battlemetrics_url_resolved(
            "https://www.battlemetrics.com/servers/dayz/999"
        )
    m.assert_called_once_with("https://www.battlemetrics.com/servers/dayz/999")
