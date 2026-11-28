"""Unit tests for ModSection.

Covers mod query worker lifecycle, API source dispatch, lock management,
button state, and service resolution paths.
"""

from __future__ import annotations

from typing import cast
from unittest.mock import MagicMock, patch

import pytest

from core.services.servers.a2s_query_lock_manager import A2SQueryLockManager
from core.services.servers.mod_list_api_service import ModListApiService
from gui.server_browser.selected_server_components import ServerModQueryService
from gui.server_browser.selected_server_widget.mod_section import ModSection


@pytest.fixture
def mock_mod_query_service() -> MagicMock:
    return MagicMock(spec=ServerModQueryService)


@pytest.fixture
def mock_lock_manager() -> MagicMock:
    return MagicMock(spec=A2SQueryLockManager)


@pytest.fixture
def mod_section(
    mock_mod_query_service: MagicMock,
    mock_lock_manager: MagicMock,
) -> ModSection:
    return ModSection(
        mod_query_service=mock_mod_query_service,
        lock_manager=mock_lock_manager,
    )


def _make_button() -> MagicMock:
    """Create a mock button that behaves like QPushButton."""
    return MagicMock()


class TestSetButtons:
    def test_set_buttons_assigns_references(self, mod_section: ModSection) -> None:
        btn1 = _make_button()
        btn2 = _make_button()

        mod_section.set_buttons(btn1, btn2)

        assert mod_section.find_mods_button is btn1
        assert mod_section.refresh_infos_button is btn2


class TestQueryModsWorker:
    """_query_mods_worker: lock acquisition, error handling, finally release."""

    def test_no_server_id_returns_early(
        self,
        mod_section: ModSection,
        mock_mod_query_service: MagicMock,
        mock_lock_manager: MagicMock,
    ) -> None:
        server = {"name": "srv"}

        result = mod_section._query_mods_worker(server=server)

        assert result["_query_skipped"] is True
        assert result["name"] == "srv"
        mock_lock_manager.try_acquire_server_lock.assert_not_called()
        mock_mod_query_service.query_and_store_server_mods.assert_not_called()

    def test_lock_not_acquired_returns_early(
        self,
        mod_section: ModSection,
        mock_mod_query_service: MagicMock,
        mock_lock_manager: MagicMock,
    ) -> None:
        mock_lock_manager.try_acquire_server_lock.return_value = False
        server = {"id": "1", "name": "srv"}

        result = mod_section._query_mods_worker(server=server)

        assert result["_query_skipped"] is True
        assert result["id"] == "1"
        mock_lock_manager.release_server_lock.assert_not_called()
        mock_mod_query_service.query_and_store_server_mods.assert_not_called()

    def test_lock_acquired_queries_mods(
        self,
        mod_section: ModSection,
        mock_mod_query_service: MagicMock,
        mock_lock_manager: MagicMock,
    ) -> None:
        mock_lock_manager.try_acquire_server_lock.return_value = True
        server = {"id": "1", "name": "srv"}
        mock_mod_query_service.query_and_store_server_mods.return_value = {
            "id": "1",
            "modIds": ["100"],
        }

        result = mod_section._query_mods_worker(server=server)

        assert result == {"id": "1", "modIds": ["100"]}
        mock_lock_manager.try_acquire_server_lock.assert_called_once_with("1")
        mock_mod_query_service.query_and_store_server_mods.assert_called_once_with(
            server, force_refresh=True
        )
        mock_lock_manager.release_server_lock.assert_called_once_with("1")

    def test_lock_released_on_exception(
        self,
        mod_section: ModSection,
        mock_mod_query_service: MagicMock,
        mock_lock_manager: MagicMock,
    ) -> None:
        mock_lock_manager.try_acquire_server_lock.return_value = True
        server = {"id": "1"}
        mock_mod_query_service.query_and_store_server_mods.side_effect = RuntimeError(
            "worker crashed"
        )

        with pytest.raises(RuntimeError, match="worker crashed"):
            mod_section._query_mods_worker(server=server)

        mock_lock_manager.release_server_lock.assert_called_once_with("1")


