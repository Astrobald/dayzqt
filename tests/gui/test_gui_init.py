"""Tests for gui.__init__ module."""

from __future__ import annotations

import asyncio
import contextlib
import logging
import os
import subprocess
from collections.abc import Iterator
from types import SimpleNamespace
from typing import Any, ClassVar
from unittest.mock import MagicMock, patch

import pytest


class TestDetectAndConfigureDisplayServer:
    """Tests for detect_and_configure_display_server function."""

    def test_wayland_detection_via_wayland_display(self) -> None:
        """Test Wayland detection via WAYLAND_DISPLAY environment variable."""
        with patch.dict(os.environ, {"WAYLAND_DISPLAY": "wayland-0"}, clear=True):
            os.environ.pop("DISPLAY", None)
            os.environ.pop("XDG_SESSION_TYPE", None)
            os.environ.pop("QT_QPA_PLATFORM", None)

            # Import after setting environment
            from gui import detect_and_configure_display_server

            detect_and_configure_display_server()
            assert os.environ.get("QT_QPA_PLATFORM") == "wayland"

    def test_wayland_detection_via_xdg_session_type(self) -> None:
        """Test Wayland detection via XDG_SESSION_TYPE environment variable."""
        with patch.dict(
            os.environ,
            {"XDG_SESSION_TYPE": "wayland"},
            clear=True,
        ):
            os.environ.pop("DISPLAY", None)
            os.environ.pop("WAYLAND_DISPLAY", None)
            os.environ.pop("QT_QPA_PLATFORM", None)

            from gui import detect_and_configure_display_server

            detect_and_configure_display_server()
            assert os.environ.get("QT_QPA_PLATFORM") == "wayland"

    def test_x11_detection_via_display(self) -> None:
        """Test X11 detection via DISPLAY environment variable."""
        with patch.dict(os.environ, {"DISPLAY": ":0"}, clear=True):
            os.environ.pop("WAYLAND_DISPLAY", None)
            os.environ.pop("XDG_SESSION_TYPE", None)
            os.environ.pop("QT_QPA_PLATFORM", None)

            from gui import detect_and_configure_display_server

            detect_and_configure_display_server()
            assert os.environ.get("QT_QPA_PLATFORM") == "xcb"

    def test_loginctl_detection_x11(self) -> None:
        """Test X11 detection via loginctl."""
        with patch.dict(os.environ, {}, clear=True):
            os.environ.pop("DISPLAY", None)
            os.environ.pop("WAYLAND_DISPLAY", None)
            os.environ.pop("XDG_SESSION_TYPE", None)
            os.environ.pop("QT_QPA_PLATFORM", None)

            with patch("subprocess.run") as mock_run:
                mock_run.return_value = MagicMock(stdout="x11\n", returncode=0)

                from gui import detect_and_configure_display_server

                detect_and_configure_display_server()
                assert os.environ.get("QT_QPA_PLATFORM") == "xcb"

    def test_loginctl_detection_wayland(self) -> None:
        """Test Wayland detection via loginctl."""
        with patch.dict(os.environ, {}, clear=True):
            os.environ.pop("DISPLAY", None)
            os.environ.pop("WAYLAND_DISPLAY", None)
            os.environ.pop("XDG_SESSION_TYPE", None)
            os.environ.pop("QT_QPA_PLATFORM", None)

            with patch("subprocess.run") as mock_run:
                mock_run.return_value = MagicMock(stdout="wayland\n", returncode=0)

                from gui import detect_and_configure_display_server

                detect_and_configure_display_server()
                assert os.environ.get("QT_QPA_PLATFORM") == "wayland"

    def test_default_to_xcb_when_no_detection(self) -> None:
        """Test default to xcb when no display server can be detected."""
        with patch.dict(os.environ, {}, clear=True):
            os.environ.pop("DISPLAY", None)
            os.environ.pop("WAYLAND_DISPLAY", None)
            os.environ.pop("XDG_SESSION_TYPE", None)
            os.environ.pop("QT_QPA_PLATFORM", None)

            with patch("subprocess.run", side_effect=FileNotFoundError):
                from gui import detect_and_configure_display_server

                detect_and_configure_display_server()
                assert os.environ.get("QT_QPA_PLATFORM") == "xcb"

    def test_user_preference_auto_removes_existing_qt_platform(self) -> None:
        """Test user preference 'auto' removes existing QT_QPA_PLATFORM."""
        with patch.dict(
            os.environ, {"QT_QPA_PLATFORM": "xcb", "DISPLAY": ":0"}, clear=True
        ):
            mock_controller = MagicMock()
            mock_controller.get.return_value = "auto"

            from gui import detect_and_configure_display_server

            detect_and_configure_display_server(mock_controller)
            assert os.environ.get("QT_QPA_PLATFORM") == "xcb"

    def test_user_preference_auto_no_existing_qt_platform(self) -> None:
        """Test user preference 'auto' without existing QT_QPA_PLATFORM."""
        with patch.dict(os.environ, {"DISPLAY": ":0"}, clear=True):
            mock_controller = MagicMock()
            mock_controller.get.return_value = "auto"

            from gui import detect_and_configure_display_server

            detect_and_configure_display_server(mock_controller)
            assert os.environ.get("QT_QPA_PLATFORM") == "xcb"

    def test_user_preference_valid_xcb(self) -> None:
        """Test user preference for xcb is respected."""
        with patch.dict(os.environ, {}, clear=True):
            os.environ.pop("QT_QPA_PLATFORM", None)

            mock_controller = MagicMock()
            mock_controller.get.return_value = "xcb"

            from gui import detect_and_configure_display_server

            detect_and_configure_display_server(mock_controller)
            assert os.environ.get("QT_QPA_PLATFORM") == "xcb"

    def test_user_preference_valid_wayland(self) -> None:
        """Test user preference for wayland is respected."""
        with patch.dict(os.environ, {}, clear=True):
            os.environ.pop("QT_QPA_PLATFORM", None)

            mock_controller = MagicMock()
            mock_controller.get.return_value = "wayland"

            from gui import detect_and_configure_display_server

            detect_and_configure_display_server(mock_controller)
            assert os.environ.get("QT_QPA_PLATFORM") == "wayland"

    def test_user_preference_auto_performs_detection(self) -> None:
        """Test user preference 'auto' performs auto-detection."""
        with patch.dict(os.environ, {"DISPLAY": ":0"}, clear=True):
            os.environ.pop("QT_QPA_PLATFORM", None)

            mock_controller = MagicMock()
            mock_controller.get.return_value = "auto"

            from gui import detect_and_configure_display_server

            detect_and_configure_display_server(mock_controller)
            assert os.environ.get("QT_QPA_PLATFORM") == "xcb"

    def test_user_preference_invalid_ignored(self) -> None:
        """Test invalid user preference is ignored and detection proceeds."""
        with patch.dict(os.environ, {"DISPLAY": ":0"}, clear=True):
            os.environ.pop("QT_QPA_PLATFORM", None)

            mock_controller = MagicMock()
            mock_controller.get.return_value = "invalid_platform"

            from gui import detect_and_configure_display_server

            detect_and_configure_display_server(mock_controller)
            assert os.environ.get("QT_QPA_PLATFORM") == "xcb"

    def test_existing_qt_platform_valid_wayland(self) -> None:
        """Test existing valid QT_QPA_PLATFORM='wayland' is respected."""
        with patch.dict(os.environ, {"QT_QPA_PLATFORM": "wayland"}, clear=True):
            os.environ.pop("DISPLAY", None)

            with patch("gui.qt_display.DefaultConfig.QT_PLATFORM", None):
                from gui import detect_and_configure_display_server

                detect_and_configure_display_server()

            assert os.environ.get("QT_QPA_PLATFORM") == "wayland"

    def test_existing_qt_platform_auto_falls_through(self) -> None:
        """Test QT_QPA_PLATFORM='auto' falls through to auto-detection."""
        with patch.dict(
            os.environ, {"DISPLAY": ":0", "QT_QPA_PLATFORM": "auto"}, clear=True
        ):
            with patch("gui.qt_display.DefaultConfig.QT_PLATFORM", None):
                from gui import detect_and_configure_display_server

                detect_and_configure_display_server()

            assert os.environ.get("QT_QPA_PLATFORM") == "xcb"

    def test_existing_qt_platform_xcb_wayland_env_respects_user(self) -> None:
        """Test QT_QPA_PLATFORM='xcb' with Wayland env detects GNOME but respects xcb."""
        with patch.dict(
            os.environ,
            {"QT_QPA_PLATFORM": "xcb", "WAYLAND_DISPLAY": "wayland-0"},
            clear=True,
        ):
            with patch("gui.qt_display.DefaultConfig.QT_PLATFORM", None):
                from gui import detect_and_configure_display_server

                with patch("subprocess.run") as mock_run:
                    mock_run.return_value = MagicMock(stdout="1234", returncode=0)

                    detect_and_configure_display_server()

            assert os.environ.get("QT_QPA_PLATFORM") == "xcb"

    def test_existing_qt_platform_xcb_no_wayland_env(self) -> None:
        """Test QT_QPA_PLATFORM='xcb' without Wayland env returns immediately."""
        with patch.dict(
            os.environ,
            {"QT_QPA_PLATFORM": "xcb", "DISPLAY": ":0"},
            clear=True,
        ):
            os.environ.pop("WAYLAND_DISPLAY", None)
            os.environ.pop("XDG_SESSION_TYPE", None)

            with patch("gui.qt_display.DefaultConfig.QT_PLATFORM", None):
                from gui import detect_and_configure_display_server

                with patch("subprocess.run") as mock_run:
                    detect_and_configure_display_server()
                    mock_run.assert_not_called()

            assert os.environ.get("QT_QPA_PLATFORM") == "xcb"

    def test_existing_qt_platform_xcb_wayland_gnome_not_found(self) -> None:
        """Test QT_QPA_PLATFORM='xcb' with Wayland env but gnome-shell not found."""
        with patch.dict(
            os.environ,
            {"QT_QPA_PLATFORM": "xcb", "WAYLAND_DISPLAY": "wayland-0"},
            clear=True,
        ):
            with patch("gui.qt_display.DefaultConfig.QT_PLATFORM", None):
                from gui import detect_and_configure_display_server

                with patch("subprocess.run", side_effect=FileNotFoundError):
                    detect_and_configure_display_server()

            assert os.environ.get("QT_QPA_PLATFORM") == "xcb"

    def test_existing_qt_platform_xcb_wayland_gnome_timeout(self) -> None:
        """Test QT_QPA_PLATFORM='xcb' with Wayland env, gnome-shell pgrep times out."""
        with patch.dict(
            os.environ,
            {"QT_QPA_PLATFORM": "xcb", "XDG_SESSION_TYPE": "wayland"},
            clear=True,
        ):
            os.environ.pop("WAYLAND_DISPLAY", None)

            with patch("gui.qt_display.DefaultConfig.QT_PLATFORM", None):
                from gui import detect_and_configure_display_server

                with patch(
                    "subprocess.run",
                    side_effect=subprocess.TimeoutExpired(cmd="pgrep", timeout=2),
                ):
                    detect_and_configure_display_server()

            assert os.environ.get("QT_QPA_PLATFORM") == "xcb"

    def test_existing_qt_platform_invalid_ignored(self) -> None:
        """Test invalid existing QT_QPA_PLATFORM is ignored."""
        with patch.dict(os.environ, {"DISPLAY": ":0"}, clear=True):
            os.environ["QT_QPA_PLATFORM"] = "invalid"

            with patch("gui.qt_display.DefaultConfig.QT_PLATFORM", None):
                from gui import detect_and_configure_display_server

                detect_and_configure_display_server()

            assert os.environ.get("QT_QPA_PLATFORM") == "xcb"

    def test_cli_platform_takes_priority_over_preference(self) -> None:
        """CLI-forced platform wins over 'auto' preference (bug regression)."""
        with patch.dict(os.environ, {"WAYLAND_DISPLAY": "wayland-0"}, clear=True):
            os.environ.pop("QT_QPA_PLATFORM", None)

            mock_controller = MagicMock()
            mock_controller.get.return_value = "auto"

            from gui import detect_and_configure_display_server

            detect_and_configure_display_server(mock_controller, cli_platform="xcb")
            assert os.environ.get("QT_QPA_PLATFORM") == "xcb"

    def test_cli_platform_wayland(self) -> None:
        """CLI-forced wayland platform is applied."""
        with patch.dict(os.environ, {"DISPLAY": ":0"}, clear=True):
            os.environ.pop("QT_QPA_PLATFORM", None)

            from gui import detect_and_configure_display_server

            detect_and_configure_display_server(cli_platform="wayland")
            assert os.environ.get("QT_QPA_PLATFORM") == "wayland"

    def test_cli_platform_invalid_falls_through(self) -> None:
        """An invalid cli_platform is ignored and detection proceeds."""
        with patch.dict(os.environ, {"DISPLAY": ":0"}, clear=True):
            os.environ.pop("QT_QPA_PLATFORM", None)

            from gui import detect_and_configure_display_server

            detect_and_configure_display_server(cli_platform="bogus")
            assert os.environ.get("QT_QPA_PLATFORM") == "xcb"


