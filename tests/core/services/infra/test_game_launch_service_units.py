"""Unit tests for GameLaunchService pure/synchronous logic (no Steam runtime)."""

import subprocess
from pathlib import Path
from typing import Any
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from core.config.default_config import DefaultConfig
from core.services.infra.game_launch_service import (
    GameLaunchResult,
    GameLaunchService,
)
from core.services.infra.launch.launch_components import (
    create_mods_file,
    is_mod_content_valid,
)
from core.services.infra.launch.launch_validator import LaunchValidator
from core.types.mod_progress import ModDownloadPhase, ModProgress


class FakePrefs:
    """Minimal IPreferences-like stub backed by a dict."""

    def __init__(self, data: dict[str, Any] | None = None) -> None:
        self._d: dict[str, Any] = data or {}

    def get(self, key: str, default: Any = None) -> Any:
        return self._d.get(key, default)

    def set(self, key: str, value: Any) -> None:
        self._d[key] = value


def _service(**kwargs: Any) -> GameLaunchService:
    steam_owner = AsyncMock()
    steam_owner.verify_dayz_ownership.return_value = True
    kwargs.setdefault("steam_ownership_verifier", steam_owner)
    return GameLaunchService(**kwargs)


# _is_mod_content_valid


def test_mod_content_valid_meta_cpp(tmp_path: Path) -> None:
    mod = tmp_path / "mod"
    mod.mkdir()
    (mod / "meta.cpp").write_text("protocol=1", encoding="utf-8")
    assert is_mod_content_valid(mod) is True


def test_mod_content_valid_addons(tmp_path: Path) -> None:
    mod = tmp_path / "mod"
    (mod / "addons").mkdir(parents=True)
    (mod / "addons" / "file.pbo").write_text("x", encoding="utf-8")
    assert is_mod_content_valid(mod) is True


def test_mod_content_valid_root_file(tmp_path: Path) -> None:
    mod = tmp_path / "mod"
    mod.mkdir()
    (mod / "readme.txt").write_text("x", encoding="utf-8")
    assert is_mod_content_valid(mod) is True


def test_mod_content_valid_empty(tmp_path: Path) -> None:
    mod = tmp_path / "mod"
    mod.mkdir()
    assert is_mod_content_valid(mod) is False


def test_mod_content_valid_missing(tmp_path: Path) -> None:
    assert is_mod_content_valid(tmp_path / "nope") is False


# _get_server_mod_list


def test_mod_list_from_details() -> None:
    data = {"details": {"modIds": [12345678, 12345679]}}
    assert LaunchValidator.get_server_mod_list(data) == ["12345678", "12345679"]


def test_mod_list_from_mods_dicts() -> None:
    data = {"mods": [{"id": "12345678"}, {"steamId": "12345679"}]}
    assert LaunchValidator.get_server_mod_list(data) == ["12345678", "12345679"]


def test_mod_list_from_mods_strings() -> None:
    data = {"mods": ["12345678", "12345679"]}
    assert LaunchValidator.get_server_mod_list(data) == ["12345678", "12345679"]


def test_mod_list_from_final_mod_ids() -> None:
    data = {"final_mod_ids": ["12345678", "12345679"]}
    assert LaunchValidator.get_server_mod_list(data) == ["12345678", "12345679"]


def test_mod_list_empty() -> None:
    assert LaunchValidator.get_server_mod_list({}) == []


def test_mod_list_filters_invalid_ids() -> None:
    # Non-numeric / traversal IDs must be filtered by P0-SEC-02
    data = {"details": {"modIds": ["12345678", "../evil", "not_a_number"]}}
    result = LaunchValidator.get_server_mod_list(data)
    assert result == ["12345678"]


def test_mod_list_all_invalid_ids_raise() -> None:
    """All-invalid declared IDs must fail instead of launching as vanilla."""
    data = {"details": {"modIds": ["../evil", "not_a_number"]}}
    with pytest.raises(ValueError, match="only invalid mod IDs"):
        LaunchValidator.get_server_mod_list(data)


# _scan_missing_mods (filesystem + path traversal security)


def test_scan_missing_mods_present(tmp_path: Path) -> None:
    content = tmp_path / "content" / "221100"
    mod = content / "123"
    mod.mkdir(parents=True)
    (mod / "meta.cpp").write_text("x", encoding="utf-8")
    validator = LaunchValidator(None, None, None, None, None, app_id="221100")
    assert validator._scan_missing_mods(["123"], tmp_path) == []


def test_scan_missing_mods_absent(tmp_path: Path) -> None:
    validator = LaunchValidator(None, None, None, None, None, app_id="221100")
    assert validator._scan_missing_mods(["999"], tmp_path) == ["999"]


def test_scan_missing_mods_invalid_content(tmp_path: Path) -> None:
    content = tmp_path / "content" / "221100"
    mod = content / "123"
    mod.mkdir(parents=True)
    validator = LaunchValidator(None, None, None, None, None, app_id="221100")
    assert validator._scan_missing_mods(["123"], tmp_path) == ["123"]


def test_scan_missing_mods_path_traversal_blocked(tmp_path: Path) -> None:
    validator = LaunchValidator(None, None, None, None, None, app_id="221100")
    # '../evil' resolves outside content_dir -> security block -> treated missing
    result = validator._scan_missing_mods(["../evil"], tmp_path)
    assert result == ["../evil"]


# _find_missing_and_outdated_mods


@pytest.mark.asyncio
async def test_find_missing_and_outdated_present(tmp_path: Path) -> None:
    content = tmp_path / "content" / "221100"
    mod = content / "123"
    mod.mkdir(parents=True)
    (mod / "meta.cpp").write_text("x", encoding="utf-8")
    validator = LaunchValidator(None, None, None, None, None, app_id="221100")
    out = await validator.find_missing_and_outdated_mods(["123"], tmp_path)
    assert out == {"missing_mods": [], "outdated_mods": []}


@pytest.mark.asyncio
async def test_find_missing_and_outdated_absent(tmp_path: Path) -> None:
    validator = LaunchValidator(None, None, None, None, None, app_id="221100")
    out = await validator.find_missing_and_outdated_mods(["123"], tmp_path)
    assert out["missing_mods"] == ["123"]
    assert out["outdated_mods"] == []


# _ensure_server_address


def test_ensure_address_provided() -> None:
    validator = LaunchValidator(None, None, None, None, None, app_id="221100")
    data: dict[str, Any] = {"ip": "1.2.3.4", "port": 2302}
    validator.ensure_server_address(data)
    assert data["server_ip"] == "1.2.3.4"
    assert data["server_port"] == 2302


def test_ensure_address_via_server_source() -> None:
    server_source = MagicMock()
    server_source.get_server_by_id.return_value = {"ip": "9.9.9.9", "port": 1234}
    validator = LaunchValidator(server_source, None, None, None, None, app_id="221100")
    data: dict[str, Any] = {"id": "server-1"}
    validator.ensure_server_address(data)
    assert data["server_ip"] == "9.9.9.9"
    assert data["server_port"] == 1234


def test_ensure_address_no_id_raises() -> None:
    validator = LaunchValidator(None, None, None, None, None, app_id="221100")
    with pytest.raises(KeyError):
        validator.ensure_server_address({})


def test_ensure_address_source_returns_none_raises() -> None:
    server_source = MagicMock()
    server_source.get_server_by_id.return_value = None
    validator = LaunchValidator(server_source, None, None, None, None, app_id="221100")
    with pytest.raises(RuntimeError):
        validator.ensure_server_address({"id": "x"})


def test_ensure_address_source_missing_ip_raises() -> None:
    server_source = MagicMock()
    server_source.get_server_by_id.return_value = {"name": "srv"}
    validator = LaunchValidator(server_source, None, None, None, None, app_id="221100")
    with pytest.raises(RuntimeError):
        validator.ensure_server_address({"id": "x"})


# _build_launch_command (no mods path)


def test_build_launch_command_no_mods() -> None:
    from core.services.infra.launch.launch_builder import LaunchBuilder

    builder = LaunchBuilder(None, FakePrefs({}))
    server_data: dict[str, Any] = {"server_ip": "1.2.3.4", "server_port": 2302}
    params = builder.build_launch_command(server_data, [])
    assert params["ip"] == "1.2.3.4"
    assert params["port"] == 2302
    assert params["mod_string"] == ""
    assert "audio_env_dict" in params
    assert "performance_options" in params
    assert "ui_options" in params


# Async orchestration (mocked Steam stack)


@pytest.mark.asyncio
async def test_prepare_launch_no_mods_success(tmp_path: Path) -> None:
    from unittest.mock import AsyncMock

    steam = AsyncMock()
    steam.get_steam_library_paths.return_value = [tmp_path]
    steam.find_workshop_base_path.return_value = tmp_path
    steam.find_dayz_game_path.return_value = tmp_path / "dayz"
    steam.validate_dayz_prerequisites.return_value = {"valid": True}

    svc = _service(steam_service=steam, preferences=FakePrefs({}))
    server_data: dict[str, Any] = {"ip": "1.2.3.4", "port": 2302}
    result = await svc.prepare_launch(server_data)
    assert result.success is True
    lp = result.launch_params
    assert lp is not None
    assert lp["ip"] == "1.2.3.4"
    assert lp["mod_string"] == ""


@pytest.mark.asyncio
async def test_prepare_callbacks_not_clobbered_by_queued_prepare() -> None:
    """A queued then cancelled prepare must not steal/clear callbacks."""
    import asyncio
    import contextlib

    svc = _service()
    started = asyncio.Event()
    release = asyncio.Event()

    async def _first_steps(*_args: Any, **_kwargs: Any) -> GameLaunchResult:
        svc._status("first-inside")
        started.set()
        await release.wait()
        svc._status("first-after-wait")
        return GameLaunchResult(True, "ok", launch_params={})

    svc._prepare_launch_steps = _first_steps  # type: ignore[method-assign]
    first_messages: list[str] = []
    second_messages: list[str] = []
    server_data: dict[str, Any] = {"ip": "1.2.3.4", "port": 2302}

    task1 = asyncio.create_task(
        svc.prepare_launch(server_data, status_callback=first_messages.append)
    )
    await started.wait()

    task2 = asyncio.create_task(
        svc.prepare_launch(server_data, status_callback=second_messages.append)
    )
    await asyncio.sleep(0.05)
    task2.cancel()
    with contextlib.suppress(asyncio.CancelledError):
        await task2

    release.set()
    result = await task1

    assert result.success is True
    assert "first-after-wait" in first_messages
    assert second_messages == ["Waiting for another launch to finish..."]


@pytest.mark.asyncio
async def test_uncontended_cancel_during_acquire_probe_releases_lock() -> None:
    """Cancelling during the yield must not leak a fast-path-acquired lock."""
    import asyncio
    import contextlib

    svc = _service()
    svc._prepare_launch_steps = AsyncMock(  # type: ignore[method-assign]
        return_value=GameLaunchResult(True, "ok", launch_params={})
    )

    task = asyncio.create_task(svc.prepare_launch({"ip": "1.2.3.4", "port": 2302}))
    await asyncio.sleep(0)
    task.cancel()
    with contextlib.suppress(asyncio.CancelledError):
        await task

    assert not svc._launch_lock.locked()


@pytest.mark.asyncio
async def test_prepare_uncontended_emits_no_waiting_message() -> None:
    """Without contention the zero-timeout probe acquires silently."""
    svc = _service()

    async def _steps(*_args: Any, **_kwargs: Any) -> GameLaunchResult:
        return GameLaunchResult(True, "ok", launch_params={})

    svc._prepare_launch_steps = _steps  # type: ignore[method-assign]
    messages: list[str] = []

    result = await svc.prepare_launch(
        {"ip": "1.2.3.4", "port": 2302}, status_callback=messages.append
    )

    assert result.success is True
    assert not any("Waiting for another launch" in m for m in messages)


@pytest.mark.asyncio
async def test_raising_wait_callback_does_not_orphan_lock() -> None:
    """A status callback raising during the wait must not strand the lock."""
    import asyncio

    svc = _service()

    async def _steps(*_args: Any, **_kwargs: Any) -> GameLaunchResult:
        return GameLaunchResult(True, "ok", launch_params={})

    svc._prepare_launch_steps = _steps  # type: ignore[method-assign]

    def _raising_callback(message: str) -> None:
        if "Waiting for another launch" in message:
            raise RuntimeError("ui gone")

    await svc._launch_lock.acquire()
    task = asyncio.create_task(
        svc.prepare_launch(
            {"ip": "1.2.3.4", "port": 2302}, status_callback=_raising_callback
        )
    )
    await asyncio.sleep(0.05)
    svc._launch_lock.release()

    result = await asyncio.wait_for(task, timeout=5)
    assert result.success is True
    assert not svc._launch_lock.locked()


