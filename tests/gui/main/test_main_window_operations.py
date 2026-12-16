"""Tests for gui.main.main_window_operations handler classes.

Covers ModOperationsHandler, AcfManagementHandler, SettingsApplier,
ServerSourceHandler, GameVerificationHandler, ProcessManagementHandler,
KeyboardShortcutHandler.
"""

from __future__ import annotations

import asyncio
from pathlib import Path
from typing import Any
from unittest.mock import ANY, DEFAULT, AsyncMock, MagicMock, patch

import pytest
from PyQt6.QtWidgets import QDialog, QMainWindow, QMessageBox

from core.config.default_config import DefaultConfig
from core.types.required_mods_report import RequiredModsReport
from core.utils.mod_id_rules import MAX_MOD_ID_DIGITS, MIN_MOD_ID_DIGITS
from gui.main.main_window_operations import (
    AcfManagementHandler,
    GameVerificationHandler,
    KeyboardShortcutHandler,
    ModOperationsHandler,
    ProcessManagementHandler,
    ServerSourceHandler,
    SettingsApplier,
)
from gui.main.main_window_operations.acf_management_handler import (
    AcfRemovalState,
)


def _run_coro_and_return_task(coro: Any) -> Any:
    """Run the coroutine synchronously and return a task-like sentinel."""
    asyncio.run(coro)
    return MagicMock()


def _make_append_log() -> tuple[list[str], Any]:
    """Return (messages_list, log_func) that records every call."""
    messages: list[str] = []

    def append_log(msg: str) -> None:
        messages.append(msg)

    return messages, append_log


@pytest.fixture
def mod_operations_handler() -> tuple[ModOperationsHandler, list[str], dict[str, Any]]:
    mocks: dict[str, Any] = {}
    messages, append_log = _make_append_log()
    handler = ModOperationsHandler(
        mod_management_controller=MagicMock(),
        mod_lock_service=MagicMock(),
        append_log=append_log,
        gui_bridge_service=MagicMock(),
        async_runtime=MagicMock(),
        mod_management_facade=MagicMock(),
        mod_metadata_provider=MagicMock(),
        mod_business_logic_service=MagicMock(),
        cache_manager_service=None,
        status_bar_manager=None,
        application_context=None,
        theme_manager=MagicMock(),
        force_update_service=MagicMock(),
    )
    return handler, messages, mocks


def _make_stateful_lock() -> MagicMock:
    """ModLockService mock backed by a real in-progress set.

    ``is_operation_in_progress`` must reflect acquisitions so the global
    "one mod operation at a time" guard and the per-type release behave
    like the real service.
    """
    in_progress: set[str] = set()
    lock = MagicMock()
    lock.acquire_operation_lock.return_value = DEFAULT

    def _acquire(op: str) -> bool:
        override = lock.acquire_operation_lock.return_value
        if override is not DEFAULT:
            granted = bool(override)
            if granted:
                in_progress.add(op)
            return granted
        if op in in_progress:
            return False
        in_progress.add(op)
        return True

    lock.acquire_operation_lock.side_effect = _acquire
    lock.release_operation_lock.side_effect = in_progress.discard
    lock.is_operation_in_progress.side_effect = lambda op=None: (
        (op in in_progress) if op else bool(in_progress)
    )
    return lock


@pytest.fixture
def acf_handler() -> tuple[AcfManagementHandler, list[str], dict[str, Any]]:
    mocks: dict[str, Any] = {}
    messages, append_log = _make_append_log()
    handler = AcfManagementHandler(
        mod_lock_service=_make_stateful_lock(),
        append_log=append_log,
        gui_bridge_service=MagicMock(),
        async_runtime=MagicMock(),
        acf_manager=MagicMock(),
        steam_integration_service=MagicMock(),
        mod_business_logic_service=MagicMock(),
        mod_metadata_provider=MagicMock(),
    )
    return handler, messages, mocks


@pytest.fixture
def settings_applier() -> tuple[SettingsApplier, list[str], dict[str, Any]]:
    mocks: dict[str, Any] = {"server_source_factory": MagicMock()}
    messages, append_log = _make_append_log()
    mock_prefs = MagicMock()
    mock_prefs.get.return_value = "default"
    handler = SettingsApplier(
        preferences_controller=mock_prefs,
        theme_manager=MagicMock(),
        menu_bar_manager=MagicMock(),
        append_log=append_log,
        server_source_factory=mocks["server_source_factory"],
        ctx=MagicMock(),
    )
    return handler, messages, mocks


@pytest.fixture
def server_source_handler() -> tuple[ServerSourceHandler, list[str], dict[str, Any]]:
    mocks: dict[str, Any] = {"server_source_factory": MagicMock()}
    messages, append_log = _make_append_log()
    mock_prefs = MagicMock()
    mock_prefs.get.return_value = "default"
    handler = ServerSourceHandler(
        preferences_controller=mock_prefs,
        tab_coordinator=None,
        append_log=append_log,
        server_source_factory=mocks["server_source_factory"],
    )
    return handler, messages, mocks


class TestModOperationsHandler:
    def test_init_stores_attributes(self, mod_operations_handler: Any) -> None:
        handler, _, _ = mod_operations_handler
        assert handler._mod_management_controller is not None
        assert handler._mod_lock_service is not None

    def test_on_force_update_mods_operation_in_progress(
        self, mod_operations_handler: Any
    ) -> None:
        handler, messages, _ = mod_operations_handler
        handler._mod_lock_service.is_operation_in_progress.return_value = True

        with patch(
            "gui.main.main_window_operations.mod_operations_handler.DialogFactory.question"
        ) as mock_q:
            handler.on_force_update_mods_clicked(parent=MagicMock())

            handler._gui_bridge_service.show_information.assert_called_once()
            mock_q.assert_not_called()
        assert len(messages) == 0

    def test_on_force_update_mods_user_declines(
        self, mod_operations_handler: Any
    ) -> None:
        handler, messages, _ = mod_operations_handler
        handler._mod_lock_service.is_operation_in_progress.return_value = False
        handler._mod_lock_service.acquire_operation_lock.return_value = True
        handler._gui_bridge_service = MagicMock()

        with patch(
            "gui.main.main_window_operations.mod_operations_handler.DialogFactory.question",
            return_value=QMessageBox.StandardButton.No,
        ):
            handler.on_force_update_mods_clicked(parent=MagicMock())

        handler._mod_lock_service.acquire_operation_lock.assert_not_called()
        assert len(messages) == 0

    @pytest.mark.qt_test
    def test_on_force_update_mods_user_accepts_schedules_task(
        self, mod_operations_handler: Any, qtbot: Any
    ) -> None:
        handler, _, _ = mod_operations_handler
        handler._mod_lock_service.is_operation_in_progress.return_value = False
        handler._mod_lock_service.acquire_operation_lock.return_value = True
        handler._gui_bridge_service = MagicMock()

        with (
            patch(
                "gui.main.main_window_operations.mod_operations_handler.DialogFactory.question",
                return_value=QMessageBox.StandardButton.Yes,
            ),
            patch("core.utils.async_helpers.safe_create_task") as mock_create,
        ):
            handler.on_force_update_mods_clicked(parent=MagicMock())

            mock_create.assert_called_once()

    def test_on_force_update_mods_lock_acquisition_fails(
        self, mod_operations_handler: Any
    ) -> None:
        handler, messages, _ = mod_operations_handler
        handler._mod_lock_service.is_operation_in_progress.return_value = False
        handler._mod_lock_service.acquire_operation_lock.return_value = False

        with patch(
            "gui.main.main_window_operations.mod_operations_handler.DialogFactory.question",
            return_value=__import__(
                "PyQt6.QtWidgets", fromlist=["QMessageBox"]
            ).QMessageBox.StandardButton.Yes,
        ):
            handler.on_force_update_mods_clicked(parent=MagicMock())

            handler._gui_bridge_service.show_information.assert_called_once()
        assert len(messages) == 0

    def test_on_force_update_mods_exception_logs_error(
        self, mod_operations_handler: Any
    ) -> None:
        handler, messages, _ = mod_operations_handler
        handler._mod_lock_service.is_operation_in_progress.side_effect = RuntimeError(
            "boom"
        )

        with patch(
            "gui.main.main_window_operations.mod_operations_handler.DialogFactory.question"
        ):
            handler.on_force_update_mods_clicked(parent=MagicMock())

        assert len(messages) == 1
        assert "Failed to start force update" in messages[0]
        handler._mod_lock_service.release_operation_lock.assert_not_called()

    @pytest.mark.qt_test
    def test_on_clean_unused_mods_operation_in_progress(
        self, mod_operations_handler: Any, qtbot: Any
    ) -> None:
        handler, messages, _mocks = mod_operations_handler
        handler._mod_lock_service.is_operation_in_progress.return_value = True
        gui_bridge = MagicMock()
        handler._gui_bridge_service = gui_bridge

        handler.on_clean_unused_mods_clicked(parent=MagicMock())

        gui_bridge.show_information.assert_called_once()
        assert len(messages) == 0

    @pytest.mark.qt_test
    def test_on_clean_unused_mods_no_unused_shows_in_dialog(
        self, mod_operations_handler: Any, qtbot: Any, qapp: Any
    ) -> None:
        handler, _, _ = mod_operations_handler
        handler._mod_lock_service.is_operation_in_progress.return_value = False
        handler._mod_lock_service.acquire_operation_lock.return_value = True
        handler._mod_management_facade = MagicMock()
        handler._mod_metadata_provider = MagicMock()
        handler._mod_business_logic_service = MagicMock()
        handler._gui_bridge_service = MagicMock()
        handler._theme_manager = MagicMock()

        facade = handler._mod_management_facade
        facade.get_installed_mods = MagicMock(return_value=set())
        facade.get_required_mods = MagicMock(return_value=set())
        facade.get_required_mods_report = MagicMock(
            return_value=RequiredModsReport(mod_ids=set(), total_servers=0)
        )

        mock_submit = handler._async_runtime.submit_coroutine
        empty_report = RequiredModsReport(mod_ids=set(), total_servers=0)
        mock_submit.side_effect = [
            _immediate_future(set()),
            _immediate_future(empty_report),
        ]
        with patch(
            "gui.main.cleanup_unused_mods_dialog.CleanupUnusedModsDialog"
        ) as dialog_cls:
            dialog = dialog_cls.return_value
            dialog.exec.return_value = QDialog.DialogCode.Rejected

            handler.on_clean_unused_mods_clicked(parent=MagicMock())
            _drain_qt_events(qapp)

            dialog.set_unused_mods.assert_called_once_with(set(), {})
            handler._gui_bridge_service.show_information.assert_not_called()

    @pytest.mark.qt_test
    def test_on_clean_unused_mods_timeout_logs_error(
        self, mod_operations_handler: Any, qtbot: Any, qapp: Any
    ) -> None:
        handler, messages, _ = mod_operations_handler
        handler._mod_lock_service.is_operation_in_progress.return_value = False
        handler._mod_lock_service.acquire_operation_lock.return_value = True
        handler._mod_management_facade = MagicMock()
        handler._mod_metadata_provider = MagicMock()
        handler._mod_business_logic_service = MagicMock()
        handler._gui_bridge_service = MagicMock()
        handler._theme_manager = MagicMock()

        facade = handler._mod_management_facade
        facade.get_installed_mods = MagicMock(return_value=set())
        facade.get_required_mods = MagicMock(return_value=set())
        facade.get_required_mods_report = MagicMock(
            return_value=RequiredModsReport(mod_ids=set(), total_servers=0)
        )

        mock_submit = handler._async_runtime.submit_coroutine
        mock_future = _immediate_future(set(), side=TimeoutError("timed out"))
        mock_submit.return_value = mock_future
        with patch(
            "gui.main.cleanup_unused_mods_dialog.CleanupUnusedModsDialog"
        ) as dialog_cls:
            dialog = dialog_cls.return_value
            dialog.exec.return_value = QDialog.DialogCode.Rejected

            handler.on_clean_unused_mods_clicked(parent=MagicMock())
            _drain_qt_events(qapp)

        assert len(messages) == 1
        assert "Failed to get unused mods" in messages[0]
        assert "timed out" in messages[0]

    def test_on_clean_unused_mods_lock_acquisition_fails(
        self, mod_operations_handler: Any, qapp: Any
    ) -> None:
        handler, messages, mocks = mod_operations_handler
        handler._mod_lock_service.is_operation_in_progress.return_value = False
        handler._mod_lock_service.acquire_operation_lock.return_value = False
        handler._gui_bridge_service = MagicMock()
        mocks["mod_management_facade"] = MagicMock()
        mocks["mod_metadata_provider"] = MagicMock()
        mocks["mod_business_logic_service"] = MagicMock()

        handler.on_clean_unused_mods_clicked(parent=MagicMock())
        _drain_qt_events(qapp)

        handler._gui_bridge_service.show_information.assert_called_once()
        assert len(messages) == 0