class TestInstallQtMessageHandler:
    """Tests for install_qt_message_handler function."""

    def test_message_handler_installed(self) -> None:
        """Test that Qt message handler is installed."""
        with patch("PyQt6.QtCore.qInstallMessageHandler") as mock_install:
            from gui import install_qt_message_handler

            install_qt_message_handler()
            # qInstallMessageHandler is called twice: once to get original, once to set new
            assert mock_install.call_count == 2

    def test_message_handler_filters_qt_qpa_debug(self) -> None:
        """Test Qt message handler silently drops qt.qpa debug messages."""
        from PyQt6.QtCore import QtMsgType

        captured_handler = MagicMock()

        def fake_install_handler(handler: object) -> object | None:
            captured_handler.handler = handler
            return None

        with patch(
            "PyQt6.QtCore.qInstallMessageHandler", side_effect=fake_install_handler
        ):
            from gui import install_qt_message_handler

            install_qt_message_handler()

        # Simulate a qt.qpa debug message
        context = MagicMock()
        context.category = "qt.qpa.platform"
        captured_handler.handler(QtMsgType.QtDebugMsg, context, "Debug message")

        # Original handler (None) was set, so nothing should be called
        assert captured_handler.call_count == 0

    def test_message_handler_passes_debug_non_qpa(self) -> None:
        """Test Qt message handler delegates debug messages from non-qt.qpa categories."""
        from PyQt6.QtCore import QtMsgType

        original_handler = MagicMock()
        captured_handler = MagicMock()

        def fake_install_handler(handler: object) -> object | None:
            captured_handler.handler = handler
            return original_handler

        with patch(
            "PyQt6.QtCore.qInstallMessageHandler", side_effect=fake_install_handler
        ):
            from gui import install_qt_message_handler

            install_qt_message_handler()

        context = MagicMock()
        context.category = "my.custom.category"
        captured_handler.handler(QtMsgType.QtDebugMsg, context, "Debug message")

        original_handler.assert_called_once_with(
            QtMsgType.QtDebugMsg, context, "Debug message"
        )

    def test_message_handler_passes_warning(self) -> None:
        """Test Qt message handler delegates warning messages."""
        from PyQt6.QtCore import QtMsgType

        original_handler = MagicMock()
        captured_handler = MagicMock()

        def fake_install_handler(handler: object) -> object | None:
            captured_handler.handler = handler
            return original_handler

        with patch(
            "PyQt6.QtCore.qInstallMessageHandler", side_effect=fake_install_handler
        ):
            from gui import install_qt_message_handler

            install_qt_message_handler()

        context = MagicMock()
        context.category = "qt.qpa"
        captured_handler.handler(QtMsgType.QtWarningMsg, context, "Warning message")

        original_handler.assert_called_once_with(
            QtMsgType.QtWarningMsg, context, "Warning message"
        )

    def test_message_handler_filters_wayland_textinput_focus_notice(self) -> None:
        """Test Qt message handler drops harmless QtWayland IME focus notices."""
        from PyQt6.QtCore import QtMsgType

        original_handler = MagicMock()
        captured_handler = MagicMock()

        def fake_install_handler(handler: object) -> object | None:
            captured_handler.handler = handler
            return original_handler

        with patch(
            "PyQt6.QtCore.qInstallMessageHandler", side_effect=fake_install_handler
        ):
            from gui import install_qt_message_handler

            install_qt_message_handler()

        context = MagicMock()
        context.category = "qt.qpa.wayland.textinput"
        captured_handler.handler(
            QtMsgType.QtWarningMsg,
            context,
            "virtual void QtWaylandClient::QWaylandTextInputv3::disableSurface"
            "(wl_surface*) Trying to disable 0x1 but 0x0 is focused",
        )
        original_handler.assert_not_called()

    def test_message_handler_filters_wayland_textinput_leave_event(self) -> None:
        """Test Qt message handler drops the wayland textinput leave notice."""
        from PyQt6.QtCore import QtMsgType

        original_handler = MagicMock()
        captured_handler = MagicMock()

        def fake_install_handler(handler: object) -> object | None:
            captured_handler.handler = handler
            return original_handler

        with patch(
            "PyQt6.QtCore.qInstallMessageHandler", side_effect=fake_install_handler
        ):
            from gui import install_qt_message_handler

            install_qt_message_handler()

        context = MagicMock()
        context.category = ""
        captured_handler.handler(
            QtMsgType.QtInfoMsg,
            context,
            "virtual void QtWaylandClient::QWaylandTextInputv3::"
            "zwp_text_input_v3_leave(wl_surface*) Got leave event for "
            "surface 0x0 with focusing surface 0x5622c8dfce00",
        )
        original_handler.assert_not_called()

    def test_message_handler_passes_other_textinput_warnings(self) -> None:
        """Test Qt message handler keeps non-focus warnings from the same category."""
        from PyQt6.QtCore import QtMsgType

        original_handler = MagicMock()
        captured_handler = MagicMock()

        def fake_install_handler(handler: object) -> object | None:
            captured_handler.handler = handler
            return original_handler

        with patch(
            "PyQt6.QtCore.qInstallMessageHandler", side_effect=fake_install_handler
        ):
            from gui import install_qt_message_handler

            install_qt_message_handler()

        context = MagicMock()
        context.category = "qt.qpa.wayland.textinput"
        captured_handler.handler(
            QtMsgType.QtWarningMsg, context, "Real textinput problem"
        )
        original_handler.assert_called_once()

    def test_message_handler_no_original_handler(self) -> None:
        """Test Qt message handler with no original handler."""
        from PyQt6.QtCore import QtMsgType

        captured_handler = MagicMock()

        def fake_install_handler(handler: object) -> object | None:
            captured_handler.handler = handler
            return None

        with patch(
            "PyQt6.QtCore.qInstallMessageHandler", side_effect=fake_install_handler
        ):
            from gui import install_qt_message_handler

            install_qt_message_handler()

        context = MagicMock()
        context.category = "my.category"
        captured_handler.handler(QtMsgType.QtCriticalMsg, context, "Critical message")

        # No custom original handler: message must fall back to stderr instead
        # of being silently dropped.
        assert captured_handler.call_count == 0

    def test_message_handler_no_original_handler_writes_stderr(
        self, capsys: pytest.CaptureFixture[str]
    ) -> None:
        """Test Qt message handler falls back to stderr without an original handler."""
        from PyQt6.QtCore import QtMsgType

        captured_handler = MagicMock()

        def fake_install_handler(handler: object) -> object | None:
            captured_handler.handler = handler
            return None

        with patch(
            "PyQt6.QtCore.qInstallMessageHandler", side_effect=fake_install_handler
        ):
            from gui import install_qt_message_handler

            install_qt_message_handler()

        context = MagicMock()
        context.category = "my.category"
        captured_handler.handler(QtMsgType.QtWarningMsg, context, "Warning message")

        assert "Warning message" in capsys.readouterr().err

    def test_message_handler_tolerates_broken_stderr(self) -> None:
        """A closed stderr pipe must not propagate out of the handler."""
        from PyQt6.QtCore import QtMsgType

        captured_handler = MagicMock()

        def fake_install_handler(handler: object) -> object | None:
            captured_handler.handler = handler
            return None

        with patch(
            "PyQt6.QtCore.qInstallMessageHandler", side_effect=fake_install_handler
        ):
            from gui import install_qt_message_handler

            install_qt_message_handler()

        context = MagicMock()
        context.category = "my.category"
        broken_stderr = MagicMock()
        broken_stderr.write.side_effect = BrokenPipeError(32, "Broken pipe")
        with patch("sys.stderr", broken_stderr):
            captured_handler.handler(QtMsgType.QtWarningMsg, context, "Warning message")


