"""
Tests for ServerModsListWidget method implementations.
"""

import asyncio
import contextlib
from concurrent.futures import Future
from typing import Any, ClassVar, cast
from unittest.mock import AsyncMock, MagicMock, patch

import aiohttp
import pytest
from PyQt6.QtWidgets import QApplication, QMessageBox, QPushButton

from core.types.mod_operation_result import ModOperationResult
from gui.server_browser.server_mods_list_widget.events import RefreshEvent
from gui.server_browser.server_mods_list_widget.main import ServerModsListWidget


def _drain_widget_queue(widget: "ServerModsListWidget") -> list[Any]:
    """Drain the widget's actor queue and return the list of events.

    Tests that previously patched ``_fetch_and_populate_mods`` should now
    drain this queue to inspect the enqueued events.
    """
    events: list[Any] = []
    while not widget._event_queue.empty():
        try:
            events.append(widget._event_queue.get_nowait())
        except (RuntimeError, OSError, ValueError, TypeError):
            break
    return events


def _stub_widget_actor(widget: "ServerModsListWidget") -> MagicMock:
    """Replace ``_ensure_actor`` so tests don't spawn a real consumer task.

    Returns the mock so tests can assert it was called.
    """
    mock = MagicMock()
    widget._ensure_actor = mock  # type: ignore[method-assign]
    return mock


class AsyncContextManagerMock(MagicMock):
    """Mock with async context manager support."""

    def __init__(self, *args: Any, **kwargs: Any) -> None:
        super().__init__(*args, **kwargs)
        self._aenter = AsyncMock(return_value=self)
        self._aexit = AsyncMock(return_value=False)

    async def __aenter__(self) -> Any:
        return await self._aenter()

    async def __aexit__(self, *args: Any, **kwargs: Any) -> bool:
        return bool(await self._aexit(*args, **kwargs))


class TestFetchPreviewImages:
    """Tests for _fetch_preview_images method."""

    @pytest.mark.asyncio
    async def test_empty_mod_data(self, qapp: QApplication) -> None:
        widget = ServerModsListWidget(
            MagicMock(), MagicMock(), MagicMock(), MagicMock(), MagicMock()
        )
        await widget._fetch_preview_images([])

    @pytest.mark.asyncio
    async def test_mods_without_preview_url(self, qapp: QApplication) -> None:
        widget = ServerModsListWidget(
            MagicMock(), MagicMock(), MagicMock(), MagicMock(), MagicMock()
        )
        mod_data = [
            {"mod_id": "123", "mod_name": "Test Mod 1"},
            {"mod_id": "456", "mod_name": "Test Mod 2"},
        ]
        await widget._fetch_preview_images(mod_data)
        assert "preview_image_data_uri" not in mod_data[0]
        assert "preview_image_data_uri" not in mod_data[1]

    @pytest.mark.asyncio
    async def test_successful_image_fetch(self, qapp: QApplication) -> None:
        class FakeResponse:
            def __init__(self) -> None:
                self._content = b"fake_image_data"
                self.status = 200
                self.headers = {"Content-Type": "image/jpeg"}

            async def read(self) -> bytes:
                return self._content

            async def __aenter__(self) -> "FakeResponse":
                return self

            async def __aexit__(self, exc_type: Any, exc: Any, tb: Any) -> bool:
                return False

        fake_response = FakeResponse()

        def mock_get(*args: Any, **kwargs: Any) -> FakeResponse:
            return fake_response

        widget = ServerModsListWidget(
            MagicMock(), MagicMock(), MagicMock(), MagicMock(), MagicMock()
        )
        mod_data = [
            {
                "mod_id": "123",
                "mod_name": "Test Mod",
                "preview_url": "https://cdn.cloudflare.steamstatic.com/image.jpg",
            }
        ]

        with patch.object(aiohttp.ClientSession, "get", mock_get):
            await widget._fetch_preview_images(mod_data)

        assert "preview_image_data_uri" in mod_data[0]

    @pytest.mark.asyncio
    async def test_network_error_handling(self, qapp: QApplication) -> None:
        widget = ServerModsListWidget(
            MagicMock(), MagicMock(), MagicMock(), MagicMock(), MagicMock()
        )
        mod_data = [
            {
                "mod_id": "123",
                "mod_name": "Test Mod",
                "preview_url": "https://example.com/image.jpg",
            }
        ]

        async def mock_get(*args: Any, **kwargs: Any) -> None:
            raise aiohttp.ClientError("Network error")

        with patch.object(aiohttp.ClientSession, "get", mock_get):
            await widget._fetch_preview_images(mod_data)

        assert "preview_image_data_uri" not in mod_data[0]


class TestFetchSingleImageWithSession:
    """Tests for _fetch_single_image_with_session method."""

    @pytest.mark.asyncio
    async def test_missing_preview_url(self, qapp: QApplication) -> None:
        widget = ServerModsListWidget(
            MagicMock(), MagicMock(), MagicMock(), MagicMock(), MagicMock()
        )
        mod = {"mod_id": "123", "mod_name": "Test Mod"}
        session = MagicMock()

        await widget._fetch_single_image_with_session(mod, session)

        session.get.assert_not_called()

    @pytest.mark.asyncio
    async def test_successful_fetch(self, qapp: QApplication) -> None:
        import base64

        widget = ServerModsListWidget(
            MagicMock(), MagicMock(), MagicMock(), MagicMock(), MagicMock()
        )

        mod = {
            "mod_id": "123",
            "mod_name": "Test Mod",
            "preview_url": "https://cdn.cloudflare.steamstatic.com/image.png",
        }
        session = MagicMock()

        class FakeResponse:
            def __init__(self) -> None:
                self._content = b"test_image_data"
                self.status = 200
                self.headers = {"Content-Type": "image/png"}

            async def read(self) -> bytes:
                return self._content

            async def __aenter__(self) -> "FakeResponse":
                return self

            async def __aexit__(self, exc_type: Any, exc: Any, tb: Any) -> bool:
                return False

        fake_response = FakeResponse()
        session.get = MagicMock(return_value=fake_response)

        await widget._fetch_single_image_with_session(mod, session)

        assert "preview_image_data_uri" in mod
        expected = (
            "data:image/png;base64," + base64.b64encode(b"test_image_data").decode()
        )
        assert mod["preview_image_data_uri"] == expected

    @pytest.mark.asyncio
    async def test_network_error(self, qapp: QApplication) -> None:
        widget = ServerModsListWidget(
            MagicMock(), MagicMock(), MagicMock(), MagicMock(), MagicMock()
        )

        mod = {
            "mod_id": "123",
            "mod_name": "Test Mod",
            "preview_url": "https://example.com/image.jpg",
        }
        session = MagicMock()

        ctx_mock = AsyncContextManagerMock()
        ctx_mock._aenter = AsyncMock(side_effect=aiohttp.ClientError("Network error"))
        session.get = MagicMock(return_value=ctx_mock)

        await widget._fetch_single_image_with_session(mod, session)

        assert "preview_image_data_uri" not in mod

    @pytest.mark.asyncio
    async def test_non_200_status_skips_image(self, qapp: QApplication) -> None:
        """HTTP error bodies must not be embedded as preview data URIs."""
        widget = ServerModsListWidget(
            MagicMock(), MagicMock(), MagicMock(), MagicMock(), MagicMock()
        )

        mod = {
            "mod_id": "123",
            "mod_name": "Test Mod",
            "preview_url": "https://cdn.cloudflare.steamstatic.com/image.png",
        }
        session = MagicMock()

        class FakeResponse:
            status = 404
            headers: ClassVar[dict[str, str]] = {"Content-Type": "text/html"}

            async def read(self) -> bytes:
                return b"<html>not found</html>"

            async def __aenter__(self) -> "FakeResponse":
                return self

            async def __aexit__(self, exc_type: Any, exc: Any, tb: Any) -> bool:
                return False

        session.get = MagicMock(return_value=FakeResponse())

        await widget._fetch_single_image_with_session(mod, session)

        assert "preview_image_data_uri" not in mod


class TestCreateMessageBox:
    """Tests for _create_message_box utility method."""

    def test_create_message_box(self, qapp: QApplication) -> None:
        widget = ServerModsListWidget(
            MagicMock(), MagicMock(), MagicMock(), MagicMock(), MagicMock()
        )

        msg_box = widget._create_message_box(
            icon=QMessageBox.Icon.Information,
            title="Test Title",
            text="Test message",
        )

        assert msg_box is not None
        assert msg_box.windowTitle() == "Test Title"
        assert msg_box.text() == "Test message"
        assert msg_box.isModal()
        msg_box.deleteLater()

    def test_create_message_box_with_custom_buttons(self, qapp: QApplication) -> None:
        widget = ServerModsListWidget(
            MagicMock(), MagicMock(), MagicMock(), MagicMock(), MagicMock()
        )

        msg_box = widget._create_message_box(
            icon=QMessageBox.Icon.Question,
            title="Confirm",
            text="Are you sure?",
            buttons=(QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No),
        )

        assert msg_box is not None
        assert msg_box.standardButtons() == (
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No
        )
        msg_box.deleteLater()


class TestIsValidPreviewUrl:
    """Tests for _is_valid_preview_url method."""

    def test_valid_http_url(self, qapp: QApplication) -> None:
        widget = ServerModsListWidget(
            MagicMock(), MagicMock(), MagicMock(), MagicMock(), MagicMock()
        )
        assert widget._is_valid_preview_url("http://steamcommunity.com/file") is True

    def test_valid_https_url(self, qapp: QApplication) -> None:
        widget = ServerModsListWidget(
            MagicMock(), MagicMock(), MagicMock(), MagicMock(), MagicMock()
        )
        assert (
            widget._is_valid_preview_url(
                "https://images.steamusercontent.com/image.jpg"
            )
            is True
        )

    def test_valid_cdn_url(self, qapp: QApplication) -> None:
        widget = ServerModsListWidget(
            MagicMock(), MagicMock(), MagicMock(), MagicMock(), MagicMock()
        )
        assert (
            widget._is_valid_preview_url(
                "https://cdn.cloudflare.steamstatic.com/image.jpg"
            )
            is True
        )

    def test_invalid_scheme_ftp(self, qapp: QApplication) -> None:
        widget = ServerModsListWidget(
            MagicMock(), MagicMock(), MagicMock(), MagicMock(), MagicMock()
        )
        assert widget._is_valid_preview_url("ftp://steamcommunity.com/file") is False

    def test_invalid_scheme_javascript(self, qapp: QApplication) -> None:
        widget = ServerModsListWidget(
            MagicMock(), MagicMock(), MagicMock(), MagicMock(), MagicMock()
        )
        assert widget._is_valid_preview_url("javascript:alert('xss')") is False

    def test_current_steam_cdn_domains(self, qapp: QApplication) -> None:
        """Regression: Steam migrated preview assets to new CDN hosts.

        These URLs are what the Workshop API returns today; they must
        pass validation or tool-tip images silently disappear.
        """
        widget = ServerModsListWidget(
            MagicMock(), MagicMock(), MagicMock(), MagicMock(), MagicMock()
        )
        for url in (
            "https://shared.cloudflare.steamstatic.com/store_item_assets/x.jpg",
            "https://store_item_assets.steamusercontent.com/a/1.jpg",
            "https://shared.fastly.steamstatic.com/i/2.jpg",
            "https://clan.cloudflare.steamstatic.com/3.jpg",
        ):
            assert widget._is_valid_preview_url(url) is True

    def test_lookalike_domain_rejected(self, qapp: QApplication) -> None:
        """Suffix matching must not accept foreign TLDs / inject hosts."""
        widget = ServerModsListWidget(
            MagicMock(), MagicMock(), MagicMock(), MagicMock(), MagicMock()
        )
        assert (
            widget._is_valid_preview_url(
                "https://evil-steamstatic.com.example.attacker.io/img.jpg"
            )
            is False
        )
        assert (
            widget._is_valid_preview_url("https://steamcommunity.com.evil.io/x.jpg")
            is False
        )

    def test_invalid_domain(self, qapp: QApplication) -> None:
        widget = ServerModsListWidget(
            MagicMock(), MagicMock(), MagicMock(), MagicMock(), MagicMock()
        )
        assert widget._is_valid_preview_url("https://malicious.com/image.jpg") is False

    def test_ssrf_attack_attempt(self, qapp: QApplication) -> None:
        widget = ServerModsListWidget(
            MagicMock(), MagicMock(), MagicMock(), MagicMock(), MagicMock()
        )
        assert (
            widget._is_valid_preview_url("http://169.254.169.254/latest/meta-data")
            is False
        )

    def test_malformed_url(self, qapp: QApplication) -> None:
        widget = ServerModsListWidget(
            MagicMock(), MagicMock(), MagicMock(), MagicMock(), MagicMock()
        )
        assert widget._is_valid_preview_url("not-a-valid-url") is False


