"""Tests for ServerSourceFactory, focused on the BattleMetrics API gating.

The BattleMetrics API requires a paid subscription, so it must only be used
as a server source when the ``BATTLEMETRICS_API_ENABLED`` master switch is on.
When it is off (the default), selecting BattleMetrics must transparently fall
back to the Steam API source.
"""

from typing import Any
from unittest.mock import MagicMock

import pytest

from core.services.servers.server_source_factory import ServerSourceFactory


def _make_prefs(values: dict[str, Any]) -> MagicMock:
    """Build a preferences controller mock backed by a case-insensitive dict."""
    store = {k.lower(): v for k, v in values.items()}

    def _get(key: str, default: Any = None) -> Any:
        return store.get(key.lower(), default)

    prefs = MagicMock()
    prefs.get.side_effect = _get
    return prefs


@pytest.fixture
def factory_with_bm() -> ServerSourceFactory:
    """Factory with BattleMetrics dependencies available."""
    return ServerSourceFactory(
        cache_service=MagicMock(),
        preferences_controller=_make_prefs({"server_source": "battlemetrics"}),
        battlemetrics_api_client=MagicMock(),
        battlemetrics_response_parser=MagicMock(),
    )


class TestBattleMetricsSourceGating:
    """create_server_source() must honor BATTLEMETRICS_API_ENABLED."""

    def test_battlemetrics_disabled_falls_back_to_steam(self) -> None:
        """BattleMetrics selected but disabled -> Steam API fallback (DZSA off by default)."""
        factory = ServerSourceFactory(
            cache_service=MagicMock(),
            preferences_controller=_make_prefs(
                {
                    "server_source": "battlemetrics",
                    "battlemetrics_api_enabled": False,
                }
            ),
            battlemetrics_api_client=MagicMock(),
            battlemetrics_response_parser=MagicMock(),
        )
        sentinel = object()
        factory._create_battlemetrics_source = MagicMock()  # type: ignore[method-assign]
        factory.create_steam_api_server_source = MagicMock(  # type: ignore[method-assign]
            return_value=sentinel
        )

        result = factory.create_server_source()

        assert result is sentinel
        factory._create_battlemetrics_source.assert_not_called()
        factory.create_steam_api_server_source.assert_called_once()

    def test_battlemetrics_default_is_disabled(self) -> None:
        """Without an explicit flag, BattleMetrics must not be used (default)."""
        factory = ServerSourceFactory(
            cache_service=MagicMock(),
            preferences_controller=_make_prefs({"server_source": "battlemetrics"}),
            battlemetrics_api_client=MagicMock(),
            battlemetrics_response_parser=MagicMock(),
        )
        factory._create_battlemetrics_source = MagicMock()  # type: ignore[method-assign]
        factory.create_steam_api_server_source = MagicMock()  # type: ignore[method-assign]

        factory.create_server_source()

        factory._create_battlemetrics_source.assert_not_called()
        factory.create_steam_api_server_source.assert_called_once()

    def test_battlemetrics_enabled_creates_battlemetrics_source(
        self, factory_with_bm: ServerSourceFactory
    ) -> None:
        """BattleMetrics selected and enabled -> BattleMetrics source."""
        factory_with_bm.preferences_controller = _make_prefs(
            {
                "server_source": "battlemetrics",
                "battlemetrics_api_enabled": True,
            }
        )
        sentinel = object()
        factory_with_bm._create_battlemetrics_source = MagicMock(  # type: ignore[method-assign]
            return_value=sentinel
        )
        factory_with_bm._create_dayz_sa_launcher_source = MagicMock()  # type: ignore[method-assign]

        result = factory_with_bm.create_server_source()

        assert result is sentinel
        factory_with_bm._create_battlemetrics_source.assert_called_once()
        factory_with_bm._create_dayz_sa_launcher_source.assert_not_called()