class TestAcfManagementHandler:
    def test_on_remove_acf_cancelled(self, acf_handler: Any) -> None:
        handler, messages, _ = acf_handler
        handler._gui_bridge_service = MagicMock()

        with patch(
            "gui.main.main_window_operations.acf_management_handler.TextInputDialog.get_text_value",
            return_value=("", False),  # Cancelled
        ):
            handler.on_remove_acf_entry_clicked(parent=MagicMock())

        assert len(messages) == 0

    def test_on_remove_acf_empty_input(self, acf_handler: Any) -> None:
        handler, messages, _ = acf_handler
        handler._gui_bridge_service = MagicMock()

        with patch(
            "gui.main.main_window_operations.acf_management_handler.TextInputDialog.get_text_value",
            return_value=("", True),
        ):
            handler.on_remove_acf_entry_clicked(parent=MagicMock())

        assert len(messages) == 0

    def test_on_remove_acf_invalid_id_shows_warning(self, acf_handler: Any) -> None:
        handler, messages, _ = acf_handler
        handler._gui_bridge_service = MagicMock()

        with (
            patch(
                "gui.main.main_window_operations.acf_management_handler.TextInputDialog.get_text_value",
                return_value=("abc", True),
            ),
            patch(
                "gui.main.main_window_operations.acf_management_handler.DialogFactory.warning"
            ) as mock_warning,
        ):
            handler.on_remove_acf_entry_clicked(parent=MagicMock())
            mock_warning.assert_called_once()
            args = mock_warning.call_args[0]
            assert "Invalid Mod ID" in args[3]

        assert len(messages) == 0

    def test_on_remove_acf_lock_in_progress_shows_info(self, acf_handler: Any) -> None:
        handler, _, _ = acf_handler
        handler._mod_lock_service.acquire_operation_lock.return_value = False
        handler._gui_bridge_service = MagicMock()

        with patch(
            "gui.main.main_window_operations.acf_management_handler.TextInputDialog.get_text_value",
            return_value=("1559212036", True),
        ):
            handler.on_remove_acf_entry_clicked(parent=MagicMock())

        handler._gui_bridge_service.show_information.assert_called_once()

    def test_on_remove_acf_blocked_by_other_operation(self, acf_handler: Any) -> None:
        """A different mod operation in progress must block ACF removal.

        Regression: ``_remove_ensure_lock`` only acquired the per-type
        ``remove_acf`` lock, so an ACF removal could run concurrently with
        a cleanup or force-update (both delete mod files).
        """
        handler, _, _ = acf_handler
        handler._mod_lock_service.acquire_operation_lock("clean_unused")
        handler._gui_bridge_service = MagicMock()

        with patch(
            "gui.main.main_window_operations.acf_management_handler.TextInputDialog.get_text_value",
            return_value=("1559212036", True),
        ):
            handler.on_remove_acf_entry_clicked(parent=MagicMock())

        handler._gui_bridge_service.show_information.assert_called_once()
        acquired_ops = [
            call.args[0]
            for call in handler._mod_lock_service.acquire_operation_lock.call_args_list
        ]
        assert "remove_acf" not in acquired_ops
        # The other operation's lock is untouched.
        assert handler._mod_lock_service.is_operation_in_progress("clean_unused")

    def test_on_remove_acf_user_declines_removal(self, acf_handler: Any) -> None:
        handler, messages, _ = acf_handler
        handler._mod_lock_service.acquire_operation_lock.return_value = True
        handler._gui_bridge_service = MagicMock()
        handler._acf_manager = MagicMock()
        handler._steam_integration_service = MagicMock()
        handler._mod_business_logic_service = MagicMock(
            is_mod_required_by_favorites=MagicMock(return_value=False),
        )
        handler._mod_metadata_provider = MagicMock(
            get_mod_name=MagicMock(return_value="TestMod"),
        )

        handler._async_runtime.submit_coroutine.side_effect = [
            _immediate_future(False),
            _immediate_future("TestMod"),
            _immediate_future(None),
        ]

        with (
            patch(
                "gui.main.main_window_operations.acf_management_handler.TextInputDialog.get_text_value",
                return_value=("1559212036", True),
            ),
            patch(
                "gui.main.main_window_operations.acf_management_handler.DialogFactory.question",
                return_value=QMessageBox.StandardButton.No,
            ),
        ):
            handler.on_remove_acf_entry_clicked(parent=MagicMock())

        # release_operation_lock is called both in the decline path and
        # in the finally block (2 times total)
        handler._mod_lock_service.release_operation_lock.assert_called_with(
            "remove_acf"
        )
        assert len(messages) == 0

    @pytest.mark.qt_test
    def test_on_remove_acf_success_removes_and_deletes(
        self, acf_handler: Any, qtbot: Any, tmp_path: Any
    ) -> None:
        handler, messages, _ = acf_handler
        handler._mod_lock_service.acquire_operation_lock.return_value = True
        handler._gui_bridge_service = MagicMock()

        handler._mod_business_logic_service = MagicMock(
            is_mod_required_by_favorites=MagicMock(return_value=False),
        )
        handler._mod_metadata_provider = MagicMock(
            get_mod_name=MagicMock(return_value="TestMod"),
        )

        # Dossier reel, pour que le controle de containment resolve correctement
        lib_path = tmp_path / "steam_library"
        mod_folder = (
            lib_path / "steamapps" / "workshop" / "content" / "221100" / "1559212036"
        )
        mod_folder.mkdir(parents=True, exist_ok=True)

        mock_acf_manager = MagicMock()
        mock_acf_manager.app_id = "221100"
        mock_acf_manager.remove_mods_from_acf_only.return_value = True
        mock_acf_manager.delete_mod_folder_with_retry.return_value = True
        handler._acf_manager = mock_acf_manager
        handler._steam_integration_service = MagicMock()

        submit_side_effects = [
            _immediate_future(False),  # is_mod_required_by_favorites
            _immediate_future("TestMod"),  # get_mod_name
            _immediate_future(None),  # taille pour la confirmation
            _immediate_future(False),  # is_steam_running
            _immediate_future((True, True, None)),  # suppression directe
        ]

        handler._async_runtime.submit_coroutine.side_effect = submit_side_effects

        with (
            patch(
                "gui.main.main_window_operations.acf_management_handler.TextInputDialog.get_text_value",
                return_value=("1559212036", True),
            ),
            patch(
                "gui.main.main_window_operations.acf_management_handler.DialogFactory.question",
                return_value=QMessageBox.StandardButton.Yes,
            ),
            patch(
                "gui.main.main_window_operations.acf_management_handler.DialogFactory.information"
            ),
            patch(
                "gui.main.main_window_operations.acf_management_handler.DialogFactory.critical"
            ),
        ):
            handler.on_remove_acf_entry_clicked(parent=MagicMock())

        assert any("Removed mod 1559212036 from ACF" in m for m in messages)
        assert any("Deleted mod folder" in m for m in messages)
        handler._mod_lock_service.release_operation_lock.assert_called_with(
            "remove_acf"
        )

    def test_on_settings_saved_first_time_initializes(
        self, settings_applier: Any
    ) -> None:
        handler, messages, _ = settings_applier

        def get_side_effect(key: str, default: Any = None) -> Any:
            if key == "_previous_server_source":
                return None
            return default

        handler._preferences.get.side_effect = get_side_effect

        handler.on_settings_saved(tab_coordinator=MagicMock())

        handler._preferences.set.assert_any_call(
            "_previous_server_source",
            handler._preferences.get("server_source", DefaultConfig.SERVER_SOURCE),
        )
        assert any("Settings saved" in m for m in messages)

    def test_on_settings_saved_no_change_skips(self, settings_applier: Any) -> None:
        handler, messages, _ = settings_applier

        def get_side_effect(key: str, default: Any = None) -> Any:
            if key in ("server_source", "_previous_server_source"):
                return "default"
            return default

        handler._preferences.get.side_effect = get_side_effect

        handler.on_settings_saved(tab_coordinator=MagicMock())

        assert len(messages) == 1
        assert "Settings saved" in messages[0]

    def test_on_settings_saved_source_change_updates_tab(
        self, settings_applier: Any
    ) -> None:
        handler, messages, mocks = settings_applier

        def get_side_effect(key: str, default: Any = None) -> Any:
            if key == "_previous_server_source":
                return "old_source"
            if key == "server_source":
                return "new_source"
            return default

        handler._preferences.get.side_effect = get_side_effect
        mocks["server_source_factory"].create_server_source.return_value = MagicMock()

        tab_coordinator = MagicMock()
        handler.on_settings_saved(tab_coordinator=tab_coordinator)

        handler._preferences.set.assert_any_call(
            "_previous_server_source", "new_source"
        )
        mocks["server_source_factory"].create_server_source.assert_called_once()
        assert tab_coordinator.server_source is not None
        assert any("Server source changed" in m for m in messages)

    def test_on_theme_changed_sets_preferences(self, settings_applier: Any) -> None:
        handler, _, _ = settings_applier
        handler.on_theme_changed("Dark")

        handler._preferences.set.assert_any_call("theme_mode", "Dark")
        handler._preferences.set.assert_any_call("use_dark_theme", True)
        handler._preferences.save_config.assert_called_once()
        handler._menu_bar_manager.update_theme_checkmarks.assert_called_once_with(
            "Dark"
        )

    def test_on_theme_changed_light_theme(self, settings_applier: Any) -> None:
        handler, _, _ = settings_applier
        handler.on_theme_changed("Light")
        handler._preferences.set.assert_any_call("use_dark_theme", False)

    @pytest.mark.qt_test
    def test_on_settings_clicked_opens_window(
        self, settings_applier: Any, qtbot: Any
    ) -> None:
        handler, _, _ = settings_applier

        mock_window = MagicMock()
        mock_window.exec.return_value = 0  # QDialog.DialogCode.Accepted

        with patch(
            "gui.main.main_window_operations.settings_applier.SettingsWindow",
            return_value=mock_window,
        ):
            tab_coordinator = MagicMock()
            handler.on_settings_clicked(
                parent=MagicMock(), tab_coordinator=tab_coordinator
            )

            mock_window.exec.assert_called_once()
            mock_window.settings_saved.connect.assert_called_once()

    def test_on_settings_saved_error_logs_message(self, settings_applier: Any) -> None:
        handler, messages, _ = settings_applier

        handler._apply_server_source_settings = MagicMock(
            side_effect=RuntimeError("test error")
        )

        handler.on_settings_saved(tab_coordinator=MagicMock())

        assert any("Error applying settings" in m for m in messages)