class TestQueryModsFromApiWorker:
    """_query_mods_api_worker: service resolution and source dispatch."""

    def test_service_none_returns_error(self, mod_section: ModSection) -> None:
        result = mod_section._query_mods_api_worker(
            source="all", ip="1.2.3.4", port=27015
        )

        assert result == {
            "error": "Mod list service not available",
            "source": "all",
        }

    def test_source_all_calls_query_all_sources(
        self,
        mock_mod_query_service: MagicMock,
        mock_lock_manager: MagicMock,
    ) -> None:
        api_service = MagicMock(spec=ModListApiService)
        api_service.query_all_sources.return_value = {
            "source": "steam",
            "mod_ids": ["100"],
        }
        section = ModSection(
            mock_mod_query_service,
            mock_lock_manager,
            mod_list_api_service=api_service,
        )

        result = section._query_mods_api_worker(
            source="all", ip="1.2.3.4", port=27015, server_name="srv"
        )

        api_service.query_all_sources.assert_called_once_with("1.2.3.4", 27015, "srv")
        assert result["ip"] == "1.2.3.4"
        assert result["port"] == 27015
        assert result["source"] == "steam"
        assert result["mod_ids"] == ["100"]

    def test_source_dzsa(
        self,
        mock_mod_query_service: MagicMock,
        mock_lock_manager: MagicMock,
    ) -> None:
        api_service = MagicMock(spec=ModListApiService)
        api_service.query_dzsa.return_value = ["100"]
        section = ModSection(
            mock_mod_query_service,
            mock_lock_manager,
            mod_list_api_service=api_service,
        )

        result = section._query_mods_api_worker(source="dzsa", ip="1.2.3.4", port=27015)

        api_service.query_dzsa.assert_called_once_with("1.2.3.4", 27015)
        assert result["mod_ids"] == ["100"]

    def test_source_steam(
        self,
        mock_mod_query_service: MagicMock,
        mock_lock_manager: MagicMock,
    ) -> None:
        api_service = MagicMock(spec=ModListApiService)
        api_service.query_steam.return_value = ["200"]
        section = ModSection(
            mock_mod_query_service,
            mock_lock_manager,
            mod_list_api_service=api_service,
        )

        result = section._query_mods_api_worker(
            source="steam", ip="1.2.3.4", port=27015
        )

        api_service.query_steam.assert_called_once_with("1.2.3.4", 27015)
        assert result["mod_ids"] == ["200"]

    def test_source_battlemetrics(
        self,
        mock_mod_query_service: MagicMock,
        mock_lock_manager: MagicMock,
    ) -> None:
        api_service = MagicMock(spec=ModListApiService)
        api_service.query_battlemetrics.return_value = ["300"]
        section = ModSection(
            mock_mod_query_service,
            mock_lock_manager,
            mod_list_api_service=api_service,
        )

        result = section._query_mods_api_worker(
            source="battlemetrics",
            ip="1.2.3.4",
            port=27015,
            server_name="srv",
            battlemetrics_id="bm-1",
        )

        api_service.query_battlemetrics.assert_called_once_with(
            "1.2.3.4", 27015, "srv", "bm-1"
        )
        assert result["mod_ids"] == ["300"]

    def test_unknown_source(
        self,
        mock_mod_query_service: MagicMock,
        mock_lock_manager: MagicMock,
    ) -> None:
        api_service = MagicMock(spec=ModListApiService)
        section = ModSection(
            mock_mod_query_service,
            mock_lock_manager,
            mod_list_api_service=api_service,
        )

        result = section._query_mods_api_worker(
            source="unknown", ip="1.2.3.4", port=27015
        )

        assert result["mod_ids"] is None
        assert "Unknown source" in result["error"]