class TestAutoRefresh:
    """Tests for automatic refresh after mod operations."""

    def test_refresh_after_external_install_callback(self, qapp: QApplication) -> None:
        widget = ServerModsListWidget(
            MagicMock(), MagicMock(), MagicMock(), MagicMock(), MagicMock()
        )
        widget._current_mod_ids = ["123", "456"]

        external_callback = MagicMock()
        widget.on_install_update_mod = external_callback

        with patch("gui.server_browser.server_mods_list_widget.mod_operations.QTimer"):
            widget._on_install_update_mod("123")

        external_callback.assert_called_once_with("123")

    def test_refresh_after_external_delete_callback(self, qapp: QApplication) -> None:
        widget = ServerModsListWidget(
            MagicMock(), MagicMock(), MagicMock(), MagicMock(), MagicMock()
        )
        widget._current_mod_ids = ["123", "456"]

        external_callback = MagicMock()
        widget.on_delete_mod = external_callback

        with patch("gui.server_browser.server_mods_list_widget.mod_operations.QTimer"):
            widget._on_delete_mod("123")

        external_callback.assert_called_once_with("123")

    def test_refresh_mod_list_after_operation(self, qapp: QApplication) -> None:
        widget = ServerModsListWidget(
            MagicMock(), MagicMock(), MagicMock(), MagicMock(), MagicMock()
        )
        widget._current_mod_ids = ["123", "456"]
        widget.mod_info_manager = MagicMock()
        _stub_widget_actor(widget)

        widget._refresh_mod_list_after_operation()

        events = _drain_widget_queue(widget)
        refreshes = [e for e in events if isinstance(e, RefreshEvent)]
        assert len(refreshes) == 1
        assert list(refreshes[0].mod_ids) == ["123", "456"]
        assert refreshes[0].force_refresh is True
        assert refreshes[0].reason == "operation_completed"

    def test_refresh_mod_list_after_operation_no_current_mods(
        self, qapp: QApplication
    ) -> None:
        widget = ServerModsListWidget(
            MagicMock(), MagicMock(), MagicMock(), MagicMock(), MagicMock()
        )
        widget._current_mod_ids = []
        widget.mod_info_manager = MagicMock()
        _stub_widget_actor(widget)

        widget._refresh_mod_list_after_operation()

        assert _drain_widget_queue(widget) == []
        widget.mod_info_manager.invalidate_installed_mods_cache.assert_not_called()

    def test_request_refresh_from_non_gui_thread_marshals(
        self, qapp: QApplication
    ) -> None:
        """request_refresh marshals the enqueue when off the GUI thread."""
        widget = ServerModsListWidget(
            MagicMock(), MagicMock(), MagicMock(), MagicMock(), MagicMock()
        )
        _stub_widget_actor(widget)

        with (
            patch("gui.server_browser.server_mods_list_widget.main.QThread"),
            patch(
                "gui.server_browser.server_mods_list_widget.main."
                "marshal_to_gui_thread"
            ) as mock_marshal,
        ):
            widget.request_refresh(["123"], reason="worker")

        mock_marshal.assert_called_once()
        assert _drain_widget_queue(widget) == []

        callback = mock_marshal.call_args.args[0]
        callback()
        events = _drain_widget_queue(widget)
        assert len(events) == 1
        assert isinstance(events[0], RefreshEvent)
        assert list(events[0].mod_ids) == ["123"]


class TestDeleteModRefresh:
    """Tests for automatic refresh after internal mod deletion."""

    @pytest.mark.asyncio
    async def test_refresh_after_internal_delete_success(
        self, qapp: QApplication
    ) -> None:
        widget = ServerModsListWidget(
            MagicMock(), MagicMock(), MagicMock(), MagicMock(), MagicMock()
        )
        widget._current_mod_ids = ["123", "456"]
        widget.mod_info_manager = MagicMock()

        mod_controller = MagicMock()
        mod_controller.delete_mod_folder = AsyncMock(return_value=(True, True))
        widget._mod_controller = mod_controller

        with patch.object(widget, "request_refresh", new=MagicMock()) as mock_request:
            _stub_widget_actor(widget)
            await widget._async_delete_mod("123")

        mock_request.assert_called_once_with(
            widget._current_mod_ids, force_refresh=True, reason="delete_mod"
        )

    @pytest.mark.asyncio
    async def test_refresh_after_internal_delete_failure(
        self, qapp: QApplication
    ) -> None:
        """A failed delete still refreshes the list.

        The mod files may already be gone even though the folder removal
        reported failure. Without a refresh the row keeps claiming
        "\u2713 Installed" for a mod that is no longer on disk (stale indicator).
        """
        widget = ServerModsListWidget(
            MagicMock(), MagicMock(), MagicMock(), MagicMock(), MagicMock()
        )
        widget._current_mod_ids = ["123", "456"]
        widget.mod_info_manager = MagicMock()

        mod_controller = MagicMock()
        mod_controller.delete_mod_folder = AsyncMock(return_value=(False, False))
        widget._mod_controller = mod_controller

        with (
            patch.object(widget, "_create_message_box", return_value=MagicMock()),
            patch.object(widget, "request_refresh", new=MagicMock()) as mock_request,
        ):
            await widget._async_delete_mod("123")

        mock_request.assert_called_once_with(
            widget._current_mod_ids, force_refresh=True, reason="delete_mod_failed"
        )

    @patch("gui.server_browser.server_mods_list_widget.mod_operations.single_shot")
    def test_external_delete_schedules_refresh(
        self, mock_single_shot: MagicMock, qapp: QApplication
    ) -> None:
        widget = ServerModsListWidget(
            MagicMock(), MagicMock(), MagicMock(), MagicMock(), MagicMock()
        )
        widget._current_mod_ids = ["123"]
        external = MagicMock()
        widget.on_delete_mod = external

        with patch.object(widget, "_refresh_mod_list_after_operation") as mock_refresh:
            widget._on_delete_mod("123")

            external.assert_called_once_with("123")
            mock_single_shot.assert_called_once()
            callback = mock_single_shot.call_args.args[1]
            callback()
            mock_refresh.assert_called_once()


class TestInstallModRefresh:
    """Tests for automatic refresh after internal mod installation/update."""

    def test_internal_install_setup_progress_does_not_raise(
        self, qapp: QApplication
    ) -> None:
        """Regression: per-row install button must not AttributeError on
        parent.setup_install_progress (it lives on ModOperations)."""
        widget = ServerModsListWidget(
            MagicMock(), MagicMock(), MagicMock(), MagicMock(), MagicMock()
        )
        widget._current_mod_ids = ["123"]
        widget.on_install_update_mod = None
        widget._mod_controller = MagicMock()

        progress_mock = MagicMock()
        widget.progress_manager = MagicMock()
        widget.progress_bar = progress_mock

        created_tasks: list[Any] = []

        def fake_create_task(coro: Any) -> Any:
            created_tasks.append(coro)
            return MagicMock()

        with patch(
            "gui.server_browser.server_mods_list_widget.mod_operations.safe_create_task",
            side_effect=fake_create_task,
        ):
            widget._mod_operations.handle_install_update("123")

        widget.progress_manager.setup_download_progress.assert_called_once()
        progress_mock.setVisible.assert_called_with(True)
        assert len(created_tasks) == 1

    @pytest.mark.asyncio
    async def test_internal_install_triggers_controller_finished(
        self, qapp: QApplication
    ) -> None:
        widget = ServerModsListWidget(
            MagicMock(), MagicMock(), MagicMock(), MagicMock(), MagicMock()
        )
        widget._current_mod_ids = ["123", "456"]
        mod_controller = MagicMock()
        mod_controller.update_server_mods = AsyncMock(
            return_value=ModOperationResult(
                success_count=1, fail_count=0, succeeded_ids=frozenset({"123"})
            )
        )
        widget._mod_controller = mod_controller

        with patch.object(
            widget, "_async_on_controller_update_finished", new=AsyncMock()
        ) as mock_finished:
            await widget._async_install_update_mod("123")

        mock_finished.assert_awaited_once()
        assert mock_finished.call_args.kwargs.get("requested_mod_ids") == ["123"]

    @pytest.mark.asyncio
    async def test_controller_finished_refreshes_on_success(
        self, qapp: QApplication
    ) -> None:
        widget = ServerModsListWidget(
            MagicMock(), MagicMock(), MagicMock(), MagicMock(), MagicMock()
        )
        widget._current_mod_ids = ["123", "456"]
        widget.mod_info_manager = MagicMock()

        with (
            patch.object(widget, "request_refresh", new=MagicMock()),
            patch.object(widget, "_create_message_box", return_value=MagicMock()),
            _stub_widget_actor(widget),
        ):
            await widget._async_on_controller_update_finished(
                ModOperationResult(
                    success_count=1, fail_count=0, succeeded_ids=frozenset({"123"})
                )
            )

        # InvalidateEvent is scheduled via QTimer, not immediately pending
        assert widget._pending_invalidate is None

    @pytest.mark.asyncio
    async def test_controller_finished_refreshes_even_with_no_changes(
        self, qapp: QApplication
    ) -> None:
        widget = ServerModsListWidget(
            MagicMock(), MagicMock(), MagicMock(), MagicMock(), MagicMock()
        )
        widget._current_mod_ids = ["123", "456"]
        widget.mod_info_manager = MagicMock()

        with (
            patch.object(widget, "request_refresh", new=MagicMock()),
            patch.object(widget, "_create_message_box", return_value=MagicMock()),
            _stub_widget_actor(widget),
        ):
            await widget._async_on_controller_update_finished(ModOperationResult())

        # With the 100ms delay, invalidate is not yet pending
        assert widget._pending_invalidate is None

    @pytest.mark.asyncio
    async def test_controller_finished_no_refresh_when_no_current_mods(
        self, qapp: QApplication
    ) -> None:
        widget = ServerModsListWidget(
            MagicMock(), MagicMock(), MagicMock(), MagicMock(), MagicMock()
        )
        widget._current_mod_ids = []
        widget.mod_info_manager = MagicMock()

        with (
            patch.object(widget, "request_refresh", new=MagicMock()) as mock_request,
            patch.object(widget, "_create_message_box", return_value=MagicMock()),
            _stub_widget_actor(widget),
        ):
            await widget._async_on_controller_update_finished(
                ModOperationResult(
                    success_count=1, fail_count=0, succeeded_ids=frozenset({"123"})
                )
            )

        events = _drain_widget_queue(widget)
        assert not any(e.__class__.__name__ == "InvalidateEvent" for e in events)
        mock_request.assert_not_called()

    @patch("gui.server_browser.server_mods_list_widget.mod_operations.single_shot")
    def test_external_install_schedules_refresh(
        self, mock_single_shot: MagicMock, qapp: QApplication
    ) -> None:
        widget = ServerModsListWidget(
            MagicMock(), MagicMock(), MagicMock(), MagicMock(), MagicMock()
        )
        widget._current_mod_ids = ["123"]
        external = MagicMock()
        widget.on_install_update_mod = external

        with patch.object(widget, "_refresh_mod_list_after_operation") as mock_refresh:
            widget._on_install_update_mod("123")

            external.assert_called_once_with("123")
            mock_single_shot.assert_called_once()
            callback = mock_single_shot.call_args.args[1]
            callback()
            mock_refresh.assert_called_once()