@pytest.mark.asyncio
async def test_prepare_launch_prereq_failure(tmp_path: Path) -> None:
    from unittest.mock import AsyncMock

    steam = AsyncMock()
    steam.get_steam_library_paths.return_value = [tmp_path]
    steam.find_workshop_base_path.return_value = tmp_path
    steam.find_dayz_game_path.return_value = tmp_path / "dayz"
    steam.validate_dayz_prerequisites.return_value = {
        "valid": False,
        "errors": ["missing dll"],
    }

    svc = _service(steam_service=steam, preferences=FakePrefs({}))
    server_data: dict[str, Any] = {"ip": "1.2.3.4", "port": 2302}
    result = await svc.prepare_launch(server_data)
    assert result.success is False


@pytest.mark.asyncio
async def test_prepare_launch_no_steam_libs(tmp_path: Path) -> None:
    from unittest.mock import AsyncMock

    steam = AsyncMock()
    steam.get_steam_library_paths.return_value = []

    svc = _service(steam_service=steam, preferences=FakePrefs({}))
    server_data: dict[str, Any] = {"ip": "1.2.3.4", "port": 2302}
    result = await svc.prepare_launch(server_data)
    assert result.success is False


# _download_mods


@pytest.mark.asyncio
async def test_download_mods_empty_list_succeeds() -> None:
    from core.services.infra.launch.launch_downloader import LaunchDownloader

    downloader = LaunchDownloader(None, None)
    result = await downloader.download_mods([])
    assert result.success is True


@pytest.mark.asyncio
async def test_download_mods_no_downloader() -> None:
    from core.services.infra.launch.launch_downloader import LaunchDownloader

    downloader = LaunchDownloader(None, None)
    result = await downloader.download_mods(["1"])
    assert result.success is False


@pytest.mark.asyncio
async def test_download_mods_no_workshop_path(tmp_path: Path) -> None:
    from unittest.mock import AsyncMock

    from core.services.infra.launch.launch_downloader import LaunchDownloader

    steam = AsyncMock()
    steam.get_steam_library_paths.return_value = [tmp_path]
    steam.find_workshop_base_path.return_value = None
    downloader = LaunchDownloader(steam, MagicMock())
    result = await downloader.download_mods(["1"])
    assert result.success is False


@pytest.mark.asyncio
async def test_download_mods_success(tmp_path: Path) -> None:
    from unittest.mock import AsyncMock

    from core.services.infra.launch.launch_downloader import LaunchDownloader

    steam = AsyncMock()
    steam.get_steam_library_paths.return_value = [tmp_path]
    steam.find_workshop_base_path.return_value = tmp_path
    downloader = AsyncMock()

    async def _fake(**kwargs: Any) -> Any:
        cb = kwargs.get("mod_progress_callback")
        if cb:
            cb(ModProgress("1", ModDownloadPhase.COMPLETED, 100, 1, 5))
            cb(ModProgress("2", ModDownloadPhase.FAILED, -1, 2, 5))
        return ["1", "2"]

    downloader.download_mods.side_effect = _fake
    dl = LaunchDownloader(steam, downloader)
    result = await dl.download_mods(
        ["1", "2"], mod_progress_callback=MagicMock(), outdated_mods=["2"]
    )
    assert result.success is True
    assert result.downloaded_mods == ["1", "2"]


@pytest.mark.asyncio
async def test_download_mods_size_counts_completion_once(tmp_path: Path) -> None:
    """Duplicate COMPLETED events for one mod must not double-count its size."""
    from unittest.mock import AsyncMock

    from core.services.infra.launch.launch_downloader import LaunchDownloader

    steam = AsyncMock()
    steam.get_steam_library_paths.return_value = [tmp_path]
    steam.find_workshop_base_path.return_value = tmp_path
    downloader = AsyncMock()

    async def _fake(**kwargs: Any) -> Any:
        cb = kwargs.get("mod_progress_callback")
        if cb:
            cb(ModProgress("1", ModDownloadPhase.COMPLETED, 100, 5, 5))
            cb(ModProgress("1", ModDownloadPhase.COMPLETED, 100, 5, 5))
        return ["1"]

    downloader.download_mods.side_effect = _fake
    dl = LaunchDownloader(steam, downloader)
    result = await dl.download_mods(["1"])
    assert result.success is True
    assert result.downloaded_size == 5


@pytest.mark.asyncio
async def test_download_mods_empty_result(tmp_path: Path) -> None:
    from unittest.mock import AsyncMock

    from core.services.infra.launch.launch_downloader import LaunchDownloader

    steam = AsyncMock()
    steam.get_steam_library_paths.return_value = [tmp_path]
    steam.find_workshop_base_path.return_value = tmp_path
    downloader = AsyncMock()
    downloader.download_mods.return_value = []
    dl = LaunchDownloader(steam, downloader)
    result = await dl.download_mods(["1"])
    assert result.success is False


@pytest.mark.asyncio
async def test_download_mods_timeout(tmp_path: Path) -> None:
    from unittest.mock import AsyncMock

    from core.services.infra.launch.launch_downloader import LaunchDownloader

    steam = AsyncMock()
    steam.get_steam_library_paths.return_value = [tmp_path]
    steam.find_workshop_base_path.return_value = tmp_path
    downloader = AsyncMock()
    dl = LaunchDownloader(steam, downloader)
    with patch("asyncio.wait_for", side_effect=TimeoutError()):
        result = await dl.download_mods(["1"])
    assert result.success is False


@pytest.mark.asyncio
async def test_download_mods_exception(tmp_path: Path) -> None:
    from unittest.mock import AsyncMock

    from core.services.infra.launch.launch_downloader import LaunchDownloader

    steam = AsyncMock()
    steam.get_steam_library_paths.return_value = [tmp_path]
    steam.find_workshop_base_path.return_value = tmp_path
    downloader = AsyncMock()
    downloader.download_mods.side_effect = OSError("boom")
    dl = LaunchDownloader(steam, downloader)
    result = await dl.download_mods(["1"])
    assert result.success is False


@pytest.mark.asyncio
async def test_download_mods_partial_failure(tmp_path: Path) -> None:
    """Returns failure when only some mods are downloaded."""
    from unittest.mock import AsyncMock

    from core.services.infra.launch.launch_downloader import LaunchDownloader

    steam = AsyncMock()
    steam.get_steam_library_paths.return_value = [tmp_path]
    steam.find_workshop_base_path.return_value = tmp_path
    downloader = AsyncMock()
    downloader.download_mods.return_value = ["1"]
    dl = LaunchDownloader(steam, downloader)
    result = await dl.download_mods(["1", "2", "3"])
    assert result.success is False
    assert "3" in result.message


# _build_launch_command (with mods)


def test_build_launch_command_with_mods() -> None:
    from core.services.infra.launch.launch_builder import LaunchBuilder

    mfs = MagicMock()
    mfs.create_mod_symlinks.return_value = {"success": True}
    mfs.build_mod_string.return_value = "@123;@456"
    builder = LaunchBuilder(mfs, FakePrefs({}))
    server_data: dict[str, Any] = {
        "server_ip": "1.2.3.4",
        "server_port": 2302,
        "workshop_base_path": "/ws",
        "dayz_game_path": "/dayz",
        "final_mod_ids": ["123", "456"],
    }
    params = builder.build_launch_command(server_data, ["123", "456"])
    assert params["mod_string"].startswith("-mod=@123")
    assert "mods_file_path" in params


def test_build_launch_command_symlink_failure() -> None:
    from core.services.infra.launch.launch_builder import LaunchBuilder

    mfs = MagicMock()
    mfs.create_mod_symlinks.return_value = {"success": False, "failed": ["123"]}
    builder = LaunchBuilder(mfs, FakePrefs({}))
    server_data: dict[str, Any] = {
        "server_ip": "1.2.3.4",
        "server_port": 2302,
        "workshop_base_path": "/ws",
        "dayz_game_path": "/dayz",
        "final_mod_ids": ["123"],
    }
    with pytest.raises(RuntimeError):
        builder.build_launch_command(server_data, ["123"])


def test_build_launch_command_missing_paths() -> None:
    from core.services.infra.launch.launch_builder import LaunchBuilder

    builder = LaunchBuilder(MagicMock(), FakePrefs({}))
    server_data: dict[str, Any] = {
        "server_ip": "1.2.3.4",
        "server_port": 2302,
        "workshop_base_path": None,
        "dayz_game_path": "/dayz",
        "final_mod_ids": ["123"],
    }
    with pytest.raises(RuntimeError, match="Missing paths"):
        builder.build_launch_command(server_data, ["123"])


def test_build_launch_command_missing_mod_sources_fails() -> None:
    """A vanished mod source must fail the build, not launch a partial set."""
    from core.services.infra.launch.launch_builder import LaunchBuilder

    mfs = MagicMock()
    mfs.create_mod_symlinks.return_value = {"success": True, "missing": ["999"]}
    builder = LaunchBuilder(mfs, FakePrefs({}))
    server_data: dict[str, Any] = {
        "server_ip": "1.2.3.4",
        "server_port": 2302,
        "workshop_base_path": "/ws",
        "dayz_game_path": "/dayz",
        "final_mod_ids": ["999"],
        "mods_file_path": "/stale/dayzqt_mods_old.txt",
    }
    with pytest.raises(RuntimeError, match="source folders missing"):
        builder.build_launch_command(server_data, ["999"])
    assert "mods_file_path" not in server_data


# build_mod_parameter / create_mods_file


def test_build_mod_parameter_normal() -> None:
    from core.services.infra.launch.launch_components import build_mod_parameter

    mod_string, path = build_mod_parameter("@123;@456", 2, MagicMock())
    assert mod_string == "-mod=@123;@456"
    assert path is None


def test_build_mod_parameter_over_threshold(tmp_path: Path) -> None:
    from core.services.infra.launch.launch_components import build_mod_parameter

    mod_string, path = build_mod_parameter("@123;@456", 2, MagicMock(), threshold=1)
    assert path is not None
    assert mod_string == f"-mod={path}"
    assert Path(path).read_text(encoding="utf-8") == "@123;@456"
    Path(path).unlink(missing_ok=True)


def test_build_mod_parameter_over_threshold_file_failure() -> None:
    from core.services.infra.launch.launch_components import build_mod_parameter

    with patch(
        "core.services.infra.launch.launch_components.create_mods_file",
        return_value=None,
    ):
        mod_string, path = build_mod_parameter("@123;@456", 2, MagicMock(), threshold=1)
    assert mod_string == "-mod=@123;@456"
    assert path is None


def test_create_mods_file(tmp_path: Path) -> None:
    from core.services.infra.launch.launch_components import create_mods_file

    path = create_mods_file("-mod=@1", MagicMock())
    assert path is not None
    assert Path(path).read_text(encoding="utf-8") == "-mod=@1"
    Path(path).unlink(missing_ok=True)


def test_create_mods_file_oserror_fallback() -> None:
    from core.services.infra.launch.launch_components import create_mods_file

    with patch("builtins.open", side_effect=OSError("denied")):
        result = create_mods_file("-mod=@1", MagicMock())
    assert result is None


# _validate_and_prepare_mods (direct)


@pytest.mark.asyncio
async def test_validate_and_prepare_no_address() -> None:
    svc = _service()
    result = await svc._validate_and_prepare_mods({"server_ip": None}, False)
    assert result.success is False


@pytest.mark.asyncio
async def test_validate_and_prepare_no_mods(tmp_path: Path) -> None:
    from unittest.mock import AsyncMock

    steam = AsyncMock()
    steam.get_steam_library_paths.return_value = [tmp_path]
    svc = _service(steam_service=steam, preferences=FakePrefs({}))
    server_data: dict[str, Any] = {
        "server_ip": "1.2.3.4",
        "server_port": 2302,
        "workshop_base_path": tmp_path,
        "details": {"modIds": []},
    }
    result = await svc._validate_and_prepare_mods(server_data, False)
    assert result.success is True


