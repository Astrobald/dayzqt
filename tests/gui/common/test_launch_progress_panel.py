"""Tests for LaunchProgressPanel."""

from __future__ import annotations

import inspect
from typing import Any
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from PyQt6.QtWidgets import QApplication

from core.types.mod_progress import ModDownloadPhase, ModProgress


def _make_panel(qapp: QApplication) -> Any:
    from gui.common.launch_progress_panel import LaunchProgressPanel

    steam = MagicMock()
    steam.app_id = "221100"
    return LaunchProgressPanel(
        mod_metadata_provider=MagicMock(),
        steam_integration_service=steam,
        workshop_display_service=MagicMock(),
    )


def _make_steam_panel(qapp: QApplication, steam_mock: MagicMock) -> Any:
    from gui.common.launch_progress_panel import LaunchProgressPanel

    return LaunchProgressPanel(
        mod_metadata_provider=MagicMock(),
        steam_integration_service=steam_mock,
        workshop_display_service=MagicMock(),
    )


class TestLaunchProgressPanelInit:
    """Tests for LaunchProgressPanel initialization and UI setup."""

    @pytest.fixture
    def panel(self, qapp: QApplication) -> Any:
        return _make_panel(qapp)

    def test_init_creates_widget(self, panel: Any) -> None:
        assert panel is not None
        assert panel.server_name == ""
        assert panel.server_address == ""
        assert panel._downloaded_size == 0
        assert panel._downloaded_count == 0
        assert panel._mod_names == {}
        assert panel._mod_log_phase == {}
        assert panel._mod_side_flags == {}

    def test_init_setup_ui(self, panel: Any) -> None:
        assert panel.header_label is not None
        assert panel.log_text is not None
        assert panel.progress_bar is not None
        assert panel.progress_bar.minimum() == 0
        assert panel.progress_bar.maximum() == 100
        assert panel.progress_bar.value() == 0
        assert panel.progress_bar.isTextVisible() is True

    def test_init_creates_mod_info_manager(self, panel: Any) -> None:
        from gui.common.mod_info_manager import ModInfoManager

        assert isinstance(panel.mod_info_manager, ModInfoManager)


class TestReset:
    """Tests for LaunchProgressPanel.reset."""

    @pytest.fixture
    def panel(self, qapp: QApplication) -> Any:
        return _make_panel(qapp)

    def test_reset_sets_server_name(self, panel: Any) -> None:
        panel.reset("MyServer", "1.2.3.4:27015")
        assert panel.server_name == "MyServer"
        assert panel.server_address == "1.2.3.4:27015"

    def test_reset_clears_state(self, panel: Any) -> None:
        panel._mod_names = {"1": "Test"}
        panel._mod_log_phase = {"1": "started"}
        panel._mod_side_flags = {"1": {"error"}}
        panel._downloaded_size = 1000
        panel._downloaded_count = 5
        panel.progress_bar.setValue(50)

        panel.reset("Server")

        assert panel._mod_names == {}
        assert panel._mod_log_phase == {}
        assert panel._mod_side_flags == {}
        assert panel._downloaded_size == 0
        assert panel._downloaded_count == 0
        assert panel.progress_bar.value() == 0

    def test_reset_updates_header(self, panel: Any) -> None:
        panel.reset("TestServer", "1.2.3.4:27015")
        assert "TestServer" in panel.header_label.text()

    def test_reset_with_empty_name(self, panel: Any) -> None:
        panel.reset("", "")
        assert panel.server_name == ""
        assert panel.server_address == ""
        assert panel.progress_bar.value() == 0

    def test_reset_progress_bar_format(self, panel: Any) -> None:
        panel.reset("Server")
        assert (
            panel.progress_bar.format() == "\U0001f504 Initializing launch process..."
        )

    def test_reset_log_content(self, panel: Any) -> None:
        panel.reset("Server", "1.2.3.4:27015")
        log_content = panel.log_text.toPlainText()
        assert "Launch process started" in log_content
        assert "Server: Server" in log_content
        assert "Target: 1.2.3.4:27015" in log_content

    def test_reset_without_address(self, panel: Any) -> None:
        panel.reset("Server", "")
        log_content = panel.log_text.toPlainText()
        assert "Server: Server" in log_content
        assert "Target:" not in log_content


class TestUpdateHeader:
    """Tests for LaunchProgressPanel._update_header."""

    @pytest.fixture
    def panel(self, qapp: QApplication) -> Any:
        return _make_panel(qapp)

    def test_update_header_with_name(self, panel: Any) -> None:
        panel.server_name = "MyServer"
        panel._update_header()
        assert "MyServer" in panel.header_label.text()

    def test_update_header_empty_name(self, panel: Any) -> None:
        panel.server_name = ""
        panel._update_header()
        assert "server" in panel.header_label.text()


class TestGetProgressEmoji:
    """Tests for LaunchProgressPanel._get_progress_emoji."""

    def test_emoji_zero(self) -> None:
        from gui.common.launch_progress_panel import LaunchProgressPanel

        assert LaunchProgressPanel._get_progress_emoji(0) == "\U0001f504"

    def test_emoji_below_30(self) -> None:
        from gui.common.launch_progress_panel import LaunchProgressPanel

        assert LaunchProgressPanel._get_progress_emoji(15) == "\U0001f4e5"

    def test_emoji_below_70(self) -> None:
        from gui.common.launch_progress_panel import LaunchProgressPanel

        assert LaunchProgressPanel._get_progress_emoji(50) == "\u23f3"

    def test_emoji_below_100(self) -> None:
        from gui.common.launch_progress_panel import LaunchProgressPanel

        assert LaunchProgressPanel._get_progress_emoji(90) == "\U0001f528"

    def test_emoji_100(self) -> None:
        from gui.common.launch_progress_panel import LaunchProgressPanel

        assert LaunchProgressPanel._get_progress_emoji(100) == "\u2705"