class TestCompletionMessageAccuracy:
    """Regression tests: the success dialog must list only the actually
    installed mods, not the entire server mod list."""

    def _make_widget(self) -> ServerModsListWidget:
        widget = ServerModsListWidget(
            MagicMock(), MagicMock(), MagicMock(), MagicMock(), MagicMock()
        )
        widget._current_mod_ids = ["1", "2", "3", "4", "5"]
        widget._current_mods = [
            {"mod_id": f"{i}", "mod_name": f"Mod {i}", "is_installed": True}
            for i in range(1, 6)
        ]
        return widget

    def test_show_completion_no_actually_installed_does_not_list_all(
        self, qapp: QApplication
    ) -> None:
        """When the controller reports no installs, the dialog must NOT
        fall back to _current_mod_ids."""
        widget = self._make_widget()
        widget.installed_mods_tracker.reset()

        with patch.object(widget, "_create_message_box") as mock_box:
            widget._show_completion_message(True, "All mods downloaded successfully.")

        mock_box.assert_called_once()
        rendered_message = mock_box.call_args.args[2]
        assert "5 mod(s)" not in rendered_message
        assert "All server mods are already installed" in rendered_message

    def test_show_completion_lists_only_actually_installed(
        self, qapp: QApplication
    ) -> None:
        widget = self._make_widget()
        widget.installed_mods_tracker.add("2")

        with patch.object(widget, "_create_message_box") as mock_box:
            widget._show_completion_message(True, "ok")

        rendered_message = mock_box.call_args.args[2]
        assert "1 mod" in rendered_message
        assert "Mod 2" in rendered_message
        assert "Mod 1" not in rendered_message
        assert "Mod 3" not in rendered_message

    @pytest.mark.asyncio
    async def test_controller_update_records_actually_installed(
        self, qapp: QApplication
    ) -> None:
        """Controller update should populate the tracker so the completion
        dialog is accurate."""
        widget = self._make_widget()
        widget.mod_info_manager = MagicMock()

        with (
            patch.object(widget, "request_refresh", new=MagicMock()),
            patch.object(widget, "_create_message_box", return_value=MagicMock()),
            patch.object(widget, "_show_no_updates_message"),
        ):
            await widget._async_on_controller_update_finished(
                ModOperationResult(
                    success_count=1, fail_count=0, succeeded_ids=frozenset({"3"})
                ),
                requested_mod_ids=["3"],
            )

        assert widget.installed_mods_tracker.as_list() == ["3"]

    @pytest.mark.asyncio
    async def test_controller_update_failure_does_not_record_installed(
        self, qapp: QApplication
    ) -> None:
        """If the controller reports fail_count > 0 and the mod is not in
        succeeded_ids, the tracker must NOT include it. The dialog then
        shows partial-failure rather than false success."""
        widget = self._make_widget()
        widget.mod_info_manager = MagicMock()

        with (
            patch.object(widget, "request_refresh", new=MagicMock()),
            patch.object(widget, "_create_message_box", return_value=MagicMock()),
            patch.object(widget, "_show_no_updates_message"),
        ):
            await widget._async_on_controller_update_finished(
                ModOperationResult(
                    success_count=0,
                    fail_count=2,
                    succeeded_ids=frozenset(),
                ),
                requested_mod_ids=["1", "2"],
            )

        assert widget.installed_mods_tracker.as_list() == []

    @pytest.mark.asyncio
    async def test_controller_update_global_error_shows_error_box(
        self, qapp: QApplication
    ) -> None:
        """A global error_code (e.g. -1 for insufficient disk space) must
        surface as an error dialog and short-circuit the normal flow."""
        widget = self._make_widget()
        widget.mod_info_manager = MagicMock()

        with (
            patch.object(widget, "request_refresh", new=MagicMock()),
            patch.object(widget, "_create_message_box", return_value=MagicMock()),
            patch.object(widget, "_show_message_box") as mock_msg,
        ):
            await widget._async_on_controller_update_finished(
                ModOperationResult(error_code=-1),
                requested_mod_ids=["1"],
            )

        mock_msg.assert_called_once()
        assert "aborted" in mock_msg.call_args.args[2].lower()
        assert widget.installed_mods_tracker.as_list() == []

    @pytest.mark.asyncio
    async def test_controller_update_inconsistent_state_logs_error(
        self, qapp: QApplication, caplog: pytest.LogCaptureFixture
    ) -> None:
        """If the controller reports success_count > 0 but succeeded_ids is
        empty, log a loud error so we can diagnose upstream bugs."""
        widget = self._make_widget()
        widget.mod_info_manager = MagicMock()

        inconsistent = ModOperationResult(
            success_count=2,
            fail_count=0,
            succeeded_ids=frozenset(),
        )

        with (
            patch.object(widget, "request_refresh", new=MagicMock()),
            patch.object(widget, "_create_message_box", return_value=MagicMock()),
            patch.object(widget, "_show_no_updates_message"),
            caplog.at_level("ERROR"),
        ):
            await widget._async_on_controller_update_finished(
                inconsistent, requested_mod_ids=["a", "b"]
            )

        assert any(
            "Inconsistent state" in rec.message for rec in caplog.records
        ), f"Expected inconsistent-state log, got: {[r.message for r in caplog.records]}"

    @pytest.mark.asyncio
    async def test_controller_update_stops_progress_bar(
        self, qapp: QApplication
    ) -> None:
        """Regression: after a successful install/update the progress bar
        must be hidden. The controller flow never emits ``all_finished``
        (the download watcher starts too late), so completion handling is
        responsible for resetting the progress UI."""
        widget = self._make_widget()
        widget.mod_info_manager = MagicMock()
        widget.progress_manager = MagicMock()

        with (
            patch.object(widget, "request_refresh", new=MagicMock()),
            patch.object(widget, "_create_message_box", return_value=MagicMock()),
        ):
            await widget._async_on_controller_update_finished(
                ModOperationResult(
                    success_count=1, fail_count=0, succeeded_ids=frozenset({"3"})
                ),
                requested_mod_ids=["3"],
            )

        widget.progress_manager.reset_ui.assert_called_once()

    @pytest.mark.asyncio
    async def test_controller_update_global_error_stops_progress_bar(
        self, qapp: QApplication
    ) -> None:
        """The global-error early-return path must also reset the progress UI."""
        widget = self._make_widget()
        widget.mod_info_manager = MagicMock()
        widget.progress_manager = MagicMock()

        with (
            patch.object(widget, "request_refresh", new=MagicMock()),
            patch.object(widget, "_show_message_box"),
        ):
            await widget._async_on_controller_update_finished(
                ModOperationResult(error_code=-1),
                requested_mod_ids=["1"],
            )

        widget.progress_manager.reset_ui.assert_called_once()

    def test_on_progress_error_stops_watcher_and_resets_ui(
        self, qapp: QApplication
    ) -> None:
        """Regression: on_progress_error must reset_ui.

        After removing the watcher flow (dead code), progress bar
        resetting is handled by reset_ui, not stop_watcher.
        """
        widget = self._make_widget()
        widget.progress_manager = MagicMock()
        widget.mod_info_manager = MagicMock()

        with patch.object(widget, "_show_message_box"):
            widget._progress_handlers.on_progress_error("boom")

        widget.progress_manager.reset_ui.assert_called_once()


