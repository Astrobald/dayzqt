"""P2 E2E integration test: launch chain (query → presence → download → symlinks → launch command).

Seams to fake (per §17 P2):
- a2s_query_orchestrator: mocked via server_source
- download_coordinator / WorkshopModDownloader: mocked via workshop_mod_downloader
- mod_file_system_service.create_mod_symlinks: patched to record calls
"""

from __future__ import annotations

import tempfile
from collections.abc import Iterator
from pathlib import Path
from typing import Any
from unittest.mock import AsyncMock, MagicMock

import pytest

from core.services.infra.game_launch_service import GameLaunchService
from core.services.mods.mod_file_system_service import ModFileSystemService

VALID_MOD_A = "123456789"
VALID_MOD_B = "987654321"


class FakePrefs:
    """Minimal IPreferences-like stub backed by a dict."""

    def __init__(self, data: dict[str, Any] | None = None) -> None:
        self._d: dict[str, Any] = data or {}

    def get(self, key: str, default: Any = None) -> Any:
        return self._d.get(key, default)

    def set(self, key: str, value: Any) -> None:
        self._d[key] = value


class FakeWorkshopDownloader:
    """Fake WorkshopModDownloader: simulates download by creating mod dirs on disk."""

    async def download_mods(
        self,
        mod_ids: list[str],
        mod_progress_callback: object | None = None,
        cancellation_token: object | None = None,
        outdated_mods: list[str] | None = None,
    ) -> list[str]:
        """Return the list of mod IDs that were 'downloaded' (created on disk)."""
        installed: list[str] = []
        for mid in mod_ids:
            installed.append(mid)
        return installed


class IncompleteFakeDownloader:
    """Fake downloader that only installs mod A, leaving B missing."""

    async def download_mods(
        self,
        mod_ids: list[str],
        mod_progress_callback: object | None = None,
        cancellation_token: object | None = None,
        outdated_mods: list[str] | None = None,
    ) -> list[str]:
        installed: list[str] = []
        for mid in mod_ids:
            if mid == VALID_MOD_A:
                installed.append(VALID_MOD_A)
        return installed


class LyingFakeDownloader:
    """Fake downloader that claims success for all mods but doesn't create B dir."""

    async def download_mods(
        self,
        mod_ids: list[str],
        mod_progress_callback: object | None = None,
        cancellation_token: object | None = None,
        outdated_mods: list[str] | None = None,
    ) -> list[str]:
        # Claims both A and B were installed, but doesn't actually create B dir
        return list(mod_ids)


@pytest.fixture
def tmp_workspace() -> Iterator[dict[str, Any]]:
    """Create temporary workspace with DayZ game dir and workshop base."""
    with tempfile.TemporaryDirectory() as tmp:
        tmp_path = Path(tmp)
        dayz_game = tmp_path / "dayz"
        dayz_game.mkdir()
        workshop = tmp_path / "workshop"
        workshop.mkdir()
        content_dir = workshop / "content" / "251570"  # DayZ app ID
        content_dir.mkdir(parents=True)
        yield {
            "tmp_path": tmp_path,
            "dayz_game": dayz_game,
            "workshop": workshop,
            "content_dir": content_dir,
        }


@pytest.fixture
def steam_service(tmp_workspace: dict[str, Any]) -> AsyncMock:
    """AsyncMock steam service returning valid paths."""
    steam = AsyncMock()
    steam.get_steam_library_paths.return_value = [tmp_workspace["tmp_path"]]
    steam.find_workshop_base_path.return_value = tmp_workspace["workshop"]
    steam.find_dayz_game_path.return_value = tmp_workspace["dayz_game"]
    steam.validate_dayz_prerequisites.return_value = {"valid": True}
    return steam


@pytest.fixture
def steam_ownership_verifier() -> AsyncMock:
    """AsyncMock that always verifies ownership."""
    verifier = AsyncMock()
    verifier.verify_dayz_ownership.return_value = True
    return verifier


