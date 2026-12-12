"""Branch tests for GameLaunchService conflict/ownership/revalidation paths."""

from __future__ import annotations

from typing import Any
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from core.services.infra.game_launch_service import GameLaunchService
from core.services.steam.steam_ownership_verifier import OwnershipStatus


class FakePrefs:
    """Minimal preferences stub backed by a dict."""

    def __init__(self, data: dict[str, Any] | None = None) -> None:
        self._d: dict[str, Any] = data or {}

    def get(self, key: str, default: Any = None) -> Any:
        return self._d.get(key, default)

    def set(self, key: str, value: Any) -> None:
        self._d[key] = value


def _service(**kwargs: Any) -> GameLaunchService:
    kwargs.setdefault("preferences", FakePrefs({}))
    kwargs.setdefault("steam_ownership_verifier", AsyncMock())
    return GameLaunchService(**kwargs)


# _check_mod_conflicts


@pytest.mark.asyncio
async def test_check_mod_conflicts_empty() -> None:
    svc = _service()
    result = await svc._check_mod_conflicts([])
    assert result == {"success": True, "message": "", "warnings": []}


@pytest.mark.asyncio
async def test_check_mod_conflicts_duplicates() -> None:
    svc = _service()
    result = await svc._check_mod_conflicts(["1", "2", "1", "1"])
    assert result["success"] is False
    assert "Duplicate mods detected" in result["message"]
    assert "1 (3x)" in result["message"]


@pytest.mark.asyncio
async def test_check_mod_conflicts_tag_warnings() -> None:
    provider = MagicMock()
    provider.get_workshop_mod_details = AsyncMock(
        return_value={"1": {"tags": ["overhaul"]}}
    )
    svc = _service(mod_metadata_provider=provider)
    with patch(
        "core.services.mods.mod_business_logic_service.validation_section"
        ".ValidationSection.detect_mod_conflicts",
        return_value={"1": ["2"]},
    ):
        result = await svc._check_mod_conflicts(["1", "2"])
    assert result["success"] is True
    assert len(result["warnings"]) == 1
    assert "conflicts with 2" in result["warnings"][0]


@pytest.mark.asyncio
async def test_check_mod_conflicts_provider_without_method() -> None:
    provider = MagicMock(spec=[])  # no get_workshop_mod_details
    svc = _service(mod_metadata_provider=provider)
    result = await svc._check_mod_conflicts(["1"])
    assert result["success"] is True
    assert result["warnings"] == []


@pytest.mark.asyncio
async def test_check_mod_conflicts_provider_error_swallowed() -> None:
    provider = MagicMock()
    provider.get_workshop_mod_details = AsyncMock(side_effect=OSError("steam down"))
    svc = _service(mod_metadata_provider=provider)
    result = await svc._check_mod_conflicts(["1"])
    assert result["success"] is True
    assert result["warnings"] == ["Could not check mod conflicts; launching anyway"]


@pytest.mark.asyncio
async def test_check_mod_conflicts_empty_metadata() -> None:
    provider = MagicMock()
    provider.get_workshop_mod_details = AsyncMock(return_value={})
    svc = _service(mod_metadata_provider=provider)
    result = await svc._check_mod_conflicts(["1"])
    assert result["success"] is True
    assert result["warnings"] == []


# _verify_dayz_ownership


@pytest.mark.asyncio
async def test_ownership_disabled_returns() -> None:
    svc = _service(preferences=FakePrefs({"verify_ownership_enabled": False}))
    svc._steam_ownership_verifier = None
    await svc._verify_dayz_ownership()  # must not raise


@pytest.mark.asyncio
async def test_ownership_no_verifier_raises() -> None:
    svc = _service(preferences=FakePrefs({"verify_ownership_enabled": True}))
    svc._steam_ownership_verifier = None
    with pytest.raises(RuntimeError, match="ownership_verifier"):
        await svc._verify_dayz_ownership()


@pytest.mark.asyncio
async def test_ownership_no_steam_id_returns() -> None:
    svc = _service(
        preferences=FakePrefs({"verify_ownership_enabled": True, "user_steam_id": ""})
    )
    statuses: list[str] = []
    await svc._verify_dayz_ownership(status_callback=statuses.append)  # warning only
    assert statuses == ["Ownership check skipped: no Steam ID configured"]


@pytest.mark.asyncio
async def test_ownership_owned_passes() -> None:
    verifier = AsyncMock()
    verifier.verify_dayz_ownership.return_value = OwnershipStatus.OWNED
    svc = _service(
        preferences=FakePrefs(
            {"verify_ownership_enabled": True, "user_steam_id": "7656119"}
        ),
        steam_ownership_verifier=verifier,
    )
    statuses: list[str] = []
    await svc._verify_dayz_ownership(status_callback=statuses.append)
    verifier.verify_dayz_ownership.assert_awaited_once_with("7656119")
    assert "Verifying DayZ ownership..." in statuses