class TestServerSourceHandler:
    def test_update_server_source_first_time_initializes(
        self, server_source_handler: Any
    ) -> None:
        handler, _, _ = server_source_handler
        handler._preferences.get.side_effect = lambda key, default=None: (
            None if key == "_previous_server_source" else "default"
        )

        handler.update_server_source("dzsa")

        handler._preferences.set.assert_any_call("_previous_server_source", "dzsa")

    def test_update_server_source_no_change_skips(
        self, server_source_handler: Any
    ) -> None:
        handler, messages, _ = server_source_handler
        handler._preferences.get.side_effect = lambda key, default=None: (
            "default"
            if key in ("server_source", "_previous_server_source")
            else default
        )

        handler.update_server_source("default")

        handler._preferences.set.assert_not_called()
        assert len(messages) == 0

    def test_update_server_source_change_with_tab_coordinator(
        self, server_source_handler: Any
    ) -> None:
        handler, messages, mocks = server_source_handler

        def get_side_effect(key: str, default: Any = None) -> Any:
            if key == "_previous_server_source":
                return "old_source"
            if key == "server_source":
                return "default"
            return default

        handler._preferences.get.side_effect = get_side_effect
        mocks["server_source_factory"].create_server_source.return_value = MagicMock()

        tab_coordinator = MagicMock()
        handler.update_server_source("new_source")

        handler._preferences.set.assert_any_call(
            "_previous_server_source", "new_source"
        )
        mocks["server_source_factory"].create_server_source.assert_called_once()
        assert tab_coordinator.server_source is not None
        assert any("Server source changed" in m for m in messages)

    def test_update_server_source_creation_failure_keeps_old_bookkeeping(
        self, server_source_handler: Any
    ) -> None:
        """A factory failure must not record the new source as applied.

        Otherwise the next settings save sees old == new and never retries
        the creation, leaving the tab on the previous source forever.
        """
        handler, _, mocks = server_source_handler

        def get_side_effect(key: str, default: Any = None) -> Any:
            if key == "_previous_server_source":
                return "old_source"
            if key == "server_source":
                return "default"
            return default

        handler._preferences.get.side_effect = get_side_effect
        mocks["server_source_factory"].create_server_source.side_effect = RuntimeError(
            "factory boom"
        )

        with pytest.raises(RuntimeError, match="factory boom"):
            handler.update_server_source("new_source")

        handler._preferences.set.assert_not_called()

    def test_update_server_source_null_uses_prefs(
        self, server_source_handler: Any
    ) -> None:
        handler, _, _ = server_source_handler

        def get_side_effect(key: str, default: Any = None) -> Any:
            if key == "server_source":
                return "from_prefs"
            if key == "_previous_server_source":
                return None
            return default

        handler._preferences.get.side_effect = get_side_effect

        handler.update_server_source()

        handler._preferences.set.assert_any_call(
            "_previous_server_source", "from_prefs"
        )

    def test_update_server_source_no_tab_coordinator(
        self, server_source_handler: Any
    ) -> None:
        handler, messages, mocks = server_source_handler

        def get_side_effect(key: str, default: Any = None) -> Any:
            if key == "_previous_server_source":
                return "old_source"
            if key == "server_source":
                return "new_source"
            return default

        handler._preferences.get.side_effect = get_side_effect
        mocks["server_source_factory"].create_server_source.return_value = MagicMock()

        handler._tab_coordinator = None
        handler.update_server_source("new_source")

        handler._preferences.set.assert_any_call(
            "_previous_server_source", "new_source"
        )
        mocks["server_source_factory"].create_server_source.assert_called_once()
        assert any("Server source changed" in m for m in messages)


class TestGameVerificationHandler:
    def test_on_verify_files_clicked_success(self) -> None:
        append_log = MagicMock()
        dayzqt = MagicMock()
        handler = GameVerificationHandler(
            append_log=append_log,
            dayzqt=dayzqt,
        )

        handler.on_verify_files_clicked(parent=MagicMock())

        dayzqt.validate_game_files.assert_called_once()
        append_log.assert_called_once()
        assert "Steam file verification" in append_log.call_args[0][0]

    def test_on_verify_files_clicked_error(self) -> None:
        append_log = MagicMock()
        handler = GameVerificationHandler(
            append_log=append_log,
            dayzqt=None,
        )

        handler.on_verify_files_clicked(parent=MagicMock())

        append_log.assert_called_once()
        assert "Failed" in append_log.call_args[0][0]


class TestProcessManagementHandler:
    def test_on_stop_dayz_declined(self) -> None:
        append_log = MagicMock()
        gui_bridge = MagicMock()
        gui_bridge.show_confirmation.return_value = False
        cancel_preparation = MagicMock()
        handler = ProcessManagementHandler(
            launcher_controller=MagicMock(),
            append_log=append_log,
            gui_bridge_service=gui_bridge,
            async_runtime=MagicMock(),
            cancel_launch_preparation=cancel_preparation,
        )

        handler.on_stop_dayz_clicked(parent=MagicMock())

        append_log.assert_not_called()
        cancel_preparation.assert_not_called()

    def test_on_stop_dayz_confirmed_cancels_preparation(self) -> None:
        gui_bridge = MagicMock()
        gui_bridge.show_confirmation.return_value = True
        cancel_preparation = MagicMock()
        handler = ProcessManagementHandler(
            launcher_controller=MagicMock(),
            append_log=MagicMock(),
            gui_bridge_service=gui_bridge,
            async_runtime=MagicMock(),
            cancel_launch_preparation=cancel_preparation,
        )
        mock_submit = handler._async_runtime.submit_coroutine
        mock_future = MagicMock()
        mock_future.cancelled.return_value = False
        mock_future.exception.return_value = None
        mock_future.result.return_value = True
        mock_submit.return_value = mock_future  # type: ignore[attr-defined]

        handler.on_stop_dayz_clicked(parent=MagicMock())

        cancel_preparation.assert_called_once_with()
        mock_submit.assert_called_once()  # type: ignore[attr-defined]

    def test_on_stop_dayz_confirmed_success(self) -> None:
        append_log = MagicMock()
        gui_bridge = MagicMock()
        gui_bridge.show_confirmation.return_value = True
        handler = ProcessManagementHandler(
            launcher_controller=MagicMock(),
            append_log=append_log,
            gui_bridge_service=gui_bridge,
            async_runtime=MagicMock(),
        )

        mock_submit = handler._async_runtime.submit_coroutine
        mock_future = MagicMock()
        mock_future.cancelled.return_value = False
        mock_future.exception.return_value = None
        mock_future.result.return_value = True
        mock_submit.return_value = mock_future  # type: ignore[attr-defined]

        handler.on_stop_dayz_clicked(parent=MagicMock())

        mock_submit.assert_called_once()  # type: ignore[attr-defined]
        # Manually invoke the done callback to simulate the async result
        mock_future.add_done_callback.assert_called_once()
        callback = mock_future.add_done_callback.call_args[0][0]
        callback(mock_future)

        append_log.assert_called_once()
        assert "stopped successfully" in append_log.call_args[0][0]
        gui_bridge.show_information.assert_called_once()

    def test_on_stop_dayz_confirmed_failure(self) -> None:
        append_log = MagicMock()
        gui_bridge = MagicMock()
        gui_bridge.show_confirmation.return_value = True
        handler = ProcessManagementHandler(
            launcher_controller=MagicMock(),
            append_log=append_log,
            gui_bridge_service=gui_bridge,
            async_runtime=MagicMock(),
        )

        mock_submit = handler._async_runtime.submit_coroutine
        mock_future = MagicMock()
        mock_future.cancelled.return_value = False
        mock_future.exception.return_value = None
        mock_future.result.return_value = False
        mock_submit.return_value = mock_future  # type: ignore[attr-defined]

        handler.on_stop_dayz_clicked(parent=MagicMock())

        # Manually invoke the done callback
        callback = mock_future.add_done_callback.call_args[0][0]
        callback(mock_future)

        append_log.assert_called_once()
        assert "Failed to stop" in append_log.call_args[0][0]
        gui_bridge.show_warning.assert_called_once()

    def test_on_stop_done_off_gui_thread_emits_dialog_signal(self, qapp: Any) -> None:
        """Done callbacks run on AsyncRuntime: dialogs must go through signals."""
        gui_bridge = MagicMock()
        gui_bridge.show_confirmation.return_value = True
        handler = ProcessManagementHandler(
            launcher_controller=MagicMock(),
            append_log=MagicMock(),
            gui_bridge_service=gui_bridge,
            async_runtime=MagicMock(),
        )
        info_spy = MagicMock()
        handler._dialog_signals.information.connect(info_spy)

        mock_submit = handler._async_runtime.submit_coroutine
        mock_future = MagicMock()
        mock_future.cancelled.return_value = False
        mock_future.exception.return_value = None
        mock_future.result.return_value = True
        mock_submit.return_value = mock_future  # type: ignore[attr-defined]

        handler.on_stop_dayz_clicked(parent=MagicMock())
        callback = mock_future.add_done_callback.call_args[0][0]

        with patch(
            "gui.main.main_window_operations."
            "process_management_handler.QThread.currentThread",
            return_value=MagicMock(),
        ):
            callback(mock_future)

        info_spy.assert_called_once()
        assert info_spy.call_args[0][0] == "Success"

    def test_on_stop_dayz_exception_during_submit(self) -> None:
        append_log = MagicMock()
        gui_bridge = MagicMock()
        gui_bridge.show_confirmation.return_value = True
        handler = ProcessManagementHandler(
            launcher_controller=MagicMock(),
            append_log=append_log,
            gui_bridge_service=gui_bridge,
            async_runtime=MagicMock(),
        )

        handler._async_runtime.submit_coroutine.side_effect = RuntimeError(  # type: ignore[attr-defined]
            "No event loop"
        )

        handler.on_stop_dayz_clicked(parent=MagicMock())

        append_log.assert_called_once()
        assert "Failed" in append_log.call_args[0][0]