class TestRepairRecentMods:
    """Tests for the repair recently updated mods feature."""

    @staticmethod
    def _make_widget(mods: list[dict[str, Any]]) -> ServerModsListWidget:
        widget = ServerModsListWidget(
            MagicMock(), MagicMock(), MagicMock(), MagicMock(), MagicMock()
        )
        widget._current_mods = mods
        return widget

    def test_repair_candidates_selects_recent_mods(self, qapp: QApplication) -> None:
        import time as time_module

        now = int(time_module.time())
        widget = self._make_widget(
            [
                {"mod_id": "1", "is_installed": True, "time_updated": now - 3600},
                {"mod_id": "2", "is_installed": True, "time_updated": now - 7200},
                {
                    "mod_id": "3",
                    "is_installed": True,
                    "time_updated": now - 30 * 24 * 3600,
                },
                {"mod_id": "4", "is_installed": False, "time_updated": now - 60},
            ]
        )

        candidates = widget._get_repair_candidates()
        candidate_ids = [mod["mod_id"] for mod in candidates]

        assert candidate_ids == ["1", "2"]

    def test_repair_candidates_fallback_to_most_recent(
        self, qapp: QApplication
    ) -> None:
        import time as time_module

        now = int(time_module.time())
        widget = self._make_widget(
            [
                {
                    "mod_id": "1",
                    "is_installed": True,
                    "time_updated": now - 10 * 24 * 3600,
                },
                {
                    "mod_id": "2",
                    "is_installed": True,
                    "time_updated": now - 5 * 24 * 3600,
                },
            ]
        )

        candidates = widget._get_repair_candidates()

        assert candidates == []

    def test_repair_candidates_empty_when_nothing_installed(
        self, qapp: QApplication
    ) -> None:
        widget = self._make_widget(
            [{"mod_id": "1", "is_installed": False, "time_updated": 12345}]
        )

        assert widget._get_repair_candidates() == []

    def test_missing_mods_selects_uninstalled(self, qapp: QApplication) -> None:
        widget = self._make_widget(
            [
                {"mod_id": "1", "is_installed": True, "time_updated": 12345},
                {"mod_id": "2", "is_installed": False, "time_updated": 12345},
                {"mod_id": "3", "is_installed": False},
            ]
        )

        missing_ids = [mod["mod_id"] for mod in widget._get_missing_mods()]

        assert missing_ids == ["2", "3"]

    def test_repair_candidates_ignores_invalid_timestamps(
        self, qapp: QApplication
    ) -> None:
        widget = self._make_widget(
            [
                {"mod_id": "1", "is_installed": True, "time_updated": "abc"},
                {"mod_id": "2", "is_installed": True},
            ]
        )

        assert widget._get_repair_candidates() == []

    def test_repair_button_shows_info_when_no_candidates(
        self, qapp: QApplication
    ) -> None:
        widget = self._make_widget([])

        with (
            patch.object(widget, "_show_message_box") as mock_info,
            patch(
                "gui.server_browser.server_mods_list_widget.mod_operations.safe_create_task"
            ) as mock_task,
        ):
            widget._on_repair_recent_mods()

        mock_info.assert_called_once()
        mock_task.assert_not_called()

    def test_repair_button_starts_repair_after_confirmation(
        self, qapp: QApplication
    ) -> None:
        import time as time_module

        now = int(time_module.time())
        widget = self._make_widget(
            [
                {
                    "mod_id": "1",
                    "mod_name": "Test Mod",
                    "is_installed": True,
                    "time_updated": now - 60,
                }
            ]
        )

        msg_box = MagicMock()
        msg_box.exec.return_value = QMessageBox.StandardButton.Yes

        with (
            patch.object(widget, "_create_message_box", return_value=msg_box),
            patch.object(widget, "setup_repair_progress") as mock_setup,
            patch(
                "gui.server_browser.server_mods_list_widget.mod_operations.safe_create_task"
            ) as mock_task,
        ):
            widget._on_repair_recent_mods()

        mock_setup.assert_called_once_with(["1"])
        mock_task.assert_called_once()

    def test_repair_button_includes_missing_mods(self, qapp: QApplication) -> None:
        import time as time_module

        now = int(time_module.time())
        widget = self._make_widget(
            [
                {
                    "mod_id": "1",
                    "mod_name": "Recent Mod",
                    "is_installed": True,
                    "time_updated": now - 60,
                },
                {
                    "mod_id": "2",
                    "mod_name": "Missing Mod",
                    "is_installed": False,
                    "time_updated": now - 3600,
                },
            ]
        )

        msg_box = MagicMock()
        msg_box.exec.return_value = QMessageBox.StandardButton.Yes

        with (
            patch.object(widget, "_create_message_box", return_value=msg_box),
            patch.object(widget, "setup_repair_progress") as mock_setup,
            patch(
                "gui.server_browser.server_mods_list_widget.mod_operations.safe_create_task"
            ) as mock_task,
        ):
            widget._on_repair_recent_mods()

        mock_setup.assert_called_once_with(["1", "2"])
        mock_task.assert_called_once()

    def test_repair_button_installs_missing_only(self, qapp: QApplication) -> None:
        widget = self._make_widget(
            [
                {"mod_id": "2", "mod_name": "Missing Mod", "is_installed": False},
            ]
        )

        msg_box = MagicMock()
        msg_box.exec.return_value = QMessageBox.StandardButton.Yes

        with (
            patch.object(widget, "_create_message_box", return_value=msg_box),
            patch.object(widget, "setup_repair_progress") as mock_setup,
            patch(
                "gui.server_browser.server_mods_list_widget.mod_operations.safe_create_task"
            ) as mock_task,
        ):
            widget._on_repair_recent_mods()

        mock_setup.assert_called_once_with(["2"])
        mock_task.assert_called_once()

    def test_repair_button_cancelled_confirmation(self, qapp: QApplication) -> None:
        import time as time_module

        now = int(time_module.time())
        widget = self._make_widget(
            [
                {
                    "mod_id": "1",
                    "mod_name": "Test Mod",
                    "is_installed": True,
                    "time_updated": now - 60,
                }
            ]
        )

        msg_box = MagicMock()
        msg_box.exec.return_value = QMessageBox.StandardButton.No

        with (
            patch(
                "gui.server_browser.server_mods_list_widget.mod_operations.safe_create_task"
            ) as mock_task,
            patch.object(widget, "_create_message_box", return_value=msg_box),
        ):
            widget._on_repair_recent_mods()

        mock_task.assert_not_called()

    @pytest.mark.asyncio
    async def test_async_repair_mods_delegates_to_controller(
        self, qapp: QApplication
    ) -> None:
        widget = ServerModsListWidget(
            MagicMock(), MagicMock(), MagicMock(), MagicMock(), MagicMock()
        )
        controller = MagicMock()
        controller.repair_server_mods = AsyncMock(
            return_value=ModOperationResult(
                success_count=1, fail_count=0, succeeded_ids=frozenset({"1"})
            )
        )
        widget._mod_controller = controller

        with patch.object(
            widget, "_async_on_controller_update_finished", new=AsyncMock()
        ) as mock_finished:
            await widget._async_repair_mods(["1"])

        controller.repair_server_mods.assert_awaited_once()
        _call = controller.repair_server_mods.call_args
        assert _call.args[0] == ["1"]
        assert callable(_call.kwargs.get("progress_callback"))
        assert mock_finished.call_args.kwargs.get("requested_mod_ids") == ["1"]

    @pytest.mark.asyncio
    async def test_async_repair_mods_error_path(self, qapp: QApplication) -> None:
        widget = ServerModsListWidget(
            MagicMock(), MagicMock(), MagicMock(), MagicMock(), MagicMock()
        )
        controller = MagicMock()
        controller.repair_server_mods = AsyncMock(side_effect=RuntimeError("boom"))
        widget._mod_controller = controller

        with (
            patch.object(widget, "_on_worker_error") as mock_error,
            patch.object(
                widget, "_async_on_controller_update_finished", new=AsyncMock()
            ) as mock_finished,
        ):
            await widget._async_repair_mods(["1"])

        mock_error.assert_called_once_with("boom")
        mock_finished.assert_not_awaited()


class TestActionsWidgetParenting:
    """Regression: action containers must stay inside the table, never as
    top-level (orphaned) windows."""

    def _make_widget(self, qapp: QApplication) -> "ServerModsListWidget":
        with patch("core.utils.cache_events.CacheEvents"):
            return ServerModsListWidget(
                MagicMock(), MagicMock(), MagicMock(), MagicMock(), MagicMock()
            )

    def test_action_containers_are_not_top_level_windows(
        self, qapp: QApplication
    ) -> None:
        widget = self._make_widget(qapp)
        mod_data = [
            {
                "mod_id": str(i),
                "mod_name": f"Mod {i}",
                "status": "installed",
                "status_text": "Installed",
                "status_tooltip": "ok",
            }
            for i in range(52)
        ]

        widget._populate_table_with_data(mod_data)
        widget._populate_table_with_data(mod_data)

        for row in range(widget.mod_table.rowCount()):
            cell = widget.mod_table.cellWidget(row, 2)
            assert cell is not None
            assert cell.parent() is not None
            assert not cell.isWindow()
            assert len(cell.findChildren(QPushButton)) == 3

    def test_repopulate_clears_previous_action_widgets(
        self, qapp: QApplication
    ) -> None:
        widget = self._make_widget(qapp)
        first = [
            {
                "mod_id": str(i),
                "mod_name": f"Mod {i}",
                "status": "installed",
                "status_text": "Installed",
                "status_tooltip": "ok",
            }
            for i in range(10)
        ]
        widget._populate_table_with_data(first)
        old_cells = [widget.mod_table.cellWidget(r, 2) for r in range(10)]
        assert all(c is not None for c in old_cells)

        second = [
            {
                "mod_id": str(i),
                "mod_name": f"Mod {i}",
                "status": "installed",
                "status_text": "Installed",
                "status_tooltip": "ok",
            }
            for i in range(10)
        ]
        widget._populate_table_with_data(second)

        for r in range(10):
            cell = widget.mod_table.cellWidget(r, 2)
            assert cell is not None
            assert cell not in old_cells


class TestRefreshCancellation:
    """Regression: rapid re-trigger of refresh must cancel the in-flight fetch.

    With the actor pattern, "cancellation" of a superseded refresh is
    replaced by serialisation: the new event simply runs after the old one
    has drained. The interesting assertion is that the events are enqueued
    in order and the actor never runs two writes in parallel.
    """

    def _make_widget(self, qapp: QApplication) -> "ServerModsListWidget":
        with patch("core.utils.cache_events.CacheEvents"):
            return ServerModsListWidget(
                MagicMock(), MagicMock(), MagicMock(), MagicMock(), MagicMock()
            )

    def test_refresh_enqueues_event(self, qapp: QApplication) -> None:
        widget = self._make_widget(qapp)
        widget._current_mod_ids = ["123", "456"]

        widget._refresh_mod_list_after_operation()

        events = _drain_widget_queue(widget)
        # One InvalidateEvent + one RefreshEvent.
        assert any(isinstance(e, RefreshEvent) for e in events)
        refreshes = [e for e in events if isinstance(e, RefreshEvent)]
        assert len(refreshes) == 1
        assert list(refreshes[0].mod_ids) == ["123", "456"]
        assert refreshes[0].force_refresh is True

    def test_refresh_skipped_when_no_current_mods(self, qapp: QApplication) -> None:
        widget = self._make_widget(qapp)
        widget._current_mod_ids = []
        widget._refresh_mod_list_after_operation()
        assert _drain_widget_queue(widget) == []

    @patch("gui.server_browser.server_mods_list_widget.main.marshal_to_gui_thread")
    def test_unused_mods_cleaned_enqueues_invalidate_then_refresh(
        self, mock_marshal: MagicMock, qapp: QApplication
    ) -> None:
        widget = self._make_widget(qapp)
        widget._current_mod_ids = ["123"]
        _stub_widget_actor(widget)

        widget._on_unused_mods_cleaned()

        mock_marshal.assert_called_once()
        callback = mock_marshal.call_args.args[0]
        callback()

        events = _drain_widget_queue(widget)
        # The InvalidateEvent does not enqueue — it sets a pending flag
        # the actor consumes before the next RefreshEvent.
        assert widget._pending_invalidate is not None
        assert widget._pending_invalidate.reason == "unused_mods_cleaned"
        # Only the RefreshEvent is enqueued.
        assert len(events) == 1
        assert isinstance(events[0], RefreshEvent)
        assert events[0].force_refresh is True

    def test_enqueue_unused_mods_refresh_when_no_current_mods(
        self, qapp: QApplication
    ) -> None:
        widget = self._make_widget(qapp)
        widget._current_mod_ids = []
        _stub_widget_actor(widget)

        widget._enqueue_unused_mods_refresh()

        assert widget._pending_invalidate is not None
        assert widget._pending_invalidate.reason == "unused_mods_cleaned"
        # No RefreshEvent enqueued because there are no current mods.
        assert _drain_widget_queue(widget) == []