@pytest.mark.asyncio
async def test_ownership_not_owned_raises() -> None:
    verifier = AsyncMock()
    verifier.verify_dayz_ownership.return_value = OwnershipStatus.NOT_OWNED
    svc = _service(
        preferences=FakePrefs(
            {"verify_ownership_enabled": True, "user_steam_id": "7656119"}
        ),
        steam_ownership_verifier=verifier,
    )
    with pytest.raises(RuntimeError, match="must own DayZ"):
        await svc._verify_dayz_ownership()


@pytest.mark.asyncio
async def test_ownership_unverifiable_warns_but_passes() -> None:
    verifier = AsyncMock()
    verifier.verify_dayz_ownership.return_value = OwnershipStatus.UNVERIFIABLE
    svc = _service(
        preferences=FakePrefs(
            {"verify_ownership_enabled": True, "user_steam_id": "7656119"}
        ),
        steam_ownership_verifier=verifier,
    )
    await svc._verify_dayz_ownership()  # must not raise


# _order_mods_for_install


def test_order_mods_empty() -> None:
    svc = _service()
    assert svc._order_mods_for_install([]) == []


def test_order_mods_dedup_preserves_server_order() -> None:
    svc = _service()
    result = svc._order_mods_for_install(["3", "1", "2", "1", "3"])
    assert result == ["3", "1", "2"]


# _revalidate_for_final_launch


def _revalidation_service(
    prefs: dict[str, Any] | None = None,
) -> tuple[GameLaunchService, MagicMock]:
    svc = _service(preferences=FakePrefs(prefs or {}))
    validator = MagicMock()
    validator.ensure_server_address = MagicMock()
    validator.validate_prerequisites = AsyncMock()
    validator.find_missing_and_outdated_mods = AsyncMock(
        return_value={"missing_mods": [], "outdated_mods": []}
    )
    svc._validator = validator
    return svc, validator


@pytest.mark.asyncio
async def test_revalidate_no_workshop_path_fails() -> None:
    svc, _ = _revalidation_service()
    result = await svc._revalidate_for_final_launch(
        {"server_ip": "1.2.3.4"}, {"mod_ids": []}
    )
    assert result.success is False
    assert "Workshop path" in result.message


@pytest.mark.asyncio
async def test_revalidate_missing_mods_fails() -> None:
    svc, validator = _revalidation_service()
    validator.find_missing_and_outdated_mods.return_value = {
        "missing_mods": ["9"],
        "outdated_mods": [],
    }
    result = await svc._revalidate_for_final_launch(
        {"workshop_base_path": "/ws"}, {"mod_ids": ["9"]}
    )
    assert result.success is False
    assert "missing since preparation" in result.message


@pytest.mark.asyncio
async def test_revalidate_outdated_over_threshold_blocks() -> None:
    svc, validator = _revalidation_service({"block_launch_outdated_threshold": 1})
    validator.find_missing_and_outdated_mods.return_value = {
        "missing_mods": [],
        "outdated_mods": ["1", "2"],
    }
    result = await svc._revalidate_for_final_launch(
        {"workshop_base_path": "/ws"}, {"mod_ids": ["1", "2"]}
    )
    assert result.success is False
    assert "outdated" in result.message


@pytest.mark.asyncio
async def test_revalidate_outdated_within_threshold_passes() -> None:
    svc, validator = _revalidation_service({"block_launch_outdated_threshold": 5})
    validator.find_missing_and_outdated_mods.return_value = {
        "missing_mods": [],
        "outdated_mods": ["1"],
    }
    statuses: list[str] = []
    result = await svc._revalidate_for_final_launch(
        {"workshop_base_path": "/ws"},
        {"mod_ids": ["1"]},
        status_callback=statuses.append,
    )
    assert result.success is True
    assert "Revalidating prerequisites..." in statuses
    assert "Revalidation passed" in statuses


@pytest.mark.asyncio
async def test_revalidate_exception_returns_failure() -> None:
    svc, validator = _revalidation_service()
    validator.validate_prerequisites.side_effect = RuntimeError("steam closed")
    result = await svc._revalidate_for_final_launch(
        {"workshop_base_path": "/ws"}, {"mod_ids": []}
    )
    assert result.success is False
    assert "Revalidation failed" in result.message


# _validate_and_prepare_mods warnings loop + launch_game prepared-params flow


@pytest.mark.asyncio
async def test_prepare_mods_conflict_warnings_notified() -> None:
    svc = _service()
    svc._validator.get_server_mod_list = MagicMock(  # type: ignore[method-assign]
        return_value=["1", "2"]
    )
    svc._check_mod_conflicts = AsyncMock(  # type: ignore[method-assign]
        return_value={
            "success": True,
            "message": "",
            "warnings": ["Potential conflict: mod 1 conflicts with 2"],
        }
    )
    statuses: list[str] = []
    # No workshop_base_path -> fails right after the warnings loop.
    result = await svc._validate_and_prepare_mods(
        {"server_ip": "1.2.3.4", "server_port": 2302},
        force_validation=False,
        status_callback=statuses.append,
    )
    assert result.success is False
    assert "Workshop path" in result.message
    assert any("Warning:" in s for s in statuses)