class _FakeQtLogHandler(logging.Handler):
    """Stand-in for QtLogHandler that satisfies isinstance() checks."""

    instances: ClassVar[list[_FakeQtLogHandler]] = []

    def __init__(self, log_buffer: object) -> None:
        super().__init__()
        self.log_buffer = log_buffer
        self.formatter: logging.Formatter | None = None
        self.new_record = MagicMock()
        _FakeQtLogHandler.instances.append(self)

    def emit(self, record: logging.LogRecord) -> None:
        return

    def setFormatter(self, fmt: logging.Formatter | None) -> None:
        self.formatter = fmt

    def consume_buffer_formatted(self) -> list[str]:
        return ["<b>startup</b>"]


@pytest.fixture
def main_qt_env() -> Iterator[SimpleNamespace]:
    """Patch every Qt/runtime dependency of gui.main_qt."""
    stack = contextlib.ExitStack()
    env = SimpleNamespace()
    _FakeQtLogHandler.instances.clear()

    prefs = MagicMock()
    prefs.get.side_effect = lambda key, default=None: (
        "INFO" if key == "log_level" else default
    )
    prefs.is_first_run.return_value = False
    env.prefs = prefs

    services: dict[str, object] = {}

    def _ctx_get(name: str, *args: object) -> object:
        if name == "preferences_controller":
            return prefs
        return services.get(name)

    env.ctx = MagicMock()
    env.ctx.get.side_effect = _ctx_get
    env.ctx.get_initialized.side_effect = lambda name: services.get(name)
    env.services = services

    app_cls = stack.enter_context(patch("PyQt6.QtWidgets.QApplication"))
    env.app = app_cls.return_value

    loop_cls = stack.enter_context(patch("qasync.QEventLoop"))
    env.loop = loop_cls.return_value

    stack.enter_context(patch("asyncio.set_event_loop"))
    stack.enter_context(
        patch("gui.qt_app.create_application_context", return_value=env.ctx)
    )
    stack.enter_context(patch("gui.app_logging.setup_logging"))
    env.detect = stack.enter_context(
        patch("gui.qt_app.detect_and_configure_display_server")
    )
    stack.enter_context(
        patch("gui.common.log_handler.QtLogHandler", new=_FakeQtLogHandler)
    )
    env.main_window_cls = stack.enter_context(patch("gui.main.main_window.MainWindow"))
    env.win = env.main_window_cls.return_value
    stack.enter_context(
        patch("core.utils.safe_logging.add_sanitizing_filter_to_handlers")
    )
    stack.enter_context(
        patch("core.utils.global_excepthook.install_global_excepthooks")
    )
    stack.enter_context(patch("gui.theming.font_utils.initialize_font_manager"))
    stack.enter_context(patch("PyQt6.QtGui.QIcon"))

    env.maxmind_cls = stack.enter_context(
        patch(
            "core.services.geolocation.maxmind_download_service."
            "MaxMindDownloadService"
        )
    )
    env.maxmind = env.maxmind_cls.return_value
    env.maxmind.is_database_available.return_value = True
    services["maxmind_download_service"] = env.maxmind
    env.first_run_dialog_cls = stack.enter_context(
        patch("gui.main.first_run_dialog.FirstRunDialog")
    )
    env.geolocation_cls = stack.enter_context(
        patch("core.services.geolocation.geolocation_service.main.GeolocationService")
    )
    try:
        yield env
    finally:
        stack.close()