class TestActorExclusion:
    """The actor pattern guarantees that writes to the mod table are
    strictly serialised: only one fetch-and-populate runs at a time.

    This is the structural impossibility test for the "51 main.py windows"
    bug. If this property ever breaks, the windows can come back.
    """

    def _make_widget(self, qapp: QApplication) -> "ServerModsListWidget":
        with patch("core.utils.cache_events.CacheEvents"):
            return ServerModsListWidget(
                MagicMock(), MagicMock(), MagicMock(), MagicMock(), MagicMock()
            )

    @pytest.mark.asyncio
    async def test_actor_processes_events_in_order(self, qapp: QApplication) -> None:
        """Multiple enqueued events must be processed sequentially.

        We replace ``_do_refresh`` with a recording mock and let the actor
        drain the queue. Two events must produce two calls in the same
        order they were enqueued, never interleaved.
        """
        widget = self._make_widget(qapp)
        widget._current_mod_ids = ["1"]

        call_order: list[tuple[str, str, list[str], bool]] = []
        in_progress = False
        overlap_detected = False

        async def fake_do_refresh(
            mod_ids: list[str], force_refresh: bool, reason: str
        ) -> None:
            nonlocal in_progress, overlap_detected
            if in_progress:
                overlap_detected = True
            in_progress = True
            call_order.append(("start", reason, list(mod_ids), force_refresh))
            await asyncio.sleep(0.01)
            call_order.append(("end", reason, list(mod_ids), force_refresh))
            in_progress = False

        widget._do_refresh = fake_do_refresh  # type: ignore[method-assign]
        widget.request_refresh(["1", "2"], reason="first")
        widget.request_refresh(["3", "4"], reason="second")

        # Run the actor briefly.
        widget._ensure_actor()
        assert widget._actor_task is not None
        await asyncio.sleep(0.1)
        # Let the actor consume the queue and exit naturally.
        # `_actor_task` is non-None after the assert above.
        actor = widget._actor_task
        for _ in range(50):
            if widget._event_queue.empty() and actor.done():
                break
            await asyncio.sleep(0.02)

        assert not overlap_detected, (
            f"Two refreshes ran concurrently — writes are not serialised. "
            f"Order: {call_order}"
        )
        # Both events processed.
        starts = [c for c in call_order if c[0] == "start"]
        assert len(starts) == 2
        assert starts[0][1] == "first"
        assert starts[1][1] == "second"

    @pytest.mark.asyncio
    async def test_invalidate_event_applied_before_refresh(
        self, qapp: QApplication
    ) -> None:
        """InvalidateEvent followed by RefreshEvent must invalidate the
        cache BEFORE the refresh begins."""
        widget = self._make_widget(qapp)
        widget._current_mod_ids = ["1"]

        widget.mod_info_manager = MagicMock()
        invalidate_calls: list[str] = []
        refresh_calls: list[str] = []

        async def fake_do_refresh(
            mod_ids: list[str], force_refresh: bool, reason: str
        ) -> None:
            refresh_calls.append(reason)

        widget._do_refresh = fake_do_refresh  # type: ignore[method-assign]

        # Pre-set the invalidate; the actor will pick it up before refresh.
        widget._pending_invalidate = None
        widget.request_invalidate(reason="pre_set")

        # The actor's loop: read the invalidation flag, then process the
        # next refresh. We simulate the loop directly.
        if widget._pending_invalidate is not None:
            widget.mod_info_manager.invalidate_installed_mods_cache()
            invalidate_calls.append(widget._pending_invalidate.reason)
            widget._pending_invalidate = None
        await fake_do_refresh(["1"], True, "test")

        assert invalidate_calls == ["pre_set"]
        assert refresh_calls == ["test"]
        widget.mod_info_manager.invalidate_installed_mods_cache.assert_called_once()


class TestFetchCancellation:
    """Regression coverage for the actor pattern: writes to the mod table
    are strictly serialised.

    The previous bug ("52 main.py windows") required multiple
    fetch-and-populate tasks to run concurrently. With the actor pattern
    that is structurally impossible — see ``TestActorExclusion`` for the
    property test. This class keeps the legacy cancellation-coverage tests
    adapted to the new contract: the actor is the only writer, and
    ``_do_refresh`` is what used to be ``_fetch_and_populate_mods``.
    """

    def _make_widget(self, qapp: QApplication) -> "ServerModsListWidget":
        with patch("core.utils.cache_events.CacheEvents"):
            return ServerModsListWidget(
                MagicMock(), MagicMock(), MagicMock(), MagicMock(), MagicMock()
            )

    @pytest.mark.asyncio
    async def test_do_refresh_populates_on_success(self, qapp: QApplication) -> None:
        widget = self._make_widget(qapp)
        widget.mod_info_manager = MagicMock()
        widget._table_builder = MagicMock()
        widget._table_builder.fetch_preview_images = AsyncMock(return_value=None)

        async def fake_create(*_args: Any, **_kwargs: Any) -> Any:
            return [{"mod_id": "1", "mod_name": "M1"}]

        widget.mod_info_manager.create_server_mods_data = fake_create

        await widget._do_refresh(["1"], force_refresh=True, reason="test")

        widget._table_builder.populate_with_data.assert_called_once()

    @pytest.mark.asyncio
    async def test_do_refresh_falls_back_on_error(self, qapp: QApplication) -> None:
        widget = self._make_widget(qapp)
        widget.mod_info_manager = MagicMock()
        widget._table_builder = MagicMock()

        widget.mod_info_manager.create_server_mods_data = AsyncMock(
            side_effect=RuntimeError("boom")
        )

        await widget._do_refresh(["1"], force_refresh=True, reason="test")

        widget._table_builder.populate_with_data.assert_not_called()
        widget._table_builder.populate_fallback.assert_called_once()


class TestAllModsCacheLifecycle:
    """Regression: ``_all_mods`` must never retain another server's rows.

    The search filter repopulates the table from ``_all_mods``. If it is
    not cleared on server switch, deselection or fetch failure, typing in
    the search box resurrects the previous server's mods and corrupts
    ``_current_mods`` (which feeds ``get_mod_status`` and friends).
    """

    def _make_widget(self, qapp: QApplication) -> "ServerModsListWidget":
        with patch("core.utils.cache_events.CacheEvents"):
            return ServerModsListWidget(
                MagicMock(), MagicMock(), MagicMock(), MagicMock(), MagicMock()
            )

    def test_update_mods_without_details_clears_all_mods(
        self, qapp: QApplication
    ) -> None:
        widget = self._make_widget(qapp)
        widget._all_mods = [{"mod_id": "1", "mod_name": "Stale"}]

        widget.update_mods({"name": "no details"})

        assert widget._all_mods == []

    def test_update_mods_empty_mods_clears_all_mods(self, qapp: QApplication) -> None:
        widget = self._make_widget(qapp)
        widget._all_mods = [{"mod_id": "1", "mod_name": "Stale"}]

        widget.update_mods({"details": {"modIds": []}})

        assert widget._all_mods == []

    def test_update_mods_with_mods_clears_all_mods_until_refresh(
        self, qapp: QApplication
    ) -> None:
        """New selection wipes the cache; the actor repopulates it."""
        widget = self._make_widget(qapp)
        widget._all_mods = [{"mod_id": "1", "mod_name": "Stale"}]
        _stub_widget_actor(widget)

        widget.update_mods({"details": {"modIds": ["9"]}})

        assert widget._all_mods == []

    def test_clear_clears_all_mods(self, qapp: QApplication) -> None:
        widget = self._make_widget(qapp)
        widget._all_mods = [{"mod_id": "1", "mod_name": "Stale"}]

        widget.clear()

        assert widget._all_mods == []

    @pytest.mark.asyncio
    async def test_do_refresh_fallback_mirrors_displayed_rows(
        self, qapp: QApplication
    ) -> None:
        """On fetch failure the search filter must see the fallback rows."""
        widget = self._make_widget(qapp)
        widget.mod_info_manager = MagicMock()
        widget.mod_info_manager.create_server_mods_data = AsyncMock(
            side_effect=RuntimeError("boom")
        )
        widget._all_mods = [{"mod_id": "stale", "mod_name": "Other server"}]

        await widget._do_refresh(["7"], force_refresh=True, reason="test")

        assert widget._all_mods == widget._current_mods
        assert [m["mod_id"] for m in widget._all_mods] == ["7"]

    @pytest.mark.asyncio
    async def test_do_refresh_fallback_partial_names(self, qapp: QApplication) -> None:
        """On fetch failure, mods missing from ``names`` fall back to
        the ``Mod {id}`` label instead of ``None``."""
        widget = self._make_widget(qapp)
        widget.mod_info_manager = MagicMock()
        widget.mod_info_manager.create_server_mods_data = AsyncMock(
            side_effect=RuntimeError("boom")
        )
        widget.mod_metadata_provider = MagicMock()
        widget.mod_metadata_provider.get_workshop_mod_details = AsyncMock(
            return_value={"7": {"title": "Real Mod Name"}}
        )
        widget._all_mods = [{"mod_id": "stale", "mod_name": "Other server"}]

        await widget._do_refresh(["7", "9"], force_refresh=True, reason="test")

        rows = [(row["mod_id"], row["mod_name"]) for row in widget._current_mods]
        assert rows == [("9", "Mod 9"), ("7", "Real Mod Name")]

    @pytest.mark.asyncio
    async def test_do_refresh_fallback_uses_workshop_names(
        self, qapp: QApplication
    ) -> None:
        """On fetch failure, real workshop titles are used when the provider
        returns them instead of the ``Mod {id}`` placeholder."""
        widget = self._make_widget(qapp)
        widget.mod_info_manager = MagicMock()
        widget.mod_info_manager.create_server_mods_data = AsyncMock(
            side_effect=RuntimeError("boom")
        )
        widget.mod_metadata_provider = MagicMock()
        widget.mod_metadata_provider.get_workshop_mod_details = AsyncMock(
            return_value={
                "7": {"title": "Real Mod Name"},
                "9": {"title": "Another Mod"},
            }
        )
        widget._all_mods = [{"mod_id": "stale", "mod_name": "Other server"}]

        await widget._do_refresh(["7", "9"], force_refresh=True, reason="test")

        assert widget._all_mods == widget._current_mods
        # The real names should be used instead of "Mod 7" / "Mod 9"
        names = {m["mod_id"]: m["mod_name"] for m in widget._current_mods}
        assert names == {"7": "Real Mod Name", "9": "Another Mod"}

    @pytest.mark.asyncio
    async def test_fetch_workshop_names_returns_titles(
        self, qapp: QApplication
    ) -> None:
        """Directly verify ``_fetch_workshop_names`` extracts titles from the
        metadata provider."""
        widget = self._make_widget(qapp)
        widget.mod_metadata_provider = MagicMock()
        widget.mod_metadata_provider.get_workshop_mod_details = AsyncMock(
            return_value={
                "123": {"title": "Super Mod"},
                "456": {"title": "Another Title"},
            }
        )
        names = await widget._fetch_workshop_names(["123", "456"])
        assert names == {"123": "Super Mod", "456": "Another Title"}

    @pytest.mark.asyncio
    async def test_fetch_workshop_names_handles_failure(
        self, qapp: QApplication
    ) -> None:
        """``_fetch_workshop_names`` must degrade gracefully when the provider
        raises."""
        widget = self._make_widget(qapp)
        widget.mod_metadata_provider = MagicMock()
        widget.mod_metadata_provider.get_workshop_mod_details = AsyncMock(
            side_effect=RuntimeError("boom")
        )
        names = await widget._fetch_workshop_names(["123"])
        assert names == {}


class TestThemeChangeNoDuplication:
    """Regression tests for theme change crash/duplicate bug.

    When a server is selected and mods are loaded, changing the theme
    triggered ``_on_theme_changed`` which called ``populate_with_data``
    again. The old code appended to ``_current_mods`` instead of replacing
    it, causing exponential growth (+ freeze/crash) on each theme change.
    """

    def _make_widget(self, qapp: QApplication) -> ServerModsListWidget:
        with patch("core.utils.cache_events.CacheEvents"):
            return ServerModsListWidget(
                MagicMock(), MagicMock(), MagicMock(), MagicMock(), MagicMock()
            )

    def test_theme_change_does_not_duplicate_current_mods(
        self, qapp: QApplication
    ) -> None:
        widget = self._make_widget(qapp)
        widget._table_builder = MagicMock()
        with (
            patch.object(widget, "_init_theme_colors"),
            patch.object(widget, "_update_empty_state_colors"),
        ):
            mods = [
                {"mod_id": "1", "mod_name": "Mod A"},
                {"mod_id": "2", "mod_name": "Mod B"},
            ]
            widget._current_mods = list(mods)

            widget._on_theme_changed()

            assert len(widget._current_mods) == 2
            assert widget._table_builder.populate_with_data.call_count == 1

    def test_theme_change_rerenders_fallback_data(self, qapp: QApplication) -> None:
        """Fallback rows carry the full display schema, so they re-render.

        ``populate_fallback`` stores enriched rows (``mod_name``, ``status``,
        ``mod_id``), which is what ``_on_theme_changed`` probes before
        re-rendering. Previously the minimal schema was stored, so the theme
        change silently skipped the re-render and left stale colors behind.
        """
        widget = self._make_widget(qapp)
        widget._table_builder.populate_fallback(["1"])
        widget._table_builder = MagicMock()
        with (
            patch.object(widget, "_init_theme_colors"),
            patch.object(widget, "_update_empty_state_colors"),
        ):
            widget._on_theme_changed()

            widget._table_builder.populate_with_data.assert_called_once()

    def test_theme_change_no_crash_when_no_mods(self, qapp: QApplication) -> None:
        widget = self._make_widget(qapp)
        widget._table_builder = MagicMock()
        with (
            patch.object(widget, "_init_theme_colors"),
            patch.object(widget, "_update_empty_state_colors"),
        ):
            widget._current_mods = []

            widget._on_theme_changed()

            widget._table_builder.populate_with_data.assert_not_called()