class TestModQueryProgress:
    """on_mod_query_progress updates button text and tooltip."""

    def test_querying_status(self, mod_section: ModSection) -> None:
        btn = _make_button()
        mod_section.find_mods_button = btn

        mod_section.on_mod_query_progress("querying", "Fetching mods...")

        btn.setText.assert_called_once()
        btn.setToolTip.assert_called_once_with("Fetching mods...")
        btn.setEnabled.assert_called_once_with(False)

    def test_fallback_status(self, mod_section: ModSection) -> None:
        btn = _make_button()
        mod_section.find_mods_button = btn

        mod_section.on_mod_query_progress("fallback", "Trying A2S...")

        btn.setToolTip.assert_called_once_with("Trying A2S...")

    def test_no_button_noop(self, mod_section: ModSection) -> None:
        mod_section.find_mods_button = None
        mod_section.on_mod_query_progress("querying", "test")


class TestSetQueryButtonsState:
    """_set_query_buttons_state enables/disables and updates tooltips."""

    def test_enable(self, mod_section: ModSection) -> None:
        btn_find = _make_button()
        btn_refresh = _make_button()
        mod_section.find_mods_button = btn_find
        mod_section.refresh_infos_button = btn_refresh

        mod_section._set_query_buttons_state(True)

        btn_find.setEnabled.assert_called_once_with(True)
        btn_refresh.setEnabled.assert_called_once_with(True)
        btn_refresh.setToolTip.assert_called_once()

    def test_disable(self, mod_section: ModSection) -> None:
        btn_find = _make_button()
        btn_refresh = _make_button()
        mod_section.find_mods_button = btn_find
        mod_section.refresh_infos_button = btn_refresh

        mod_section._set_query_buttons_state(False)

        btn_find.setEnabled.assert_called_once_with(False)
        btn_refresh.setEnabled.assert_called_once_with(False)
        btn_refresh.setToolTip.assert_called_once()

    def test_none_buttons_noop(self, mod_section: ModSection) -> None:
        mod_section.find_mods_button = None
        mod_section.refresh_infos_button = None
        mod_section._set_query_buttons_state(True)


class TestSafeSetEnabled:
    def test_runtime_error_suppressed(self) -> None:
        btn = _make_button()
        btn.setEnabled.side_effect = RuntimeError("widget deleted")

        ModSection._safe_set_enabled(btn, True)

        btn.setEnabled.assert_called_once_with(True)


class TestSafeSetTooltip:
    def test_runtime_error_suppressed(self) -> None:
        btn = _make_button()
        btn.setToolTip.side_effect = RuntimeError("widget deleted")

        ModSection._safe_set_tooltip(btn, "test tooltip")

        btn.setToolTip.assert_called_once_with("test tooltip")


class TestShowOfflineServerDialog:
    """show_offline_server_dialog respects lock and delegates to service."""

    def test_can_show_dialog_delegates(
        self,
        mod_section: ModSection,
        mock_lock_manager: MagicMock,
    ) -> None:
        mock_lock_manager.can_show_dialog.return_value = True

        with patch(
            "gui.server_browser.selected_server_widget.mod_section."
            "ServerModQueryService.show_offline_server_dialog"
        ) as dialog_mock:
            mod_section.show_offline_server_dialog("srv-1", parent=None)

        mock_lock_manager.can_show_dialog.assert_called_once_with("srv-1")
        dialog_mock.assert_called_once_with(
            "srv-1",
            parent=None,
            theme_manager=None,
            preferences_controller=None,
        )

    def test_cannot_show_dialog_skips(
        self,
        mod_section: ModSection,
        mock_lock_manager: MagicMock,
    ) -> None:
        mock_lock_manager.can_show_dialog.return_value = False

        with patch(
            "gui.server_browser.selected_server_widget.mod_section."
            "ServerModQueryService.show_offline_server_dialog"
        ) as dialog_mock:
            mod_section.show_offline_server_dialog("srv-1", parent=None)

        dialog_mock.assert_not_called()


class TestGetModListApiService:
    """_get_mod_list_api_service returns the injected service."""

    def test_injected_service_returned(
        self,
        mock_mod_query_service: MagicMock,
        mock_lock_manager: MagicMock,
    ) -> None:
        api_service = MagicMock(spec=ModListApiService)
        section = ModSection(
            mock_mod_query_service,
            mock_lock_manager,
            mod_list_api_service=api_service,
        )

        assert section._get_mod_list_api_service() is api_service

    def test_none_service_returns_none(self, mod_section: ModSection) -> None:
        assert mod_section._get_mod_list_api_service() is None


