"""Tests for core.utils.game_app_id.get_game_app_id."""

from __future__ import annotations

import logging
from collections.abc import Iterator
from typing import Any

import pytest

from core.config.default_config import DefaultConfig
from core.services.mods.acf.acf_manager import ACFManager
from core.utils.game_app_id import (
    APP_ID_EDITABLE_PREF,
    clear_app_id_cache,
    get_game_app_id,
)
from tests.mock_factories import make_service_mock


class FakePrefs:
    """Minimal duck-typed preferences controller."""

    def __init__(self, store: dict[str, Any] | None = None) -> None:
        self._store: dict[str, Any] = dict(store or {})

    def get(self, key: str, default: Any = None) -> Any:
        return self._store.get(key, default)

    def set(self, key: str, value: Any) -> None:
        self._store[key] = value


@pytest.fixture(autouse=True)
def _reset_app_id_cache() -> Iterator[None]:
    """Clear the memo cache around each test.

    ``get_game_app_id`` memoizes by resolved inputs; clearing the cache keeps
    the log-count assertions below isolated from one another.
    """
    clear_app_id_cache()
    yield
    clear_app_id_cache()


@pytest.fixture
def mock_steam_integration() -> Any:
    """Minimal mock for ISteamIntegrationService."""
    return make_service_mock()


class TestGetGameAppId:
    """Resolution of the effective Game AppID."""

    def test_disabled_returns_default(self) -> None:
        """When the option is off, the DayZ default is always returned."""
        prefs = FakePrefs({APP_ID_EDITABLE_PREF: False})
        assert get_game_app_id(prefs) == DefaultConfig.GAME_APP_ID

    def test_unset_flag_returns_default(self) -> None:
        """A missing opt-in flag forces the default."""
        prefs = FakePrefs({DefaultConfig.GAME_APP_ID: "12345"})
        assert get_game_app_id(prefs) == DefaultConfig.GAME_APP_ID

    def test_enabled_returns_custom(self) -> None:
        """Opt-in + a numeric custom value is honored."""
        prefs = FakePrefs(
            {APP_ID_EDITABLE_PREF: True, DefaultConfig.GAME_APP_ID: "12345"}
        )
        assert get_game_app_id(prefs) == "12345"

    def test_enabled_empty_falls_back_to_default(self) -> None:
        """An empty custom value falls back to the default."""
        prefs = FakePrefs({APP_ID_EDITABLE_PREF: True, DefaultConfig.GAME_APP_ID: ""})
        assert get_game_app_id(prefs) == DefaultConfig.GAME_APP_ID

    def test_enabled_non_numeric_falls_back_to_default(self) -> None:
        """A non-numeric custom value is rejected; the default is returned."""
        prefs = FakePrefs(
            {APP_ID_EDITABLE_PREF: True, DefaultConfig.GAME_APP_ID: "not_a_number"}
        )
        assert get_game_app_id(prefs) == DefaultConfig.GAME_APP_ID

    def test_enabled_no_custom_persisted_returns_default(self) -> None:
        """Opt-in without a custom value persisted returns the default."""
        prefs = FakePrefs({APP_ID_EDITABLE_PREF: True})
        assert get_game_app_id(prefs) == DefaultConfig.GAME_APP_ID

    def test_none_controller_returns_default(self) -> None:
        """A None controller must not raise; the default is returned."""
        assert get_game_app_id(None) == DefaultConfig.GAME_APP_ID

    @pytest.mark.parametrize("enabled", [True, False, None])
    def test_default_is_numerical(self, enabled: bool | None) -> None:
        """The default is always a numeric string (DayZ AppID)."""
        prefs = FakePrefs({APP_ID_EDITABLE_PREF: enabled})
        app_id = get_game_app_id(prefs)
        assert app_id.isdigit()

    def test_disabled_resolution_logs_default_lock_once(
        self, caplog: pytest.LogCaptureFixture
    ) -> None:
        """Resolving the same disabled inputs twice must not duplicate the lock log."""
        prefs = FakePrefs(
            {APP_ID_EDITABLE_PREF: False, DefaultConfig.GAME_APP_ID: "99999"}
        )
        with caplog.at_level(logging.DEBUG, logger="core.utils.game_app_id"):
            first = get_game_app_id(prefs)
            second = get_game_app_id(prefs)
        assert first == DefaultConfig.GAME_APP_ID
        assert second == DefaultConfig.GAME_APP_ID
        assert caplog.text.count("forcing default AppID") == 1

    def test_custom_resolution_logs_only_when_inputs_change(
        self, caplog: pytest.LogCaptureFixture
    ) -> None:
        """A changed (enabled, custom) combination re-resolves and re-logs once."""
        disabled = FakePrefs(
            {APP_ID_EDITABLE_PREF: False, DefaultConfig.GAME_APP_ID: "99999"}
        )
        enabled = FakePrefs(
            {APP_ID_EDITABLE_PREF: True, DefaultConfig.GAME_APP_ID: "12345"}
        )
        with caplog.at_level(logging.DEBUG, logger="core.utils.game_app_id"):
            assert get_game_app_id(disabled) == DefaultConfig.GAME_APP_ID
            assert get_game_app_id(disabled) == DefaultConfig.GAME_APP_ID
            assert get_game_app_id(enabled) == "12345"
            assert get_game_app_id(enabled) == "12345"
        assert caplog.text.count("forcing default AppID") == 1
        assert caplog.text.count("Using custom Game AppID") == 1

    def test_acf_manager_app_id_matches_get_game_app_id_at_init(
        self, mock_steam_integration: Any
    ) -> None:
        """ACFManager.app_id matches get_game_app_id() at initialization."""
        prefs = FakePrefs(
            {APP_ID_EDITABLE_PREF: True, DefaultConfig.GAME_APP_ID: "12345"}
        )
        clear_app_id_cache()

        manager = ACFManager(
            steam_integration=mock_steam_integration,
            game_app_id=get_game_app_id(prefs),
        )

        assert manager.app_id == "12345"
        assert manager.app_id == get_game_app_id(prefs)

    def test_acf_manager_app_id_diverges_after_pref_change(
        self, mock_steam_integration: Any
    ) -> None:
        """ACFManager.app_id does NOT track get_game_app_id() after pref change."""
        prefs = FakePrefs(
            {APP_ID_EDITABLE_PREF: False, DefaultConfig.GAME_APP_ID: "12345"}
        )
        clear_app_id_cache()

        manager = ACFManager(
            steam_integration=mock_steam_integration,
            game_app_id=get_game_app_id(prefs),
        )

        assert manager.app_id == DefaultConfig.GAME_APP_ID

        prefs.set(APP_ID_EDITABLE_PREF, True)
        clear_app_id_cache()

        assert manager.app_id == DefaultConfig.GAME_APP_ID
        assert get_game_app_id(prefs) == "12345"
        assert manager.app_id != get_game_app_id(prefs)