class TestUpdateProgress:
    """Tests for LaunchProgressPanel.update_status."""

    @pytest.fixture
    def panel(self, qapp: QApplication) -> Any:
        return _make_panel(qapp)

    def test_update_status_valid(self, panel: Any) -> None:
        panel.update_status("Downloading mods", 50)
        assert panel.progress_bar.value() == 50
        assert "Downloading mods" in panel.progress_bar.format()

    def test_update_status_cancelling_countdown_emits_action(self, panel: Any) -> None:
        received: list[str] = []
        panel.action_button_status.connect(received.append)
        panel.update_status("Cancelling game launch in 4 seconds...")

        assert received == ["Cancelling game launch in 4 seconds..."]

    def test_update_status_after_countdown_emits_done_once(self, panel: Any) -> None:
        done: list[bool] = []
        panel.action_button_status_done.connect(lambda: done.append(True))
        panel.update_status("Cancelling game launch in 4 seconds...")
        panel.update_status("Cancelling game launch in 3 seconds...")
        panel.update_status("Waiting for DayZ to start...")
        panel.update_status("Still waiting...")

        assert done == [True]

    def test_update_status_done_not_emitted_without_countdown(self, panel: Any) -> None:
        done: list[bool] = []
        panel.action_button_status_done.connect(lambda: done.append(True))
        panel.update_status("Waiting for DayZ to start...")

        assert done == []

    def test_update_status_empty_message_skipped(self, panel: Any) -> None:
        panel.update_status("", 50)
        assert panel.progress_bar.value() == 0

    def test_update_status_negative_percentage_skipped(self, panel: Any) -> None:
        panel.update_status("test", -1)
        assert panel.progress_bar.value() == 0

    def test_update_status_over_100_skipped(self, panel: Any) -> None:
        panel.update_status("test", 101)
        assert panel.progress_bar.value() == 0

    def test_update_status_step_message_logged(self, panel: Any) -> None:
        panel.update_status("Checking prerequisites", 10)
        log_content = panel.log_text.toPlainText()
        assert "Checking prerequisites" in log_content

    def test_update_status_download_message_logged(self, panel: Any) -> None:
        panel.update_status("Downloading mods", 30)
        log_content = panel.log_text.toPlainText()
        assert "Downloading mods" in log_content

    def test_update_status_verify_message_logged(self, panel: Any) -> None:
        panel.update_status("Verifying mods", 60)
        log_content = panel.log_text.toPlainText()
        assert "Verifying mods" in log_content

    def test_update_status_non_step_message_logged(self, panel: Any) -> None:
        panel.update_status("Custom progress", 45)
        log_content = panel.log_text.toPlainText()
        assert "Custom progress" in log_content

    def test_update_status_prerequisites_verified_logged(self, panel: Any) -> None:
        panel.update_status("Prerequisites verified", 20)
        log_content = panel.log_text.toPlainText()
        assert "Prerequisites verified" in log_content

    def test_update_status_mods_verified_logged(self, panel: Any) -> None:
        panel.update_status("Mods verified", 70)
        log_content = panel.log_text.toPlainText()
        assert "Mods verified" in log_content

    def test_update_status_launch_ready_logged(self, panel: Any) -> None:
        panel.update_status("Launch command ready", 90)
        log_content = panel.log_text.toPlainText()
        assert "Launch command ready" in log_content

    def test_update_status_sets_tooltip(self, panel: Any) -> None:
        panel.update_status("Downloading mods", 50)
        tooltip = panel.progress_bar.toolTip()
        assert "Downloading mods" in tooltip
        assert "50%" in tooltip

    def test_update_status_text_only_sets_tooltip(self, panel: Any) -> None:
        panel.update_status("Checking prerequisites")
        assert panel.progress_bar.toolTip() == "Checking prerequisites"

    def test_show_error_sets_tooltip(self, panel: Any) -> None:
        panel.show_error("Something went wrong")
        assert panel.progress_bar.toolTip() == "\u274c Launch Failed"

    def test_mark_ready_sets_tooltip(self, panel: Any) -> None:
        panel.mark_ready()
        assert panel.progress_bar.toolTip() == "\u2705 Ready to connect"


class TestUpdateStatus:
    """Tests for LaunchProgressPanel.update_status."""

    def test_update_status(self, qapp: QApplication) -> None:
        panel = _make_panel(qapp)
        panel.update_status("Connecting to Steam")
        assert "Connecting to Steam" in panel.progress_bar.format()
        assert "Connecting to Steam" in panel.log_text.toPlainText()

    def test_update_status_empty_message(self, qapp: QApplication) -> None:
        panel = _make_panel(qapp)
        panel.update_status("")
        assert (
            panel.progress_bar.format() == "\U0001f504 Initializing launch process..."
        )

    def test_update_status_none_message(self, qapp: QApplication) -> None:
        panel = _make_panel(qapp)
        panel.update_status(None)
        assert (
            panel.progress_bar.format() == "\U0001f504 Initializing launch process..."
        )

    def test_update_status_whitespace_only(self, qapp: QApplication) -> None:
        panel = _make_panel(qapp)
        panel.update_status("   ")
        assert (
            panel.progress_bar.format() == "\U0001f504 Initializing launch process..."
        )

    def test_update_status_strips_whitespace(self, qapp: QApplication) -> None:
        panel = _make_panel(qapp)
        panel.update_status("  Valid message  ")
        assert "Valid message" in panel.progress_bar.format()
        assert "Valid message" in panel.log_text.toPlainText()


class TestUpdateSummary:
    """Tests for LaunchProgressPanel.update_summary."""

    @pytest.fixture
    def panel(self, qapp: QApplication) -> Any:
        return _make_panel(qapp)

    def test_update_summary_with_install(self, panel: Any) -> None:
        panel.update_summary(["mod1", "mod2"], [])
        log_content = panel.log_text.toPlainText()
        assert "2 to install" in log_content
        assert "mod1" in log_content
        assert "mod2" in log_content

    def test_update_summary_with_update(self, panel: Any) -> None:
        panel.update_summary([], ["mod3"])
        log_content = panel.log_text.toPlainText()
        assert "1 to update" in log_content
        assert "mod3" in log_content

    def test_update_summary_both(self, panel: Any) -> None:
        panel.update_summary(["mod1"], ["mod2", "mod3"])
        log_content = panel.log_text.toPlainText()
        assert "1 to install" in log_content
        assert "2 to update" in log_content

    def test_update_summary_empty(self, panel: Any) -> None:
        panel.update_summary([], [])
        log_content = panel.log_text.toPlainText()
        assert "to install" not in log_content
        assert "to update" not in log_content

    def test_update_summary_none_lists(self, panel: Any) -> None:
        panel.update_summary([], [])
        log_content = panel.log_text.toPlainText()
        assert "to install" not in log_content
        assert "to update" not in log_content

    def test_update_summary_non_string_elements(self, panel: Any) -> None:
        panel.update_summary([123, 456], [None, "mod2"])
        log_content = panel.log_text.toPlainText()
        assert "2 to install" in log_content
        assert "123" in log_content
        assert "456" in log_content
        assert "1 to update" in log_content
        assert "mod2" in log_content

    def test_update_summary_empty_strings_filtered(self, panel: Any) -> None:
        panel.update_summary(["mod1", "", "mod2"], ["", "mod3"])
        log_content = panel.log_text.toPlainText()
        assert "2 to install" in log_content
        assert "mod1" in log_content
        assert "mod2" in log_content
        assert "1 to update" in log_content
        assert "mod3" in log_content