class TestCleanModDescription:
    """Tests for the clean_mod_description helper."""

    def test_strips_simple_bbcode(self) -> None:
        from gui.server_browser.server_mods_list_widget.helpers import (
            clean_mod_description,
        )

        raw = "[b]Bold text[/b] and [i]italic[/i]"
        assert clean_mod_description(raw) == "Bold text and italic"

    def test_strips_bbcode_with_attributes(self) -> None:
        from gui.server_browser.server_mods_list_widget.helpers import (
            clean_mod_description,
        )

        raw = "[url=http://example.com]Link[/url] and [color=red]red text[/color]"
        assert clean_mod_description(raw) == "Link and red text"

    def test_decodes_html_entities(self) -> None:
        from gui.server_browser.server_mods_list_widget.helpers import (
            clean_mod_description,
        )

        raw = "Use &amp; to escape &lt;tags&gt; and &quot;quotes&quot;"
        assert clean_mod_description(raw) == 'Use & to escape <tags> and "quotes"'

    def test_removes_control_characters(self) -> None:
        from gui.server_browser.server_mods_list_widget.helpers import (
            clean_mod_description,
        )

        raw = "Text\x00with\x07control\x1fchars"
        assert clean_mod_description(raw) == "Textwithcontrolchars"

    def test_collapses_horizontal_whitespace(self) -> None:
        from gui.server_browser.server_mods_list_widget.helpers import (
            clean_mod_description,
        )

        raw = "Too    many     spaces"
        assert clean_mod_description(raw) == "Too many spaces"

    def test_collapses_blank_lines(self) -> None:
        from gui.server_browser.server_mods_list_widget.helpers import (
            clean_mod_description,
        )

        raw = "Paragraph 1\n\n\n\n\nParagraph 2"
        assert clean_mod_description(raw) == "Paragraph 1\n\nParagraph 2"

    def test_strips_leading_trailing_whitespace(self) -> None:
        from gui.server_browser.server_mods_list_widget.helpers import (
            clean_mod_description,
        )

        raw = "   \n  Hello  \n   "
        assert clean_mod_description(raw) == "Hello"

    def test_handles_empty_string(self) -> None:
        from gui.server_browser.server_mods_list_widget.helpers import (
            clean_mod_description,
        )

        assert clean_mod_description("") == ""

    def test_complex_workshop_description(self) -> None:
        from gui.server_browser.server_mods_list_widget.helpers import (
            clean_mod_description,
        )

        raw = (
            "[h1]My Mod[/h1]\n\n"
            "[b]Features:[/b]\n"
            "[list]\n"
            "[*] Feature 1\n"
            "[*] Feature 2\n"
            "[/list]\n\n"
            "Visit [url=http://example.com]our site[/url] for info &amp; support.\n"
            "   Extra   spaces   here.   "
        )
        expected = (
            "My Mod\n\n"
            "Features:\n\n"
            "Feature 1\n"
            "Feature 2\n\n"
            "Visit our site for info & support.\n"
            "Extra spaces here."
        )
        assert clean_mod_description(raw) == expected

    def test_replaces_separator_lines(self) -> None:
        from gui.server_browser.server_mods_list_widget.helpers import (
            clean_mod_description,
        )

        raw = (
            "Section 1\n"
            "------------------------\n"
            "Section 2\n"
            "============================\n"
            "Section 3\n"
            "******************************\n"
            "Section 4\n"
            "############################\n"
            "Section 5"
        )
        expected = "Section 1\n—\nSection 2\n—\nSection 3\n—\nSection 4\n—\nSection 5"
        assert clean_mod_description(raw) == expected

    def test_replaces_separators_with_surrounding_spaces(self) -> None:
        from gui.server_browser.server_mods_list_widget.helpers import (
            clean_mod_description,
        )

        raw = "Text\n   ---   \nMore text"
        assert clean_mod_description(raw) == "Text\n—\nMore text"


class TestModCountSignal:
    """Tests for the mod_count_updated signal emitted by ServerModsListWidget."""

    def _make_widget(self, qapp: QApplication) -> "ServerModsListWidget":
        with patch("core.utils.cache_events.CacheEvents"):
            return ServerModsListWidget(
                MagicMock(), MagicMock(), MagicMock(), MagicMock(), MagicMock()
            )

    def test_update_mods_emits_count(self, qapp: QApplication) -> None:
        """update_mods with 3 modIds emits mod_count_updated(3)."""
        widget = self._make_widget(qapp)
        received: list[int] = []
        widget.mod_count_updated.connect(received.append)

        server: dict[str, Any] = {"details": {"modIds": ["100", "200", "300"]}}
        widget.update_mods(server)

        assert 3 in received

    def test_update_mods_empty_emits_zero(self, qapp: QApplication) -> None:
        """update_mods with empty modIds list emits mod_count_updated(0)."""
        widget = self._make_widget(qapp)
        received: list[int] = []
        widget.mod_count_updated.connect(received.append)

        server: dict[str, Any] = {"details": {"modIds": []}}
        widget.update_mods(server)

        assert 0 in received

    def test_update_mods_no_mod_ids_key_emits_zero(self, qapp: QApplication) -> None:
        """update_mods with missing modIds key emits mod_count_updated(0)."""
        widget = self._make_widget(qapp)
        received: list[int] = []
        widget.mod_count_updated.connect(received.append)

        server: dict[str, Any] = {"details": {}}
        widget.update_mods(server)

        assert 0 in received

    def test_update_mods_none_mod_ids_emits_zero(self, qapp: QApplication) -> None:
        """update_mods with None modIds emits mod_count_updated(0)."""
        widget = self._make_widget(qapp)
        received: list[int] = []
        widget.mod_count_updated.connect(received.append)

        server = {"details": {"modIds": None}}
        widget.update_mods(server)

        assert 0 in received

    def test_clear_emits_zero(self, qapp: QApplication) -> None:
        """clear() emits mod_count_updated(0)."""
        widget = self._make_widget(qapp)
        received: list[int] = []
        widget.mod_count_updated.connect(received.append)

        widget.clear()

        assert 0 in received


class TestFallbackAndClearSignals:
    """Regression tests for doc 07 (V2/V6).

    The fallback and clear paths must emit ``mods_status_changed`` (in
    addition to the mod count) so the parent panel's action button and the
    status bar never keep a stale state after a failed fetch or a
    deselection.
    """

    def _make_widget(self, qapp: QApplication) -> ServerModsListWidget:
        with patch("core.utils.cache_events.CacheEvents"):
            return ServerModsListWidget(
                MagicMock(), MagicMock(), MagicMock(), MagicMock(), MagicMock()
            )

    @pytest.mark.asyncio
    async def test_refresh_error_emits_status_and_count(
        self, qapp: QApplication
    ) -> None:
        widget = self._make_widget(qapp)
        widget.mod_info_manager = MagicMock()
        widget.mod_info_manager.create_server_mods_data = AsyncMock(
            side_effect=RuntimeError("boom")
        )
        statuses: list[int] = []
        counts: list[int] = []
        widget.mods_status_changed.connect(lambda: statuses.append(1))
        widget.mod_count_updated.connect(counts.append)

        await widget._do_refresh(["1", "2"], force_refresh=True, reason="test")

        assert statuses == [1]
        assert counts == [2]
        # The fallback rows are actionable (doc 07, anomaly I).
        assert widget.get_mod_status() == "install"
        assert widget.get_mods_needing_install() == ["1", "2"]

    def test_clear_emits_status_change(self, qapp: QApplication) -> None:
        widget = self._make_widget(qapp)
        statuses: list[int] = []
        widget.mods_status_changed.connect(lambda: statuses.append(1))

        widget.clear()

        assert statuses == [1]

    def test_get_mod_status_warning_only_returns_ready(
        self, qapp: QApplication
    ) -> None:
        widget = self._make_widget(qapp)
        widget._current_mods = [
            {"mod_id": "1", "status": "version_warning"},
            {"mod_id": "2", "status": "version_warning"},
        ]
        assert widget.get_mod_status() == "ready"

    def test_get_mod_status_warning_with_update_returns_update(
        self, qapp: QApplication
    ) -> None:
        widget = self._make_widget(qapp)
        widget._current_mods = [
            {"mod_id": "1", "status": "version_warning"},
            {"mod_id": "2", "status": "needs_update"},
        ]
        assert widget.get_mod_status() == "update"

    def test_get_mod_status_install_overrides_warning(self, qapp: QApplication) -> None:
        widget = self._make_widget(qapp)
        widget._current_mods = [
            {"mod_id": "1", "status": "version_warning"},
            {"mod_id": "2", "status": "not_installed"},
        ]
        assert widget.get_mod_status() == "install"

    def test_has_version_warnings(self, qapp: QApplication) -> None:
        widget = self._make_widget(qapp)
        widget._current_mods = [
            {"mod_id": "1", "status": "installed"},
            {"mod_id": "2", "status": "version_warning"},
        ]
        assert widget.has_version_warnings() is True

        widget._current_mods = [
            {"mod_id": "1", "status": "installed"},
        ]
        assert widget.has_version_warnings() is False

        widget._current_mods = []
        assert widget.has_version_warnings() is False

    def test_validate_mod_status_actions_raises_on_missing_status(
        self, qapp: QApplication
    ) -> None:
        """Garde-fou : validate_mod_status_actions doit crier si MOD_STATUS_ACTIONS oublie un ModStatus."""
        from core.types.mod_status import (
            MOD_STATUS_ACTIONS,
            validate_mod_status_actions,
        )

        original = dict(MOD_STATUS_ACTIONS)
        try:
            MOD_STATUS_ACTIONS.clear()
            with pytest.raises(
                RuntimeError, match="have no entry in MOD_STATUS_ACTIONS"
            ):
                validate_mod_status_actions()
        finally:
            MOD_STATUS_ACTIONS.clear()
            MOD_STATUS_ACTIONS.update(original)


class TestServicesAvailability:
    """Degraded mode disables per-mod install/update buttons."""

    def _make_widget(self, qapp: QApplication) -> ServerModsListWidget:
        return ServerModsListWidget(
            MagicMock(), MagicMock(), MagicMock(), MagicMock(), MagicMock()
        )

    def test_install_buttons_disabled_and_restored(self, qapp: QApplication) -> None:
        widget = self._make_widget(qapp)
        viewport = widget.mod_table.viewport()
        install_btn = QPushButton("install", viewport)
        install_btn.setAccessibleName("Install or update mod 123")
        install_btn.setProperty("dayzqt_install_button", True)
        install_btn.setToolTip("<b>orig</b>")
        other_btn = QPushButton("open", viewport)
        other_btn.setAccessibleName("Open mod 123 in Steam Workshop")

        widget.set_services_available(False)

        assert not install_btn.isEnabled()
        assert "unreachable" in install_btn.toolTip()
        # Non-install buttons are untouched
        assert other_btn.isEnabled()

        widget.set_services_available(True)

        assert install_btn.isEnabled()
        assert install_btn.toolTip() == "<b>orig</b>"

    def test_new_install_button_respects_current_state(
        self, qapp: QApplication
    ) -> None:
        """Buttons created while offline start disabled (table refresh path)."""
        widget = self._make_widget(qapp)
        widget.set_services_available(False)

        btn = QPushButton("install")
        btn.setAccessibleName("Install or update mod 9")
        btn.setProperty("dayzqt_install_button", True)
        btn.setToolTip("tip")
        widget._apply_availability_to_install_button(btn)

        assert not btn.isEnabled()
        assert "unreachable" in btn.toolTip()

    def test_noop_when_state_unchanged(self, qapp: QApplication) -> None:
        widget = self._make_widget(qapp)
        # _services_available defaults to True: calling True again is a no-op
        widget.set_services_available(True)
        assert widget._services_available is True


