from collections.abc import Callable
from typing import Any
from unittest.mock import MagicMock, Mock

import pytest
from PyQt6.QtWidgets import QApplication, QDialog

from core.interfaces.infrastructure_interfaces import IPreferencesController
from gui.main import SettingsWindow
from gui.theme.colors import build_palette, current_palette, install_palette
from gui.theming.theme_manager import ThemeManager
from tests.mock_factories import make_service_mock


@pytest.fixture
def mock_preferences_controller() -> MagicMock:
    """Mocks IPreferencesController for SettingsWindow testing."""
    mock_service = make_service_mock(IPreferencesController)

    def get_side_effect(key: str, default: Any = None) -> Any:
        # Return the mock values or the default if key not found
        mock_values = {
            "PLAYER_NAME": "TestPlayer",
            "BATTLEMETRICS_API_KEY": "TEST_BM_KEY",
            "STEAM_API_KEY": "TEST_STEAM_KEY",
            "USE_GEOIP_API": False,
            # Use relative paths for security
            "STEAM_PATH": "~/.steam/steam",
            "STEAMAPPS_PATH": "~/.steam/steam/steamapps",
            # Network settings
            "SERVER_SOURCE": "steam_api",
            "SERVER_PAGE_SIZE": 50,
            "SERVER_MAX_PAGES": 200,
            "STEAM_EXCLUDE_EMPTY": False,
            "STEAM_SECURE_ONLY": True,
            "BATTLEMETRICS_MAX_SERVERS": 1000,
            "BATTLEMETRICS_EXCLUDE_OFFLINE": False,
            "BATTLEMETRICS_SORT_BY": "rank",
            "BATTLEMETRICS_REGION": "",
            "A2S_MAX_RETRIES": 1,
            # Cache settings
            "SERVER_INFO_CACHE_TTL": 30,
            # Geolocation settings
            "USER_LATITUDE": "",
            "USER_LONGITUDE": "",
            "USE_ONLINE_GEOLOCATION": False,
            "USE_ENHANCED_GEOLOCATION": True,
            "USE_OFFLINE_GEOLOCATION_CACHE": True,
            # Validation settings
            "VALIDATE_MOD_FORMAT_ENABLED": True,
            "VALIDATE_MOD_OPERATIONS_ENABLED": True,
            "VERIFY_OWNERSHIP_ENABLED": True,
            "VALIDATE_STEAM_SUBSCRIPTION_ENABLED": True,
            "VALIDATION_INTERVAL": 48,
            "STRICT_VALIDATION_ENABLED": False,
            "AUTO_VALIDATE_DOWNLOADS_ENABLED": True,
            "USER_STEAM_ID": "",
            # Environment settings
            "AUDIO_LATENCY_MS": 0,
            "SHOW_STEAM_OUTPUT": False,
            "AUDIO_PRESET": "",
            "PIPEWIRE_LOW_LATENCY": False,
            "PIPEWIRE_QUANTUM": 0,
            # Steam settings
            "GAME_PATH": "",
            "GAME_APP_ID": "",
        }
        return mock_values.get(key, default)

    mock_service.get.side_effect = get_side_effect
    return mock_service


@pytest.fixture
def mock_context() -> MagicMock:
    """Mocks ApplicationContext for SettingsWindow testing."""
    mock_ctx = MagicMock()
    mock_ctx.get.return_value = MagicMock()
    return mock_ctx


@pytest.fixture
def settings_window(
    mock_preferences_controller: MagicMock, mock_context: MagicMock, qtbot: Any
) -> SettingsWindow:
    """Provides a SettingsWindow instance for testing."""
    if not QApplication.instance():
        _ = QApplication([])

    window = SettingsWindow(
        mock_preferences_controller,
        ctx=mock_context,
    )
    window._load_config_to_ui()
    qtbot.addWidget(window)
    return window