class TestClassifyProgress:
    """Tests for LaunchProgressPanel._classify_progress."""

    @staticmethod
    def _classify(phase: ModDownloadPhase, message: str = "") -> str:
        from gui.common.launch_progress_panel import LaunchProgressPanel

        return LaunchProgressPanel._classify_progress(
            ModProgress("m", phase, 0, message=message)
        )

    def test_error_failed(self) -> None:
        assert self._classify(ModDownloadPhase.FAILED) == "error"

    def test_error_integrity(self) -> None:
        assert self._classify(ModDownloadPhase.INTEGRITY_ERROR) == "error"

    def test_warning_marker_in_message(self) -> None:
        assert (
            self._classify(ModDownloadPhase.COMPLETED, "\u26a0\ufe0f Structure issues")
            == "warning"
        )

    def test_done_completed(self) -> None:
        assert self._classify(ModDownloadPhase.COMPLETED) == "done"

    def test_active_pending(self) -> None:
        assert self._classify(ModDownloadPhase.PENDING) == "active"

    def test_active_initializing(self) -> None:
        assert self._classify(ModDownloadPhase.INITIALIZING) == "active"

    def test_active_downloading(self) -> None:
        assert self._classify(ModDownloadPhase.DOWNLOADING) == "active"

    def test_active_waiting_for_steam(self) -> None:
        assert self._classify(ModDownloadPhase.WAITING_FOR_STEAM) == "active"

    def test_active_preparing(self) -> None:
        assert self._classify(ModDownloadPhase.PREPARING) == "active"


class TestSideFlags:
    """Tests for LaunchProgressPanel._side_flags."""

    @pytest.fixture
    def panel(self, qapp: QApplication) -> Any:
        return _make_panel(qapp)

    def test_side_flags_creates_new(self, panel: Any) -> None:
        flags = panel._side_flags("mod1")
        assert isinstance(flags, set)
        assert "mod1" in panel._mod_side_flags

    def test_side_flags_returns_existing(self, panel: Any) -> None:
        flags1 = panel._side_flags("mod1")
        flags2 = panel._side_flags("mod1")
        assert flags1 is flags2


class TestUpdateModProgress:
    """Tests for LaunchProgressPanel.update_mod_progress."""

    @pytest.fixture
    def panel(self, qapp: QApplication) -> Any:
        return _make_panel(qapp)

    @pytest.mark.asyncio
    async def test_error_category_logged_once(self, panel: Any) -> None:
        await panel.update_mod_progress(
            ModProgress("123", ModDownloadPhase.INTEGRITY_ERROR, 50)
        )
        log_content = panel.log_text.toPlainText()
        assert "Error with" in log_content
        assert "Integrity Error" in log_content

        log_count = log_content.count("Error with")
        await panel.update_mod_progress(ModProgress("123", ModDownloadPhase.FAILED, -1))
        new_log = panel.log_text.toPlainText()
        assert new_log.count("Error with") == log_count

    @pytest.mark.asyncio
    async def test_warning_category_logged_once(self, panel: Any) -> None:
        await panel.update_mod_progress(
            ModProgress(
                "456",
                ModDownloadPhase.COMPLETED,
                100,
                message="\u26a0\ufe0f Warning status",
            )
        )
        log_content = panel.log_text.toPlainText()
        assert "Warning for" in log_content

        await panel.update_mod_progress(
            ModProgress(
                "456",
                ModDownloadPhase.COMPLETED,
                100,
                message="\u26a0\ufe0f Another Warning",
            )
        )
        new_log = panel.log_text.toPlainText()
        assert new_log.count("Warning for") == log_content.count("Warning for")

    @pytest.mark.asyncio
    async def test_done_category_logs_completion(self, panel: Any) -> None:
        await panel.update_mod_progress(
            ModProgress("789", ModDownloadPhase.COMPLETED, 100, 0, 1024)
        )
        log_content = panel.log_text.toPlainText()
        assert "Completed:" in log_content
        assert panel._mod_log_phase.get("789") == "finished"

    @pytest.mark.asyncio
    async def test_done_category_with_started_phase_increments_download(
        self, panel: Any
    ) -> None:
        await panel.update_mod_progress(
            ModProgress("789", ModDownloadPhase.DOWNLOADING, 50, 512, 1024)
        )
        await panel.update_mod_progress(
            ModProgress("789", ModDownloadPhase.COMPLETED, 100, 1024, 1024)
        )
        assert panel._downloaded_count == 1
        assert panel._downloaded_size == 1024

    @pytest.mark.asyncio
    async def test_done_category_without_started_phase(self, panel: Any) -> None:
        await panel.update_mod_progress(
            ModProgress("789", ModDownloadPhase.COMPLETED, 100, 0, 1024)
        )
        assert panel._downloaded_count == 1
        assert panel._downloaded_size == 1024

    @pytest.mark.asyncio
    async def test_done_category_no_size(self, panel: Any) -> None:
        await panel.update_mod_progress(
            ModProgress("789", ModDownloadPhase.COMPLETED, 100, 0, 0)
        )
        log_content = panel.log_text.toPlainText()
        assert "Completed:" in log_content

    @pytest.mark.asyncio
    async def test_downloads_started_emitted_once_per_reset(self, panel: Any) -> None:
        """First download activity emits downloads_started exactly once."""
        started: list[Any] = []
        panel.downloads_started.connect(lambda: started.append(1))
        await panel.update_mod_progress(
            ModProgress("111", ModDownloadPhase.DOWNLOADING, 30, 512, 1024)
        )
        await panel.update_mod_progress(
            ModProgress("111", ModDownloadPhase.DOWNLOADING, 60, 768, 1024)
        )
        assert started == [1]
        panel.reset("Srv", "1.2.3.4:2302")
        await panel.update_mod_progress(
            ModProgress("222", ModDownloadPhase.DOWNLOADING, 10, 128, 1024)
        )
        assert started == [1, 1]

    @pytest.mark.asyncio
    async def test_active_category_logs_start(self, panel: Any) -> None:
        await panel.update_mod_progress(
            ModProgress("111", ModDownloadPhase.DOWNLOADING, 30, 512, 1024)
        )
        log_content = panel.log_text.toPlainText()
        assert "Mod 111" in log_content
        assert panel.progress_bar.value() == 30
        assert panel._mod_log_phase.get("111") == "started"

    @pytest.mark.asyncio
    async def test_active_category_with_unknown_size(self, panel: Any) -> None:
        await panel.update_mod_progress(
            ModProgress("111", ModDownloadPhase.DOWNLOADING, 30, 0, 0)
        )
        log_content = panel.log_text.toPlainText()
        assert "Unknown size" in log_content

    @pytest.mark.asyncio
    async def test_done_skips_when_already_finished(self, panel: Any) -> None:
        panel._mod_log_phase["999"] = "finished"
        await panel.update_mod_progress(
            ModProgress("999", ModDownloadPhase.COMPLETED, 100, 0, 1024)
        )
        assert panel._downloaded_count == 0

    @pytest.mark.asyncio
    async def test_error_does_not_change_phase(self, panel: Any) -> None:
        await panel.update_mod_progress(ModProgress("222", ModDownloadPhase.FAILED, -1))
        assert "222" not in panel._mod_log_phase