def _patch_validator(
    service: GameLaunchService, mod_ids: list[str], missing: list[str]
) -> None:
    """Patch validator to return given mod_ids and missing mods."""
    service._validator.get_server_mod_list = lambda sd: mod_ids  # type: ignore[method-assign, assignment]

    async def fake_find(
        mids: list[str],
        base: Path,
        force_validation: bool = False,
        status_callback: object | None = None,
    ) -> dict[str, list[str]]:
        return {"missing_mods": missing, "outdated_mods": []}

    service._validator.find_missing_and_outdated_mods = fake_find  # type: ignore[method-assign, assignment]


def _setup_service(
    mod_downloader: Any,
    recorded_ids: list[str],
    steam_service: AsyncMock,
    steam_ownership_verifier: AsyncMock,
) -> tuple[GameLaunchService, Any]:
    """Create a GameLaunchService with fakes and a spy on create_mod_symlinks."""
    prefs = FakePrefs({"verify_ownership_enabled": False})

    acf_mock = MagicMock()
    acf_mock.app_id = "251570"
    mod_fs_service = ModFileSystemService(acf_mock)

    original_create = mod_fs_service.create_mod_symlinks

    def recording_create(*args: Any, **kwargs: Any) -> Any:
        mod_ids_to_link = (
            args[2] if len(args) > 2 else kwargs.get("mod_ids_to_link", [])
        )
        recorded_ids[:] = list(mod_ids_to_link)
        return original_create(*args, **kwargs)

    mod_fs_service.create_mod_symlinks = recording_create  # type: ignore[method-assign]

    service = GameLaunchService(
        server_source=MagicMock(),
        mod_manager=MagicMock(),
        steam_service=steam_service,
        preferences=prefs,
        mod_file_system=mod_fs_service,
        workshop_mod_downloader=mod_downloader,
        mod_metadata_provider=MagicMock(),
        steam_ownership_verifier=steam_ownership_verifier,
        app_id="251570",
    )

    service._recorded_ids = recorded_ids  # type: ignore[attr-defined]
    return service, mod_fs_service


@pytest.mark.asyncio
async def test_p2_happy_path_full_chain(
    tmp_workspace: dict[str, Any],
    steam_service: AsyncMock,
    steam_ownership_verifier: AsyncMock,
) -> None:
    """Happy path: all required mods downloaded; create_mod_symlinks gets full list;
    launch command built successfully."""
    content_dir = tmp_workspace["content_dir"]
    # Both mod dirs on disk (already installed)
    for mid in [VALID_MOD_A, VALID_MOD_B]:
        mod_dir = content_dir / mid
        mod_dir.mkdir()
        (mod_dir / "meta.cpp").write_text('"publishedid" "123456789"\n')

    server_data: dict[str, Any] = {"ip": "1.2.3.4", "port": 2302}

    service, _mod_fs_service = _setup_service(
        mod_downloader=FakeWorkshopDownloader(),
        recorded_ids=[],
        steam_service=steam_service,
        steam_ownership_verifier=steam_ownership_verifier,
    )

    _patch_validator(
        service, mod_ids=[VALID_MOD_A, VALID_MOD_B], missing=[VALID_MOD_A, VALID_MOD_B]
    )

    # Run full prepare_launch (steps 1-4)
    result = await service.prepare_launch(server_data)

    assert result.success, f"Expected success, got: {result.message}"
    assert result.launch_params is not None, "Launch params should be present"

    # KEY P2 ASSERTION: create_mod_symlinks received the FULL required mod list
    recorded = getattr(service, "_recorded_ids", [])
    assert len(recorded) == 2, (
        f"FAIL: Expected create_mod_symlinks to receive 2 mod IDs, "
        f"got {len(recorded)}: {recorded}"
    )
    assert set(recorded) == {VALID_MOD_A, VALID_MOD_B}, (
        f"FAIL: Expected full set {{'123456789', '987654321'}}, " f"got {set(recorded)}"
    )

    print(
        "P2 happy path: create_mod_symlinks received full list "
        f"({recorded}), launch command built successfully"
    )