@pytest.mark.asyncio
async def test_validate_and_prepare_missing_path(tmp_path: Path) -> None:
    svc = _service(preferences=FakePrefs({}))
    server_data: dict[str, Any] = {
        "server_ip": "1.2.3.4",
        "server_port": 2302,
        "workshop_base_path": None,
        "details": {"modIds": ["12345678"]},
    }
    result = await svc._validate_and_prepare_mods(server_data, False)
    assert result.success is False


@pytest.mark.asyncio
async def test_validate_and_prepare_with_missing_mods(tmp_path: Path) -> None:
    from unittest.mock import AsyncMock

    steam = AsyncMock()
    steam.get_steam_library_paths.return_value = [tmp_path]
    steam.find_workshop_base_path.return_value = tmp_path
    downloader = AsyncMock()
    downloader.download_mods.return_value = ["12345678"]
    svc = _service(
        steam_service=steam,
        preferences=FakePrefs({}),
        workshop_mod_downloader=downloader,
    )
    server_data: dict[str, Any] = {
        "server_ip": "1.2.3.4",
        "server_port": 2302,
        "workshop_base_path": tmp_path,
        "details": {"modIds": ["12345678"]},
    }
    result = await svc._validate_and_prepare_mods(server_data, False)
    assert result.success is True
    assert result.downloaded_mods == ["12345678"]


@pytest.mark.asyncio
async def test_validate_and_prepare_download_failure(tmp_path: Path) -> None:
    from unittest.mock import AsyncMock

    steam = AsyncMock()
    steam.get_steam_library_paths.return_value = [tmp_path]
    steam.find_workshop_base_path.return_value = tmp_path
    downloader = AsyncMock()
    downloader.download_mods.return_value = []
    svc = _service(
        steam_service=steam,
        preferences=FakePrefs({}),
        workshop_mod_downloader=downloader,
    )
    server_data: dict[str, Any] = {
        "server_ip": "1.2.3.4",
        "server_port": 2302,
        "workshop_base_path": tmp_path,
        "details": {"modIds": ["12345678"]},
    }
    result = await svc._validate_and_prepare_mods(server_data, False)
    assert result.success is False


@pytest.mark.asyncio
async def test_validate_and_prepare_thread_error(tmp_path: Path) -> None:
    from unittest.mock import AsyncMock

    steam = AsyncMock()
    steam.get_steam_library_paths.return_value = [tmp_path]
    svc = _service(steam_service=steam, preferences=FakePrefs({}))
    server_data: dict[str, Any] = {
        "server_ip": "1.2.3.4",
        "server_port": 2302,
        "workshop_base_path": tmp_path,
        "details": {"modIds": ["12345678"]},
    }

    def _boom(*args: Any, **kwargs: Any) -> Any:
        raise OSError("boom")

    with patch.object(svc._validator, "find_missing_and_outdated_mods", _boom):
        result = await svc._validate_and_prepare_mods(server_data, False)
    assert result.success is False


# prepare_launch / launch_game full orchestration


@pytest.mark.asyncio
async def test_prepare_launch_with_mods(tmp_path: Path) -> None:
    from unittest.mock import AsyncMock

    steam = AsyncMock()
    steam.get_steam_library_paths.return_value = [tmp_path]
    steam.find_workshop_base_path.return_value = tmp_path
    steam.find_dayz_game_path.return_value = tmp_path / "dayz"
    steam.validate_dayz_prerequisites.return_value = {"valid": True}
    mfs = MagicMock()
    mfs.create_mod_symlinks.return_value = {"success": True}
    mfs.build_mod_string.return_value = "@12345678;@12345679"
    svc = _service(steam_service=steam, preferences=FakePrefs({}), mod_file_system=mfs)
    content = tmp_path / "content" / "221100"
    for mid in ["12345678", "12345679"]:
        d = content / mid
        d.mkdir(parents=True)
        (d / "meta.cpp").write_text("x", encoding="utf-8")
    server_data: dict[str, Any] = {
        "ip": "1.2.3.4",
        "port": 2302,
        "details": {"modIds": ["12345678", "12345679"]},
    }
    result = await svc.prepare_launch(server_data)
    assert result.success is True
    assert result.launch_params is not None
    assert result.launch_params["mod_string"].startswith("-mod=")


@pytest.mark.asyncio
async def test_prepare_launch_mod_download_failure(tmp_path: Path) -> None:
    from unittest.mock import AsyncMock

    steam = AsyncMock()
    steam.get_steam_library_paths.return_value = [tmp_path]
    steam.find_workshop_base_path.return_value = tmp_path
    steam.find_dayz_game_path.return_value = tmp_path / "dayz"
    steam.validate_dayz_prerequisites.return_value = {"valid": True}
    downloader = AsyncMock()
    downloader.download_mods.return_value = []
    svc = _service(
        steam_service=steam,
        preferences=FakePrefs({}),
        mod_file_system=MagicMock(),
        workshop_mod_downloader=downloader,
    )
    server_data: dict[str, Any] = {
        "ip": "1.2.3.4",
        "port": 2302,
        "details": {"modIds": ["12345678"]},
    }
    result = await svc.prepare_launch(server_data)
    assert result.success is False


@pytest.mark.asyncio
async def test_launch_game_prepared_params_success() -> None:
    svc = _service(preferences=FakePrefs({}))
    svc._revalidate_for_final_launch = AsyncMock(  # type: ignore[method-assign]
        return_value=GameLaunchResult(True, "revalidation ok")
    )
    svc._executor._execute_launch = AsyncMock(  # type: ignore[method-assign]
        return_value=GameLaunchResult(True, "ok")
    )
    result = await svc.launch_game(
        {"ip": "1.2.3.4", "port": 2302},
        prepared_launch_params={"ip": "1.2.3.4", "port": 2302},
    )
    assert result.success is True


@pytest.mark.asyncio
async def test_launch_game_prepared_params_failure() -> None:
    svc = _service(preferences=FakePrefs({}))
    svc._revalidate_for_final_launch = AsyncMock(  # type: ignore[method-assign]
        return_value=GameLaunchResult(True, "revalidation ok")
    )
    svc._executor._execute_launch = AsyncMock(  # type: ignore[method-assign]
        return_value=GameLaunchResult(False, "fail")
    )
    result = await svc.launch_game(
        {"ip": "1.2.3.4", "port": 2302},
        prepared_launch_params={"ip": "1.2.3.4", "port": 2302},
    )
    assert result.success is False
    assert result.message == "fail"


@pytest.mark.asyncio
async def test_launch_game_prepared_params_mismatched_server() -> None:
    svc = _service(preferences=FakePrefs({}))
    svc._revalidate_for_final_launch = AsyncMock(  # type: ignore[method-assign]
        return_value=GameLaunchResult(True, "revalidation ok")
    )
    svc._executor._execute_launch = AsyncMock(  # type: ignore[method-assign]
        return_value=GameLaunchResult(True, "ok")
    )
    result = await svc.launch_game(
        {"ip": "5.6.7.8", "port": 2302},
        prepared_launch_params={"ip": "1.2.3.4", "port": 2302},
    )
    assert result.success is False
    svc._revalidate_for_final_launch.assert_not_called()
    svc._executor._execute_launch.assert_not_called()


@pytest.mark.asyncio
async def test_launch_game_full_success(tmp_path: Path) -> None:
    from unittest.mock import AsyncMock

    steam = AsyncMock()
    steam.get_steam_library_paths.return_value = [tmp_path]
    steam.find_workshop_base_path.return_value = tmp_path
    steam.find_dayz_game_path.return_value = tmp_path / "dayz"
    steam.validate_dayz_prerequisites.return_value = {"valid": True}
    svc = _service(steam_service=steam, preferences=FakePrefs({}))
    svc._executor._execute_launch = AsyncMock(  # type: ignore[method-assign]
        return_value=GameLaunchResult(True, "ok")
    )
    server_data: dict[str, Any] = {"ip": "1.2.3.4", "port": 2302}
    result = await svc.launch_game(server_data)
    assert result.success is True


# _clean_dayz_logs_if_enabled


@pytest.mark.asyncio
async def test_clean_dayz_logs_success() -> None:
    svc = _service(preferences=FakePrefs({}))
    with patch(
        "core.services.infra.launch.launch_executor.clean_dayz_logs_on_launch",
        new_callable=AsyncMock,
    ):
        await svc._executor._clean_dayz_logs_if_enabled()


@pytest.mark.asyncio
async def test_clean_dayz_logs_error_suppressed() -> None:
    svc = _service(preferences=FakePrefs({}))
    with patch(
        "core.services.infra.launch.launch_executor.clean_dayz_logs_on_launch",
        new_callable=AsyncMock,
        side_effect=RuntimeError("boom"),
    ):
        await svc._executor._clean_dayz_logs_if_enabled()


# _sync_steam_launch_options


@pytest.mark.asyncio
async def test_sync_launch_options_no_steam_path() -> None:
    from unittest.mock import AsyncMock

    steam = AsyncMock()
    steam.find_steam_path.return_value = None
    svc = _service(steam_service=steam, preferences=FakePrefs({}))
    await svc._executor._sync_steam_launch_options({})


@pytest.mark.asyncio
async def test_sync_launch_options_read_none(tmp_path: Path) -> None:
    from unittest.mock import AsyncMock

    steam = AsyncMock()
    steam.find_steam_path.return_value = tmp_path
    svc = _service(steam_service=steam, preferences=FakePrefs({}))
    svc._executor._launch_options_service = MagicMock()
    svc._executor._launch_options_service.read_launch_options.return_value = None
    with patch(
        "core.services.infra.launch.launch_executor.build_launch_options",
        return_value="DESIRED",
    ):
        await svc._executor._sync_steam_launch_options({})


@pytest.mark.asyncio
async def test_sync_launch_options_up_to_date(tmp_path: Path) -> None:
    from unittest.mock import AsyncMock

    steam = AsyncMock()
    steam.find_steam_path.return_value = tmp_path
    svc = _service(steam_service=steam, preferences=FakePrefs({}))
    svc._executor._launch_options_service = MagicMock()
    svc._executor._launch_options_service.read_launch_options.return_value = "DESIRED"
    with patch(
        "core.services.infra.launch.launch_executor.build_launch_options",
        return_value="DESIRED",
    ):
        await svc._executor._sync_steam_launch_options({})


@pytest.mark.asyncio
async def test_sync_launch_options_user_managed(tmp_path: Path) -> None:
    from unittest.mock import AsyncMock

    steam = AsyncMock()
    steam.find_steam_path.return_value = tmp_path
    svc = _service(
        steam_service=steam,
        preferences=FakePrefs({"steam_launch_options_last_written": "X"}),
    )
    svc._executor._launch_options_service = MagicMock()
    svc._executor._launch_options_service.read_launch_options.return_value = "USER"
    with patch(
        "core.services.infra.launch.launch_executor.build_launch_options",
        return_value="DESIRED",
    ):
        await svc._executor._sync_steam_launch_options({})


# --------------------------------------------------------------------------- #
# Remaining uncovered lines: prepare_launch failure, _validate_prerequisites,
# _validate_and_prepare_mods status callbacks, _download_mods edge cases,
# _execute_launch PipeWire error, _schedule_pipewire_restoration phases,
# _create_mods_file edge cases
# --------------------------------------------------------------------------- #


@pytest.mark.asyncio
async def test_prepare_launch_mod_validation_failure(tmp_path: Path) -> None:
    steam = AsyncMock()
    steam.get_steam_library_paths.return_value = [tmp_path]
    steam.find_workshop_base_path.return_value = tmp_path
    steam.find_dayz_game_path.return_value = tmp_path / "dayz"
    steam.validate_dayz_prerequisites.return_value = {"valid": True}
    svc = _service(steam_service=steam, preferences=FakePrefs({}))
    server_data: dict[str, Any] = {"ip": "1.2.3.4", "port": 2302}

    def _boom(*args: Any, **kwargs: Any) -> Any:
        raise OSError("mod boom")

    with patch.object(svc, "_validate_and_prepare_mods", _boom):
        result = await svc.prepare_launch(server_data)
    assert result.success is False