@pytest.mark.asyncio
class TestUpdateServerModsList:
    """Tests for LaunchProgressPanel.update_server_mods_list."""

    @pytest.fixture
    def panel(self, qapp: QApplication) -> Any:
        return _make_panel(qapp)

    async def test_update_server_mods_list_with_mods(self, panel: Any) -> None:
        panel._mod_names = {"1": "Old Name"}
        mod_info = MagicMock()
        mod_info.id = "1"
        mod_info.name = "New Name"
        panel.mod_info_manager.create_mod_list_info = AsyncMock(return_value=[mod_info])
        await panel.update_server_mods_list([{"mod_id": "1", "name": "Fallback"}])
        assert panel._mod_names["1"] == "New Name"

    async def test_update_server_mods_list_no_mod_ids(self, panel: Any) -> None:
        panel._mod_names = {}
        await panel.update_server_mods_list([])
        assert panel._mod_names == {}

    async def test_update_server_mods_list_accepts_id_key(self, panel: Any) -> None:
        panel._mod_names = {}
        panel.mod_info_manager.create_mod_list_info = AsyncMock(return_value=[])
        await panel.update_server_mods_list([{"id": "789", "name": "By Id"}])
        assert panel._mod_names["789"] == "By Id"

    async def test_update_server_mods_list_runtime_error_fallback(
        self, panel: Any
    ) -> None:
        panel._mod_names = {}
        panel.mod_info_manager.create_mod_list_info = AsyncMock(
            side_effect=RuntimeError("no loop")
        )
        await panel.update_server_mods_list([{"mod_id": "123", "name": "Fallback Mod"}])
        assert panel._mod_names["123"] == "Fallback Mod"

    async def test_update_server_mods_list_no_mod_id(self, panel: Any) -> None:
        panel._mod_names = {}
        panel.mod_info_manager.create_mod_list_info = AsyncMock(return_value=[])
        await panel.update_server_mods_list([{"mod_id": "", "name": "No ID"}])
        assert panel._mod_names == {}

    async def test_update_server_mods_list_name_from_mod_name_key(
        self, panel: Any
    ) -> None:
        panel._mod_names = {}
        panel.mod_info_manager.create_mod_list_info = AsyncMock(return_value=[])
        await panel.update_server_mods_list([{"mod_id": "456", "mod_name": "Alt Name"}])
        assert panel._mod_names["456"] == "Alt Name"