class TestKeyboardShortcutHandler:
    def test_setup_creates_shortcuts(self, qtbot: Any) -> None:
        window = QMainWindow()
        qtbot.addWidget(window)

        handler = KeyboardShortcutHandler(window)
        handler.setup()

        shortcuts = window.findChildren(
            __import__("PyQt6.QtGui", fromlist=["QShortcut"]).QShortcut
        )
        assert len(shortcuts) == 5

    def test_toggle_fullscreen_when_normal(self, qtbot: Any) -> None:
        window = QMainWindow()
        qtbot.addWidget(window)

        handler = KeyboardShortcutHandler(window)
        handler.setup()
        handler._toggle_fullscreen()

        assert window.isFullScreen() is True

    def test_focus_server_browser_search_switches_tab_and_focuses(
        self, qtbot: Any
    ) -> None:
        window: Any = QMainWindow()
        qtbot.addWidget(window)

        handler = KeyboardShortcutHandler(window)
        handler.setup()

        mock_tab = MagicMock()
        mock_search_edit = MagicMock()
        mock_tab.server_filters_widget.search_edit = mock_search_edit
        mock_coordinator = MagicMock()
        mock_coordinator.get_server_browser_tab.return_value = mock_tab
        window.tab_coordinator = mock_coordinator

        mock_tabs = MagicMock()
        mock_tabs.count.return_value = 1
        mock_tabs.widget.return_value = mock_tab
        window.tabs = mock_tabs

        handler._focus_server_browser_search()

        mock_tabs.setCurrentIndex.assert_called_once_with(0)
        mock_search_edit.setFocus.assert_called_once()

    def test_focus_server_browser_search_no_tab_is_noop(self, qtbot: Any) -> None:
        window: Any = QMainWindow()
        qtbot.addWidget(window)

        handler = KeyboardShortcutHandler(window)
        handler.setup()

        mock_coordinator = MagicMock()
        mock_coordinator.get_server_browser_tab.return_value = None
        window.tab_coordinator = mock_coordinator

        # Must not raise when no browser tab exists.
        handler._focus_server_browser_search()

    def test_refresh_server_list_calls_controller(self, qtbot: Any) -> None:
        window: Any = QMainWindow()
        qtbot.addWidget(window)

        handler = KeyboardShortcutHandler(window)
        handler.setup()

        mock_controller = MagicMock()
        mock_tab = MagicMock()
        mock_tab.controller = mock_controller
        mock_coordinator = MagicMock()
        mock_coordinator.get_server_browser_tab.return_value = mock_tab
        window.tab_coordinator = mock_coordinator

        handler._refresh_server_list()

        mock_controller.refresh_servers.assert_called_once_with(force_refresh=True)

    def test_refresh_server_list_no_tab_is_noop(self, qtbot: Any) -> None:
        window: Any = QMainWindow()
        qtbot.addWidget(window)

        handler = KeyboardShortcutHandler(window)
        handler.setup()

        mock_coordinator = MagicMock()
        mock_coordinator.get_server_browser_tab.return_value = None
        window.tab_coordinator = mock_coordinator

        # Must not raise when no browser tab exists.
        handler._refresh_server_list()

    def test_toggle_fullscreen_when_already_fullscreen(self, qtbot: Any) -> None:
        window = QMainWindow()
        qtbot.addWidget(window)

        handler = KeyboardShortcutHandler(window)
        handler.setup()
        handler._toggle_fullscreen()
        assert window.isFullScreen() is True
        handler._toggle_fullscreen()
        assert window.isFullScreen() is False

    def test_exit_fullscreen_when_fullscreen(self, qtbot: Any) -> None:
        window = QMainWindow()
        qtbot.addWidget(window)

        handler = KeyboardShortcutHandler(window)
        handler.setup()
        handler._toggle_fullscreen()
        assert window.isFullScreen() is True

        handler._exit_fullscreen()
        assert window.isFullScreen() is False

    def test_exit_fullscreen_when_not_fullscreen_is_noop(self, qtbot: Any) -> None:
        window = QMainWindow()
        qtbot.addWidget(window)

        handler = KeyboardShortcutHandler(window)
        handler.setup()
        handler._exit_fullscreen()

        assert window.isFullScreen() is False


def _immediate_future(data: Any, side: Any = None) -> MagicMock:
    """Future mock whose add_done_callback fires synchronously.

    Mirrors an already-resolved concurrent Future so the async cleanup
    fetch chain (installed -> report -> details) runs inline in tests.
    """
    fut = MagicMock()
    fut.cancelled.return_value = False
    if side is not None:
        fut.exception.return_value = side
        fut.result.side_effect = side
    else:
        fut.exception.return_value = None
        fut.result.return_value = data

    def add_done_callback(callback: Any) -> None:
        callback(fut)

    fut.add_done_callback.side_effect = add_done_callback
    return fut


def _drain_qt_events(qapp: Any = None) -> None:
    """Process pending Qt events so queued signal emissions are delivered."""
    try:
        from PyQt6.QtWidgets import QApplication

        app = qapp or QApplication.instance()
        if app is not None:
            app.processEvents()
    except (AttributeError, RuntimeError):
        pass


@pytest.mark.qt_test
class TestModOperationsForceUpdateCoverage:
    def test_on_force_update_success_path(
        self, mod_operations_handler: Any, qapp: Any
    ) -> None:
        handler, messages, _ = mod_operations_handler
        handler._status_bar_manager = MagicMock()
        handler._mod_lock_service.is_operation_in_progress.return_value = False
        handler._mod_lock_service.acquire_operation_lock.return_value = True

        svc = MagicMock()
        svc.execute_force_update = AsyncMock(return_value=(7, 0))
        handler._force_update_service = svc

        with (
            patch(
                "gui.main.main_window_operations.mod_operations_handler.DialogFactory.question",
                return_value=QMessageBox.StandardButton.Yes,
            ),
            patch(
                "core.utils.async_helpers.safe_create_task",
                side_effect=_run_coro_and_return_task,
            ),
        ):
            handler.on_force_update_mods_clicked(parent=MagicMock())

        handler._status_bar_manager.begin_busy.assert_called_once_with(
            "Force-updating all mods..."
        )
        handler._status_bar_manager.end_busy.assert_called_once()
        handler._mod_lock_service.release_operation_lock.assert_called_once_with(
            "force_update"
        )
        assert any("7 mods checked" in m for m in messages)

    def test_on_force_update_partial_failure(
        self, mod_operations_handler: Any, qapp: Any
    ) -> None:
        handler, messages, _ = mod_operations_handler
        handler._status_bar_manager = MagicMock()
        handler._mod_lock_service.is_operation_in_progress.return_value = False
        handler._mod_lock_service.acquire_operation_lock.return_value = True

        svc = MagicMock()
        svc.execute_force_update = AsyncMock(return_value=(2, 3))
        handler._force_update_service = svc

        with (
            patch(
                "gui.main.main_window_operations.mod_operations_handler.DialogFactory.question",
                return_value=QMessageBox.StandardButton.Yes,
            ),
            patch(
                "core.utils.async_helpers.safe_create_task",
                side_effect=_run_coro_and_return_task,
            ),
        ):
            handler.on_force_update_mods_clicked(parent=MagicMock())

        handler._status_bar_manager.end_busy.assert_called_once()
        handler._mod_lock_service.release_operation_lock.assert_called_once_with(
            "force_update"
        )
        assert any("failed" in m.lower() for m in messages)

    def test_on_force_update_task_schedule_failure(
        self, mod_operations_handler: Any
    ) -> None:
        handler, messages, _ = mod_operations_handler
        handler._mod_lock_service.is_operation_in_progress.return_value = False
        handler._mod_lock_service.acquire_operation_lock.return_value = True

        with (
            patch(
                "core.services.mods.force_update_service.ForceUpdateService",
            ),
            patch(
                "gui.main.main_window_operations.mod_operations_handler.DialogFactory.question",
                return_value=QMessageBox.StandardButton.Yes,
            ),
            patch(
                "core.utils.async_helpers.safe_create_task",
                side_effect=RuntimeError("schedule error"),
            ),
        ):
            handler.on_force_update_mods_clicked(parent=MagicMock())

        handler._mod_lock_service.release_operation_lock.assert_called_once_with(
            "force_update"
        )
        assert any("Failed to initiate force update" in m for m in messages)

    def test_on_force_update_task_none_releases_lock(
        self, mod_operations_handler: Any
    ) -> None:
        """safe_create_task returning None must not leak the operation lock."""
        handler, messages, _ = mod_operations_handler
        handler._mod_lock_service.is_operation_in_progress.return_value = False
        handler._mod_lock_service.acquire_operation_lock.return_value = True

        with (
            patch(
                "gui.main.main_window_operations.mod_operations_handler.DialogFactory.question",
                return_value=QMessageBox.StandardButton.Yes,
            ),
            patch(
                "core.utils.async_helpers.safe_create_task",
                return_value=None,
            ),
        ):
            handler.on_force_update_mods_clicked(parent=MagicMock())

        handler._mod_lock_service.release_operation_lock.assert_called_once_with(
            "force_update"
        )
        assert any("no event loop" in m for m in messages)