class TestQueryModsFromApiSourcePortParsing:
    """query_mods_from_api_source handles invalid port types."""

    def test_invalid_port_returns_early(
        self,
        mock_mod_query_service: MagicMock,
        mock_lock_manager: MagicMock,
    ) -> None:
        section = ModSection(mock_mod_query_service, mock_lock_manager)
        section.find_mods_button = _make_button()
        section.refresh_infos_button = _make_button()

        runtime_mock = MagicMock()
        with patch(
            "gui.server_browser.selected_server_widget.mod_section.AsyncRuntime",
            return_value=runtime_mock,
        ):
            runtime_mock.start = MagicMock()
            with patch(
                "gui.server_browser.selected_server_widget.mod_section.Worker"
            ) as worker_mock:
                section.query_mods_from_api_source(
                    "all",
                    "1.2.3.4",
                    cast(int, "not-a-port"),
                    "srv",
                    None,
                    lambda x: None,
                    lambda x: None,
                )
                worker_mock.assert_not_called()


class TestStartModsQueryWorker:
    """start_mods_query_worker wires signals and starts the worker."""

    def test_starts_worker_on_thread_pool(self, mod_section: ModSection) -> None:
        pool = MagicMock()
        with (
            patch(
                "gui.server_browser.selected_server_widget.mod_section.Worker"
            ) as worker_cls,
            patch(
                "gui.server_browser.selected_server_widget.mod_section."
                "QThreadPool.globalInstance",
                return_value=pool,
            ),
        ):
            on_finished = MagicMock()
            on_error = MagicMock()
            mod_section.start_mods_query_worker({"id": "1"}, on_finished, on_error)

        worker = worker_cls.return_value
        worker.signals.result.connect.assert_called_once()
        worker.signals.error.connect.assert_called_once()
        pool.start.assert_called_once_with(worker)

    def test_no_thread_pool_skips_start(self, mod_section: ModSection) -> None:
        with (
            patch("gui.server_browser.selected_server_widget.mod_section.Worker"),
            patch(
                "gui.server_browser.selected_server_widget.mod_section."
                "QThreadPool.globalInstance",
                return_value=None,
            ),
        ):
            mod_section.start_mods_query_worker({}, MagicMock(), MagicMock())


class TestQueryModsFromApiSource:
    """query_mods_from_api_source validates port and dispatches a worker."""

    def _call(
        self,
        mod_section: ModSection,
        port: object,
        pool: MagicMock | None,
    ) -> MagicMock:
        worker_cls = MagicMock()
        with (
            patch(
                "gui.server_browser.selected_server_widget.mod_section.Worker",
                worker_cls,
            ),
            patch(
                "gui.server_browser.selected_server_widget.mod_section."
                "QThreadPool.globalInstance",
                return_value=pool,
            ),
            patch(
                "core.async_runtime.async_runtime.start",
                side_effect=RuntimeError("no loop"),
            ),
        ):
            mod_section.query_mods_from_api_source(
                "all", "1.2.3.4", port, "srv", "bm", MagicMock(), MagicMock()  # type: ignore[arg-type]
            )
        return worker_cls

    def test_invalid_port_returns_early(self, mod_section: ModSection) -> None:
        worker_cls = self._call(mod_section, "not-a-port", MagicMock())
        worker_cls.assert_not_called()

    def test_valid_port_starts_worker(self, mod_section: ModSection) -> None:
        pool = MagicMock()
        worker_cls = self._call(mod_section, "27016", pool)
        worker_cls.assert_called_once()
        _, kwargs = worker_cls.call_args
        assert kwargs["port"] == 27016
        pool.start.assert_called_once_with(worker_cls.return_value)

    def test_no_thread_pool_restores_buttons(self, mod_section: ModSection) -> None:
        btn = _make_button()
        mod_section.find_mods_button = btn
        worker_cls = self._call(mod_section, 27015, None)
        worker_cls.assert_called_once()
        # else branch: buttons re-enabled and label restored
        btn.setText.assert_any_call("\U0001f50d Find Mods")