class TestShowLaunchSummary:
    """Tests for LaunchProgressPanel.show_launch_summary."""

    @pytest.fixture
    def panel(self, qapp: QApplication) -> Any:
        return _make_panel(qapp)

    def test_vanilla_no_mods(self, panel: Any) -> None:
        panel.show_launch_summary("Server", "1.2.3.4:27015", 0, 0, 0, 0)
        assert "Vanilla" in panel.log_text.toPlainText()

    def test_all_up_to_date(self, panel: Any) -> None:
        panel.show_launch_summary("Server", "1.2.3.4:27015", 5, 5, 0, 0)
        log = panel.log_text.toPlainText()
        assert "5 mods" in log
        assert "5 up to date" in log

    def test_mixed_installed_and_new(self, panel: Any) -> None:
        panel.show_launch_summary("Server", "1.2.3.4:27015", 10, 3, 0, 0)
        log = panel.log_text.toPlainText()
        assert "10 mods" in log
        assert "3 installed" in log
        assert "7 new" in log

    def test_with_updates(self, panel: Any) -> None:
        panel.show_launch_summary("Server", "1.2.3.4:27015", 5, 2, 2, 5000)
        log = panel.log_text.toPlainText()
        assert "2 downloaded" in log

    def test_launch_params_ui_options(self, panel: Any) -> None:
        launch_params: dict[str, Any] = {
            "ui_options": {"nolauncher": True, "nosplash": True, "skipintro": True}
        }
        panel.show_launch_summary("Server", "1.2.3.4:27015", 3, 3, 0, 0, launch_params)
        log = panel.log_text.toPlainText()
        assert "nolauncher" in log
        assert "nosplash" in log
        assert "skipintro" in log

    def test_launch_params_player_name(self, panel: Any) -> None:
        launch_params: dict[str, Any] = {"player_name": "MyPlayer"}
        panel.show_launch_summary("Server", "1.2.3.4:27015", 3, 3, 0, 0, launch_params)
        log = panel.log_text.toPlainText()
        assert "Player: MyPlayer" in log

    def test_launch_params_performance_options(self, panel: Any) -> None:
        launch_params: dict[str, Any] = {
            "performance_options": {
                "cpu_count": 4,
                "exthreads": 7,
                "malloc_system": "jemalloc",
                "winxp": True,
                "nologs": True,
            }
        }
        panel.show_launch_summary("Server", "1.2.3.4:27015", 3, 3, 0, 0, launch_params)
        log = panel.log_text.toPlainText()
        assert "cpu_count=4" in log
        assert "exthreads=7" in log
        assert "malloc=jemalloc" in log
        assert "winxp" in log
        assert "nologs" in log

    def test_launch_params_extra_params(self, panel: Any) -> None:
        launch_params: dict[str, Any] = {"extra_params": "-customParam"}
        panel.show_launch_summary("Server", "1.2.3.4:27015", 3, 3, 0, 0, launch_params)
        log = panel.log_text.toPlainText()
        assert "Extra params: -customParam" in log

    def test_launch_params_pipewire(self, panel: Any) -> None:
        launch_params: dict[str, Any] = {
            "pipewire_low_latency": True,
            "pipewire_quantum": 256,
        }
        panel.show_launch_summary("Server", "1.2.3.4:27015", 3, 3, 0, 0, launch_params)
        log = panel.log_text.toPlainText()
        assert "PipeWire" in log
        assert "256" in log

    def test_launch_params_pipewire_default_quantum(self, panel: Any) -> None:
        launch_params: dict[str, Any] = {"pipewire_low_latency": True}
        panel.show_launch_summary("Server", "1.2.3.4:27015", 3, 3, 0, 0, launch_params)
        log = panel.log_text.toPlainText()
        assert "512" in log

    def test_launch_params_audio_env(self, panel: Any) -> None:
        launch_params: dict[str, Any] = {
            "audio_env_dict": {"PIPEWIRE_REMOTE": "remote1"},
        }
        panel.show_launch_summary("Server", "1.2.3.4:27015", 3, 3, 0, 0, launch_params)
        log = panel.log_text.toPlainText()
        assert "Steam Launch Options" in log

    def test_launch_params_wrapper_command(self, panel: Any) -> None:
        launch_params: dict[str, Any] = {"launch_wrapper_command": "gamescope -f"}
        panel.show_launch_summary("Server", "1.2.3.4:27015", 3, 3, 0, 0, launch_params)
        log = panel.log_text.toPlainText()
        assert "Steam Launch Options" in log

    def test_launch_params_empty_ui_options(self, panel: Any) -> None:
        launch_params: dict[str, Any] = {"ui_options": {}}
        panel.show_launch_summary("Server", "1.2.3.4:27015", 3, 3, 0, 0, launch_params)
        log = panel.log_text.toPlainText()
        assert "Options:" not in log

    def test_steam_launch_command_logged(self, panel: Any) -> None:
        launch_params: dict[str, Any] = {
            "ui_options": {},
            "mod_string": "-mod=@abc123;@def456",
        }
        panel.show_launch_summary("Server", "1.2.3.4:27015", 2, 2, 0, 0, launch_params)
        log = panel.log_text.toPlainText()
        assert "steam -applaunch 221100" in log
        assert "-connect=1.2.3.4:27015" in log
        assert "-mod=@abc123;@def456" in log

    def test_steam_launch_command_no_mods_no_address(self, panel: Any) -> None:
        panel.show_launch_summary("Server", "", 3, 3, 0, 0, {"ui_options": {}})
        log = panel.log_text.toPlainText()
        assert "steam -applaunch 221100" in log
        assert "-connect=" not in log

    def test_summary_includes_server_address(self, panel: Any) -> None:
        panel.show_launch_summary("Server", "1.2.3.4:27015", 3, 3, 0, 0)
        log = panel.log_text.toPlainText()
        assert "on 1.2.3.4:27015" in log

    def test_summary_without_server_address(self, panel: Any) -> None:
        panel.show_launch_summary("Server", "", 3, 3, 0, 0)
        log = panel.log_text.toPlainText()
        assert "on " not in log