def test_settings_window_initialization(settings_window: SettingsWindow) -> None:
    """Test that SettingsWindow initializes correctly with default values."""
    assert isinstance(settings_window, QDialog)
    assert settings_window.windowTitle() == "Settings"
    # Test that the pages are initialized
    assert hasattr(settings_window, "general_page")
    assert hasattr(settings_window, "api_page")
    assert hasattr(settings_window, "steam_page")
    assert hasattr(settings_window, "network_page")
    assert hasattr(settings_window, "cache_page")
    assert hasattr(settings_window, "geolocation_page")
    assert hasattr(settings_window, "mod_page")

    # Test that values are loaded into the pages
    assert settings_window.general_page.player_name_edit.text() == "TestPlayer"
    assert settings_window.api_page.battlemetrics_api_key_edit.text() == "TEST_BM_KEY"
    assert settings_window.api_page.steam_api_key_edit.text() == "TEST_STEAM_KEY"
    assert settings_window.cache_page.server_info_cache_ttl_spin.value() == 30
    # Test that default values are used when preferences return None
    # Steam path is auto-detected, so we check it ends with .steam/steam
    steam_path = settings_window.steam_page.steam_path_edit.text()
    assert steam_path.endswith(".steam/steam") or steam_path.endswith("steam")
    assert (
        settings_window.steam_page.steamapps_path_edit.text()
        == "~/.steam/steam/steamapps"
    )


def test_settings_window_save(
    settings_window: SettingsWindow, mock_preferences_controller: MagicMock
) -> None:
    """Test that saving settings calls preferences controller correctly."""
    # Set new values in the appropriate pages
    settings_window.general_page.player_name_edit.setText("NewPlayer")
    settings_window.api_page.battlemetrics_api_key_edit.setText("NEW_BM_KEY")
    settings_window.api_page.steam_api_key_edit.setText("NEW_STEAM_KEY")
    settings_window.steam_page.steam_path_edit.setText("/new/steam/path")
    settings_window.steam_page.steamapps_path_edit.setText("/new/steamapps/path")

    # Test network settings including server page size
    settings_window.network_page.server_page_size_spin.setValue(50)
    settings_window.geolocation_page.user_latitude_edit.setText("48.8566")
    settings_window.geolocation_page.user_longitude_edit.setText("2.3522")
    settings_window.cache_page.server_info_cache_ttl_spin.setValue(45)

    # Simulate clicking the save button
    settings_window.on_save_clicked()

    # Verify that the preferences controller was called with the correct values
    mock_preferences_controller.set.assert_any_call("PLAYER_NAME", "NewPlayer")
    mock_preferences_controller.set.assert_any_call(
        "BATTLEMETRICS_API_KEY", "NEW_BM_KEY"
    )
    mock_preferences_controller.set.assert_any_call("STEAM_API_KEY", "NEW_STEAM_KEY")
    mock_preferences_controller.set.assert_any_call("STEAM_PATH", "/new/steam/path")
    mock_preferences_controller.set.assert_any_call(
        "STEAMAPPS_PATH", "/new/steamapps/path"
    )

    # Verify network settings were saved
    mock_preferences_controller.set.assert_any_call("SERVER_PAGE_SIZE", 50)
    mock_preferences_controller.set.assert_any_call("USER_LATITUDE", "48.8566")
    mock_preferences_controller.set.assert_any_call("USER_LONGITUDE", "2.3522")
    mock_preferences_controller.set.assert_any_call("SERVER_INFO_CACHE_TTL", 45)

    mock_preferences_controller.save_config.assert_called_once()


def test_network_settings_server_page_size(qapp: Any, qtbot: Any) -> None:
    """Test that the Server Page Size setting is properly implemented and functional."""
    from unittest.mock import MagicMock

    from gui.main.settings.network_settings_page import NetworkSettingsPage

    # Create mock preferences controller
    mock_prefs = MagicMock()
    mock_prefs.get.side_effect = lambda key, default=None: {
        "SERVER_PAGE_SIZE": 75,
        "SERVER_SOURCE": "battlemetrics",
        "USER_LATITUDE": "40.7128",
        "USER_LONGITUDE": "-74.0060",
        "USE_GEOIP_API": True,
    }.get(key, default)

    # Create network settings page
    page = NetworkSettingsPage(mock_prefs)
    qtbot.addWidget(page)

    # Test loading config
    page.load_config(mock_prefs)

    # Verify the spin box was set to the configured value
    assert page.server_page_size_spin.value() == 75

    # Verify spin box limits
    assert page.server_page_size_spin.minimum() == 10
    assert page.server_page_size_spin.maximum() == 200

    # Test setting a new value
    page.server_page_size_spin.setValue(200)

    # Test saving config
    page.save_config(mock_prefs)

    # Verify the new value was saved
    mock_prefs.set.assert_any_call("SERVER_PAGE_SIZE", 200)

    # Test reset to defaults
    page.reset_to_defaults(mock_prefs)

    # Verify reset to default value (50)
    assert page.server_page_size_spin.value() == 50