@pytest.mark.asyncio
async def test_p2_download_partial_failure_blocks_launch(
    tmp_workspace: dict[str, Any],
    steam_service: AsyncMock,
    steam_ownership_verifier: AsyncMock,
) -> None:
    """Download partial failure: fake downloader only installs A; B missing.

    The launch must be blocked at step 3 (download), create_mod_symlinks
    never called (chain blocks before symlink stage).
    """
    content_dir = tmp_workspace["content_dir"]
    # Only A on disk
    mod_a = content_dir / VALID_MOD_A
    mod_a.mkdir()
    (mod_a / "meta.cpp").write_text('"publishedid" "123456789"\n')

    server_data: dict[str, Any] = {"ip": "5.6.7.8", "port": 2303}

    service, _mod_fs_service = _setup_service(
        mod_downloader=IncompleteFakeDownloader(),
        recorded_ids=[],
        steam_service=steam_service,
        steam_ownership_verifier=steam_ownership_verifier,
    )

    _patch_validator(
        service, mod_ids=[VALID_MOD_A, VALID_MOD_B], missing=[VALID_MOD_A, VALID_MOD_B]
    )

    result = await service.prepare_launch(server_data)

    # Launch must fail at step 3 (download incomplete)
    assert not result.success, f"Expected failure, got success: {result.message}"
    assert (
        VALID_MOD_B in result.message
    ), f"Missing mod {VALID_MOD_B} should be mentioned: {result.message}"

    # create_mod_symlinks was NOT called because step 3 failed before step 4
    recorded = getattr(service, "_recorded_ids", [])
    assert (
        len(recorded) == 0
    ), f"create_mod_symlinks should not be called when download fails: got {recorded}"

    print(
        "P2 download partial failure: launch blocked at download step, "
        f"message: {result.message}"
    )


@pytest.mark.asyncio
async def test_p2_lying_downloader_caught_at_symlink_stage(
    tmp_workspace: dict[str, Any],
    steam_service: AsyncMock,
    steam_ownership_verifier: AsyncMock,
) -> None:
    """Download lies: fake claims success for all mods but B dir absent.

    The chain proceeds to step 4; create_mod_symlinks receives the FULL list
    (not truncated), but detects missing source folder → launch fails.
    This verifies the second safety net.
    """
    content_dir = tmp_workspace["content_dir"]
    # Only A on disk; B dir does NOT exist
    mod_a = content_dir / VALID_MOD_A
    mod_a.mkdir()
    (mod_a / "meta.cpp").write_text('"publishedid" "123456789"\n')

    server_data: dict[str, Any] = {"ip": "9.10.11.12", "port": 2304}

    service, _mod_fs_service = _setup_service(
        mod_downloader=LyingFakeDownloader(),
        recorded_ids=[],
        steam_service=steam_service,
        steam_ownership_verifier=steam_ownership_verifier,
    )

    _patch_validator(
        service, mod_ids=[VALID_MOD_A, VALID_MOD_B], missing=[VALID_MOD_A, VALID_MOD_B]
    )

    result = await service.prepare_launch(server_data)

    # Launch fails at step 4 (symlink stage detects missing source)
    assert (
        not result.success
    ), f"Expected failure at symlink stage, got: {result.message}"
    assert (
        "Mod source folders missing" in result.message or VALID_MOD_B in result.message
    )

    # KEY P2 ASSERTION: create_mod_symlinks was called with the FULL required list
    recorded = getattr(service, "_recorded_ids", [])
    assert len(recorded) == 2, (
        f"FAIL: Expected create_mod_symlinks to receive 2 mod IDs, "
        f"got {len(recorded)}: {recorded}"
    )
    assert set(recorded) == {VALID_MOD_A, VALID_MOD_B}, (
        f"FAIL: Expected full set {{'123456789', '987654321'}}, " f"got {set(recorded)}"
    )

    print(
        "P2 lying downloader: create_mod_symlinks received full list "
        f"({recorded}), launch correctly fails with missing mod source"
    )