@pytest.mark.qt_test
class TestModOperationsCleanCoverage:
    def test_on_clean_unused_logs_common_mods(
        self, mod_operations_handler: Any, qapp: Any
    ) -> None:
        handler, _, _ = mod_operations_handler
        handler._mod_lock_service.is_operation_in_progress.return_value = False
        handler._mod_lock_service.acquire_operation_lock.return_value = True
        handler._mod_management_facade = MagicMock()
        handler._mod_metadata_provider = MagicMock()
        handler._mod_business_logic_service = MagicMock()
        handler._gui_bridge_service = MagicMock()
        handler._theme_manager = MagicMock()

        handler._async_runtime.submit_coroutine.side_effect = [
            _immediate_future({"1", "2"}),
            _immediate_future(RequiredModsReport(mod_ids={"1", "2"}, total_servers=2)),
        ]

        with (
            patch(
                "gui.main.cleanup_unused_mods_dialog.CleanupUnusedModsDialog"
            ) as dialog_cls,
        ):
            dialog = dialog_cls.return_value
            dialog.exec.return_value = QDialog.DialogCode.Rejected
            handler.on_clean_unused_mods_clicked(parent=MagicMock())
            _drain_qt_events(qapp)

        handler._gui_bridge_service.show_information.assert_not_called()
        dialog.set_unused_mods.assert_called_once()

    def test_on_clean_unused_set_context_raises(
        self, mod_operations_handler: Any, qapp: Any
    ) -> None:
        handler, _, _ = mod_operations_handler
        handler._mod_lock_service.is_operation_in_progress.return_value = False
        handler._mod_lock_service.acquire_operation_lock.return_value = True
        mbl = MagicMock()
        mbl.set_required_ids_context.side_effect = AttributeError
        handler._mod_business_logic_service = mbl
        handler._gui_bridge_service = MagicMock()
        handler._mod_management_facade = MagicMock()
        handler._mod_metadata_provider = MagicMock()
        handler._theme_manager = MagicMock()

        handler._async_runtime.submit_coroutine.side_effect = [
            _immediate_future(set()),
            _immediate_future(RequiredModsReport(mod_ids=set(), total_servers=0)),
        ]

        with (
            patch(
                "gui.main.cleanup_unused_mods_dialog.CleanupUnusedModsDialog"
            ) as dialog_cls,
        ):
            dialog = dialog_cls.return_value
            dialog.exec.return_value = QDialog.DialogCode.Rejected
            handler.on_clean_unused_mods_clicked(parent=MagicMock())
            _drain_qt_events(qapp)

        handler._gui_bridge_service.show_information.assert_not_called()
        dialog.set_unused_mods.assert_called_once()

    def test_on_clean_unused_non_timeout_error(
        self, mod_operations_handler: Any, qapp: Any
    ) -> None:
        handler, messages, _ = mod_operations_handler
        handler._mod_lock_service.is_operation_in_progress.return_value = False
        handler._mod_lock_service.acquire_operation_lock.return_value = True
        handler._mod_management_facade = MagicMock()
        handler._mod_metadata_provider = MagicMock()
        handler._mod_business_logic_service = MagicMock()
        handler._gui_bridge_service = MagicMock()
        handler._theme_manager = MagicMock()

        handler._async_runtime.submit_coroutine.side_effect = [
            _immediate_future({"1"}),
            _immediate_future(set(), side=ValueError("boom")),
        ]

        with (
            patch(
                "gui.main.cleanup_unused_mods_dialog.CleanupUnusedModsDialog"
            ) as dialog_cls,
        ):
            dialog = dialog_cls.return_value
            dialog.exec.return_value = QDialog.DialogCode.Rejected
            handler.on_clean_unused_mods_clicked(parent=MagicMock())
            _drain_qt_events(qapp)

        assert any("Failed to get unused mods" in m for m in messages)

    def test_on_clean_unused_dialog_accepted_with_cache_manager(
        self, mod_operations_handler: Any, qapp: Any
    ) -> None:
        handler, _, _ = mod_operations_handler
        handler._cache_manager_service = MagicMock()
        handler._mod_lock_service.is_operation_in_progress.return_value = False
        handler._mod_lock_service.acquire_operation_lock.return_value = True
        handler._mod_management_facade = MagicMock()
        handler._mod_metadata_provider = MagicMock()
        handler._mod_business_logic_service = MagicMock()
        handler._gui_bridge_service = MagicMock()
        handler._theme_manager = MagicMock()

        installed = {"1", "2"}
        required = {"1"}
        mod_details = {"2": {"title": "Mod2", "file_size": 2048}}

        handler._async_runtime.submit_coroutine.side_effect = [
            _immediate_future(installed),
            _immediate_future(RequiredModsReport(mod_ids=required, total_servers=2)),
            _immediate_future(mod_details),
        ]

        with (
            patch(
                "gui.main.cleanup_unused_mods_dialog.CleanupUnusedModsDialog"
            ) as dialog_cls,
        ):
            dialog = dialog_cls.return_value
            dialog.exec.return_value = QDialog.DialogCode.Accepted
            handler.on_clean_unused_mods_clicked(parent=MagicMock())
            _drain_qt_events(qapp)

            dialog.set_unused_mods.assert_called_once_with({"2"}, mod_details)
            dialog.set_cleanup_task.assert_called_once()
            dialog.set_lock_release_func.assert_called_once()
            handler._cache_manager_service.clear_timestamp_cache.assert_called_once()

    def test_on_clean_unused_dialog_accepted_no_cache_manager(
        self, mod_operations_handler: Any, qapp: Any
    ) -> None:
        handler, _, _ = mod_operations_handler
        handler._cache_manager_service = None
        handler._mod_lock_service.is_operation_in_progress.return_value = False
        handler._mod_lock_service.acquire_operation_lock.return_value = True
        handler._mod_business_logic_service = MagicMock()
        handler._gui_bridge_service = MagicMock()
        handler._theme_manager = MagicMock()

        installed = {"1", "2"}
        required = {"1"}
        mod_details = {"2": {"title": "Mod2", "file_size": 2048}}

        handler._async_runtime.submit_coroutine.side_effect = [
            _immediate_future(installed),
            _immediate_future(RequiredModsReport(mod_ids=required, total_servers=2)),
            _immediate_future(mod_details),
        ]

        with (
            patch(
                "gui.main.cleanup_unused_mods_dialog.CleanupUnusedModsDialog"
            ) as dialog_cls,
        ):
            dialog = dialog_cls.return_value
            dialog.exec.return_value = QDialog.DialogCode.Accepted
            handler.on_clean_unused_mods_clicked(parent=MagicMock())
            _drain_qt_events(qapp)

            dialog.set_unused_mods.assert_called_once_with({"2"}, mod_details)
            dialog.set_cleanup_task.assert_called_once()
            dialog.set_lock_release_func.assert_called_once()

    def test_on_clean_unused_dialog_rejected_releases_lock(
        self, mod_operations_handler: Any, qapp: Any
    ) -> None:
        handler, _, _mocks = mod_operations_handler
        handler._cache_manager_service = None
        handler._mod_lock_service.is_operation_in_progress.side_effect = [
            False,
            True,
        ]
        handler._mod_lock_service.acquire_operation_lock.return_value = True
        handler._mod_management_facade = MagicMock()
        handler._mod_metadata_provider = MagicMock()
        handler._mod_business_logic_service = MagicMock()
        handler._gui_bridge_service = MagicMock()
        handler._theme_manager = MagicMock()
        handler._cache_manager_service = MagicMock()

        installed = {"1", "2"}
        required = {"1"}
        mod_details = {"2": {"title": "Mod2", "file_size": 2048}}

        handler._async_runtime.submit_coroutine.side_effect = [
            _immediate_future(installed),
            _immediate_future(RequiredModsReport(mod_ids=required, total_servers=2)),
            _immediate_future(mod_details),
        ]

        with (
            patch(
                "gui.main.cleanup_unused_mods_dialog.CleanupUnusedModsDialog"
            ) as dialog_cls,
        ):
            dialog = dialog_cls.return_value
            dialog.exec.return_value = QDialog.DialogCode.Rejected
            handler.on_clean_unused_mods_clicked(parent=MagicMock())
            _drain_qt_events(qapp)

            handler._mod_lock_service.release_operation_lock.assert_called_once_with(
                "clean_unused"
            )
            handler._cache_manager_service.clear_timestamp_cache.assert_not_called()

    def test_on_clean_unused_executes_cleanup_task(
        self, mod_operations_handler: Any, qapp: Any
    ) -> None:
        handler, _, _mocks = mod_operations_handler
        handler._cache_manager_service = MagicMock()
        handler._status_bar_manager = MagicMock()
        handler._mod_lock_service.is_operation_in_progress.return_value = False
        handler._mod_lock_service.acquire_operation_lock.return_value = True

        mbl = MagicMock()
        mbl.cleanup_unused_mods = AsyncMock(return_value={"total_cleaned": 4})
        handler._mod_management_controller = mbl
        handler._mod_business_logic_service = mbl
        handler._mod_management_facade = MagicMock()
        handler._mod_metadata_provider = MagicMock()
        handler._gui_bridge_service = MagicMock()
        handler._theme_manager = MagicMock()

        captured: dict[str, Any] = {}

        def set_cleanup_task(task: Any) -> None:
            captured["task"] = task

        dialog_mock = MagicMock()
        dialog_mock.set_cleanup_task.side_effect = set_cleanup_task
        dialog_mock.exec.return_value = QDialog.DialogCode.Accepted
        dialog_mock.steam_shutdown_requested = False

        handler._async_runtime.submit_coroutine.side_effect = [
            _immediate_future({"1", "2"}),
            _immediate_future(RequiredModsReport(mod_ids={"1"}, total_servers=2)),
            _immediate_future({}),
            _immediate_future(False),
        ]

        with (
            patch(
                "gui.main.cleanup_unused_mods_dialog.CleanupUnusedModsDialog",
                return_value=dialog_mock,
            ),
        ):
            handler.on_clean_unused_mods_clicked(parent=MagicMock())
            _drain_qt_events(qapp)

        task = captured.get("task")
        assert task is not None
        asyncio.run(task(lambda done, total: None))

        mbl.cleanup_unused_mods.assert_called_once_with(
            unused_mod_ids={"2"}, progress_callback=ANY
        )
        handler._status_bar_manager.begin_busy.assert_called_once_with(
            "Cleaning up unused mods..."
        )
        handler._status_bar_manager.end_busy.assert_called_once()
        handler._cache_manager_service.clear_timestamp_cache.assert_called_once()

    def test_on_clean_unused_dialog_creation_failure(
        self, mod_operations_handler: Any, qapp: Any
    ) -> None:
        handler, messages, _mocks = mod_operations_handler
        handler._cache_manager_service = None
        handler._mod_lock_service.is_operation_in_progress.side_effect = [
            False,
            True,
        ]
        handler._mod_lock_service.acquire_operation_lock.return_value = True
        handler._mod_management_facade = MagicMock()
        handler._mod_metadata_provider = MagicMock()
        handler._mod_business_logic_service = MagicMock()
        handler._gui_bridge_service = MagicMock()
        handler._theme_manager = MagicMock()

        with (
            patch(
                "gui.main.cleanup_unused_mods_dialog.CleanupUnusedModsDialog",
                side_effect=RuntimeError("dialog fail"),
            ),
        ):
            handler.on_clean_unused_mods_clicked(parent=MagicMock())
            _drain_qt_events(qapp)

        handler._mod_lock_service.release_operation_lock.assert_called_once_with(
            "clean_unused"
        )
        assert any("Failed to open cleanup dialog" in m for m in messages)