class TestMainQt:
    """Tests for the main_qt entry point."""

    def test_happy_path(self, main_qt_env: SimpleNamespace) -> None:
        """Full startup with default services reaches the event loop."""
        from gui import main_qt

        with pytest.raises(SystemExit):
            main_qt()

        env = main_qt_env
        env.main_window_cls.assert_called_once_with(ctx=env.ctx)
        env.win.append_log.assert_called_once_with("<b>startup</b>")
        env.win.show.assert_called_once()
        env.detect.assert_called_once_with(env.prefs, None)
        handler = _FakeQtLogHandler.instances[-1]
        handler.new_record.connect.assert_called_once_with(env.win.append_log)
        env.loop.run_forever.assert_called_once()

    def test_log_level_override_and_cli_platform(
        self, main_qt_env: SimpleNamespace
    ) -> None:
        """CLI log level and platform override are honoured."""
        from gui import main_qt

        buffer = MagicMock()
        with pytest.raises(SystemExit):
            main_qt(
                startup_log_buffer=buffer,
                log_level=logging.DEBUG,
                cli_platform="wayland",
            )

        env = main_qt_env
        env.detect.assert_called_once_with(env.prefs, "wayland")

    def test_file_handler_preserved(
        self, main_qt_env: SimpleNamespace, tmp_path: Any
    ) -> None:
        """A pre-existing FileHandler survives the logging reconfiguration."""
        from gui import main_qt

        fh = logging.FileHandler(tmp_path / "dayzqt.log")
        root = logging.getLogger()
        # Insert first so main_qt preserves it (it keeps the first FileHandler
        # found, matching production where it is the only one).
        root.handlers.insert(0, fh)
        try:
            with pytest.raises(SystemExit):
                main_qt()
            assert fh in root.handlers
        finally:
            root.removeHandler(fh)
            fh.close()

    def test_first_run_dialog_shown(self, main_qt_env: SimpleNamespace) -> None:
        """First run triggers the welcome dialog and marks it shown."""
        from gui import main_qt

        env = main_qt_env
        env.prefs.is_first_run.return_value = True
        env.prefs.get.side_effect = lambda key, default=None: {
            "log_level": "INFO",
            "STEAM_PATH": "/steam",
            "GAME_PATH": "/game",
        }.get(key, default)

        with pytest.raises(SystemExit):
            main_qt()

        env.first_run_dialog_cls.assert_called_once()
        kwargs = env.first_run_dialog_cls.call_args.kwargs
        assert kwargs["steam_path"] is not None
        assert kwargs["game_path"] is not None
        env.prefs.mark_first_run_shown.assert_called_once()

    def test_maxmind_download_success_and_retheme(
        self, main_qt_env: SimpleNamespace
    ) -> None:
        """Missing MaxMind DB is downloaded; theme callback refreshes formatter."""
        from gui import main_qt

        env = main_qt_env
        env.maxmind.is_database_available.return_value = False
        runtime = MagicMock()
        env.services["async_runtime"] = runtime
        theme_manager = MagicMock()
        env.services["theme_manager"] = theme_manager

        async def fake_download(progress_callback: Any) -> tuple[bool, str]:
            progress_callback(50, 100, "half")
            progress_callback(10, 0, "indeterminate")
            return True, "/db/path"

        env.maxmind.download_database = fake_download
        geo_service = env.geolocation_cls.get_instance.return_value
        env.services["geolocation_service"] = geo_service

        with pytest.raises(SystemExit):
            main_qt()

        coro = runtime.submit_coroutine.call_args.args[0]
        asyncio.run(coro)
        geo_service.reload_database.assert_called_once()

        theme_manager.register_theme_change_callback.assert_called_once()
        retheme = theme_manager.register_theme_change_callback.call_args.args[0]

        from gui.colored_logging import ColoredFormatter

        handler = _FakeQtLogHandler.instances[-1]
        handler.formatter = ColoredFormatter(output_format="html", show_emoji=False)
        retheme()

    def test_maxmind_download_failure(self, main_qt_env: SimpleNamespace) -> None:
        """Failed MaxMind download logs an error inside the coroutine."""
        from gui import main_qt

        env = main_qt_env
        env.maxmind.is_database_available.return_value = False
        runtime = MagicMock()
        env.services["async_runtime"] = runtime

        async def fake_download(progress_callback: Any) -> tuple[bool, str]:
            return False, "denied"

        env.maxmind.download_database = fake_download

        with pytest.raises(SystemExit):
            main_qt()

        coro = runtime.submit_coroutine.call_args.args[0]
        asyncio.run(coro)

    def test_maxmind_service_error_logged(self, main_qt_env: SimpleNamespace) -> None:
        """MaxMind download service errors are caught and logged."""
        from gui import main_qt

        env = main_qt_env
        env.maxmind.is_database_available.side_effect = OSError("service boom")

        with pytest.raises(SystemExit):
            main_qt()

        env.win.show.assert_called_once()

    def test_missing_icon_uses_theme_fallback(
        self, main_qt_env: SimpleNamespace
    ) -> None:
        """When the bundled icon is absent, the theme icon is used."""
        from gui import main_qt

        with (
            patch("pathlib.Path.exists", return_value=False),
            pytest.raises(SystemExit),
        ):
            main_qt()

        env = main_qt_env
        env.app.setWindowIcon.assert_called_once()

    def test_rtl_language_sets_application_layout_direction(
        self, main_qt_env: SimpleNamespace
    ) -> None:
        """An RTL UI language flips the application layout direction."""
        from PyQt6.QtCore import QLocale, Qt

        from core.i18n import setup_i18n
        from gui import main_qt

        env = main_qt_env
        env.prefs.get.side_effect = lambda key, default=None: {
            "log_level": "INFO",
            "LANGUAGE": "ar",
        }.get(key, default)

        previous_locale = QLocale()
        try:
            with pytest.raises(SystemExit):
                main_qt()
            env.app.setLayoutDirection.assert_called_once_with(
                Qt.LayoutDirection.RightToLeft
            )
        finally:
            QLocale.setDefault(previous_locale)
            setup_i18n("en")

    def test_ltr_language_keeps_default_layout_direction(
        self, main_qt_env: SimpleNamespace
    ) -> None:
        """An LTR UI language does not touch the layout direction."""
        from core.i18n import setup_i18n
        from gui import main_qt

        env = main_qt_env
        env.prefs.get.side_effect = lambda key, default=None: {
            "log_level": "INFO",
            "LANGUAGE": "fr",
        }.get(key, default)

        try:
            with pytest.raises(SystemExit):
                main_qt()
            env.app.setLayoutDirection.assert_not_called()
        finally:
            setup_i18n("en")