@pytest.mark.asyncio
async def test_launch_game_mod_validation_failure(tmp_path: Path) -> None:
    steam = AsyncMock()
    steam.get_steam_library_paths.return_value = [tmp_path]
    steam.find_workshop_base_path.return_value = tmp_path
    steam.find_dayz_game_path.return_value = tmp_path / "dayz"
    steam.validate_dayz_prerequisites.return_value = {"valid": True}
    svc = _service(steam_service=steam, preferences=FakePrefs({}))
    svc._executor._execute_launch = AsyncMock(  # type: ignore[method-assign]
        return_value=GameLaunchResult(True, "ok")
    )
    server_data: dict[str, Any] = {"ip": "1.2.3.4", "port": 2302}

    async def _failed(*args: Any, **kwargs: Any) -> GameLaunchResult:
        return GameLaunchResult(False, "mod validation failed")

    with patch.object(svc, "_validate_and_prepare_mods", _failed):
        result = await svc.launch_game(server_data)
    assert result.success is False


@pytest.mark.asyncio
async def test_launch_game_launch_failed(tmp_path: Path) -> None:
    steam = AsyncMock()
    steam.get_steam_library_paths.return_value = [tmp_path]
    steam.find_workshop_base_path.return_value = tmp_path
    steam.find_dayz_game_path.return_value = tmp_path / "dayz"
    steam.validate_dayz_prerequisites.return_value = {"valid": True}
    svc = _service(steam_service=steam, preferences=FakePrefs({}))
    svc._executor._launch_dayz = MagicMock(  # type: ignore[method-assign]
        return_value=False
    )
    svc._executor._sync_steam_launch_options = AsyncMock()  # type: ignore[method-assign]
    svc._executor._schedule_pipewire_restoration = MagicMock()  # type: ignore[method-assign]
    with patch(
        "core.services.infra.launch.launch_executor.clean_dayz_logs_on_launch",
        new_callable=AsyncMock,
    ):
        result = await svc.launch_game({"ip": "1.2.3.4", "port": 2302})
    assert result.success is False


@pytest.mark.asyncio
async def test_validate_prerequisites_no_ip_port(tmp_path: Path) -> None:
    steam = AsyncMock()
    steam.get_steam_library_paths.return_value = [tmp_path]
    svc = _service(steam_service=steam, preferences=FakePrefs({}))
    with pytest.raises(ValueError, match="Server IP and port required"):
        await svc._validator.validate_prerequisites({"server_ip": None})


@pytest.mark.asyncio
async def test_validate_prerequisites_no_workshop(tmp_path: Path) -> None:
    steam = AsyncMock()
    steam.get_steam_library_paths.return_value = [tmp_path]
    steam.find_workshop_base_path.return_value = None
    svc = _service(steam_service=steam, preferences=FakePrefs({}))
    with pytest.raises(RuntimeError):
        await svc._validator.validate_prerequisites(
            {"server_ip": "1.2.3.4", "server_port": 2302}
        )


@pytest.mark.asyncio
async def test_validate_prerequisites_no_dayz(tmp_path: Path) -> None:
    steam = AsyncMock()
    steam.get_steam_library_paths.return_value = [tmp_path]
    steam.find_workshop_base_path.return_value = tmp_path
    steam.find_dayz_game_path.return_value = None
    svc = _service(steam_service=steam, preferences=FakePrefs({}))
    with pytest.raises(RuntimeError):
        await svc._validator.validate_prerequisites(
            {"server_ip": "1.2.3.4", "server_port": 2302}
        )


@pytest.mark.asyncio
async def test_validate_mods_status_callback_not_force(tmp_path: Path) -> None:
    steam = AsyncMock()
    steam.get_steam_library_paths.return_value = [tmp_path]
    svc = _service(steam_service=steam, preferences=FakePrefs({}))
    server_data: dict[str, Any] = {
        "server_ip": "1.2.3.4",
        "server_port": 2302,
        "workshop_base_path": tmp_path,
        "details": {"modIds": []},
    }
    status_calls: list[str] = []

    def _status(msg: str) -> None:
        status_calls.append(msg)

    result = await svc._validate_and_prepare_mods(server_data, False, _status)
    assert result.success is True
    assert "Checking for mod updates..." in status_calls


@pytest.mark.asyncio
async def test_validate_mods_mod_ids_no_len(tmp_path: Path) -> None:
    steam = AsyncMock()
    steam.get_steam_library_paths.return_value = [tmp_path]
    svc = _service(steam_service=steam, preferences=FakePrefs({}))

    class _NoLen:
        pass

    with (
        patch.object(
            LaunchValidator, "get_server_mod_list", staticmethod(lambda _: _NoLen())
        ),
        pytest.raises(TypeError, match="has no len"),
    ):
        await svc._validate_and_prepare_mods(
            {
                "server_ip": "1.2.3.4",
                "server_port": 2302,
                "workshop_base_path": tmp_path,
            },
            False,
        )


@pytest.mark.asyncio
async def test_validate_mods_no_mods_status_callback(tmp_path: Path) -> None:
    steam = AsyncMock()
    steam.get_steam_library_paths.return_value = [tmp_path]
    svc = _service(steam_service=steam, preferences=FakePrefs({}))
    status_calls: list[str] = []

    def _status(msg: str) -> None:
        status_calls.append(msg)

    result = await svc._validate_and_prepare_mods(
        {"server_ip": "1.2.3.4", "server_port": 2302, "workshop_base_path": tmp_path},
        False,
        _status,
    )
    assert result.success is True
    assert "No mods required for this server" in status_calls


@pytest.mark.asyncio
async def test_validate_mods_download_status_callback(tmp_path: Path) -> None:
    steam = AsyncMock()
    steam.get_steam_library_paths.return_value = [tmp_path]
    steam.find_workshop_base_path.return_value = tmp_path
    downloader = AsyncMock()
    downloader.download_mods.return_value = ["12345678"]
    svc = _service(
        steam_service=steam,
        preferences=FakePrefs({}),
        workshop_mod_downloader=downloader,
    )

    status_calls: list[str] = []

    def _status(msg: str) -> None:
        status_calls.append(msg)

    server_data: dict[str, Any] = {
        "server_ip": "1.2.3.4",
        "server_port": 2302,
        "workshop_base_path": tmp_path,
        "details": {"modIds": ["12345678"]},
    }
    result = await svc._validate_and_prepare_mods(server_data, False, _status)
    assert result.success is True
    assert any("Downloading" in s for s in status_calls)


@pytest.mark.asyncio
async def test_validate_mods_timestamp_update(tmp_path: Path) -> None:
    steam = AsyncMock()
    steam.get_steam_library_paths.return_value = [tmp_path]
    steam.find_workshop_base_path.return_value = tmp_path
    downloader = AsyncMock()
    downloader.download_mods.return_value = ["12345678"]
    svc = _service(
        steam_service=steam,
        preferences=FakePrefs({}),
        workshop_mod_downloader=downloader,
    )

    async def _return_outdated(*args: Any, **kwargs: Any) -> GameLaunchResult:
        return GameLaunchResult(
            True, "Downloaded 1 mods", downloaded_mods=["12345678"], downloaded_size=100
        )

    with (
        patch.object(
            svc._validator,
            "find_missing_and_outdated_mods",
            return_value={"missing_mods": ["12345678"], "outdated_mods": ["999"]},
        ),
        patch.object(svc._downloader, "download_mods", side_effect=_return_outdated),
    ):
        server_data: dict[str, Any] = {
            "server_ip": "1.2.3.4",
            "server_port": 2302,
            "workshop_base_path": tmp_path,
            "details": {"modIds": ["12345678"]},
        }
        result = await svc._validate_and_prepare_mods(
            server_data, False, None, None, None, {"cancelled": False}
        )
    assert result.success is True


@pytest.mark.asyncio
async def test_download_mods_downloader_becomes_falsy(tmp_path: Path) -> None:
    steam = AsyncMock()
    steam.get_steam_library_paths.return_value = [tmp_path]
    steam.find_workshop_base_path.return_value = tmp_path

    class _FlipFlop:
        """Truth y on first bool() check (line 754), falsy on second (line 794)."""

        _count: int = 0

        async def download_mods(self, **kwargs: Any) -> list[str]:
            return []

        def __bool__(self) -> bool:
            self._count += 1
            return self._count <= 1

    svc = _service(
        steam_service=steam,
        workshop_mod_downloader=_FlipFlop(),
    )
    result = await svc._downloader.download_mods(["1"], None, [], None)
    assert result.success is False
    assert "mods downloaded" in result.message


@pytest.mark.asyncio
async def test_download_mods_exception_timed_out(tmp_path: Path) -> None:
    steam = AsyncMock()
    steam.get_steam_library_paths.return_value = [tmp_path]
    steam.find_workshop_base_path.return_value = tmp_path

    async def _raise(*args: Any, **kwargs: Any) -> list[str]:
        raise OSError("operation timed out")

    downloader = AsyncMock()
    downloader.download_mods.side_effect = _raise
    svc = _service(
        steam_service=steam,
        workshop_mod_downloader=downloader,
    )
    result = await svc._downloader.download_mods(["1"], None, [], None)
    assert result.success is False


def test_build_launch_command_stores_mods_file_path() -> None:
    from core.services.infra.launch.launch_builder import LaunchBuilder

    mfs = MagicMock()
    mfs.create_mod_symlinks.return_value = {"success": True}
    mfs.build_mod_string.return_value = "@123;@456"
    builder = LaunchBuilder(mfs, FakePrefs({}))
    server_data: dict[str, Any] = {
        "server_ip": "1.2.3.4",
        "server_port": 2302,
        "workshop_base_path": "/ws",
        "dayz_game_path": "/dayz",
        "final_mod_ids": ["123", "456"],
    }
    with patch(
        "core.services.infra.launch.launch_components.build_mod_parameter",
        return_value=("-mod=/tmp/dayzqt_mods.txt", "/tmp/dayzqt_mods.txt"),
    ):
        params = builder.build_launch_command(server_data, ["123", "456"])
    assert "mods_file_path" in params
    assert params["mods_file_path"] is not None
    if params.get("mods_file_path"):
        Path(params["mods_file_path"]).unlink(missing_ok=True)


@pytest.mark.asyncio
async def test_execute_launch_pipewire_exception() -> None:
    steam = AsyncMock()
    steam.ensure_steam_running.return_value = True
    svc = _service(steam_service=steam, preferences=FakePrefs({}))
    svc._executor._launch_dayz = MagicMock(  # type: ignore[method-assign]
        return_value=True
    )
    svc._executor._wait_for_dayz_process = AsyncMock(  # type: ignore[method-assign]
        return_value=True
    )
    svc._executor._sync_steam_launch_options = AsyncMock()  # type: ignore[method-assign]
    svc._executor._schedule_pipewire_restoration = MagicMock()  # type: ignore[method-assign]

    with (
        patch(
            "core.services.infra.launch.launch_executor.clean_dayz_logs_on_launch",
            new_callable=AsyncMock,
        ),
        patch(
            "subprocess.run",
            side_effect=OSError("pw-metadata not found"),
        ),
    ):
        result = await svc._executor._execute_launch(
            {
                "ip": "1.2.3.4",
                "port": 2302,
                "audio_env_dict": {},
                "pipewire_low_latency": True,
                "pipewire_quantum": 512,
            }
        )
    assert result.success is True


def test_schedule_pipewire_subprocess_error(monkeypatch: Any) -> None:
    import threading

    class _SyncThread:
        def __init__(self, target: Any = None, **kwargs: Any) -> None:
            self._target: Any = target

        def start(self) -> None:
            self._target()

        def join(self) -> None:
            pass

    monkeypatch.setattr(threading, "Thread", _SyncThread)

    call_count = {"n": 0}

    def _run(*args: Any, **kwargs: Any) -> subprocess.CompletedProcess[str]:
        cmd = list(args[0]) if args else []
        call_count["n"] += 1
        if cmd and cmd[0] == "pgrep":
            raise subprocess.CalledProcessError(1, cmd)
        return subprocess.CompletedProcess(args=cmd, returncode=0, stdout="", stderr="")

    svc = _service(preferences=FakePrefs({}))
    svc._executor.GAME_APPEARANCE_TIMEOUT = 0.01  # type: ignore[assignment]
    svc._executor.GAME_MONITOR_INTERVAL = 0.001  # type: ignore[assignment]
    svc._executor.GAME_APPEARANCE_POLL_INTERVAL = 0.001
    with patch("subprocess.run", side_effect=_run):
        svc._executor._schedule_pipewire_restoration({})
    assert call_count["n"] >= 1