@pytest.mark.qt_test
class TestAcfManagementCoverage:
    def test_on_remove_acf_required_mod_declined(self, acf_handler: Any) -> None:
        handler, _, mocks = acf_handler
        handler._mod_lock_service.acquire_operation_lock.return_value = True
        mocks["mod_business_logic_service"] = MagicMock()
        mocks["mod_metadata_provider"] = MagicMock()
        mocks["acf_manager"] = MagicMock()

        handler._async_runtime.submit_coroutine.side_effect = [
            _immediate_future(True),
            _immediate_future("Mod"),
        ]

        with (
            patch(
                "gui.main.main_window_operations.acf_management_handler.TextInputDialog.get_text_value",
                return_value=("1559212036", True),
            ),
            patch(
                "gui.main.main_window_operations.acf_management_handler.DialogFactory.question",
                return_value=QMessageBox.StandardButton.No,
            ),
        ):
            handler.on_remove_acf_entry_clicked(parent=MagicMock())

        handler._mod_lock_service.release_operation_lock.assert_called_with(
            "remove_acf"
        )

    def test_on_remove_acf_folder_not_found(
        self, acf_handler: Any, tmp_path: Any
    ) -> None:
        handler, messages, _mocks = acf_handler
        handler._mod_lock_service.acquire_operation_lock.return_value = True
        handler._mod_business_logic_service = MagicMock(
            is_mod_required_by_favorites=MagicMock(return_value=False),
        )
        handler._mod_metadata_provider = MagicMock(
            get_mod_name=MagicMock(return_value="Mod"),
        )
        mock_acf_manager = MagicMock()
        mock_acf_manager.app_id = "221100"
        mock_acf_manager.remove_mods_from_acf_only.return_value = True
        handler._acf_manager = mock_acf_manager
        handler._steam_integration_service = MagicMock()

        handler._async_runtime.submit_coroutine.side_effect = [
            _immediate_future(False),
            _immediate_future("Mod"),
            _immediate_future(None),
            _immediate_future(False),
            _immediate_future((True, False, None)),
        ]

        with (
            patch(
                "gui.main.main_window_operations.acf_management_handler.TextInputDialog.get_text_value",
                return_value=("1559212036", True),
            ),
            patch(
                "gui.main.main_window_operations.acf_management_handler.DialogFactory.question",
                return_value=QMessageBox.StandardButton.Yes,
            ),
            patch(
                "gui.main.main_window_operations.acf_management_handler.DialogFactory.information"
            ),
            patch(
                "gui.main.main_window_operations.acf_management_handler.DialogFactory.critical"
            ),
        ):
            handler.on_remove_acf_entry_clicked(parent=MagicMock())

        assert any("Mod folder not found" in m for m in messages)

    def test_on_remove_acf_remove_ok_false(
        self, acf_handler: Any, tmp_path: Any
    ) -> None:
        handler, _, _ = acf_handler
        handler._mod_lock_service.acquire_operation_lock.return_value = True
        handler._mod_business_logic_service = MagicMock(
            is_mod_required_by_favorites=MagicMock(return_value=False),
        )
        handler._mod_metadata_provider = MagicMock(
            get_mod_name=MagicMock(return_value="Mod"),
        )
        mock_acf_manager = MagicMock()
        mock_acf_manager.app_id = "221100"
        mock_acf_manager.remove_mods_from_acf_only.return_value = False
        handler._acf_manager = mock_acf_manager
        handler._steam_integration_service = MagicMock()

        fake_folder = (
            tmp_path / "steamapps" / "workshop" / "content" / "221100" / "1559212036"
        )
        fake_folder.mkdir(parents=True, exist_ok=True)
        mock_acf_manager.delete_mod_folder_with_retry.return_value = True

        handler._async_runtime.submit_coroutine.side_effect = [
            _immediate_future(False),
            _immediate_future("Mod"),
            _immediate_future(None),
            _immediate_future(False),
            _immediate_future((False, True, None)),
        ]

        with (
            patch(
                "gui.main.main_window_operations.acf_management_handler.TextInputDialog.get_text_value",
                return_value=("1559212036", True),
            ),
            patch(
                "gui.main.main_window_operations.acf_management_handler.DialogFactory.question",
                return_value=QMessageBox.StandardButton.Yes,
            ),
            patch(
                "gui.main.main_window_operations.acf_management_handler.DialogFactory.information"
            ),
            patch(
                "gui.main.main_window_operations.acf_management_handler.DialogFactory.warning"
            ) as mock_warning,
        ):
            handler.on_remove_acf_entry_clicked(parent=MagicMock())

        assert handler._delete_mod_folders([tmp_path], "1559212036") is True
        mock_acf_manager.delete_mod_folder_with_retry.assert_called_once()
        mock_warning.assert_called_once()

    def test_on_remove_acf_folder_deletion_error(
        self, acf_handler: Any, tmp_path: Any
    ) -> None:
        handler, messages, _ = acf_handler
        handler._mod_lock_service.acquire_operation_lock.return_value = True
        handler._mod_lock_service.is_operation_in_progress.return_value = True
        handler._mod_business_logic_service = MagicMock(
            is_mod_required_by_favorites=MagicMock(return_value=False),
        )
        handler._mod_metadata_provider = MagicMock(
            get_mod_name=MagicMock(return_value="Mod"),
        )
        mock_acf_manager = MagicMock()
        mock_acf_manager.app_id = "221100"
        mock_acf_manager.remove_mods_from_acf_only.return_value = True
        handler._acf_manager = mock_acf_manager
        handler._steam_integration_service = MagicMock()

        fake_folder = (
            tmp_path / "steamapps" / "workshop" / "content" / "221100" / "1559212036"
        )
        fake_folder.mkdir(parents=True, exist_ok=True)
        mock_acf_manager.delete_mod_folder_with_retry.side_effect = PermissionError(
            "denied"
        )

        handler._async_runtime.submit_coroutine.side_effect = [
            _immediate_future(False),
            _immediate_future("Mod"),
            _immediate_future(None),
            _immediate_future(False),
            _immediate_future((False, False, "denied")),
        ]

        with (
            patch(
                "gui.main.main_window_operations.acf_management_handler.TextInputDialog.get_text_value",
                return_value=("1559212036", True),
            ),
            patch(
                "gui.main.main_window_operations.acf_management_handler.DialogFactory.question",
                return_value=QMessageBox.StandardButton.Yes,
            ),
            patch(
                "gui.main.main_window_operations.acf_management_handler.DialogFactory.critical"
            ),
            patch(
                "gui.main.main_window_operations.acf_management_handler.DialogFactory.information"
            ),
            patch(
                "gui.main.main_window_operations.acf_management_handler.DialogFactory.warning"
            ),
        ):
            handler.on_remove_acf_entry_clicked(parent=MagicMock())

        with pytest.raises(PermissionError):
            handler._delete_mod_folders([tmp_path], "1559212036")
        assert any("Could not delete mod folder" in m for m in messages)
        handler._mod_lock_service.release_operation_lock.assert_called_with(
            "remove_acf"
        )

    def test_on_remove_acf_submit_exception_handled(self, acf_handler: Any) -> None:
        handler, _, _ = acf_handler
        handler._mod_lock_service.acquire_operation_lock.return_value = True
        handler._mod_lock_service.is_operation_in_progress.return_value = True
        handler._mod_business_logic_service = MagicMock()
        handler._mod_metadata_provider = MagicMock()
        handler._acf_manager = MagicMock()
        handler._steam_integration_service = MagicMock()

        handler._async_runtime.submit_coroutine.side_effect = RuntimeError(
            "submit fail"
        )

        with (
            patch(
                "gui.main.main_window_operations.acf_management_handler.TextInputDialog.get_text_value",
                return_value=("1559212036", True),
            ),
            patch(
                "gui.main.main_window_operations.acf_management_handler.DialogFactory.question",
                return_value=QMessageBox.StandardButton.Yes,
            ),
            patch(
                "gui.main.main_window_operations.acf_management_handler.DialogFactory.critical"
            ) as mock_critical,
        ):
            handler.on_remove_acf_entry_clicked(parent=MagicMock())

        mock_critical.assert_called_once()
        handler._mod_lock_service.release_operation_lock.assert_called_with(
            "remove_acf"
        )


class TestModOperationsHandlerRetryAndFailure:
    @pytest.mark.qt_test
    def test_clean_unused_mods_retry_then_success(
        self, mod_operations_handler: Any, qtbot: Any, qapp: Any
    ) -> None:
        handler, _messages, _ = mod_operations_handler
        handler._mod_lock_service.is_operation_in_progress.return_value = False
        handler._mod_lock_service.acquire_operation_lock.return_value = True
        handler._mod_management_facade = MagicMock()
        handler._mod_metadata_provider = MagicMock()
        handler._mod_business_logic_service = MagicMock()
        handler._theme_manager = MagicMock()
        gui_bridge = MagicMock()
        gui_bridge.show_confirmation.return_value = True
        handler._gui_bridge_service = gui_bridge

        unresolved = RequiredModsReport(
            mod_ids=set(), total_servers=1, unresolved_servers=["Server1"]
        )
        resolved = RequiredModsReport(mod_ids={"1"}, total_servers=1)
        calls: list[str] = []
        attempt = {"count": 0}

        def submit_side_effect(coro: Any, *args: Any, **kwargs: Any) -> Any:
            calls.append("submit")
            if attempt["count"] == 0:
                attempt["count"] += 1
                return _immediate_future({"1"})
            if len(calls) == 2:
                return _immediate_future(unresolved)
            if len(calls) == 3:
                return _immediate_future({})
            if len(calls) == 4:
                return _immediate_future({"1"})
            return _immediate_future(resolved)

        handler._async_runtime.submit_coroutine.side_effect = submit_side_effect
        with patch(
            "gui.main.cleanup_unused_mods_dialog.CleanupUnusedModsDialog"
        ) as dialog_cls:
            dialog = dialog_cls.return_value
            dialog.exec.return_value = QDialog.DialogCode.Rejected
            handler.on_clean_unused_mods_clicked(parent=MagicMock())
            _drain_qt_events(qapp)
            _drain_qt_events(qapp)

        assert len(calls) >= 4
        gui_bridge.show_confirmation.assert_called_once()

    @pytest.mark.qt_test
    def test_remove_acf_timeout_logs_error(self, acf_handler: Any, qtbot: Any) -> None:
        handler, _messages, _ = acf_handler
        handler._mod_lock_service.acquire_operation_lock.return_value = True

        handler._async_runtime.submit_coroutine.side_effect = TimeoutError(
            "network timeout"
        )

        with (
            patch(
                "gui.main.main_window_operations.acf_management_handler.TextInputDialog.get_text_value",
                return_value=("1559212036", True),
            ),
            patch(
                "gui.main.main_window_operations.acf_management_handler.DialogFactory.question",
                return_value=QMessageBox.StandardButton.Yes,
            ),
            patch(
                "gui.main.main_window_operations.acf_management_handler.DialogFactory.critical"
            ) as mock_critical,
        ):
            handler.on_remove_acf_entry_clicked(parent=MagicMock())

        mock_critical.assert_called_once()
        handler._mod_lock_service.release_operation_lock.assert_called_with(
            "remove_acf"
        )


@pytest.mark.qt_test
class TestServerSourceHandlerCoverage:
    def test_update_server_source_with_tab_coordinator(self, qapp: Any) -> None:
        mock_prefs = MagicMock()
        mock_prefs.get.side_effect = lambda key, default=None: (
            "old_source"
            if key == "_previous_server_source"
            else "default" if key == "server_source" else default
        )
        mocks: dict[str, Any] = {}
        mocks["server_source_factory"] = MagicMock()
        mocks["server_source_factory"].create_server_source.return_value = MagicMock()

        tab_coordinator = MagicMock()
        handler = ServerSourceHandler(
            preferences_controller=mock_prefs,
            tab_coordinator=tab_coordinator,
            append_log=MagicMock(),
            server_source_factory=mocks["server_source_factory"],
        )

        handler.update_server_source("new_source")

        mock_prefs.set.assert_any_call("_previous_server_source", "new_source")
        assert tab_coordinator.server_source is not None
        tab_coordinator.get_server_browser_tab.assert_called_once()
        server_browser_tab = tab_coordinator.get_server_browser_tab.return_value
        server_browser_tab.controller.update_server_source.assert_called_once()