class TestMarkReady:
    """Tests for LaunchProgressPanel.mark_ready."""

    @pytest.fixture
    def panel(self, qapp: QApplication) -> Any:
        return _make_panel(qapp)

    def test_mark_ready_emits_signal(self, panel: Any) -> None:
        with patch.object(panel, "launch_ready") as mock_signal:
            panel.mark_ready()
            mock_signal.emit.assert_called_once()

    def test_mark_ready_sets_progress(self, panel: Any) -> None:
        panel.mark_ready()
        assert panel.progress_bar.value() == 100
        assert "Ready to connect" in panel.progress_bar.format()

    def test_mark_ready_logs_completion(self, panel: Any) -> None:
        panel.mark_ready()
        log = panel.log_text.toPlainText()
        assert "Preparation completed" in log

    def test_mark_ready_with_downloaded_mods(self, panel: Any) -> None:
        panel._downloaded_count = 2
        panel._downloaded_size = 2048
        panel.mark_ready()
        log = panel.log_text.toPlainText()
        assert "Downloaded: 2 mods" in log

    def test_mark_ready_with_errors(self, panel: Any) -> None:
        panel._mod_side_flags = {"1": {"error"}, "2": {"error"}}
        panel.mark_ready()
        log = panel.log_text.toPlainText()
        assert "2 mods with errors" in log

    def test_mark_ready_with_warnings(self, panel: Any) -> None:
        panel._mod_side_flags = {
            "1": {"warning"},
            "2": {"warning"},
            "3": {"warning"},
        }
        panel.mark_ready()
        log = panel.log_text.toPlainText()
        assert "3 mods with warnings" in log

    def test_mark_ready_no_errors_no_warnings(self, panel: Any) -> None:
        panel._mod_side_flags = {"1": set()}
        panel.mark_ready()
        log = panel.log_text.toPlainText()
        assert "errors" not in log
        assert "warnings" not in log

    def test_mark_ready_logs_mod_status_summary(self, panel: Any) -> None:
        panel._mod_names = {"1": "Mod1", "2": "Mod2", "3": "Mod3"}
        panel._mod_log_phase = {"1": "finished", "2": "started", "3": None}
        panel.mark_ready()
        log = panel.log_text.toPlainText()
        assert "Installed: Mod1" in log
        assert "In progress: Mod2" in log
        assert "Pending: Mod3" in log

    def test_mark_ready_mod_status_summary_truncates_long_lists(
        self, panel: Any
    ) -> None:
        panel._mod_names = {str(i): f"Mod{i}" for i in range(15)}
        panel._mod_log_phase = {str(i): "finished" for i in range(15)}
        panel.mark_ready()
        log = panel.log_text.toPlainText()
        assert "Installed:" in log
        assert "... (+5 more)" in log

    @pytest.mark.asyncio
    async def test_pending_mod_reported_in_ready_summary(self, panel: Any) -> None:
        panel._mod_names = {"7": "QueuedMod"}
        await panel.update_mod_progress(ModProgress("7", ModDownloadPhase.PENDING, 0))
        panel.mark_ready()
        log = panel.log_text.toPlainText()
        assert "Pending: QueuedMod" in log
        assert "1 pending" in log

    @pytest.mark.asyncio
    async def test_pending_mod_transitions_to_started(self, panel: Any) -> None:
        await panel.update_mod_progress(ModProgress("7", ModDownloadPhase.PENDING, 0))
        assert panel._mod_log_phase.get("7") == "pending"
        await panel.update_mod_progress(
            ModProgress("7", ModDownloadPhase.DOWNLOADING, 25, 256, 1024)
        )
        assert panel._mod_log_phase.get("7") == "started"

    def test_mark_ready_mod_status_summary_empty_categories(self, panel: Any) -> None:
        panel._mod_names = {"1": "Mod1"}
        panel._mod_log_phase = {"1": "finished"}
        panel.mark_ready()
        log = panel.log_text.toPlainText()
        assert "Installed: Mod1" in log
        assert "In progress:" not in log
        assert "Pending:" not in log


class TestMarkGameLaunched:
    """Tests for LaunchProgressPanel.mark_game_launched."""

    @pytest.fixture
    def panel(self, qapp: QApplication) -> Any:
        return _make_panel(qapp)

    def test_mark_game_launched(self, panel: Any) -> None:
        with patch.object(panel, "game_launched") as mock_signal:
            panel.mark_game_launched()
            mock_signal.emit.assert_called_once()
        assert panel.progress_bar.value() == 100
        assert "Game launched" in panel.progress_bar.format()
        log = panel.log_text.toPlainText()
        assert "Game launched successfully" in log


class TestShowError:
    """Tests for LaunchProgressPanel.show_error."""

    @pytest.fixture
    def panel(self, qapp: QApplication) -> Any:
        return _make_panel(qapp)

    def test_show_error_prerequisites(self, panel: Any) -> None:
        panel.show_error("Steam library not found")
        log = panel.log_text.toPlainText()
        assert "Prerequisites failed" in log
        assert "Steam library not found" in log

    def test_show_error_mod_preparation(self, panel: Any) -> None:
        panel.show_error("Mod 123 download failed")
        log = panel.log_text.toPlainText()
        assert "Mod preparation failed" in log

    def test_show_error_game_launch_timeout(self, panel: Any) -> None:
        panel.show_error("Connection timeout")
        log = panel.log_text.toPlainText()
        assert "Game launch failed" in log

    def test_show_error_game_launch_return_code(self, panel: Any) -> None:
        panel.show_error("Return code 1")
        log = panel.log_text.toPlainText()
        assert "Game launch failed" in log

    def test_show_error_generic(self, panel: Any) -> None:
        panel.show_error("Something went wrong")
        log = panel.log_text.toPlainText()
        assert "Launch failed" in log

    def test_show_error_emits_signal(self, panel: Any) -> None:
        with patch.object(panel, "launch_error") as mock_signal:
            panel.show_error("Test error")
            mock_signal.emit.assert_called_once_with("Test error")

    def test_show_error_user_stopped_is_neutral(self, panel: Any) -> None:
        """A user-stopped launch is not presented as a failure."""
        panel.show_error("Launch stopped by user.")
        assert panel.progress_bar.toolTip() == "Launch stopped by user."
        log = panel.log_text.toPlainText()
        assert "Launch stopped by user." in log
        assert "Launch failed" not in log

    def test_show_error_workshop(self, panel: Any) -> None:
        panel.show_error("Workshop mod missing")
        log = panel.log_text.toPlainText()
        assert "Prerequisites failed" in log

    def test_show_error_dayz(self, panel: Any) -> None:
        panel.show_error("DayZ executable not found")
        log = panel.log_text.toPlainText()
        assert "Prerequisites failed" in log

    def test_show_error_symlink(self, panel: Any) -> None:
        panel.show_error("Symlink creation failed")
        log = panel.log_text.toPlainText()
        assert "Mod preparation failed" in log

    def test_show_error_validation(self, panel: Any) -> None:
        panel.show_error("Validation error for mod")
        log = panel.log_text.toPlainText()
        assert "Mod preparation failed" in log

    def test_show_error_zero_progress(self, panel: Any) -> None:
        panel.show_error("Test")
        assert panel.progress_bar.value() == 0
        assert "Launch Failed" in panel.progress_bar.format()