def _is_shown(widget: Any) -> bool:
    """Return True iff the widget is not hidden, whatever the root state.

    ``isVisible()`` also depends on whether the top-level window is shown,
    which is shared process state in an xdist worker. Relying on
    ``isHidden()`` keeps these assertions local to the widget under test.
    """
    return not widget.isHidden()


def test_filter_bar_exists(settings_window: SettingsWindow) -> None:
    """Settings window should expose a filter QLineEdit at the top of categories."""
    assert hasattr(settings_window, "_filter_edit")
    assert settings_window._filter_edit is not None
    assert settings_window._filter_edit.placeholderText() != ""


def test_filter_hides_non_matching_categories(
    settings_window: SettingsWindow,
) -> None:
    """Typing in the filter should hide non-matching category buttons + sections."""
    # Initially all categories are visible
    assert all(_is_shown(btn) for btn in settings_window._category_buttons)

    # Filter by "mod" — at minimum the "Mods" category must be visible
    settings_window._filter_edit.setText("mod")
    visible_buttons = [
        btn for btn in settings_window._category_buttons if _is_shown(btn)
    ]
    visible_labels = [btn.text().split(" ", 1)[-1] for btn in visible_buttons]
    assert "Mods" in visible_labels
    # Non-matching categories should be hidden
    assert "General" not in visible_labels
    assert "Cache" not in visible_labels


def test_filter_clearing_restores_all(settings_window: SettingsWindow) -> None:
    """Clearing the filter should show every category again."""
    settings_window._filter_edit.setText("steam")
    assert any(not _is_shown(btn) for btn in settings_window._category_buttons)
    settings_window._filter_edit.setText("")
    assert all(_is_shown(btn) for btn in settings_window._category_buttons)


def test_filter_hides_section_headers(
    settings_window: SettingsWindow,
) -> None:
    """Filtering also hides the right-panel section headers + containers."""
    headers = list(settings_window.section_widgets.values())
    # All visible initially
    assert all(_is_shown(h) for h in headers)
    settings_window._filter_edit.setText("geoloc")
    # Some are now hidden
    assert any(not _is_shown(h) for h in headers)
    # Headers + containers stay in sync
    for name, header in settings_window.section_widgets.items():
        container = settings_window._section_containers[name]
        assert _is_shown(container) == _is_shown(header)


def _dark_theme_manager() -> ThemeManager:
    """ThemeManager pinned to the dark theme for render assertions."""
    ctrl = Mock(spec=IPreferencesController)
    ctrl.get.return_value = "Dark"
    return ThemeManager(ctrl)


def _light_theme_manager() -> ThemeManager:
    """ThemeManager pinned to the light theme for render assertions."""
    ctrl = Mock(spec=IPreferencesController)
    ctrl.get.return_value = "Light"
    return ThemeManager(ctrl)