class TestAcfRemovalShowsSize:
    """The ACF confirmation states how much disk space will be freed."""

    @staticmethod
    def _handler() -> Any:
        from gui.main.main_window_operations import AcfManagementHandler

        handler = AcfManagementHandler(
            mod_lock_service=MagicMock(),
            append_log=MagicMock(),
            gui_bridge_service=MagicMock(),
            async_runtime=MagicMock(),
            acf_manager=MagicMock(),
            steam_integration_service=MagicMock(),
        )
        return handler

    def test_folder_size_returns_none_without_services(self) -> None:
        """No Steam integration means no size to announce."""
        from gui.main.main_window_operations import AcfManagementHandler

        handler = AcfManagementHandler(
            mod_lock_service=MagicMock(),
            append_log=MagicMock(),
            gui_bridge_service=MagicMock(),
            async_runtime=MagicMock(),
        )
        assert handler._remove_folder_size("123") is None

    def test_folder_size_measures_recursively(self, tmp_path: Any) -> None:
        """Nested files are counted, so the total matches the deletion."""
        from gui.main.main_window_operations import AcfManagementHandler

        mod_dir = tmp_path / "steamapps" / "workshop" / "content" / "221100" / "123"
        (mod_dir / "nested").mkdir(parents=True)
        (mod_dir / "a.p3d").write_bytes(b"x" * 1000)
        (mod_dir / "nested" / "b.p3d").write_bytes(b"x" * 500)

        handler = AcfManagementHandler(
            mod_lock_service=MagicMock(),
            append_log=MagicMock(),
            gui_bridge_service=MagicMock(),
            async_runtime=MagicMock(),
            acf_manager=MagicMock(app_id="221100"),
            steam_integration_service=MagicMock(),
        )

        future = MagicMock()
        future.result.return_value = [tmp_path]
        handler._async_runtime.submit_coroutine.return_value = future  # type: ignore[attr-defined]
        assert handler._remove_folder_size("123") == 1500

    def test_folder_size_returns_none_when_missing(self, tmp_path: Any) -> None:
        """An absent folder yields None so no size is advertised."""
        from gui.main.main_window_operations import AcfManagementHandler

        handler = AcfManagementHandler(
            mod_lock_service=MagicMock(),
            append_log=MagicMock(),
            gui_bridge_service=MagicMock(),
            async_runtime=MagicMock(),
            acf_manager=MagicMock(app_id="221100"),
            steam_integration_service=MagicMock(),
        )

        future = MagicMock()
        future.result.return_value = [tmp_path]
        handler._async_runtime.submit_coroutine.return_value = future  # type: ignore[attr-defined]
        assert handler._remove_folder_size("999") is None

    def test_folder_size_closes_coroutine_when_submission_refused(self) -> None:
        """A refused submit_coroutine closes the never-started coroutine."""
        import inspect

        from gui.main.main_window_operations import AcfManagementHandler

        async def _paths() -> list[Any]:
            return []

        probe = _paths()
        steam = MagicMock()
        steam.get_steam_library_paths = MagicMock(return_value=probe)
        handler = AcfManagementHandler(
            mod_lock_service=MagicMock(),
            append_log=MagicMock(),
            gui_bridge_service=MagicMock(),
            async_runtime=MagicMock(),
            acf_manager=MagicMock(app_id="221100"),
            steam_integration_service=steam,
        )
        handler._async_runtime.submit_coroutine.side_effect = RuntimeError(  # type: ignore[attr-defined]
            "not started"
        )
        assert handler._remove_folder_size("123") is None
        assert inspect.getcoroutinestate(probe) == inspect.CORO_CLOSED

    def test_confirmation_mentions_size(self) -> None:
        """The dialog text states the amount about to be deleted."""
        from gui.main.main_window_operations import AcfManagementHandler

        handler = AcfManagementHandler(
            mod_lock_service=MagicMock(),
            append_log=MagicMock(),
            gui_bridge_service=MagicMock(),
            async_runtime=MagicMock(),
        )

        with patch(
            "gui.main.main_window_operations.acf_management_handler.DialogFactory.question",
            return_value=QMessageBox.StandardButton.Yes,
        ) as mock_question:
            handler._remove_confirm(
                MagicMock(), "123", "Big Mod", False, 3 * 1024 * 1024 * 1024
            )

        text = str(mock_question.call_args)
        assert "permanently delete" in text
        assert "3.00 GB" in text

    def test_confirmation_omits_size_when_unknown(self) -> None:
        """An unmeasurable folder does not produce a bogus size."""
        from gui.main.main_window_operations import AcfManagementHandler

        handler = AcfManagementHandler(
            mod_lock_service=MagicMock(),
            append_log=MagicMock(),
            gui_bridge_service=MagicMock(),
            async_runtime=MagicMock(),
        )

        with patch(
            "gui.main.main_window_operations.acf_management_handler.DialogFactory.question",
            return_value=QMessageBox.StandardButton.Yes,
        ) as mock_question:
            handler._remove_confirm(MagicMock(), "123", "Mod", False)

        assert "permanently delete" not in str(mock_question.call_args)


class TestModOperationsSteamShutdown:
    """Tests for closing Steam during the unused mods cleanup."""

    @pytest.mark.asyncio
    async def test_close_steam_refuses_when_dayz_running(
        self, mod_operations_handler: Any
    ) -> None:
        handler, _, _ = mod_operations_handler
        launcher = MagicMock()
        launcher.is_dayz_running.return_value = True
        handler._launcher_controller = launcher
        handler._steam_integration_service = MagicMock()

        with pytest.raises(RuntimeError, match="DayZ is running"):
            await handler._close_steam_for_cleanup()

        handler._steam_integration_service.shutdown_steam_client.assert_not_called()

    @pytest.mark.asyncio
    async def test_close_steam_returns_true_when_stopped(
        self, mod_operations_handler: Any
    ) -> None:
        handler, _, _ = mod_operations_handler
        launcher = MagicMock()
        launcher.is_dayz_running.return_value = False
        steam = MagicMock()
        steam.shutdown_steam_client = AsyncMock(return_value=True)
        handler._launcher_controller = launcher
        handler._steam_integration_service = steam

        assert await handler._close_steam_for_cleanup() is True
        steam.shutdown_steam_client.assert_awaited_once()

    @pytest.mark.asyncio
    async def test_close_steam_returns_false_on_timeout(
        self, mod_operations_handler: Any
    ) -> None:
        handler, _, _ = mod_operations_handler
        launcher = MagicMock()
        launcher.is_dayz_running.return_value = False
        steam = MagicMock()
        steam.shutdown_steam_client = AsyncMock(return_value=False)
        handler._launcher_controller = launcher
        handler._steam_integration_service = steam

        assert await handler._close_steam_for_cleanup() is False

    @pytest.mark.asyncio
    async def test_close_steam_without_service_returns_false(
        self, mod_operations_handler: Any
    ) -> None:
        handler, _, _ = mod_operations_handler
        handler._launcher_controller = None
        handler._steam_integration_service = None

        assert await handler._close_steam_for_cleanup() is False

    @pytest.mark.asyncio
    async def test_restart_steam_after_cleanup(
        self, mod_operations_handler: Any
    ) -> None:
        handler, _, _ = mod_operations_handler
        steam = MagicMock()
        steam.ensure_steam_running = AsyncMock(return_value=True)
        handler._steam_integration_service = steam

        await handler._restart_steam_after_cleanup()

        steam.ensure_steam_running.assert_awaited_once()

    @pytest.mark.asyncio
    async def test_restart_steam_swallows_errors(
        self, mod_operations_handler: Any
    ) -> None:
        handler, _, _ = mod_operations_handler
        steam = MagicMock()
        steam.ensure_steam_running = AsyncMock(side_effect=OSError("boom"))
        handler._steam_integration_service = steam

        await handler._restart_steam_after_cleanup()