def test_schedule_pipewire_game_appears_then_exits(monkeypatch: Any) -> None:
    import threading

    class _SyncThread:
        def __init__(self, target: Any = None, **kwargs: Any) -> None:
            self._target: Any = target

        def start(self) -> None:
            self._target()

        def join(self) -> None:
            pass

    monkeypatch.setattr(threading, "Thread", _SyncThread)

    state = {"checked": 0}

    def _run(*args: Any, **kwargs: Any) -> subprocess.CompletedProcess[str]:
        cmd = list(args[0]) if args else []
        if cmd and cmd[0] == "pgrep":
            state["checked"] += 1
            if state["checked"] <= 2:
                return subprocess.CompletedProcess(
                    args=cmd, returncode=0, stdout="found", stderr=""
                )
            return subprocess.CompletedProcess(
                args=cmd, returncode=1, stdout="", stderr=""
            )
        return subprocess.CompletedProcess(args=cmd, returncode=0, stdout="", stderr="")

    svc = _service(preferences=FakePrefs({}))
    svc._executor.GAME_APPEARANCE_TIMEOUT = 120
    svc._executor.GAME_MONITOR_INTERVAL = 0.001  # type: ignore[assignment]
    svc._executor.GAME_APPEARANCE_POLL_INTERVAL = 0.001
    with patch("subprocess.run", side_effect=_run):
        svc._executor._schedule_pipewire_restoration(
            {"clock.force-rate": "48000", "clock.force-quantum": "512"}
        )
    assert state["checked"] >= 3


def test_schedule_pipewire_restore_quantum(monkeypatch: Any) -> None:
    import threading

    class _SyncThread:
        def __init__(self, target: Any = None, **kwargs: Any) -> None:
            self._target: Any = target

        def start(self) -> None:
            self._target()

        def join(self) -> None:
            pass

    monkeypatch.setattr(threading, "Thread", _SyncThread)

    pgrep_calls = {"n": 0}

    def _run(*args: Any, **kwargs: Any) -> subprocess.CompletedProcess[str]:
        cmd = list(args[0]) if args else []
        if cmd and cmd[0] == "pgrep":
            pgrep_calls["n"] += 1
            if pgrep_calls["n"] <= 2:
                return subprocess.CompletedProcess(
                    args=cmd, returncode=0, stdout="found", stderr=""
                )
            return subprocess.CompletedProcess(
                args=cmd, returncode=1, stdout="", stderr=""
            )
        return subprocess.CompletedProcess(args=cmd, returncode=0, stdout="", stderr="")

    svc = _service(preferences=FakePrefs({}))
    svc._executor.GAME_APPEARANCE_TIMEOUT = 120
    svc._executor.GAME_MONITOR_INTERVAL = 0.001  # type: ignore[assignment]
    svc._executor.GAME_APPEARANCE_POLL_INTERVAL = 0.001
    with patch("subprocess.run", side_effect=_run):
        svc._executor._schedule_pipewire_restoration(
            {"clock.force-rate": "48000", "clock.force-quantum": "512"}
        )
    assert pgrep_calls["n"] >= 3


def test_schedule_pipewire_restore_exception(monkeypatch: Any) -> None:
    import threading

    class _SyncThread:
        def __init__(self, target: Any = None, **kwargs: Any) -> None:
            self._target: Any = target

        def start(self) -> None:
            self._target()

        def join(self) -> None:
            pass

    monkeypatch.setattr(threading, "Thread", _SyncThread)

    state = {"checked": 0}

    def _run(*args: Any, **kwargs: Any) -> subprocess.CompletedProcess[str]:
        cmd = list(args[0]) if args else []
        if cmd and cmd[0] == "pgrep":
            state["checked"] += 1
            if state["checked"] <= 2:
                return subprocess.CompletedProcess(
                    args=cmd, returncode=0, stdout="found", stderr=""
                )
            return subprocess.CompletedProcess(
                args=cmd, returncode=1, stdout="", stderr=""
            )
        if cmd and cmd[0] == "pw-metadata":
            raise subprocess.CalledProcessError(1, cmd)
        return subprocess.CompletedProcess(args=cmd, returncode=0, stdout="", stderr="")

    svc = _service(preferences=FakePrefs({}))
    svc._executor.GAME_APPEARANCE_TIMEOUT = 120
    svc._executor.GAME_MONITOR_INTERVAL = 0.001  # type: ignore[assignment]
    svc._executor.GAME_APPEARANCE_POLL_INTERVAL = 0.001
    with patch("subprocess.run", side_effect=_run):
        svc._executor._schedule_pipewire_restoration({"clock.force-rate": "48000"})


def test_create_mods_file_unique_path(tmp_path: Path) -> None:
    existing = tmp_path / "dayzqt_mods.txt"
    existing.write_text("old", encoding="utf-8")

    result = create_mods_file("-mod=@1", MagicMock())

    assert result is not None
    assert result != str(existing)
    assert Path(result).read_text(encoding="utf-8") == "-mod=@1"
    assert existing.read_text(encoding="utf-8") == "old"
    Path(result).unlink(missing_ok=True)


def test_create_mods_file_write_oserror_cleanup() -> None:
    original_open = open

    def _open(path: str, mode: str = "r", *args: Any, **kwargs: Any) -> Any:
        if "w" in mode:
            raise OSError("write denied")
        return original_open(path, mode, *args, **kwargs)

    with patch("builtins.open", side_effect=_open):
        result = create_mods_file("-mod=@1", MagicMock())

    assert result is None


@pytest.mark.asyncio
async def test_sync_launch_options_user_managed_no_injection(tmp_path: Path) -> None:
    steam = AsyncMock()
    steam.find_steam_path.return_value = tmp_path
    svc = _service(
        steam_service=steam,
        preferences=FakePrefs({"steam_launch_options_last_written": "USER"}),
    )
    svc._executor._launch_options_service = MagicMock()
    svc._executor._launch_options_service.read_launch_options.return_value = "DIFFERENT"
    with patch(
        "core.services.infra.launch.launch_executor.build_launch_options",
        return_value="",
    ):
        await svc._executor._sync_steam_launch_options({"env": "val"})


def test_create_mods_file_write_fails(tmp_path: Path) -> None:
    _open = open

    def _open_path(path: str, mode: str = "r", *args: Any, **kwargs: Any) -> Any:
        if "w" in mode:
            raise OSError("write denied")
        return _open(path, mode, *args, **kwargs)

    with patch("builtins.open", side_effect=_open_path):
        result = create_mods_file("-mod=@1", MagicMock())

    assert result is None


@pytest.mark.asyncio
async def test_sync_launch_options_updates(tmp_path: Path) -> None:
    from unittest.mock import AsyncMock

    steam = AsyncMock()
    steam.find_steam_path.return_value = tmp_path
    steam.shutdown_steam_client.return_value = True
    svc = _service(steam_service=steam, preferences=FakePrefs({}))
    svc._executor._launch_options_service = MagicMock()
    svc._executor._launch_options_service.read_launch_options.side_effect = [
        "OLD",
        "DESIRED",
    ]
    svc._executor._launch_options_service.write_launch_options.return_value = True
    with patch(
        "core.services.infra.launch.launch_executor.build_launch_options",
        return_value="DESIRED",
    ):
        await svc._executor._sync_steam_launch_options({})
    assert svc.preferences.get("steam_launch_options_last_written") == "DESIRED"


@pytest.mark.asyncio
async def test_sync_launch_options_shutdown_fails(tmp_path: Path) -> None:
    from unittest.mock import AsyncMock

    steam = AsyncMock()
    steam.find_steam_path.return_value = tmp_path
    steam.shutdown_steam_client.return_value = False
    svc = _service(steam_service=steam, preferences=FakePrefs({}))
    svc._executor._launch_options_service = MagicMock()
    svc._executor._launch_options_service.read_launch_options.return_value = "OLD"
    with patch(
        "core.services.infra.launch.launch_executor.build_launch_options",
        return_value="DESIRED",
    ):
        await svc._executor._sync_steam_launch_options({})


# _execute_dayz_launch / _launch_dayz


def test_execute_dayz_launch_no_service() -> None:
    svc = _service(dayzqt=None)
    with pytest.raises(RuntimeError, match="DayZQt service not available"):
        svc._executor._execute_dayz_launch(
            {
                "ip": "1",
                "port": 2,
                "mod_string": "-mod=@1",
                "player_name": "x",
                "ui_options": {},
                "performance_options": {},
                "extra_params": "",
            }
        )


def test_execute_dayz_launch_success() -> None:
    dayzqt = MagicMock()
    dayzqt.launch_dayz.return_value = None
    svc = _service(dayzqt=dayzqt)
    with patch("core.services.infra.launch.launch_executor.async_runtime") as rt:
        rt.submit_coroutine.return_value.result.return_value = None
        assert (
            svc._executor._execute_dayz_launch(
                {
                    "ip": "1",
                    "port": 2,
                    "mod_string": "-mod=@1",
                    "player_name": "x",
                    "ui_options": {},
                    "performance_options": {},
                    "extra_params": "",
                }
            )
            is True
        )


def test_execute_dayz_launch_exception() -> None:
    dayzqt = MagicMock()
    svc = _service(dayzqt=dayzqt)
    with patch("core.services.infra.launch.launch_executor.async_runtime") as rt:
        rt.submit_coroutine.side_effect = RuntimeError("boom")
        assert (
            svc._executor._execute_dayz_launch(
                {
                    "ip": "1",
                    "port": 2,
                    "mod_string": "-mod=@1",
                    "player_name": "x",
                    "ui_options": {},
                    "performance_options": {},
                    "extra_params": "",
                }
            )
            is False
        )


def test_launch_dayz_success() -> None:
    svc = _service(dayzqt=MagicMock())
    svc._executor._execute_dayz_launch = lambda lp: True  # type: ignore[assignment]
    result = svc._executor._launch_dayz({"ip": "1", "port": 2})
    assert result is True


def test_launch_dayz_exception() -> None:
    svc = _service(dayzqt=MagicMock())

    def _boom_launch(lp: Any) -> bool:
        raise RuntimeError("boom")

    svc._executor._execute_dayz_launch = _boom_launch  # type: ignore[assignment]
    result = svc._executor._launch_dayz({"ip": "1", "port": 2})
    assert result is False


def test_launch_dayz_timeout() -> None:
    svc = _service(dayzqt=MagicMock())

    def _timeout_launch(lp: Any) -> bool:
        raise TimeoutError("launch timeout")

    svc._executor._execute_dayz_launch = _timeout_launch  # type: ignore[assignment]
    result = svc._executor._launch_dayz({"ip": "1", "port": 2})
    assert result is False


# _execute_launch


@pytest.mark.asyncio
async def test_execute_launch_success() -> None:
    from unittest.mock import AsyncMock

    steam = AsyncMock()
    steam.ensure_steam_running.return_value = True
    svc = _service(steam_service=steam, preferences=FakePrefs({}))
    svc._executor._launch_dayz = MagicMock(  # type: ignore[method-assign]
        return_value=True
    )
    svc._executor._wait_for_dayz_process = AsyncMock(  # type: ignore[method-assign]
        return_value=True
    )
    svc._executor._sync_steam_launch_options = AsyncMock()  # type: ignore[method-assign]
    svc._executor._schedule_pipewire_restoration = MagicMock()  # type: ignore[method-assign]
    with patch(
        "core.services.infra.launch.launch_executor.clean_dayz_logs_on_launch",
        new_callable=AsyncMock,
    ):
        result = await svc._executor._execute_launch(
            {"ip": "1.2.3.4", "port": 2302, "audio_env_dict": {}}
        )
    assert result.success is True