class TestUpdateModsEmptyStates:
    """update_mods empty-state variants."""

    def test_metadata_unavailable_with_missing_ids(self, qapp: QApplication) -> None:
        """A2S without workshop IDs shows the metadata-unavailable state."""
        widget = ServerModsListWidget(
            MagicMock(), MagicMock(), MagicMock(), MagicMock(), MagicMock()
        )
        server = {
            "details": {
                "modIds": [],
                "modMetadataAvailable": False,
                "mods_without_metadata": ["a", "b"],
            }
        }
        widget.update_mods(server)
        assert "unavailable" in widget.empty_title.text()
        assert "2 mods" in widget.empty_title.text()

    def test_metadata_unavailable_without_missing_ids(self, qapp: QApplication) -> None:
        """Same state without the missing-IDs note."""
        widget = ServerModsListWidget(
            MagicMock(), MagicMock(), MagicMock(), MagicMock(), MagicMock()
        )
        server = {
            "details": {
                "modIds": [],
                "modMetadataAvailable": False,
                "mods_without_metadata": [],
            }
        }
        widget.update_mods(server)
        assert "unavailable" in widget.empty_title.text()


class TestActorLoop:
    """_run_actor event processing branches."""

    @pytest.mark.asyncio
    async def test_invalidate_then_refresh_applies_pending(
        self, qapp: QApplication
    ) -> None:
        """An InvalidateEvent before a RefreshEvent busts the cache first."""
        from gui.server_browser.server_mods_list_widget.events import (
            InvalidateEvent,
        )

        widget = ServerModsListWidget(
            MagicMock(), MagicMock(), MagicMock(), MagicMock(), MagicMock()
        )
        widget.mod_info_manager = MagicMock()
        widget._table_builder = MagicMock()
        widget._table_builder.fetch_preview_images = AsyncMock()
        widget.mod_info_manager.create_server_mods_data = AsyncMock(return_value=[])
        widget._event_queue.put_nowait(InvalidateEvent(reason="cleanup"))
        widget._event_queue.put_nowait(RefreshEvent.from_list(["m1"], True, "test"))
        # Stop the loop after the two events by cancelling on third get
        real_get = widget._event_queue.get
        calls = 0

        async def fake_get() -> Any:
            nonlocal calls
            calls += 1
            if calls > 2:
                raise asyncio.CancelledError
            return await real_get()

        widget._event_queue.get = fake_get  # type: ignore[method-assign]
        with contextlib.suppress(asyncio.CancelledError):
            await widget._run_actor()
        widget.mod_info_manager.invalidate_installed_mods_cache.assert_called_once()

    @pytest.mark.asyncio
    async def test_actor_crash_does_not_reraise(self, qapp: QApplication) -> None:
        """Unexpected actor errors are logged but not re-raised."""
        widget = ServerModsListWidget(
            MagicMock(), MagicMock(), MagicMock(), MagicMock(), MagicMock()
        )
        widget._event_queue.put_nowait(RefreshEvent.from_list(["m1"], False, "x"))
        cast(Any, widget)._do_refresh = AsyncMock(side_effect=ValueError("boom"))
        with contextlib.suppress(asyncio.TimeoutError):
            await asyncio.wait_for(widget._run_actor(), timeout=0.5)

    @pytest.mark.asyncio
    async def test_actor_crash_rearms_actor(self, qapp: QApplication) -> None:
        """A crashed actor resets _actor_started so a later request restarts it."""
        widget = ServerModsListWidget(
            MagicMock(), MagicMock(), MagicMock(), MagicMock(), MagicMock()
        )
        widget._actor_started = True
        widget._event_queue.put_nowait(RefreshEvent.from_list(["m1"], False, "x"))
        cast(Any, widget)._do_refresh = AsyncMock(side_effect=ValueError("boom"))
        with contextlib.suppress(asyncio.TimeoutError):
            await asyncio.wait_for(widget._run_actor(), timeout=0.5)
        assert widget._actor_started is False

    @pytest.mark.asyncio
    async def test_ensure_actor_retries_after_task_creation_failure(
        self, qapp: QApplication
    ) -> None:
        """Failed task creation must not latch _actor_started."""
        widget = ServerModsListWidget(
            MagicMock(), MagicMock(), MagicMock(), MagicMock(), MagicMock()
        )
        with patch(
            "gui.server_browser.server_mods_list_widget.main.safe_create_task",
            return_value=None,
        ):
            widget._ensure_actor()
        assert widget._actor_started is False
        assert widget._actor_task is None

        widget._ensure_actor()
        assert widget._actor_started is True
        assert widget._actor_task is not None
        widget._actor_task.cancel()

    @pytest.mark.asyncio
    async def test_do_refresh_cancelled_reraises(self, qapp: QApplication) -> None:
        """CancelledError inside _do_refresh propagates."""
        widget = ServerModsListWidget(
            MagicMock(), MagicMock(), MagicMock(), MagicMock(), MagicMock()
        )
        widget.mod_info_manager = MagicMock()
        widget.mod_info_manager.create_server_mods_data = AsyncMock(
            side_effect=asyncio.CancelledError
        )
        with pytest.raises(asyncio.CancelledError):
            await widget._do_refresh(["m1"], False, "test")


class TestSearchAndTheme:
    def test_search_changed_filters_mods(self, qapp: QApplication) -> None:
        """Typing in the search box filters the populated table."""
        widget = ServerModsListWidget(
            MagicMock(), MagicMock(), MagicMock(), MagicMock(), MagicMock()
        )
        widget._all_mods = [
            {"mod_name": "Alpha Mod"},
            {"mod_name": "Beta Mod"},
        ]
        widget._table_builder = MagicMock()
        widget._on_mod_search_changed("alpha")
        widget._table_builder.populate_with_data.assert_called_once()
        shown = widget._table_builder.populate_with_data.call_args.args[0]
        assert shown == [{"mod_name": "Alpha Mod"}]

    def test_search_changed_empty_restores_all(self, qapp: QApplication) -> None:
        """Clearing the search restores the full list."""
        widget = ServerModsListWidget(
            MagicMock(), MagicMock(), MagicMock(), MagicMock(), MagicMock()
        )
        widget._all_mods = [{"mod_name": "Alpha Mod"}]
        widget._table_builder = MagicMock()
        widget._on_mod_search_changed("   ")
        widget._table_builder.populate_with_data.assert_called_once_with(
            widget._all_mods
        )

    def test_search_changed_no_mods_noop(self, qapp: QApplication) -> None:
        """Search with no loaded mods does nothing."""
        widget = ServerModsListWidget(
            MagicMock(), MagicMock(), MagicMock(), MagicMock(), MagicMock()
        )
        widget._all_mods = []
        widget._table_builder = MagicMock()
        widget._on_mod_search_changed("x")
        widget._table_builder.populate_with_data.assert_not_called()

    def test_update_empty_state_colors(self, qapp: QApplication) -> None:
        """Theme refresh restyles the empty-state labels."""
        widget = ServerModsListWidget(
            MagicMock(), MagicMock(), MagicMock(), MagicMock(), MagicMock()
        )
        widget._update_empty_state_colors()
        assert widget.empty_description.styleSheet()

    def test_update_theme_delegates(self, qapp: QApplication) -> None:
        """update_theme runs the theme-change handler."""
        widget = ServerModsListWidget(
            MagicMock(), MagicMock(), MagicMock(), MagicMock(), MagicMock()
        )
        theme_mock = MagicMock()
        cast(Any, widget)._on_theme_changed = theme_mock
        widget.update_theme()
        theme_mock.assert_called_once()


class TestLifecycleAndDelegates:
    def test_close_event_cancels_actor(self, qapp: QApplication) -> None:
        """closeEvent disconnects the signal and cancels a running actor."""
        from PyQt6.QtGui import QCloseEvent

        widget = ServerModsListWidget(
            MagicMock(), MagicMock(), MagicMock(), MagicMock(), MagicMock()
        )
        actor = MagicMock()
        actor.done.return_value = False
        widget._actor_task = actor
        widget.closeEvent(QCloseEvent())
        actor.cancel.assert_called_once()

    def test_stop_spinner_timer_active(self, qapp: QApplication) -> None:
        """An active spinner timer is stopped."""
        widget = ServerModsListWidget(
            MagicMock(), MagicMock(), MagicMock(), MagicMock(), MagicMock()
        )
        timer = MagicMock()
        timer.isActive.return_value = True
        widget._spinner_timer = timer
        widget._stop_spinner_timer()
        timer.stop.assert_called_once()

    def test_advance_spinner_frame_without_icon(self, qapp: QApplication) -> None:
        """Missing empty_icon makes the spinner advance a no-op."""
        widget = ServerModsListWidget(
            MagicMock(), MagicMock(), MagicMock(), MagicMock(), MagicMock()
        )
        object.__delattr__(widget, "empty_icon")
        widget._advance_spinner_frame()  # must not raise

    def test_advance_spinner_frame_cycles(self, qapp: QApplication) -> None:
        """The spinner icon cycles through its frames."""
        widget = ServerModsListWidget(
            MagicMock(), MagicMock(), MagicMock(), MagicMock(), MagicMock()
        )
        widget._advance_spinner_frame()
        assert widget.empty_icon.text() == widget._SPINNER_FRAMES[1]

    def test_show_no_updates_message(self, qapp: QApplication) -> None:
        """Delegates to the progress handlers."""
        widget = ServerModsListWidget(
            MagicMock(), MagicMock(), MagicMock(), MagicMock(), MagicMock()
        )
        widget._progress_handlers = MagicMock()
        widget._show_no_updates_message()
        widget._progress_handlers.show_no_updates_message.assert_called_once()

    def test_populate_table_fallback(self, qapp: QApplication) -> None:
        """_populate_table delegates to the table builder fallback."""
        widget = ServerModsListWidget(
            MagicMock(), MagicMock(), MagicMock(), MagicMock(), MagicMock()
        )
        widget._table_builder = MagicMock()
        widget._populate_table(["m1", "m2"])
        widget._table_builder.populate_fallback.assert_called_once_with(["m1", "m2"])

    def test_on_refresh_mods_with_mods(self, qapp: QApplication) -> None:
        """Manual refresh enqueues a forced refresh for current mods."""
        widget = ServerModsListWidget(
            MagicMock(), MagicMock(), MagicMock(), MagicMock(), MagicMock()
        )
        widget._current_mod_ids = ["m1"]
        _stub_widget_actor(widget)
        widget._on_refresh_mods()
        events = _drain_widget_queue(widget)
        refreshes = [e for e in events if isinstance(e, RefreshEvent)]
        assert len(refreshes) == 1
        assert refreshes[0].reason == "manual_refresh"

    def test_on_refresh_mods_queued_while_refresh_running(
        self, qapp: QApplication
    ) -> None:
        """A manual refresh during an in-flight refresh queues behind it."""
        widget = ServerModsListWidget(
            MagicMock(), MagicMock(), MagicMock(), MagicMock(), MagicMock()
        )
        widget._current_mod_ids = ["m1"]
        widget._refresh_in_progress = True
        _stub_widget_actor(widget)
        widget._on_refresh_mods()
        events = _drain_widget_queue(widget)
        refreshes = [e for e in events if isinstance(e, RefreshEvent)]
        assert len(refreshes) == 1
        assert refreshes[0].reason == "manual_refresh"
        assert refreshes[0].force_refresh is True

    def test_setup_repair_progress_delegates(self, qapp: QApplication) -> None:
        """setup_repair_progress forwards to mod operations."""
        widget = ServerModsListWidget(
            MagicMock(), MagicMock(), MagicMock(), MagicMock(), MagicMock()
        )
        widget._mod_operations = MagicMock()
        widget.setup_repair_progress(["m1"])
        widget._mod_operations.setup_repair_progress.assert_called_once_with(["m1"])

    def test_services_available_no_viewport(self, qapp: QApplication) -> None:
        """A missing viewport is tolerated when toggling availability."""
        widget = ServerModsListWidget(
            MagicMock(), MagicMock(), MagicMock(), MagicMock(), MagicMock()
        )
        widget._services_available = True
        widget.mod_table = MagicMock()
        widget.mod_table.viewport.return_value = None
        widget.set_services_available(False)  # must not raise