class TestRemoveAcfEntrySafety:
    """Tests that 'Remove ACF Entry' uses the same guards as Clean Unused Mods."""

    def test_prompt_rejects_out_of_range_id(self, acf_handler: Any) -> None:
        """7 and 13 digit IDs are rejected by the shared rule."""
        handler, _, _ = acf_handler
        handler._gui_bridge_service = MagicMock()

        for bad in ["1234567", "1234567890123", "abc"]:
            with (
                patch(
                    "gui.main.main_window_operations.acf_management_handler.TextInputDialog.get_text_value",
                    return_value=(bad, True),
                ),
                patch(
                    "gui.main.main_window_operations.acf_management_handler.DialogFactory.warning"
                ) as mock_warning,
            ):
                handler._remove_prompt_mod_id(MagicMock())
            mock_warning.assert_called_once()
            assert f"{MIN_MOD_ID_DIGITS}-{MAX_MOD_ID_DIGITS}" in (
                mock_warning.call_args[0][4]
            )

    def test_prompt_accepts_valid_id(self, acf_handler: Any) -> None:
        """A valid 8-12 digit ID passes through."""
        handler, _, _ = acf_handler

        with patch(
            "gui.main.main_window_operations.acf_management_handler.TextInputDialog.get_text_value",
            return_value=(" 1559212036 ", True),
        ):
            mod_id = handler._remove_prompt_mod_id(MagicMock())

        assert mod_id == "1559212036"

    def test_workshop_folder_rejects_traversal(self, acf_handler: Any) -> None:
        """The fallback deletion path blocks IDs escaping the workshop dir."""
        handler, _, _ = acf_handler

        folder = handler._workshop_folder(Path("/lib"), "../../etc")
        assert handler._is_inside_workshop(folder, "../../etc") is False

        folder = handler._workshop_folder(Path("/lib"), "abc")
        assert handler._is_inside_workshop(folder, "abc") is False

    def test_workshop_folder_allows_valid_id(self, acf_handler: Any) -> None:
        """A valid ID resolves inside the workshop content directory."""
        handler, _, _ = acf_handler

        folder = handler._workshop_folder(Path("/lib"), "1559212036")
        assert handler._is_inside_workshop(folder, "1559212036") is True

    def test_workshop_folder_rejects_content_dir_itself(self, acf_handler: Any) -> None:
        """Removing the whole content directory is refused."""
        handler, _, _ = acf_handler

        with patch.object(
            Path, "resolve", return_value=Path("/lib/steamapps/workshop/content/221100")
        ):
            folder = handler._workshop_folder(Path("/lib"), "1559212036")
            assert handler._is_inside_workshop(folder, "1559212036") is False

    @pytest.mark.asyncio
    async def test_unsubscribe_called_before_removal(self, acf_handler: Any) -> None:
        """The Steam subscription is removed before the local edit."""
        handler, _, _ = acf_handler
        workshop = MagicMock()
        workshop.unsubscribe_mods = AsyncMock(
            return_value={
                "unsubscribed": ["1559212036"],
                "failed": {},
                "skipped": [],
            }
        )
        handler._mod_management_facade = MagicMock()
        handler._mod_management_facade._workshop_api_client = workshop
        state = AcfRemovalState(handler, MagicMock(), "1559212036")

        await state._unsubscribe_factory(workshop)()

        workshop.unsubscribe_mods.assert_awaited_once_with(["1559212036"])

    def test_unsubscribe_without_client_is_skipped(self, acf_handler: Any) -> None:
        """No workshop client: the removal still proceeds, only a log."""
        handler, _, _ = acf_handler
        handler._mod_management_facade = None
        state = AcfRemovalState(handler, MagicMock(), "1559212036")

        handler._async_runtime.submit_coroutine.return_value = _immediate_future(
            (True, False, None)
        )
        with patch(
            "gui.main.main_window_operations.acf_management_handler.DialogFactory.information"
        ):
            state._begin_execute()

        # No client and no facade: the pipeline falls through to the
        # direct deletion submit.
        handler._async_runtime.submit_coroutine.assert_called_once()

    @pytest.mark.asyncio
    async def test_unsubscribe_failure_does_not_raise(self, acf_handler: Any) -> None:
        """A Steam API failure never blocks the local removal."""
        handler, _, _ = acf_handler
        workshop = MagicMock()
        workshop.unsubscribe_mods = AsyncMock(side_effect=OSError("down"))
        handler._mod_management_facade = MagicMock()
        handler._mod_management_facade._workshop_api_client = workshop
        state = AcfRemovalState(handler, MagicMock(), "1559212036")

        result = await state._unsubscribe_factory(workshop)()

        assert result is None

    def test_unsubscribe_failure_warns_user_and_proceeds(
        self, acf_handler: Any
    ) -> None:
        """Unsubscribe failure surfaces as a log warning; deletion proceeds.

        The dominant failure mode is a *report* without the mod under
        ``unsubscribed`` (the factory swallows API errors into the report),
        so the detail travels with the 'unsubscribed' step for the GUI
        thread to warn about. A confirmed unsubscribe stays silent.
        """
        handler, _, _ = acf_handler
        handler._mod_management_facade = None
        state = AcfRemovalState(handler, MagicMock(), "1559212036")
        messages: list[str] = []
        handler._append_log = messages.append

        emissions: list[tuple[str, Any]] = []
        state.advance.connect(lambda step, payload: emissions.append((step, payload)))
        refused = {"unsubscribed": [], "failed": {"1559212036": "HTTP 403"}}
        state._on_unsub_done(_immediate_future(refused))
        assert emissions == [("unsubscribed", "HTTP 403")]

        # Plain mock future: do not fire the done callback, or the direct
        # deletion would finish synchronously and open the result dialog.
        handler._async_runtime.submit_coroutine.return_value = MagicMock()
        state._on_advance("unsubscribed", "HTTP 403")

        assert any(
            "Could not unsubscribe" in message and "HTTP 403" in message
            for message in messages
        )
        # The deletion step was submitted (once via the connected advance
        # signal, once via the direct _on_advance call above).
        assert handler._async_runtime.submit_coroutine.called

        # Confirmed unsubscribe: silent, error payload is None.
        messages.clear()
        emissions.clear()
        confirmed = {"unsubscribed": ["1559212036"], "failed": {}, "skipped": []}
        state._on_unsub_done(_immediate_future(confirmed))
        assert emissions == [("unsubscribed", None)]
        assert not any("unsubscribe" in message.lower() for message in messages)

    def test_steam_check_factory_returns_state(self, acf_handler: Any) -> None:
        """The Steam check coroutine reports the running state."""
        handler, _, _ = acf_handler
        steam = MagicMock()
        steam.is_steam_running = AsyncMock(return_value=False)
        state = AcfRemovalState(handler, MagicMock(), "1559212036")

        async def _run() -> bool:
            return await state._steam_check_factory(steam)()

        assert asyncio.run(_run()) is False

    def test_steam_not_running_proceeds_to_delete(self, acf_handler: Any) -> None:
        """Steam absent: the removal proceeds without any prompt."""
        handler, _, _ = acf_handler
        handler._mod_management_facade = None
        state = AcfRemovalState(handler, MagicMock(), "1559212036")

        handler._async_runtime.submit_coroutine.return_value = _immediate_future(
            (True, False, None)
        )
        with patch(
            "gui.main.main_window_operations.acf_management_handler.DialogFactory.information"
        ):
            state._on_steam_state(False)

        handler._async_runtime.submit_coroutine.assert_called_once()

    def test_steam_running_and_dayz_running_refuses(self, acf_handler: Any) -> None:
        """DayZ running: refuse, Steam is never closed."""
        handler, _, _ = acf_handler
        steam = MagicMock()
        steam.is_steam_running = AsyncMock(return_value=True)
        launcher = MagicMock()
        launcher.is_dayz_running.return_value = True
        handler._steam_integration_service = steam
        handler._launcher_controller = launcher

        with patch(
            "gui.main.main_window_operations.acf_management_handler.DialogFactory.warning"
        ) as mock_warning:
            assert handler._steam_running_decision(MagicMock()) == "abort"

        mock_warning.assert_called_once()
        steam.shutdown_steam_client.assert_not_called()

    def test_steam_running_user_declines(self, acf_handler: Any) -> None:
        """Declining to close Steam aborts the removal."""
        handler, _, _ = acf_handler
        steam = MagicMock()
        steam.is_steam_running = AsyncMock(return_value=True)
        launcher = MagicMock()
        launcher.is_dayz_running.return_value = False
        handler._steam_integration_service = steam
        handler._launcher_controller = launcher

        with patch(
            "gui.main.main_window_operations.acf_management_handler.DialogFactory.question",
            return_value=QMessageBox.StandardButton.No,
        ):
            assert handler._steam_running_decision(MagicMock()) == "abort"

    @pytest.mark.asyncio
    async def test_steam_running_user_accepts_closes_steam(
        self, acf_handler: Any
    ) -> None:
        """Accepting closes Steam and the removal proceeds."""
        handler, _, _ = acf_handler
        steam = MagicMock()
        steam.is_steam_running = AsyncMock(return_value=True)
        steam.shutdown_steam_client = AsyncMock(return_value=True)
        launcher = MagicMock()
        launcher.is_dayz_running.return_value = False
        handler._steam_integration_service = steam
        handler._launcher_controller = launcher
        state = AcfRemovalState(handler, MagicMock(), "1559212036")

        handler._async_runtime.submit_coroutine.side_effect = [
            _immediate_future(False),  # DayZ check: not running
            _immediate_future(True),  # Steam shutdown: stopped
            _immediate_future((True, True, None)),  # direct delete
        ]
        with (
            patch(
                "gui.main.main_window_operations.acf_management_handler.DialogFactory.question",
                return_value=QMessageBox.StandardButton.Yes,
            ),
            patch(
                "gui.main.main_window_operations.acf_management_handler.DialogFactory.information"
            ),
            patch(
                "gui.main.main_window_operations.acf_management_handler.DialogFactory.warning"
            ),
        ):
            assert handler._steam_running_decision(MagicMock()) == "shutdown"
            state._on_steam_state(True)

        shutdown_factory = handler._async_runtime.submit_coroutine.call_args_list[1][0][
            0
        ]
        await shutdown_factory()
        steam.shutdown_steam_client.assert_awaited_once()

    def test_steam_fails_to_stop_blocks(self, acf_handler: Any) -> None:
        """Steam still running after the request: the removal is blocked."""
        handler, _, _ = acf_handler
        steam = MagicMock()
        steam.is_steam_running = AsyncMock(return_value=True)
        steam.shutdown_steam_client = AsyncMock(return_value=False)
        launcher = MagicMock()
        launcher.is_dayz_running.return_value = False
        handler._steam_integration_service = steam
        handler._launcher_controller = launcher
        # Mirror production: the remove_acf lock is held while the state runs.
        handler._mod_lock_service.acquire_operation_lock("remove_acf")
        state = AcfRemovalState(handler, MagicMock(), "1559212036")

        handler._async_runtime.submit_coroutine.return_value = _immediate_future(False)
        with (
            patch(
                "gui.main.main_window_operations.acf_management_handler.DialogFactory.question",
                return_value=QMessageBox.StandardButton.Yes,
            ),
            patch(
                "gui.main.main_window_operations.acf_management_handler.DialogFactory.warning"
            ) as mock_warning,
        ):
            state._on_steam_state(True)

        mock_warning.assert_called_once()
        handler._mod_lock_service.release_operation_lock.assert_called_with(
            "remove_acf"
        )


class TestRemoveAcfIncompleteDeletion:
    """A partial removal must not leave the ACF entry orphaned.

    Regression: 'Remove ACF Entry' returned as soon as the facade reported a
    missing folder, so the ACF entry was never removed and the mod stayed
    subscribed in Steam.
    """

    def test_acf_entry_removed_when_folder_missing(
        self, acf_handler: Any, tmp_path: Any
    ) -> None:
        handler, messages, _ = acf_handler
        handler._mod_lock_service.acquire_operation_lock.return_value = True
        handler._mod_business_logic_service = MagicMock(
            is_mod_required_by_favorites=MagicMock(return_value=False),
        )
        handler._mod_metadata_provider = MagicMock(
            get_mod_name=MagicMock(return_value="Mod"),
        )
        mock_acf_manager = MagicMock()
        mock_acf_manager.app_id = "221100"
        mock_acf_manager.remove_mods_from_acf_only.return_value = True
        mock_acf_manager.delete_mod_folder_with_retry.return_value = False
        handler._acf_manager = mock_acf_manager
        handler._steam_integration_service = MagicMock()

        handler._async_runtime.submit_coroutine.side_effect = [
            _immediate_future(False),
            _immediate_future("Mod"),
            _immediate_future(None),
            _immediate_future(False),
            _immediate_future((True, False, None)),
        ]

        with (
            patch(
                "gui.main.main_window_operations.acf_management_handler.TextInputDialog.get_text_value",
                return_value=("1559212036", True),
            ),
            patch(
                "gui.main.main_window_operations.acf_management_handler.DialogFactory.question",
                return_value=QMessageBox.StandardButton.Yes,
            ),
            patch(
                "gui.main.main_window_operations.acf_management_handler.DialogFactory.information"
            ),
            patch(
                "gui.main.main_window_operations.acf_management_handler.DialogFactory.warning"
            ),
        ):
            handler.on_remove_acf_entry_clicked(parent=MagicMock())

        # L'entree ACF a ete supprimee malgre l'absence de dossier
        assert any("Removed mod 1559212036 from ACF" in m for m in messages)


class TestRemoveAcfConfirmationText:
    """The removal dialog must not promise a backup that does not happen."""

    def test_notice_states_no_mod_backup(self, acf_handler: Any) -> None:
        """Only the ACF file is backed up, never the mod itself."""
        handler, _, _ = acf_handler

        notice = handler._remove_deletion_notice()

        assert "No backup of the mod is kept" in notice
        assert "re-downloadable from Steam Workshop" in notice
        assert "Only the ACF entry is removed" in notice

    def test_dialog_shows_no_backup_wording(self, acf_handler: Any) -> None:
        """The confirmation dialog contains the accurate notice."""
        handler, _, _ = acf_handler
        handler._theme_manager = MagicMock()
        handler._preferences_controller = MagicMock()

        with patch(
            "gui.main.main_window_operations.acf_management_handler.DialogFactory.question",
            return_value=QMessageBox.StandardButton.No,
        ) as mock_question:
            handler._remove_confirm(MagicMock(), "1940425039", "DayZCasinoV2", False)

        message = mock_question.call_args[0][4]
        assert "No backup of the mod is kept" in message
        assert "A backup will be created" not in message

    def test_required_dialog_shows_no_backup_wording(self, acf_handler: Any) -> None:
        """The required-mod warning also states there is no mod backup."""
        handler, _, _ = acf_handler
        handler._theme_manager = MagicMock()
        handler._preferences_controller = MagicMock()

        with patch(
            "gui.main.main_window_operations.acf_management_handler.DialogFactory.question",
            return_value=QMessageBox.StandardButton.No,
        ) as mock_question:
            handler._remove_confirm(MagicMock(), "1940425039", "DayZCasinoV2", True)

        message = mock_question.call_args[0][4]
        assert "No backup of the mod is kept" in message
        assert "REQUIRED by your favorite servers" in message