class TestLogSteamStatus:
    """Tests for LaunchProgressPanel.log_steam_status."""

    @pytest.fixture
    def panel(self, qapp: QApplication) -> Any:
        mock_steam = MagicMock()
        mock_steam.is_steam_running = AsyncMock(return_value=True)
        mock_steam.is_steam_connected = AsyncMock(return_value=True)
        mock_steam.ensure_steam_running = AsyncMock(return_value=True)
        return _make_steam_panel(qapp, mock_steam)

    @pytest.mark.asyncio
    async def test_steam_running_connected(self, panel: Any) -> None:
        result = await panel.log_steam_status()
        assert result is True
        log = panel.log_text.toPlainText()
        assert "Steam client status" in log
        assert "active, ready to launch" in log

    @pytest.mark.asyncio
    async def test_steam_running_not_connected(self, panel: Any) -> None:
        panel._steam_integration_service.is_steam_connected = AsyncMock(
            return_value=False
        )
        result = await panel.log_steam_status()
        assert result is True
        log = panel.log_text.toPlainText()
        assert "not connected" in log

    @pytest.mark.asyncio
    async def test_steam_not_running_starts_successfully(self, panel: Any) -> None:
        panel._steam_integration_service.is_steam_running = AsyncMock(
            return_value=False
        )
        panel._steam_integration_service.ensure_steam_running = AsyncMock(
            return_value=True
        )
        result = await panel.log_steam_status()
        assert result is True
        log = panel.log_text.toPlainText()
        assert "not running, launching" in log
        assert "active, ready to launch" in log

    @pytest.mark.asyncio
    async def test_steam_not_running_could_not_start(self, panel: Any) -> None:
        panel._steam_integration_service.is_steam_running = AsyncMock(
            return_value=False
        )
        panel._steam_integration_service.ensure_steam_running = AsyncMock(
            return_value=False
        )
        result = await panel.log_steam_status()
        assert result is False
        log = panel.log_text.toPlainText()
        assert "could not be started" in log

    @pytest.mark.asyncio
    async def test_steam_status_error(self, panel: Any) -> None:
        panel._steam_integration_service.is_steam_running = AsyncMock(
            side_effect=AttributeError("no steam")
        )
        result = await panel.log_steam_status()
        assert result is False
        log = panel.log_text.toPlainText()
        assert "Could not check Steam status" in log


class TestLogConnectRequested:
    """Tests for LaunchProgressPanel.log_connect_requested."""

    @pytest.fixture
    def panel(self, qapp: QApplication) -> Any:
        return _make_panel(qapp)

    def test_log_connect_requested(self, panel: Any) -> None:
        with patch(
            "gui.common.launch_progress_panel.schedule_and_track"
        ) as mock_schedule:
            mock_schedule.return_value = MagicMock()
            panel.log_connect_requested()
            mock_schedule.assert_called_once()
        log = panel.log_text.toPlainText()
        assert "Launching game and connecting" in log

    def test_log_connect_no_running_loop_fallback_async_runtime(
        self, panel: Any
    ) -> None:
        mock_runtime = MagicMock()
        mock_runtime.submit_coroutine = MagicMock()

        with (
            patch(
                "gui.common.launch_progress_panel.schedule_and_track",
                side_effect=RuntimeError("no loop"),
            ),
            patch(
                "gui.common.launch_progress_panel.AsyncRuntime",
                return_value=mock_runtime,
            ),
        ):
            panel.log_connect_requested()
            mock_runtime.submit_coroutine.assert_called_once()
        log = panel.log_text.toPlainText()
        assert "Launching game and connecting" in log

    def test_log_connect_closes_coroutine_when_scheduling_fails(
        self, panel: Any
    ) -> None:
        """A refused schedule closes the coroutine instead of leaking it."""
        captured: list[Any] = []

        def _raise(coro: Any, name: str = "") -> None:
            captured.append(coro)
            raise RuntimeError("no loop")

        mock_runtime = MagicMock()
        with (
            patch(
                "gui.common.launch_progress_panel.schedule_and_track",
                side_effect=_raise,
            ),
            patch(
                "gui.common.launch_progress_panel.AsyncRuntime",
                return_value=mock_runtime,
            ),
        ):
            panel.log_connect_requested()
        assert captured
        assert inspect.getcoroutinestate(captured[0]) == inspect.CORO_CLOSED

    def test_log_connect_fallback_thread_pool(self, panel: Any) -> None:
        mock_runtime = MagicMock()
        mock_runtime.submit_coroutine = MagicMock(side_effect=RuntimeError("no loop"))
        mock_pool = MagicMock()

        with (
            patch(
                "gui.common.launch_progress_panel.schedule_and_track",
                side_effect=RuntimeError("no loop"),
            ),
            patch(
                "gui.common.launch_progress_panel.AsyncRuntime",
                return_value=mock_runtime,
            ),
            patch(
                "gui.common.launch_progress_panel.QThreadPool.globalInstance",
                return_value=mock_pool,
            ),
            patch("gui.common.launch_progress_panel.GenericWorker") as mock_worker,
            patch("asyncio.run") as mock_run,
        ):
            panel.log_connect_requested()
            mock_run.assert_not_called()
            mock_worker.assert_called_once()
            mock_pool.start.assert_called_once_with(mock_worker.return_value)

    def test_log_connect_pool_type_error_closes_worker_coroutine(
        self, panel: Any
    ) -> None:
        """A TypeError from pool submission closes the worker coroutine.

        The fallback chain must degrade with a log line instead of
        propagating the error or leaking the never-started coroutine.
        """
        mock_runtime = MagicMock()
        mock_runtime.submit_coroutine = MagicMock(side_effect=RuntimeError("no loop"))
        mock_pool = MagicMock()
        mock_pool.start = MagicMock(side_effect=TypeError("bad worker"))

        with (
            patch(
                "gui.common.launch_progress_panel.schedule_and_track",
                side_effect=RuntimeError("no loop"),
            ),
            patch(
                "gui.common.launch_progress_panel.AsyncRuntime",
                return_value=mock_runtime,
            ),
            patch(
                "gui.common.launch_progress_panel.QThreadPool.globalInstance",
                return_value=mock_pool,
            ),
            patch("gui.common.launch_progress_panel.GenericWorker") as mock_worker,
        ):
            panel.log_connect_requested()
            worker_coro = mock_worker.call_args.args[1]
            assert inspect.getcoroutinestate(worker_coro) == inspect.CORO_CLOSED
        log = panel.log_text.toPlainText()
        assert "Steam status check could not be started" in log