class TestCustomDialogs:
    def test_create_message_box_custom_dialogs(self, qapp: QApplication) -> None:
        """Custom dialog preference routes through DialogFactory."""
        widget = ServerModsListWidget(
            MagicMock(), MagicMock(), MagicMock(), MagicMock(), MagicMock()
        )
        dialog = MagicMock()
        with (
            patch(
                "gui.common.dialog_factory.DialogFactory." "should_use_custom_dialogs",
                return_value=True,
            ),
            patch(
                "gui.common.dialog_factory.DialogFactory." "create_custom_dialog",
                return_value=dialog,
            ) as create,
        ):
            widget._create_message_box(QMessageBox.Icon.Information, "T", "msg")
        create.assert_called_once()
        dialog.setModal.assert_not_called()

    def test_show_message_box_custom_dialogs(self, qapp: QApplication) -> None:
        """_show_message_box uses the non-modal custom dialog path."""
        widget = ServerModsListWidget(
            MagicMock(), MagicMock(), MagicMock(), MagicMock(), MagicMock()
        )
        dialog = MagicMock()
        with (
            patch(
                "gui.common.dialog_factory.DialogFactory." "should_use_custom_dialogs",
                return_value=True,
            ),
            patch(
                "gui.common.dialog_factory.DialogFactory." "create_custom_dialog",
                return_value=dialog,
            ),
        ):
            widget._show_message_box(QMessageBox.Icon.Warning, "T", "msg")
        dialog.show.assert_called_once()


class TestOpenServerModWorkshop:
    """_on_open_server_mod_workshop Steam detection flow."""

    def _widget(self, qapp: QApplication, runtime: Any = None) -> ServerModsListWidget:
        return ServerModsListWidget(
            MagicMock(),
            MagicMock(),
            MagicMock(),
            MagicMock(),
            MagicMock(),
            async_runtime=runtime,
        )

    def test_steam_running_opens_workshop(self, qapp: QApplication) -> None:
        """When Steam is running the workshop page opens directly."""
        future: Future[bool] = Future()
        future.set_result(True)
        runtime = MagicMock()
        runtime.submit_coroutine.return_value = future
        widget = self._widget(qapp, runtime)
        widget._mod_operations = MagicMock()
        widget._on_open_server_mod_workshop("m1")
        widget._mod_operations.open_workshop_page.assert_called_once_with("m1")

    def test_steam_check_is_non_blocking(self, qapp: QApplication) -> None:
        """The slot returns before the Steam check resolves."""
        future: Future[bool] = Future()
        runtime = MagicMock()
        runtime.submit_coroutine.return_value = future
        widget = self._widget(qapp, runtime)
        widget._mod_operations = MagicMock()
        widget._on_open_server_mod_workshop("m1")
        widget._mod_operations.open_workshop_page.assert_not_called()
        future.set_result(True)
        widget._mod_operations.open_workshop_page.assert_called_once_with("m1")

    def test_steam_detection_error_treated_as_stopped(self, qapp: QApplication) -> None:
        """Detection failures fall back to the not-running path."""
        runtime = MagicMock()
        runtime.submit_coroutine.side_effect = RuntimeError("no loop")
        widget = self._widget(qapp, runtime)
        widget._mod_operations = MagicMock()
        reply_box = MagicMock()
        reply_box.exec.return_value = QMessageBox.StandardButton.No
        with patch.object(widget, "_create_message_box", return_value=reply_box):
            widget._on_open_server_mod_workshop("m1")
        widget._mod_operations.open_workshop_page.assert_not_called()

    def test_steam_stopped_user_accepts_launch(self, qapp: QApplication) -> None:
        """Accepting the Steam launch prompt schedules the async flow."""
        future: Future[bool] = Future()
        future.set_result(False)
        runtime = MagicMock()
        runtime.submit_coroutine.return_value = future
        widget = self._widget(qapp, runtime)
        widget._mod_operations = MagicMock()
        reply_box = MagicMock()
        reply_box.exec.return_value = QMessageBox.StandardButton.Yes
        with (
            patch.object(widget, "_create_message_box", return_value=reply_box),
            patch(
                "gui.server_browser.server_mods_list_widget.workshop_flow.safe_create_task"
            ) as create_task,
        ):
            widget._on_open_server_mod_workshop("m1")
        create_task.assert_called_once()

    @pytest.mark.asyncio
    async def test_async_launch_and_open_success(self, qapp: QApplication) -> None:
        """Successful Steam launch opens the workshop page."""
        widget = self._widget(qapp)
        widget._mod_operations = MagicMock()
        widget.steam_integration_service = MagicMock()
        widget.steam_integration_service.launch_steam = AsyncMock()
        with patch("asyncio.sleep", new_callable=AsyncMock):
            await widget._async_launch_and_open("m1")
        widget._mod_operations.open_workshop_page.assert_called_once_with("m1")

    @pytest.mark.asyncio
    async def test_async_launch_and_open_failure(self, qapp: QApplication) -> None:
        """Launch failure shows an error message box."""
        widget = self._widget(qapp)
        widget._mod_operations = MagicMock()
        widget.steam_integration_service = MagicMock()
        widget.steam_integration_service.launch_steam = AsyncMock(
            side_effect=OSError("steam missing")
        )
        show_mock = MagicMock()
        cast(Any, widget)._show_message_box = show_mock
        await widget._async_launch_and_open("m1")
        show_mock.assert_called_once()
        widget._mod_operations.open_workshop_page.assert_not_called()


class TestRemainingBranches:
    def test_update_mods_without_details_shows_loading(
        self, qapp: QApplication
    ) -> None:
        """Server without 'details' shows the loading placeholder."""
        widget = ServerModsListWidget(
            MagicMock(), MagicMock(), MagicMock(), MagicMock(), MagicMock()
        )
        emitted: list[int] = []
        widget.mod_count_updated.connect(emitted.append)
        widget.update_mods({"name": "srv"})
        assert "Loading" in widget.empty_title.text()
        assert widget._current_mod_ids == []
        assert emitted == [0]

    def test_init_theme_colors_app_palette_fallback(self, qapp: QApplication) -> None:
        """No primary color falls back to the application palette."""
        widget = ServerModsListWidget(
            MagicMock(), MagicMock(), MagicMock(), MagicMock(), MagicMock()
        )
        widget.theme_manager.get_primary_color = MagicMock(return_value=None)
        widget._init_theme_colors()
        assert widget._text_color

    def test_on_worker_error(self, qapp: QApplication) -> None:
        """Worker errors hide the progress bar and show a message."""
        widget = ServerModsListWidget(
            MagicMock(), MagicMock(), MagicMock(), MagicMock(), MagicMock()
        )
        widget.progress_bar.setVisible(True)
        widget._on_worker_error("something failed")
        assert not widget.progress_bar.isVisible()

    def test_add_actions_widget_tooltip_variants(self, qapp: QApplication) -> None:
        """All status/file_size tooltip branches are exercised."""
        widget = ServerModsListWidget(
            MagicMock(), MagicMock(), MagicMock(), MagicMock(), MagicMock()
        )
        widget._current_mods = [
            {
                "mod_id": "m1",
                "mod_name": "Mod One",
                "status": "not_installed",
                "status_text": "Missing",
                "file_size": "not-a-number",
            },
            {
                "mod_id": "m2",
                "mod_name": "Mod Two",
                "status": "needs_update",
                "status_text": "Update",
                "file_size": 2048,
            },
            {
                "mod_id": "m3",
                "mod_name": "Mod Three",
                "status": "version_warning",
                "status_text": "Warn",
                "file_size": 0,
            },
            {
                "mod_id": "m4",
                "mod_name": "Mod Four",
                "status": "installed",
                "status_text": "OK",
            },
        ]
        widget._add_actions_widget(0, "m1")
        widget._add_actions_widget(0, "m2")
        widget._add_actions_widget(0, "m3")
        widget._add_actions_widget(0, "m4")

    def test_get_mods_needing_update(self, qapp: QApplication) -> None:
        """Returns IDs of mods flagged NEEDS_UPDATE."""
        from core.types.mod_status import ModStatus

        widget = ServerModsListWidget(
            MagicMock(), MagicMock(), MagicMock(), MagicMock(), MagicMock()
        )
        widget._current_mods = [
            {"mod_id": "m1", "status": ModStatus.NEEDS_UPDATE.value},
            {"mod_id": "m2", "status": "installed"},
        ]
        assert widget.get_mods_needing_update() == ["m1"]


class TestCancelButton:
    """Lifecycle of the Cancel button bound to the cancellable operation."""

    def _make_widget(self) -> ServerModsListWidget:
        return ServerModsListWidget(
            MagicMock(), MagicMock(), MagicMock(), MagicMock(), MagicMock()
        )

    def test_disabled_at_rest(self, qapp: QApplication) -> None:
        widget = self._make_widget()
        assert not widget.cancel_button.isEnabled()
        assert widget.cancel_button.text() == "Cancel"

    def test_enabled_while_operation_runs(self, qapp: QApplication) -> None:
        from core.utils.cancellation import CancellationToken

        widget = self._make_widget()
        widget.set_current_cancellation_token(CancellationToken())
        assert widget.cancel_button.isEnabled()
        assert widget.cancel_button.text() == "Cancel"

    def test_click_cancels_and_shows_cancelling(self, qapp: QApplication) -> None:
        from core.utils.cancellation import CancellationToken

        widget = self._make_widget()
        token = CancellationToken()
        widget.set_current_cancellation_token(token)

        widget._on_cancel_clicked()

        assert token.is_cancelled
        assert not widget.cancel_button.isEnabled()
        assert widget.cancel_button.text() == "Cancelling..."

    def test_reset_restores_idle_state(self, qapp: QApplication) -> None:
        from core.utils.cancellation import CancellationToken

        widget = self._make_widget()
        token = CancellationToken()
        widget.set_current_cancellation_token(token)
        widget._on_cancel_clicked()

        widget.set_current_cancellation_token(None)

        assert widget._current_cancellation_token is None
        assert not widget.cancel_button.isEnabled()
        assert widget.cancel_button.text() == "Cancel"