class TestDzsaSourceGating:
    """create_server_source() must honor DZSA_API_ENABLED."""

    def test_dzsa_disabled_by_default_falls_back_to_steam(self) -> None:
        """DZSA selected but disabled by default -> Steam API fallback."""
        factory = ServerSourceFactory(
            cache_service=MagicMock(),
            preferences_controller=_make_prefs({"server_source": "dayz_sa_launcher"}),
        )
        sentinel = object()
        factory._create_dayz_sa_launcher_source = MagicMock(  # type: ignore[method-assign]
            return_value=sentinel
        )
        factory.create_steam_api_server_source = MagicMock(  # type: ignore[method-assign]
            return_value=sentinel
        )

        result = factory.create_server_source()

        assert result is sentinel
        factory._create_dayz_sa_launcher_source.assert_not_called()
        factory.create_steam_api_server_source.assert_called_once()

    def test_dzsa_disabled_falls_back_to_steam(self) -> None:
        """DZSA selected but disabled -> Steam API fallback."""
        factory = ServerSourceFactory(
            cache_service=MagicMock(),
            preferences_controller=_make_prefs(
                {
                    "server_source": "dayz_sa_launcher",
                    "dzsa_api_enabled": False,
                }
            ),
        )
        sentinel = object()
        factory._create_dayz_sa_launcher_source = MagicMock()  # type: ignore[method-assign]
        factory.create_steam_api_server_source = MagicMock(  # type: ignore[method-assign]
            return_value=sentinel
        )

        result = factory.create_server_source()

        assert result is sentinel
        factory._create_dayz_sa_launcher_source.assert_not_called()
        factory.create_steam_api_server_source.assert_called_once()

    def test_bm_and_dzsa_disabled_falls_back_to_steam(self) -> None:
        """BattleMetrics selected but both free-fallback gates favor Steam.

        When BattleMetrics is disabled and DZSA is also disabled, the free
        fallback must land on Steam API rather than the greyed DZSA source.
        """
        factory = ServerSourceFactory(
            cache_service=MagicMock(),
            preferences_controller=_make_prefs(
                {
                    "server_source": "battlemetrics",
                    "battlemetrics_api_enabled": False,
                    "dzsa_api_enabled": False,
                }
            ),
            battlemetrics_api_client=MagicMock(),
            battlemetrics_response_parser=MagicMock(),
        )
        sentinel = object()
        factory._create_battlemetrics_source = MagicMock()  # type: ignore[method-assign]
        factory._create_dayz_sa_launcher_source = MagicMock()  # type: ignore[method-assign]
        factory.create_steam_api_server_source = MagicMock(  # type: ignore[method-assign]
            return_value=sentinel
        )

        result = factory.create_server_source()

        assert result is sentinel
        factory._create_battlemetrics_source.assert_not_called()
        factory._create_dayz_sa_launcher_source.assert_not_called()
        factory.create_steam_api_server_source.assert_called_once()

    def test_bm_disabled_dzsa_enabled_still_falls_back_to_steam(self) -> None:
        """DZSA must not be used unless it is the selected source.

        BattleMetrics disabled + DZSA enabled: the fallback must land on
        Steam API, never on the unselected DZSA source.
        """
        factory = ServerSourceFactory(
            cache_service=MagicMock(),
            preferences_controller=_make_prefs(
                {
                    "server_source": "battlemetrics",
                    "battlemetrics_api_enabled": False,
                    "dzsa_api_enabled": True,
                }
            ),
            battlemetrics_api_client=MagicMock(),
            battlemetrics_response_parser=MagicMock(),
        )
        sentinel = object()
        factory._create_battlemetrics_source = MagicMock()  # type: ignore[method-assign]
        factory._create_dayz_sa_launcher_source = MagicMock(  # type: ignore[method-assign]
            return_value=sentinel
        )
        factory.create_steam_api_server_source = MagicMock(  # type: ignore[method-assign]
            return_value=sentinel
        )

        result = factory.create_server_source()

        assert result is sentinel
        factory._create_dayz_sa_launcher_source.assert_not_called()
        factory.create_steam_api_server_source.assert_called_once()

    def test_bm_enabled_but_unconfigured_falls_back_to_steam(self) -> None:
        """BM selected+enabled but missing client/parser -> Steam, not DZSA."""
        factory = ServerSourceFactory(
            cache_service=MagicMock(),
            preferences_controller=_make_prefs(
                {
                    "server_source": "battlemetrics",
                    "battlemetrics_api_enabled": True,
                    "dzsa_api_enabled": True,
                }
            ),
            battlemetrics_api_client=None,
            battlemetrics_response_parser=None,
        )
        sentinel = object()
        factory._create_dayz_sa_launcher_source = MagicMock(  # type: ignore[method-assign]
            return_value=sentinel
        )
        factory.create_steam_api_server_source = MagicMock(  # type: ignore[method-assign]
            return_value=sentinel
        )

        result = factory.create_server_source()

        assert result is sentinel
        factory._create_dayz_sa_launcher_source.assert_not_called()
        factory.create_steam_api_server_source.assert_called_once()