class TestEnsureSteamStatus:
    """Tests for LaunchProgressPanel.ensure_steam_status_before_mods and _ensure_steam_running_async."""

    @pytest.fixture
    def panel(self, qapp: QApplication) -> Any:
        mock_steam = MagicMock()
        mock_steam.is_steam_running = AsyncMock(return_value=True)
        mock_steam.is_steam_connected = AsyncMock(return_value=True)
        mock_steam.ensure_steam_running = AsyncMock(return_value=True)
        return _make_steam_panel(qapp, mock_steam)

    def test_ensure_steam_status_schedules_task(self, panel: Any) -> None:
        with patch(
            "gui.common.launch_progress_panel.schedule_and_track"
        ) as mock_schedule:
            mock_schedule.return_value = MagicMock()
            panel.ensure_steam_status_before_mods()
            mock_schedule.assert_called_once()

    def test_ensure_steam_status_fallback_to_async_runtime(self, panel: Any) -> None:
        mock_runtime = MagicMock()
        mock_runtime.submit_coroutine = MagicMock()

        with (
            patch(
                "gui.common.launch_progress_panel.schedule_and_track",
                side_effect=RuntimeError("no loop"),
            ),
            patch(
                "gui.common.launch_progress_panel.AsyncRuntime",
                return_value=mock_runtime,
            ),
        ):
            panel.ensure_steam_status_before_mods()
            mock_runtime.submit_coroutine.assert_called_once()

    @pytest.mark.asyncio
    async def test_ensure_steam_running_async_running(self, panel: Any) -> None:
        await panel._ensure_steam_running_async()
        log = panel.log_text.toPlainText()
        assert "Steam client status: running, connected" in log
        assert "Steam client is active, ready to launch" in log

    @pytest.mark.asyncio
    async def test_ensure_steam_running_async_not_running(self, panel: Any) -> None:
        panel._steam_integration_service.is_steam_running = AsyncMock(
            return_value=False
        )
        panel._steam_integration_service.ensure_steam_running = AsyncMock(
            return_value=True
        )
        await panel._ensure_steam_running_async()
        log = panel.log_text.toPlainText()
        assert "not running, launching" in log
        assert "started successfully" in log

    @pytest.mark.asyncio
    async def test_ensure_steam_running_async_cannot_start(self, panel: Any) -> None:
        panel._steam_integration_service.is_steam_running = AsyncMock(
            return_value=False
        )
        panel._steam_integration_service.ensure_steam_running = AsyncMock(
            return_value=False
        )
        await panel._ensure_steam_running_async()
        log = panel.log_text.toPlainText()
        assert "could not be started" in log

    @pytest.mark.asyncio
    async def test_ensure_steam_running_async_error(self, panel: Any) -> None:
        panel._steam_integration_service.is_steam_running = AsyncMock(
            side_effect=OSError("steam error")
        )
        await panel._ensure_steam_running_async()
        log = panel.log_text.toPlainText()
        assert "Could not check Steam status" in log


class TestAppendLog:
    """Tests for LaunchProgressPanel._append_log."""

    def test_append_log(self, qapp: QApplication) -> None:
        panel = _make_panel(qapp)
        panel._append_log("Test message")
        assert "Test message" in panel.log_text.toPlainText()

    def test_append_log_skips_consecutive_duplicate(self, qapp: QApplication) -> None:
        panel = _make_panel(qapp)
        panel._append_log("Same message")
        panel._append_log("Same message")
        panel._append_log("Other message")
        panel._append_log("Same message")
        log = panel.log_text.toPlainText()
        assert log.count("Same message") == 2
        assert "Other message" in log

    def test_status_and_progress_same_message_logged_once(
        self, qapp: QApplication
    ) -> None:
        panel = _make_panel(qapp)
        panel.update_status("Vérification des prérequis...")
        panel.update_status("Vérification des prérequis...", 5)
        log = panel.log_text.toPlainText()
        assert log.count("Vérification des prérequis...") == 1


class TestFormatSize:
    """Tests for LaunchProgressPanel.format_size."""

    def test_format_size_none(self) -> None:
        from gui.common.launch_progress_panel import LaunchProgressPanel

        assert LaunchProgressPanel.format_size(None) == "Unknown"

    def test_format_size_bytes(self) -> None:
        from gui.common.launch_progress_panel import LaunchProgressPanel

        result = LaunchProgressPanel.format_size(500)
        assert "B" in result

    def test_format_size_kilobytes(self) -> None:
        from gui.common.launch_progress_panel import LaunchProgressPanel

        result = LaunchProgressPanel.format_size(2048)
        assert "KB" in result

    def test_format_size_megabytes(self) -> None:
        from gui.common.launch_progress_panel import LaunchProgressPanel

        result = LaunchProgressPanel.format_size(5 * 1024 * 1024)
        assert "MB" in result

    def test_format_size_gigabytes(self) -> None:
        from gui.common.launch_progress_panel import LaunchProgressPanel

        result = LaunchProgressPanel.format_size(2 * 1024 * 1024 * 1024)
        assert "GB" in result

    def test_format_size_terabytes(self) -> None:
        from gui.common.launch_progress_panel import LaunchProgressPanel

        result = LaunchProgressPanel.format_size(2 * 1024 * 1024 * 1024 * 1024)
        assert "TB" in result

    def test_format_size_negative_overflow(self) -> None:
        from gui.common.launch_progress_panel import LaunchProgressPanel

        result = LaunchProgressPanel.format_size(-1)
        assert result is not None
        assert len(result) > 0


class TestUpdateProgressEmojiIntegration:
    """Integration tests for update_status emoji selection."""

    @pytest.fixture
    def panel(self, qapp: QApplication) -> Any:
        return _make_panel(qapp)

    def test_progress_emoji_at_zero(self, panel: Any) -> None:
        panel.update_status("Starting", 0)
        assert "\U0001f504" in panel.progress_bar.format()

    def test_progress_emoji_at_15(self, panel: Any) -> None:
        panel.update_status("Starting", 15)
        assert "\U0001f4e5" in panel.progress_bar.format()

    def test_progress_emoji_at_50(self, panel: Any) -> None:
        panel.update_status("Starting", 50)
        assert "\u23f3" in panel.progress_bar.format()

    def test_progress_emoji_at_90(self, panel: Any) -> None:
        panel.update_status("Starting", 90)
        assert "\U0001f528" in panel.progress_bar.format()

    def test_progress_emoji_at_100(self, panel: Any) -> None:
        panel.update_status("Starting", 100)
        assert "\u2705" in panel.progress_bar.format()