def test_light_theme_keeps_the_settings_window_surface(
    settings_window: SettingsWindow,
) -> None:
    """The light theme must keep the window surface.

    Only the dark theme was changed: its surface had to move because it
    blended into the desktop. The light palette already separates the dialog
    from the desktop, so touching it would be an unrequested change.

    The contract is expressed as a relation to ``BASE`` rather than as a
    literal colour: both tokens come from the same installed palette, so they
    stay coherent by construction, and the assertion survives unrelated
    palette tuning. Should the light surface ever be given its own
    shade on purpose, this invariant is what has to be updated deliberately.
    """
    install_palette(build_palette(False, None))
    _light_theme_manager().apply_theme()
    # The window paints from its own palette: point it at the light one
    # exactly as _on_theme_changed would, then repaint.
    settings_window._palette = current_palette()
    settings_window._apply_surface_color()

    palette = current_palette()
    surface = palette.SETTINGS_SURFACE
    assert surface == palette.BASE

    settings_window.resize(800, 700)
    settings_window.show()
    QApplication.processEvents()

    image = settings_window.grab().toImage()
    height = image.height()
    for label, (x, y) in {
        "nav rail": (40, height // 2),
        "content area": (image.width() - 60, 30),
    }.items():
        assert image.pixelColor(x, y).name() == surface, label


def test_settings_window_paints_its_surface_token(
    settings_window: SettingsWindow,
) -> None:
    """Every region of the dialog paints ``SETTINGS_SURFACE``.

    Read from rendered pixels rather than from the palette: the scroll area
    viewport, the page widget and the group boxes are separate children that
    each paint the inherited ``Window`` role, so the probes cover the whole
    client area and would catch a region left behind.
    """
    install_palette(build_palette(True, None))
    _dark_theme_manager().apply_theme()
    settings_window._apply_surface_color()

    settings_window.resize(800, 700)
    settings_window.show()
    QApplication.processEvents()

    image = settings_window.grab().toImage()
    width = image.width()
    height = image.height()
    surface = current_palette().SETTINGS_SURFACE

    # Background-only points: away from widgets that paint their own fill
    # (inputs, group boxes, buttons) so the assertion targets the window
    # surface itself.
    probes = {
        "nav rail": (40, height // 2),
        "nav rail bottom": (40, height - 60),
        "content area": (width - 60, 30),
        "content footer": (width // 2, height - 30),
        "top strip": (width // 2, 8),
    }
    for label, (x, y) in probes.items():
        assert image.pixelColor(x, y).name() == surface, label

    assert surface != current_palette().BASE


def test_settings_window_reapplies_surface_on_theme_change(
    settings_window: SettingsWindow,
) -> None:
    """A theme change re-applies ``SETTINGS_SURFACE`` to the whole dialog.

    The explicit palettes survive the application-wide palette and
    stylesheet refresh, so the dialog refreshes them itself through the
    BaseDialog theme hook. Exercised on the dark theme, which is the only
    one whose surface differs from the window background.
    """
    install_palette(build_palette(True, None))
    settings_window._on_theme_changed()

    settings_window.resize(800, 700)
    settings_window.show()
    QApplication.processEvents()

    image = settings_window.grab().toImage()
    width = image.width()
    height = image.height()
    surface = current_palette().SETTINGS_SURFACE

    probes = {
        "nav rail": (40, height // 2),
        "nav rail bottom": (40, height - 60),
        "content area": (width - 60, 30),
        "content footer": (width // 2, height - 30),
        "top strip": (width // 2, 8),
    }
    for label, (x, y) in probes.items():
        assert image.pixelColor(x, y).name() == surface, label

    assert surface != current_palette().BASE


class TestSettingsWindowEdgeCases:
    """Edge-case coverage: ctor guards, scroll, save validation, reset."""

    def test_ctor_requires_ctx(self, mock_preferences_controller: MagicMock) -> None:
        with pytest.raises(RuntimeError, match="requires ApplicationContext"):
            SettingsWindow(mock_preferences_controller, ctx=None)

    def test_ctor_requires_theme_manager(
        self, mock_preferences_controller: MagicMock
    ) -> None:
        ctx = MagicMock()
        ctx.get.side_effect = lambda name, *a: (
            None if name == "theme_manager" else MagicMock()
        )
        with pytest.raises(RuntimeError, match="requires ApplicationContext"):
            SettingsWindow(mock_preferences_controller, ctx=ctx)

    def test_try_get_exception_returns_none(self) -> None:
        ctx = MagicMock()
        ctx.get.side_effect = ImportError("no service")
        assert SettingsWindow._try_get(ctx, "missing") is None
        ctx2 = MagicMock()
        ctx2.get.return_value = "svc"
        assert SettingsWindow._try_get(ctx2, "present") == "svc"

    def test_dynamic_spacer_size_hint_no_viewport(self, qapp: Any) -> None:
        from gui.main.settings_window import DynamicSpacer

        scroll_area = MagicMock()
        scroll_area.viewport.return_value = None
        spacer = DynamicSpacer(scroll_area)
        from PyQt6.QtCore import QSize

        assert spacer.sizeHint() == QSize(0, 0)
        scroll_area.viewport.return_value = MagicMock(
            height=MagicMock(return_value=200)
        )
        hint = spacer.sizeHint()
        assert hint.height() == 150

    def test_scroll_to_section_branches(
        self, settings_window: SettingsWindow, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        from PyQt6.QtWidgets import QScrollArea

        w = settings_window
        # scrollbar None -> early return
        monkeypatch.setattr(QScrollArea, "verticalScrollBar", lambda self: None)
        w._scroll_to_section(2)
        monkeypatch.undo()
        # row 0 -> scroll to top
        sb = w.scroll_area.verticalScrollBar()
        assert sb is not None
        sb.setValue(500)
        w._scroll_to_section(0)
        assert sb.value() == 0
        # valid row with section header -> scrolls to section
        w._scroll_to_section(1)
        # row beyond categories -> no-op
        w._scroll_to_section(99)

    def test_save_invalid_steam_id_blocks_save(
        self,
        settings_window: SettingsWindow,
        mock_preferences_controller: MagicMock,
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        w = settings_window
        if not hasattr(w.steam_page, "steam_id_edit"):
            pytest.skip("steam_id_edit not present")
        w.steam_page.steam_id_edit.setText("12345")
        warn = MagicMock()
        monkeypatch.setattr(
            "gui.main.settings_window.DialogFactory.warning", staticmethod(warn)
        )
        mock_preferences_controller.save_config.reset_mock()
        w.on_save_clicked()
        warn.assert_called_once()
        mock_preferences_controller.save_config.assert_not_called()

    def test_save_valid_steam_id_proceeds(
        self,
        settings_window: SettingsWindow,
        mock_preferences_controller: MagicMock,
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        w = settings_window
        if not hasattr(w.steam_page, "steam_id_edit"):
            pytest.skip("steam_id_edit not present")
        w.steam_page.steam_id_edit.setText("76561198000000000")
        mock_preferences_controller.save_config.reset_mock()
        w.on_save_clicked()
        mock_preferences_controller.save_config.assert_called_once()

    def test_save_page_validation_errors_block_save(
        self,
        settings_window: SettingsWindow,
        mock_preferences_controller: MagicMock,
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        """Page validate_inputs errors must abort the save."""
        w = settings_window
        monkeypatch.setattr(w.general_page, "validate_inputs", lambda: ["bad input"])
        shown = MagicMock()
        monkeypatch.setattr(
            "gui.common.dialog_factory.DialogFactory.warning",
            staticmethod(shown),
        )
        monkeypatch.setattr(
            "gui.common.dialog_factory.DialogFactory.should_use_custom_dialogs",
            staticmethod(lambda prefs: True),
        )
        mock_preferences_controller.save_config.reset_mock()
        w.on_save_clicked()
        shown.assert_called_once()
        mock_preferences_controller.save_config.assert_not_called()

    def test_validate_steam_id(self, settings_window: SettingsWindow) -> None:
        v = SettingsWindow._validate_steam_id
        assert v("76561198000000000") is True
        assert v("7656119800000000") is False  # 16 digits
        assert v("765611980000000001") is False  # 18 digits
        assert v("76561188000000000") is False  # wrong prefix
        assert v("7656119a000000000") is False  # non-digit
        assert v("") is False

    def test_reset_no_gui_bridge(
        self, settings_window: SettingsWindow, mock_preferences_controller: MagicMock
    ) -> None:
        w = settings_window
        w._gui_bridge_service = None
        w.on_reset_clicked()  # logs error, returns early

    def test_reset_confirmed(
        self,
        settings_window: SettingsWindow,
        mock_preferences_controller: MagicMock,
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        w = settings_window
        bridge = MagicMock()
        bridge.show_confirmation.return_value = True
        w._gui_bridge_service = bridge
        resets = []
        for page_name in (
            "general_page",
            "api_page",
            "steam_page",
            "network_page",
            "cache_page",
            "geolocation_page",
            "mod_page",
            "validation_page",
        ):
            page = getattr(w, page_name)
            monkeypatch.setattr(
                type(page),
                "reset_to_defaults",
                lambda self, ctrl, _n=page_name: resets.append(_n),
            )
        monkeypatch.setattr("gui.common.toast_notification.show_toast", MagicMock())
        w.on_reset_clicked()
        assert len(resets) == 8
        bridge.show_confirmation.assert_called_once()

    def test_reset_declined(
        self,
        settings_window: SettingsWindow,
        mock_preferences_controller: MagicMock,
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        w = settings_window
        bridge = MagicMock()
        bridge.show_confirmation.return_value = False
        w._gui_bridge_service = bridge
        called = []
        monkeypatch.setattr(
            type(w.general_page),
            "reset_to_defaults",
            lambda self, ctrl: called.append(1),
        )
        w.on_reset_clicked()
        assert called == []

    def test_reset_exception_logged(
        self,
        settings_window: SettingsWindow,
        mock_preferences_controller: MagicMock,
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        w = settings_window
        bridge = MagicMock()
        bridge.show_confirmation.side_effect = OSError("bridge dead")
        w._gui_bridge_service = bridge
        w.on_reset_clicked()  # exception absorbed, logged

    def test_setup_tab_order_no_buttons(
        self, settings_window: SettingsWindow, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        from PyQt6.QtWidgets import QButtonGroup

        w = settings_window
        monkeypatch.setattr(QButtonGroup, "button", lambda self, i: None)
        w._setup_tab_order()  # early return when no category button exists


class TestSettingsWindowDependencyInjection:
    """Integration: pages receive the exact services from the context.

    Uses a real ``ApplicationContext`` instead of a ``MagicMock`` so a
    missing or miswired registration (e.g. ``mods_cache_service``) is
    caught here rather than in production.
    """

    @pytest.fixture
    def di_context(
        self, mock_preferences_controller: MagicMock, tmp_path: Any
    ) -> tuple[Any, dict[str, Any]]:
        """Build a real context with every service SettingsWindow resolves."""
        from core.application_context import ApplicationContext
        from core.services.cache.mods_cache_service import ModsCacheService

        ctx = ApplicationContext()
        services: dict[str, Any] = {
            name: MagicMock(name=name)
            for name in (
                "gui_bridge_service",
                "workshop_api_client",
                "steam_ownership_verifier",
                "servers_cache_service",
                "path_auto_detector",
                "steam_launch_options_service",
                "geolocation_service",
                "async_runtime",
            )
        }
        services["mods_cache_service"] = ModsCacheService(tmp_path / "mods_cache")
        ctx.register(
            "theme_manager",
            lambda c: ThemeManager(mock_preferences_controller),
        )

        def _constant(service: Any) -> Callable[[Any], Any]:
            def factory(c: Any) -> Any:
                return service

            return factory

        for name, service in services.items():
            ctx.register(name, _constant(service))
        return ctx, services

    def test_pages_receive_registered_services(
        self,
        di_context: tuple[Any, dict[str, Any]],
        mock_preferences_controller: MagicMock,
        qtbot: Any,
    ) -> None:
        """Every page gets the identical instance registered in the context."""
        ctx, services = di_context
        if not QApplication.instance():
            _ = QApplication([])

        window = SettingsWindow(mock_preferences_controller, ctx=ctx)
        qtbot.addWidget(window)

        s = services
        assert window.steam_page._gui_bridge_service is s["gui_bridge_service"]
        assert window.steam_page._path_auto_detector is s["path_auto_detector"]
        assert window.cache_page._servers_cache_service is s["servers_cache_service"]
        assert window.geolocation_page._geolocation_service is s["geolocation_service"]
        assert window.mod_page._mods_cache_service is s["mods_cache_service"]
        assert window.validation_page._workshop_api_client is s["workshop_api_client"]
        assert (
            window.validation_page._steam_ownership_verifier
            is s["steam_ownership_verifier"]
        )
        assert window.validation_page._async_runtime is s["async_runtime"]
        assert window.environment_page._path_auto_detector is s["path_auto_detector"]
        assert (
            window.environment_page._steam_launch_options_service
            is s["steam_launch_options_service"]
        )

    def test_mods_cache_service_is_functional_after_wiring(
        self,
        di_context: tuple[Any, dict[str, Any]],
        mock_preferences_controller: MagicMock,
        qtbot: Any,
    ) -> None:
        """The injected ModsCacheService works: write, read, reset, rewrite."""
        ctx, services = di_context
        if not QApplication.instance():
            _ = QApplication([])

        window = SettingsWindow(mock_preferences_controller, ctx=ctx)
        qtbot.addWidget(window)

        service = services["mods_cache_service"]
        assert service.set_mod_data("12345", {"name": "Test Mod"}, ttl_seconds=3600)
        assert service.get_mod_data("12345") is not None
        service.reset()
        assert service.get_mod_data("12345") is None
        assert service.set_mod_data("99999", {"name": "Other"}, ttl_seconds=3600)