@pytest.mark.asyncio
async def test_execute_launch_cold_steam_waits_stabilization() -> None:
    """A Steam cold start is followed by the stabilization delay."""
    from unittest.mock import AsyncMock

    steam = AsyncMock()
    steam.is_steam_running.return_value = False
    steam.ensure_steam_running.return_value = True
    svc = _service(steam_service=steam, preferences=FakePrefs({}))
    svc._executor._launch_dayz = MagicMock(  # type: ignore[method-assign]
        return_value=True
    )
    svc._executor._wait_for_dayz_process = AsyncMock(  # type: ignore[method-assign]
        return_value=True
    )
    svc._executor._sync_steam_launch_options = AsyncMock()  # type: ignore[method-assign]
    svc._executor._schedule_pipewire_restoration = MagicMock()  # type: ignore[method-assign]
    with (
        patch(
            "core.services.infra.launch.launch_executor.clean_dayz_logs_on_launch",
            new_callable=AsyncMock,
        ),
        patch(
            "core.services.infra.launch.launch_executor.asyncio.sleep",
            new_callable=AsyncMock,
        ) as sleep_mock,
    ):
        result = await svc._executor._execute_launch(
            {"ip": "1.2.3.4", "port": 2302, "audio_env_dict": {}}
        )
    assert result.success is True
    sleep_mock.assert_awaited_once_with(DefaultConfig.STEAM_LAUNCH_STABILIZATION_DELAY)


@pytest.mark.asyncio
async def test_execute_launch_warm_steam_skips_stabilization() -> None:
    """An already-running Steam skips the stabilization delay."""
    from unittest.mock import AsyncMock

    steam = AsyncMock()
    steam.is_steam_running.return_value = True
    steam.ensure_steam_running.return_value = True
    svc = _service(steam_service=steam, preferences=FakePrefs({}))
    svc._executor._launch_dayz = MagicMock(  # type: ignore[method-assign]
        return_value=True
    )
    svc._executor._wait_for_dayz_process = AsyncMock(  # type: ignore[method-assign]
        return_value=True
    )
    svc._executor._sync_steam_launch_options = AsyncMock()  # type: ignore[method-assign]
    svc._executor._schedule_pipewire_restoration = MagicMock()  # type: ignore[method-assign]
    with (
        patch(
            "core.services.infra.launch.launch_executor.clean_dayz_logs_on_launch",
            new_callable=AsyncMock,
        ),
        patch(
            "core.services.infra.launch.launch_executor.asyncio.sleep",
            new_callable=AsyncMock,
        ) as sleep_mock,
    ):
        result = await svc._executor._execute_launch(
            {"ip": "1.2.3.4", "port": 2302, "audio_env_dict": {}}
        )
    assert result.success is True
    sleep_mock.assert_not_awaited()


@pytest.mark.asyncio
async def test_execute_launch_failure_returncode() -> None:
    from unittest.mock import AsyncMock

    steam = AsyncMock()
    steam.ensure_steam_running.return_value = True
    svc = _service(steam_service=steam, preferences=FakePrefs({}))
    svc._executor._launch_dayz = MagicMock(  # type: ignore[method-assign]
        return_value=False
    )
    svc._executor._sync_steam_launch_options = AsyncMock()  # type: ignore[method-assign]
    svc._executor._schedule_pipewire_restoration = MagicMock()  # type: ignore[method-assign]
    with patch(
        "core.services.infra.launch.launch_executor.clean_dayz_logs_on_launch",
        new_callable=AsyncMock,
    ):
        result = await svc._executor._execute_launch(
            {"ip": "1.2.3.4", "port": 2302, "audio_env_dict": {}}
        )
    assert result.success is False


@pytest.mark.asyncio
async def test_execute_launch_pipewire_branch() -> None:
    from unittest.mock import AsyncMock

    steam = AsyncMock()
    steam.ensure_steam_running.return_value = True
    svc = _service(steam_service=steam, preferences=FakePrefs({}))
    svc._executor._launch_dayz = MagicMock(  # type: ignore[method-assign]
        return_value=True
    )
    svc._executor._wait_for_dayz_process = AsyncMock(  # type: ignore[method-assign]
        return_value=True
    )
    svc._executor._sync_steam_launch_options = AsyncMock()  # type: ignore[method-assign]
    svc._executor._schedule_pipewire_restoration = MagicMock()  # type: ignore[method-assign]
    svc._executor._register_pipewire_atexit_restore = MagicMock()  # type: ignore[method-assign]
    stdout = (
        'Found "settings" metadata 31\n'
        "update: id:0 key:'clock.force-rate' value:'48000' type:''\n"
        "update: id:0 key:'clock.force-quantum' value:'512' type:''\n"
    )

    def _run(*args: Any, **kwargs: Any) -> subprocess.CompletedProcess[str]:
        if "pw-metadata" in str(args[0]) and "-n" in args[0] and "settings" in args[0]:
            return subprocess.CompletedProcess(
                args=list(args[0]), returncode=0, stdout=stdout, stderr=""
            )
        return subprocess.CompletedProcess(
            args=list(args[0]), returncode=0, stdout="", stderr=""
        )

    with (
        patch(
            "core.services.infra.launch.launch_executor.clean_dayz_logs_on_launch",
            new_callable=AsyncMock,
        ),
        patch("subprocess.run", side_effect=_run),
    ):
        result = await svc._executor._execute_launch(
            {
                "ip": "1.2.3.4",
                "port": 2302,
                "audio_env_dict": {},
                "pipewire_low_latency": True,
                "pipewire_quantum": 512,
            }
        )
    assert result.success is True


# _schedule_pipewire_restoration


def test_schedule_pipewire_restoration(monkeypatch: Any, tmp_path: Path) -> None:
    import threading

    class _SyncThread:
        def __init__(self, target: Any = None, **kwargs: Any) -> None:
            self._target: Any = target

        def start(self) -> None:
            self._target()

        def join(self) -> None:
            pass

    monkeypatch.setattr(threading, "Thread", _SyncThread)

    calls: dict[str, int] = {"pgrep": 0}

    def _run(*args: Any, **kwargs: Any) -> subprocess.CompletedProcess[str]:
        cmd = list(args[0]) if args else []
        if cmd and cmd[0] == "pgrep":
            calls["pgrep"] += 1
            return subprocess.CompletedProcess(
                args=cmd, returncode=0, stdout="", stderr=""
            )
        return subprocess.CompletedProcess(args=cmd, returncode=0, stdout="", stderr="")

    svc = _service(preferences=FakePrefs({}))
    svc._executor.GAME_APPEARANCE_TIMEOUT = 0.01  # type: ignore[assignment]
    svc._executor.GAME_MONITOR_INTERVAL = 0.001  # type: ignore[assignment]
    svc._executor.GAME_APPEARANCE_POLL_INTERVAL = 0.001
    with patch("subprocess.run", side_effect=_run):
        svc._executor._schedule_pipewire_restoration({"clock.force-rate": "48000"})
    assert calls["pgrep"] >= 1


def test_schedule_pipewire_restoration_reset(monkeypatch: Any) -> None:
    import threading

    class _SyncThread:
        def __init__(self, target: Any = None, **kwargs: Any) -> None:
            self._target: Any = target

        def start(self) -> None:
            self._target()

        def join(self) -> None:
            pass

    monkeypatch.setattr(threading, "Thread", _SyncThread)
    ran: dict[str, bool] = {"restored": False}

    def _run(*args: Any, **kwargs: Any) -> subprocess.CompletedProcess[str]:
        cmd = list(args[0]) if args else []
        if cmd and cmd[0] == "pgrep":
            return subprocess.CompletedProcess(
                args=cmd, returncode=0, stdout="", stderr=""
            )
        if cmd and "clock.force-rate" in cmd:
            ran["restored"] = True
        return subprocess.CompletedProcess(args=cmd, returncode=0, stdout="", stderr="")

    svc = _service(preferences=FakePrefs({}))
    svc._executor.GAME_APPEARANCE_TIMEOUT = 0.01  # type: ignore[assignment]
    svc._executor.GAME_MONITOR_INTERVAL = 0.001  # type: ignore[assignment]
    svc._executor.GAME_APPEARANCE_POLL_INTERVAL = 0.001
    with patch("subprocess.run", side_effect=_run):
        svc._executor._schedule_pipewire_restoration({})
    assert ran["restored"] is True


# _is_mod_content_valid (OSError branches)


class _OSErrorPath:
    """Path-like wrapper whose iterdir always raises OSError (read-only on real Path)."""

    def __init__(self, path: Path) -> None:
        self._p = path

    def is_dir(self) -> bool:
        return self._p.is_dir()

    def exists(self) -> bool:
        return self._p.exists()

    def __truediv__(self, other: str) -> "_OSErrorPath":
        return _OSErrorPath(self._p / other)

    def iterdir(self) -> Any:
        raise OSError("denied")


def test_mod_content_valid_oserror_all(tmp_path: Path) -> None:
    mod = tmp_path / "mod"
    mod.mkdir()
    (mod / "addons").mkdir()
    assert is_mod_content_valid(_OSErrorPath(mod)) is False  # type: ignore[arg-type]


# __init__ with GameLaunchServicesContext


def test_init_with_context() -> None:
    class _Ctx:
        server_source = MagicMock()
        mod_manager = MagicMock()
        steam_service = MagicMock()
        preferences = FakePrefs({})
        mod_file_system = MagicMock()
        dayzqt = MagicMock()
        workshop_mod_downloader = MagicMock()
        mod_metadata_provider = MagicMock()
        steam_ownership_verifier = MagicMock()

    svc = GameLaunchService(context=_Ctx())  # type: ignore[arg-type]
    assert svc.server_source is not None
    assert svc.steam_service is not None


# prepare_launch with callbacks + force_validation


@pytest.mark.asyncio
async def test_prepare_launch_with_callbacks(tmp_path: Path) -> None:
    from unittest.mock import AsyncMock

    steam = AsyncMock()
    steam.get_steam_library_paths.return_value = [tmp_path]
    steam.find_workshop_base_path.return_value = tmp_path
    steam.find_dayz_game_path.return_value = tmp_path / "dayz"
    steam.validate_dayz_prerequisites.return_value = {"valid": True}
    mfs = MagicMock()
    mfs.create_mod_symlinks.return_value = {"success": True}
    mfs.build_mod_string.return_value = "@12345678;@12345679"
    svc = _service(steam_service=steam, preferences=FakePrefs({}), mod_file_system=mfs)
    content = tmp_path / "content" / "221100"
    for mid in ["12345678", "12345679"]:
        d = content / mid
        d.mkdir(parents=True)
        (d / "meta.cpp").write_text("x", encoding="utf-8")
    server_data: dict[str, Any] = {
        "ip": "1.2.3.4",
        "port": 2302,
        "details": {"modIds": ["12345678", "12345679"]},
    }
    status: list[str] = []
    progress: list[tuple[str, int]] = []

    def _status(msg: str) -> None:
        status.append(msg)

    def _progress(msg: str, pct: int) -> None:
        progress.append((msg, pct))

    result = await svc.prepare_launch(
        server_data,
        force_validation=True,
        status_callback=_status,
        progress_callback=_progress,
        mod_progress_callback=MagicMock(),
    )
    assert result.success is True
    assert status  # status_callback invoked
    assert progress  # progress_callback invoked


# launch_game full failure (validation fails)


@pytest.mark.asyncio
async def test_launch_game_full_validation_failure(tmp_path: Path) -> None:
    from unittest.mock import AsyncMock

    steam = AsyncMock()
    steam.get_steam_library_paths.return_value = []
    svc = _service(steam_service=steam, preferences=FakePrefs({}))
    server_data: dict[str, Any] = {"ip": "1.2.3.4", "port": 2302}
    result = await svc.launch_game(server_data)
    assert result.success is False


# _find_missing_and_outdated_mods (invalid content)


@pytest.mark.asyncio
async def test_find_missing_and_outdated_invalid_content(tmp_path: Path) -> None:
    content = tmp_path / "content" / "221100"
    mod = content / "12345678"
    mod.mkdir(parents=True)
    svc = _service()
    out = await svc._validator.find_missing_and_outdated_mods(["12345678"], tmp_path)
    assert out["missing_mods"] == ["12345678"]


# _execute_launch edge branches


@pytest.mark.asyncio
async def test_execute_launch_steam_not_running(tmp_path: Path) -> None:
    from unittest.mock import AsyncMock

    steam = AsyncMock()
    steam.ensure_steam_running.return_value = False
    svc = _service(steam_service=steam, preferences=FakePrefs({}))
    svc._executor._launch_dayz = MagicMock(  # type: ignore[method-assign]
        return_value=True
    )
    svc._executor._wait_for_dayz_process = AsyncMock(  # type: ignore[method-assign]
        return_value=True
    )
    svc._executor._sync_steam_launch_options = AsyncMock()  # type: ignore[method-assign]
    svc._executor._schedule_pipewire_restoration = MagicMock()  # type: ignore[method-assign]
    with patch(
        "core.services.infra.launch.launch_executor.clean_dayz_logs_on_launch",
        new_callable=AsyncMock,
    ):
        result = await svc._executor._execute_launch(
            {"ip": "1.2.3.4", "port": 2302, "audio_env_dict": {}}
        )
    assert result.success is False
    assert "Steam" in result.message


