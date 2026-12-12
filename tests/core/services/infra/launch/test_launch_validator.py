"""Unit tests for LaunchValidator timestamp/outdated-check branches."""

from __future__ import annotations

from pathlib import Path
from typing import Any
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from core.services.infra.launch.launch_validator import LaunchValidator

MODULE = "core.services.infra.launch.launch_validator"


def _make_validator(
    mod_metadata_provider: Any = None,
    mod_manager: Any = None,
) -> LaunchValidator:
    """Build a LaunchValidator with mocked services."""
    return LaunchValidator(
        server_source=MagicMock(),
        steam_service=MagicMock(),
        mod_manager=mod_manager if mod_manager is not None else MagicMock(),
        mod_metadata_provider=mod_metadata_provider,
        workshop_mod_downloader=MagicMock(),
        app_id="107410",
    )


class TestLoadLocalTimestamps:
    """_load_local_timestamps parsing branches."""

    def test_missing_file_returns_empty(self, tmp_path: Path) -> None:
        result = LaunchValidator._load_local_timestamps(tmp_path / "nope.txt")
        assert result == {}

    def test_parses_valid_lines(self, tmp_path: Path) -> None:
        f = tmp_path / "versions.txt"
        f.write_text("12345,100\n67890,200\n")
        result = LaunchValidator._load_local_timestamps(f)
        assert result == {"12345": 100, "67890": 200}

    def test_skips_blank_and_malformed_lines(self, tmp_path: Path) -> None:
        f = tmp_path / "versions.txt"
        f.write_text("\n  \n12345\nabc,notanint\n,42\n999,7\n")
        result = LaunchValidator._load_local_timestamps(f)
        # "12345" has <2 parts, "abc,notanint" fails int(), ",42" parses
        # empty key with value 42, "999,7" is valid.
        assert result == {"": 42, "999": 7}

    def test_oserror_returns_partial_or_empty(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        f = tmp_path / "versions.txt"
        f.write_text("1,10\n")

        real_open = open

        def failing_open(*args: Any, **kwargs: Any) -> Any:
            if str(args[0]) == str(f):
                raise OSError("disk error")
            return real_open(*args, **kwargs)

        monkeypatch.setattr("builtins.open", failing_open)
        result = LaunchValidator._load_local_timestamps(f)
        assert result == {}


class TestCheckOutdatedMods:
    """_check_outdated_mods branches."""

    @pytest.mark.asyncio
    async def test_empty_mod_ids_returns_empty(self) -> None:
        v = _make_validator()
        assert await v._check_outdated_mods([]) is not None
        assert await v._check_outdated_mods([]) == []

    @pytest.mark.asyncio
    async def test_no_provider_returns_empty(self) -> None:
        v = _make_validator(mod_metadata_provider=None)
        v.mod_manager = MagicMock(spec=[])  # no get_mod_metadata_provider
        statuses: list[str] = []
        assert (
            await v._check_outdated_mods(["1"], status_callback=statuses.append) == []
        )
        assert statuses == [
            "Could not verify mod versions; launching with installed mods"
        ]

    @pytest.mark.asyncio
    async def test_provider_from_mod_manager_fallback(self, tmp_path: Path) -> None:
        provider = MagicMock()
        provider.get_workshop_mod_details = AsyncMock(
            return_value={"1": {"time_updated": 5}}
        )
        manager = MagicMock()
        manager.get_mod_metadata_provider = MagicMock(return_value=provider)
        v = _make_validator(mod_metadata_provider=None, mod_manager=manager)

        versions = tmp_path / "versions.txt"
        versions.write_text("1,3\n")
        with patch(
            f"{MODULE}.AppConfig.get_workshop_versions_path",
            return_value=versions,
        ):
            result = await v._check_outdated_mods(["1"])
        assert result == ["1"]

    @pytest.mark.asyncio
    async def test_fetch_failure_returns_empty(self) -> None:
        provider = MagicMock()
        provider.get_workshop_mod_details = AsyncMock(
            side_effect=ConnectionError("steam down")
        )
        v = _make_validator(mod_metadata_provider=provider)
        statuses: list[str] = []
        assert (
            await v._check_outdated_mods(["1"], status_callback=statuses.append) == []
        )
        assert statuses == [
            "Could not verify mod versions; launching with installed mods"
        ]

    @pytest.mark.asyncio
    async def test_timestamp_comparison(self, tmp_path: Path) -> None:
        provider = MagicMock()
        provider.get_workshop_mod_details = AsyncMock(
            return_value={
                "newer": {"time_updated": 200},
                "older": {"time_updated": 50},
                "same": {"time_updated": 100},
                "missing_detail": None,
            }
        )
        v = _make_validator(mod_metadata_provider=provider)

        versions = tmp_path / "versions.txt"
        versions.write_text("newer,100\nolder,100\nsame,100\n")
        with patch(
            f"{MODULE}.AppConfig.get_workshop_versions_path",
            return_value=versions,
        ):
            result = await v._check_outdated_mods(
                ["newer", "older", "same", "missing_detail", "no_local"]
            )
        # newer (200>100) and no_local (remote>0? detail absent -> skipped)
        assert result == ["newer"]