@pytest.mark.asyncio
async def test_launch_game_prepared_revalidation_failure() -> None:
    from core.services.infra.game_launch_service import GameLaunchResult

    svc = _service()
    svc._revalidate_for_final_launch = AsyncMock(  # type: ignore[method-assign]
        return_value=GameLaunchResult(False, "stale")
    )
    result = await svc.launch_game(
        {"server_ip": "1.2.3.4"}, prepared_launch_params={"mod_ids": []}
    )
    assert result.success is False
    assert result.message == "stale"


@pytest.mark.asyncio
async def test_launch_game_prepared_execute_failure() -> None:
    from core.services.infra.game_launch_service import GameLaunchResult

    svc = _service()
    svc._revalidate_for_final_launch = AsyncMock(  # type: ignore[method-assign]
        return_value=GameLaunchResult(True, "OK")
    )
    svc._executor._execute_launch = AsyncMock(  # type: ignore[method-assign]
        return_value=GameLaunchResult(False, "exec boom")
    )
    statuses: list[str] = []
    result = await svc.launch_game(
        {"server_ip": "1.2.3.4"},
        prepared_launch_params={"mod_ids": []},
        status_callback=statuses.append,
    )
    assert result.success is False
    assert result.message == "exec boom"


@pytest.mark.asyncio
async def test_prepare_mods_conflict_failure_blocks() -> None:
    svc = _service()
    svc._validator.get_server_mod_list = MagicMock(  # type: ignore[method-assign]
        return_value=["1", "1"]
    )
    svc._check_mod_conflicts = AsyncMock(  # type: ignore[method-assign]
        return_value={"success": False, "message": "Duplicate mods", "warnings": []}
    )
    result = await svc._validate_and_prepare_mods(
        {"server_ip": "1.2.3.4", "server_port": 2302},
        force_validation=False,
    )
    assert result.success is False
    assert result.message == "Duplicate mods"


def test_game_launch_result_bool() -> None:
    from core.services.infra.game_launch_service import GameLaunchResult

    assert bool(GameLaunchResult(True, "ok")) is True
    assert bool(GameLaunchResult(False, "no")) is False


# _launch_params_match_server


class TestLaunchParamsMatchServer:
    """Mod-list comparison added on top of the ip/port check."""

    def test_same_mods_different_order_match(self) -> None:
        server_data = {
            "ip": "1.2.3.4",
            "port": 2302,
            "details": {"modIds": ["12345678", "87654321"]},
        }
        params = {
            "ip": "1.2.3.4",
            "port": 2302,
            "final_mod_ids": ["87654321", "12345678"],
        }
        assert (
            GameLaunchService._launch_params_match_server(server_data, params) is True
        )

    def test_changed_mod_list_rejected(self) -> None:
        server_data = {
            "ip": "1.2.3.4",
            "port": 2302,
            "details": {"modIds": ["12345678", "87654321"]},
        }
        params = {
            "ip": "1.2.3.4",
            "port": 2302,
            "final_mod_ids": ["12345678"],
        }
        assert (
            GameLaunchService._launch_params_match_server(server_data, params) is False
        )

    def test_missing_server_mods_not_blocking(self) -> None:
        server_data = {"ip": "1.2.3.4", "port": 2302}
        params = {
            "ip": "1.2.3.4",
            "port": 2302,
            "final_mod_ids": ["12345678"],
        }
        assert (
            GameLaunchService._launch_params_match_server(server_data, params) is True
        )

    def test_explicitly_empty_server_mods_rejected(self) -> None:
        """Server reconfigured modded -> vanilla since preparation: refuse."""
        server_data = {
            "ip": "1.2.3.4",
            "port": 2302,
            "details": {"modIds": []},
        }
        params = {
            "ip": "1.2.3.4",
            "port": 2302,
            "final_mod_ids": ["12345678"],
        }
        assert (
            GameLaunchService._launch_params_match_server(server_data, params) is False
        )

    def test_prepared_empty_against_server_mods_rejected(self) -> None:
        """Server reconfigured vanilla -> modded since preparation: refuse."""
        server_data = {
            "ip": "1.2.3.4",
            "port": 2302,
            "details": {"modIds": ["12345678"]},
        }
        params = {
            "ip": "1.2.3.4",
            "port": 2302,
            "final_mod_ids": [],
        }
        assert (
            GameLaunchService._launch_params_match_server(server_data, params) is False
        )

    def test_missing_params_mods_not_blocking(self) -> None:
        server_data = {
            "ip": "1.2.3.4",
            "port": 2302,
            "details": {"modIds": ["12345678"]},
        }
        params = {"ip": "1.2.3.4", "port": 2302}
        assert (
            GameLaunchService._launch_params_match_server(server_data, params) is True
        )

    def test_ip_mismatch_still_rejected(self) -> None:
        server_data = {
            "ip": "1.2.3.4",
            "port": 2302,
            "details": {"modIds": ["12345678"]},
        }
        params = {"ip": "5.6.7.8", "port": 2302, "final_mod_ids": ["12345678"]}
        assert (
            GameLaunchService._launch_params_match_server(server_data, params) is False
        )