@pytest.mark.asyncio
async def test_execute_launch_steam_not_running_with_override(tmp_path: Path) -> None:
    """Launch proceeds when allow_launch_without_steam preference is True."""
    steam = AsyncMock()
    steam.ensure_steam_running.return_value = False
    svc = _service(
        steam_service=steam,
        preferences=FakePrefs({"allow_launch_without_steam": True}),
    )
    svc._executor._launch_dayz = MagicMock(  # type: ignore[method-assign]
        return_value=True
    )
    svc._executor._wait_for_dayz_process = AsyncMock(  # type: ignore[method-assign]
        return_value=True
    )
    svc._executor._sync_steam_launch_options = AsyncMock()  # type: ignore
    svc._executor._schedule_pipewire_restoration = MagicMock()  # type: ignore
    with patch(
        "core.services.infra.launch.launch_executor.clean_dayz_logs_on_launch",
        new_callable=AsyncMock,
    ):
        result = await svc._executor._execute_launch(
            {"ip": "1.2.3.4", "port": 2302, "audio_env_dict": {}}
        )
    assert result.success is True


@pytest.mark.asyncio
async def test_execute_launch_exception(tmp_path: Path) -> None:
    from unittest.mock import AsyncMock

    steam = AsyncMock()
    steam.ensure_steam_running.return_value = True
    svc = _service(steam_service=steam, preferences=FakePrefs({}))
    svc._executor._launch_dayz = MagicMock(side_effect=OSError("boom"))  # type: ignore[method-assign]
    svc._executor._sync_steam_launch_options = AsyncMock()  # type: ignore[method-assign]
    svc._executor._schedule_pipewire_restoration = MagicMock()  # type: ignore[method-assign]
    with patch(
        "core.services.infra.launch.launch_executor.clean_dayz_logs_on_launch",
        new_callable=AsyncMock,
    ):
        result = await svc._executor._execute_launch(
            {"ip": "1.2.3.4", "port": 2302, "audio_env_dict": {}}
        )
    assert result.success is False


# _sync_steam_launch_options (write failure)


@pytest.mark.asyncio
async def test_sync_launch_options_write_fails(tmp_path: Path) -> None:
    from unittest.mock import AsyncMock

    steam = AsyncMock()
    steam.find_steam_path.return_value = tmp_path
    steam.shutdown_steam_client.return_value = True
    svc = _service(steam_service=steam, preferences=FakePrefs({}))
    svc._executor._launch_options_service = MagicMock()
    svc._executor._launch_options_service.read_launch_options.return_value = "OLD"
    svc._executor._launch_options_service.write_launch_options.return_value = False
    with patch(
        "core.services.infra.launch.launch_executor.build_launch_options",
        return_value="DESIRED",
    ):
        await svc._executor._sync_steam_launch_options({})


@pytest.mark.asyncio
async def test_revalidate_outdated_within_threshold(tmp_path: Path) -> None:
    """Revalidation passes when outdated count is within threshold."""
    steam = AsyncMock()
    steam.find_steam_path.return_value = tmp_path
    steam.get_steam_library_paths.return_value = [tmp_path]
    steam.is_steam_running.return_value = True
    svc = _service(
        steam_service=steam,
        preferences=FakePrefs({"block_launch_outdated_threshold": 5}),
    )
    svc._validator = AsyncMock()
    svc._validator.ensure_server_address = MagicMock()
    svc._validator.validate_prerequisites = AsyncMock()
    svc._validator.find_missing_and_outdated_mods = AsyncMock(
        return_value={"missing_mods": [], "outdated_mods": ["1", "2", "3"]}
    )

    result = await svc._revalidate_for_final_launch(
        {"workshop_base_path": tmp_path},
        {"ip": "1.2.3.4", "port": 2302, "mod_ids": ["1", "2", "3"]},
    )
    assert result.success is True


@pytest.mark.asyncio
async def test_revalidate_outdated_exceeds_threshold(tmp_path: Path) -> None:
    """Revalidation blocks when outdated count exceeds threshold."""
    steam = AsyncMock()
    steam.find_steam_path.return_value = tmp_path
    steam.get_steam_library_paths.return_value = [tmp_path]
    steam.is_steam_running.return_value = True
    svc = _service(
        steam_service=steam,
        preferences=FakePrefs({"block_launch_outdated_threshold": 0}),
    )
    svc._validator = AsyncMock()
    svc._validator.ensure_server_address = MagicMock()
    svc._validator.validate_prerequisites = AsyncMock()
    svc._validator.find_missing_and_outdated_mods = AsyncMock(
        return_value={"missing_mods": [], "outdated_mods": ["1", "2"]}
    )

    result = await svc._revalidate_for_final_launch(
        {"workshop_base_path": tmp_path},
        {"ip": "1.2.3.4", "port": 2302, "mod_ids": ["1", "2"]},
    )
    assert result.success is False
    assert "outdated" in result.message.lower()


@pytest.mark.asyncio
async def test_download_mods_outer_guard_does_not_preempt_the_budget(
    tmp_path: Path,
) -> None:
    """R8: the outer safety net must not be tighter than the coordinator budget."""
    from unittest.mock import AsyncMock

    from core.config.app_config import TimeoutConfig
    from core.services.infra.launch.launch_downloader import LaunchDownloader

    steam = AsyncMock()
    steam.get_steam_library_paths.return_value = [tmp_path]
    steam.find_workshop_base_path.return_value = tmp_path
    downloader = AsyncMock()
    downloader.download_mods.return_value = ["1"]
    dl = LaunchDownloader(steam, downloader)

    captured: dict[str, float] = {}

    async def fake_wait_for(awaitable: Any, timeout: float | None = None) -> Any:
        captured["timeout"] = float(timeout) if timeout is not None else 0.0
        return await awaitable

    with patch("asyncio.wait_for", side_effect=fake_wait_for):
        result = await dl.download_mods(["1"])

    assert result.success is True
    assert captured["timeout"] == TimeoutConfig.MOD_DOWNLOAD_MAXIMUM
    # The count-based timeout (300 s for a single mod) would abort a large mod
    # long before its size-based budget.
    assert captured["timeout"] > TimeoutConfig.calculate_download_timeout(1)


# _wait_for_dayz_process / cancel_launch


@pytest.mark.asyncio
async def test_wait_for_dayz_process_true_when_running() -> None:
    """Returns True on the first poll; no launch is issued."""
    svc = _service()
    ex = svc._executor
    ex._dayz_process_running = MagicMock(return_value=True)  # type: ignore[method-assign]
    ex._launch_dayz = MagicMock(return_value=True)  # type: ignore[method-assign]
    ex.GAME_APPEARANCE_TIMEOUT = 5
    ex.GAME_MONITOR_INTERVAL = 0.01  # type: ignore[assignment]
    ex.GAME_APPEARANCE_POLL_INTERVAL = 0.01
    assert await ex._wait_for_dayz_process() is True
    ex._launch_dayz.assert_not_called()


@pytest.mark.asyncio
async def test_wait_for_dayz_process_appears_without_relaunch() -> None:
    """A late-appearing process is detected by polling; no relaunch."""
    svc = _service()
    ex = svc._executor
    polls = {"count": 0}

    def fake_running() -> bool:
        polls["count"] += 1
        return polls["count"] >= 3

    ex._dayz_process_running = fake_running  # type: ignore[method-assign]
    ex._launch_dayz = MagicMock(return_value=True)  # type: ignore[method-assign]
    ex.GAME_APPEARANCE_TIMEOUT = 5
    ex.GAME_MONITOR_INTERVAL = 0.005  # type: ignore[assignment]
    assert await ex._wait_for_dayz_process() is True
    ex._launch_dayz.assert_not_called()


@pytest.mark.asyncio
async def test_wait_for_dayz_process_times_out() -> None:
    """Returns False after the appearance timeout; no launch is re-issued."""
    svc = _service()
    ex = svc._executor
    ex._dayz_process_running = MagicMock(return_value=False)  # type: ignore[method-assign]
    ex._launch_dayz = MagicMock(return_value=True)  # type: ignore[method-assign]
    ex.GAME_APPEARANCE_TIMEOUT = 0.05  # type: ignore[assignment]
    ex.GAME_MONITOR_INTERVAL = 0.005  # type: ignore[assignment]
    assert await ex._wait_for_dayz_process() is False
    ex._launch_dayz.assert_not_called()


@pytest.mark.asyncio
async def test_wait_for_dayz_process_steam_exit_aborts_early() -> None:
    """Steam exiting while DayZ is missing aborts before appearance timeout."""
    svc = _service()
    ex = svc._executor
    ex._dayz_process_running = MagicMock(return_value=False)  # type: ignore[method-assign]
    ex._launch_dayz = MagicMock(return_value=True)  # type: ignore[method-assign]
    ex.steam_service = MagicMock()
    ex.steam_service.is_steam_running = AsyncMock(return_value=False)
    ex.GAME_APPEARANCE_TIMEOUT = 120
    ex.GAME_MONITOR_INTERVAL = 0.005  # type: ignore[assignment]
    ex.STEAM_EXIT_GRACE = 0.001  # type: ignore[assignment]
    status_mock = MagicMock()
    ex._status = status_mock  # type: ignore[method-assign]
    import time as _time

    started = _time.monotonic()
    assert await ex._wait_for_dayz_process() is False
    elapsed = _time.monotonic() - started
    assert elapsed < 5
    ex._launch_dayz.assert_not_called()
    status_texts = [call.args[0] for call in status_mock.call_args_list if call.args]
    assert any("Cancelling game launch" in text for text in status_texts)


@pytest.mark.asyncio
async def test_wait_for_dayz_process_cancelled_aborts_without_launch() -> None:
    """Cancellation aborts the wait promptly; no launch is re-issued."""
    svc = _service()
    ex = svc._executor
    polls = {"count": 0}

    def fake_running() -> bool:
        polls["count"] += 1
        if polls["count"] == 2:
            ex.cancel_launch()
        return False

    ex._dayz_process_running = fake_running  # type: ignore[method-assign]
    ex._launch_dayz = MagicMock(return_value=True)  # type: ignore[method-assign]
    ex.GAME_APPEARANCE_TIMEOUT = 30
    ex.GAME_MONITOR_INTERVAL = 0.005  # type: ignore[assignment]
    assert await ex._wait_for_dayz_process() is False
    assert polls["count"] <= 3
    ex._launch_dayz.assert_not_called()


@pytest.mark.asyncio
async def test_wait_for_dayz_process_relaunches_without_log() -> None:
    """Dropped applaunch is re-issued on the fallback interval."""
    svc = _service()
    ex = svc._executor
    ex._dayz_process_running = MagicMock(return_value=False)  # type: ignore[method-assign]
    ex._launch_dayz = MagicMock(return_value=True)  # type: ignore[method-assign]
    ex.GAME_APPEARANCE_TIMEOUT = 0.2  # type: ignore[assignment]
    ex.GAME_MONITOR_INTERVAL = 0.005  # type: ignore[assignment]
    ex.GAME_APPEARANCE_POLL_INTERVAL = 0.005
    ex.LAUNCH_RETRY_GRACE = 0.001
    ex.LAUNCH_FALLBACK_RETRY_INTERVAL = 0.01
    ex.LAUNCH_MAX_RETRIES = 3
    assert await ex._wait_for_dayz_process({"x": 1}) is False
    assert ex._launch_dayz.call_count == 3


@pytest.mark.asyncio
async def test_wait_for_dayz_process_no_relaunch_on_log_activity() -> None:
    """LaunchApp activity in the log suppresses retries (user dialog)."""
    svc = _service()
    ex = svc._executor
    watcher = MagicMock()
    watcher.poll.return_value = True
    ex._dayz_process_running = MagicMock(return_value=False)  # type: ignore[method-assign]
    ex._launch_dayz = MagicMock(return_value=True)  # type: ignore[method-assign]
    ex.GAME_APPEARANCE_TIMEOUT = 0.05  # type: ignore[assignment]
    ex.GAME_MONITOR_INTERVAL = 0.005  # type: ignore[assignment]
    ex.GAME_APPEARANCE_POLL_INTERVAL = 0.005
    ex.LAUNCH_RETRY_GRACE = 0.001
    ex.LAUNCH_FALLBACK_RETRY_INTERVAL = 0.001
    assert await ex._wait_for_dayz_process({"x": 1}, watcher) is False
    ex._launch_dayz.assert_not_called()


@pytest.mark.asyncio
async def test_wait_for_dayz_process_relaunches_when_log_silent() -> None:
    """Silent log past the grace period still triggers a re-issue."""
    svc = _service()
    ex = svc._executor
    watcher = MagicMock()
    watcher.poll.return_value = False
    ex._dayz_process_running = MagicMock(return_value=False)  # type: ignore[method-assign]
    ex._launch_dayz = MagicMock(return_value=True)  # type: ignore[method-assign]
    ex.GAME_APPEARANCE_TIMEOUT = 0.2  # type: ignore[assignment]
    ex.GAME_MONITOR_INTERVAL = 0.005  # type: ignore[assignment]
    ex.GAME_APPEARANCE_POLL_INTERVAL = 0.005
    ex.LAUNCH_RETRY_GRACE = 0.001
    ex.LAUNCH_MAX_RETRIES = 2
    assert await ex._wait_for_dayz_process({"x": 1}, watcher) is False
    assert ex._launch_dayz.call_count == 2


@pytest.mark.asyncio
async def test_wait_for_dayz_process_no_relaunch_before_grace() -> None:
    """Retries are suppressed while the log grace period has not elapsed."""
    svc = _service()
    ex = svc._executor
    watcher = MagicMock()
    watcher.poll.return_value = False
    ex._dayz_process_running = MagicMock(return_value=True)  # type: ignore[method-assign]
    ex._launch_dayz = MagicMock(return_value=True)  # type: ignore[method-assign]
    ex.GAME_APPEARANCE_TIMEOUT = 0.05  # type: ignore[assignment]
    ex.GAME_MONITOR_INTERVAL = 0.005  # type: ignore[assignment]
    ex.GAME_APPEARANCE_POLL_INTERVAL = 0.005
    ex.LAUNCH_RETRY_GRACE = 999.0
    assert await ex._wait_for_dayz_process({"x": 1}, watcher) is True
    ex._launch_dayz.assert_not_called()


@pytest.mark.asyncio
async def test_wait_for_dayz_process_aborts_after_retries_exhausted() -> None:
    """Silent log + exhausted retries aborts well before the timeout."""
    svc = _service()
    ex = svc._executor
    watcher = MagicMock()
    watcher.poll.return_value = False
    ex._dayz_process_running = MagicMock(return_value=False)  # type: ignore[method-assign]
    ex._launch_dayz = MagicMock(return_value=True)  # type: ignore[method-assign]
    ex.GAME_APPEARANCE_TIMEOUT = 120
    ex.GAME_MONITOR_INTERVAL = 0.005  # type: ignore[assignment]
    ex.GAME_APPEARANCE_POLL_INTERVAL = 0.005
    ex.LAUNCH_RETRY_GRACE = 0.01
    ex.LAUNCH_MAX_RETRIES = 2
    import time as _time

    started = _time.monotonic()
    assert await ex._wait_for_dayz_process({"x": 1}, watcher) is False
    assert _time.monotonic() - started < 5
    assert ex._launch_dayz.call_count == 2


@pytest.mark.asyncio
async def test_wait_for_dayz_process_keeps_waiting_on_late_activity() -> None:
    """LaunchApp activity appearing after retries keeps the full wait."""
    svc = _service()
    ex = svc._executor
    watcher = MagicMock()
    # Silent while retries are issued, then activity appears: the early
    # abort must notice it and let the wait run to the timeout.
    poll_calls = {"n": 0}

    def fake_poll() -> bool:
        poll_calls["n"] += 1
        return poll_calls["n"] > 15

    watcher.poll.side_effect = fake_poll
    ex._dayz_process_running = MagicMock(return_value=False)  # type: ignore[method-assign]
    ex._launch_dayz = MagicMock(return_value=True)  # type: ignore[method-assign]
    ex.GAME_APPEARANCE_TIMEOUT = 0.2  # type: ignore[assignment]
    ex.GAME_MONITOR_INTERVAL = 0.005  # type: ignore[assignment]
    ex.GAME_APPEARANCE_POLL_INTERVAL = 0.005
    ex.LAUNCH_RETRY_GRACE = 0.01
    ex.LAUNCH_MAX_RETRIES = 1
    # Activity seen -> no early abort; run until the appearance timeout.
    assert await ex._wait_for_dayz_process({"x": 1}, watcher) is False
    assert ex._launch_dayz.call_count == 1


def test_cancel_launch_delegates_to_executor() -> None:
    """Service cancellation reaches the executor."""
    svc = _service()
    svc._executor.cancel_launch = MagicMock()  # type: ignore[method-assign]
    svc.cancel_launch()
    svc._executor.cancel_launch.assert_called_once_with()


def test_reset_cancel_state_clears_cancellation() -> None:
    """A new attempt starts from a cleared cancellation flag."""
    svc = _service()
    svc._executor.cancel_launch()
    assert svc._executor._launch_cancelled.is_set()
    svc._executor.reset_cancel_state()
    assert not svc._executor._launch_cancelled.is_set()


def test_reset_cancel_state_skips_when_generation_changed() -> None:
    """A Stop arriving after the generation snapshot is not cleared."""
    svc = _service()
    generation = svc._executor.cancel_generation()
    svc._executor.cancel_launch()
    svc._executor.reset_cancel_state(generation)
    assert svc._executor._launch_cancelled.is_set()
    svc._executor.reset_cancel_state(svc._executor.cancel_generation())
    assert not svc._executor._launch_cancelled.is_set()


@pytest.mark.asyncio
async def test_queued_stop_survives_full_launch_entry_reset() -> None:
    """Stop pressed while launch_game queues on the lock must survive entry."""
    import asyncio

    svc = _service()
    svc._prepare_launch_steps = AsyncMock(  # type: ignore[method-assign]
        return_value=GameLaunchResult(
            True, "ok", launch_params={"ip": "1.2.3.4", "port": 2302}
        )
    )
    svc._executor._execute_launch = AsyncMock(  # type: ignore[method-assign]
        return_value=GameLaunchResult(True, "ok")
    )

    await svc._launch_lock.acquire()
    task = asyncio.create_task(svc.launch_game({"ip": "1.2.3.4", "port": 2302}))
    await asyncio.sleep(0.05)
    svc.cancel_launch()
    svc._launch_lock.release()

    result = await asyncio.wait_for(task, timeout=5)
    assert result.success is True  # executor mocked; flag preservation is the pin
    assert svc._executor._launch_cancelled.is_set()


@pytest.mark.asyncio
async def test_prepare_steps_honor_cancelled_token_before_prerequisites() -> None:
    """A cancelled token aborts preparation before prerequisite validation."""
    from types import SimpleNamespace

    svc = _service()
    svc._validator.validate_prerequisites = AsyncMock()  # type: ignore[method-assign]
    result = await svc._prepare_launch_steps(
        {"ip": "1.2.3.4", "port": 2302},
        False,
        None,
        None,
        None,
        SimpleNamespace(is_cancelled=True),
    )
    assert result.success is False
    assert result.message == "Launch stopped by user."
    svc._validator.validate_prerequisites.assert_not_called()


@pytest.mark.asyncio
async def test_prepare_launch_resets_cancellation() -> None:
    """Preparation entry clears a cancellation from a previous attempt."""
    svc = _service()
    svc._executor.cancel_launch()
    svc._prepare_launch_locked = AsyncMock(  # type: ignore[method-assign]
        return_value=GameLaunchResult(True, "ok")
    )
    result = await svc.prepare_launch({"ip": "1.2.3.4", "port": 2302})
    assert result.success is True
    assert not svc._executor._launch_cancelled.is_set()


@pytest.mark.asyncio
async def test_prepared_launch_preserves_cancellation() -> None:
    """Prepared launch entry must not clear a Stop from preparation time."""
    svc = _service()
    svc._executor.cancel_launch()
    svc._revalidate_for_final_launch = AsyncMock(  # type: ignore[method-assign]
        return_value=GameLaunchResult(True, "ok")
    )
    svc._executor._execute_launch = AsyncMock(  # type: ignore[method-assign]
        return_value=GameLaunchResult(True, "ok")
    )
    result = await svc.launch_game(
        {"ip": "1.2.3.4", "port": 2302},
        prepared_launch_params={"ip": "1.2.3.4", "port": 2302},
    )
    assert result.success is True
    assert svc._executor._launch_cancelled.is_set()


@pytest.mark.asyncio
async def test_full_launch_resets_cancellation_at_entry() -> None:
    """A fresh full launch starts from a cleared cancellation flag."""
    svc = _service()
    svc._executor.cancel_launch()
    svc._prepare_launch_steps = AsyncMock(  # type: ignore[method-assign]
        return_value=GameLaunchResult(
            True, "ok", launch_params={"ip": "1.2.3.4", "port": 2302}
        )
    )
    svc._executor._execute_launch = AsyncMock(  # type: ignore[method-assign]
        return_value=GameLaunchResult(True, "ok")
    )
    result = await svc.launch_game({"ip": "1.2.3.4", "port": 2302})
    assert result.success is True
    assert not svc._executor._launch_cancelled.is_set()


def test_build_launch_command_symlink_result_not_dict() -> None:
    """A create_mod_symlinks result that is not a dict fails the build."""
    from core.services.infra.launch.launch_builder import LaunchBuilder

    mfs = MagicMock()
    mfs.create_mod_symlinks.return_value = None
    builder = LaunchBuilder(mfs, FakePrefs({}))
    server_data: dict[str, Any] = {
        "server_ip": "1.2.3.4",
        "server_port": 2302,
        "workshop_base_path": "/ws",
        "dayz_game_path": "/dayz",
        "final_mod_ids": ["123"],
    }
    with pytest.raises(RuntimeError, match="invalid result"):
        builder.build_launch_command(server_data, ["123"])


def test_build_launch_command_missing_non_list_fails() -> None:
    """A non-list 'missing' value in create_mod_symlinks fails the build."""
    from core.services.infra.launch.launch_builder import LaunchBuilder

    mfs = MagicMock()
    mfs.create_mod_symlinks.return_value = {"success": True, "missing": ("999",)}
    builder = LaunchBuilder(mfs, FakePrefs({}))
    server_data: dict[str, Any] = {
        "server_ip": "1.2.3.4",
        "server_port": 2302,
        "workshop_base_path": "/ws",
        "dayz_game_path": "/dayz",
        "final_mod_ids": ["999"],
    }
    with pytest.raises(RuntimeError, match="Invalid 'missing' value"):
        builder.build_launch_command(server_data, ["999"])


def test_build_launch_command_mod_list_not_string_fails() -> None:
    """A build_mod_string result that is not a string fails the build."""
    from core.services.infra.launch.launch_builder import LaunchBuilder

    mfs = MagicMock()
    mfs.create_mod_symlinks.return_value = {"success": True}
    mfs.build_mod_string.return_value = None
    builder = LaunchBuilder(mfs, FakePrefs({}))
    server_data: dict[str, Any] = {
        "server_ip": "1.2.3.4",
        "server_port": 2302,
        "workshop_base_path": "/ws",
        "dayz_game_path": "/dayz",
        "final_mod_ids": ["123"],
    }
    with pytest.raises(RuntimeError, match="invalid result"):
        builder.build_launch_command(server_data, ["123"])


@pytest.mark.asyncio
async def test_download_mods_internal_key_error(tmp_path: Path) -> None:
    """Unexpected exception types from the inner download become a failure result."""
    from unittest.mock import AsyncMock

    from core.services.infra.launch.launch_downloader import LaunchDownloader

    steam = AsyncMock()
    steam.get_steam_library_paths.return_value = [tmp_path]
    steam.find_workshop_base_path.return_value = tmp_path
    downloader = AsyncMock()
    downloader.download_mods.side_effect = KeyError("boom")
    dl = LaunchDownloader(steam, downloader)
    result = await dl.download_mods(["1"])
    assert result.success is False
