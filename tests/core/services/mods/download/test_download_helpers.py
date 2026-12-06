"""Unit tests for download_helpers.py helper classes."""

from pathlib import Path
from unittest.mock import AsyncMock, MagicMock

import pytest

from core.services.mods.download.download_helpers import (
    ModExistenceChecker,
    SteamDownloadTrigger,
    SteamPathResolver,
    SteamWorkshopUrlBuilder,
)


class TestModExistenceCheckerGuards:
    """Path-traversal and filesystem-error guards in ModExistenceChecker."""

    @pytest.mark.parametrize("mod_id", ["", "../etc", "12a3", "-1"])
    def test_resolve_mod_path_rejects_non_digit_mod_id(self, mod_id: str) -> None:
        """Only non-empty digit strings are accepted as workshop IDs."""
        checker = ModExistenceChecker()
        assert checker._resolve_mod_path(mod_id, [Path("/tmp/lib")]) is None

    @pytest.mark.asyncio
    async def test_check_mod_exists_rejects_non_digit_mod_id(self) -> None:
        """check_mod_exists short-circuits on invalid IDs."""
        checker = ModExistenceChecker()
        assert await checker.check_mod_exists("../etc", [Path("/tmp/lib")]) is False

    def test_resolve_mod_path_survives_resolve_error(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """A ValueError/OSError from Path.resolve yields None, not a crash."""

        def _raise(self: Path, *args: object, **kwargs: object) -> object:
            raise ValueError("bad")

        monkeypatch.setattr(Path, "resolve", _raise)
        checker = ModExistenceChecker()
        assert checker._resolve_mod_path("123", [Path("/tmp/lib")]) is None

    def test_directory_has_content_oserror_returns_false(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """An unreadable directory is treated as empty."""

        def _raise(self: Path, *args: object, **kwargs: object) -> object:
            raise OSError("denied")

        monkeypatch.setattr(Path, "rglob", _raise)
        assert ModExistenceChecker._directory_has_content(Path("/tmp/x")) is False


class TestModExistenceChecker:
    """Tests for ModExistenceChecker."""

    @pytest.mark.asyncio
    async def test_check_mod_exists_not_found(self) -> None:
        """Mod not present in any library returns False."""
        checker = ModExistenceChecker()
        result = await checker.check_mod_exists("123", [Path("/nonexistent")])
        assert result is False

    @pytest.mark.asyncio
    async def test_resolve_mod_path_returns_none(self) -> None:
        """_resolve_mod_path returns None when mod not in any library."""
        checker = ModExistenceChecker()
        result = checker._resolve_mod_path("999", [Path("/nonexistent")])
        assert result is None

    @pytest.mark.asyncio
    async def test_check_mod_exists_empty_dir(self) -> None:
        """Empty mod directory returns False (no files)."""
        checker = ModExistenceChecker()
        mod_dir = Path("/tmp/test_mod_empty_dir")
        mod_dir.mkdir(exist_ok=True)
        try:
            lib = mod_dir.parent
            content = mod_dir / "steamapps" / "workshop" / "content" / "221100"
            content.mkdir(parents=True, exist_ok=True)
            (content / "999").mkdir(exist_ok=True)
            result = await checker.check_mod_exists("999", [lib])
            assert result is False
        finally:
            import shutil

            shutil.rmtree(mod_dir, ignore_errors=True)

    @pytest.mark.asyncio
    async def test_check_mod_exists_with_files(self) -> None:
        """Non-empty mod directory returns True."""
        checker = ModExistenceChecker()
        mod_dir = Path("/tmp/test_mod_with_files")
        mod_dir.mkdir(exist_ok=True)
        try:
            lib = mod_dir
            content = mod_dir / "steamapps" / "workshop" / "content" / "221100"
            (content / "888").mkdir(parents=True, exist_ok=True)
            (content / "888" / "mod.pbo").write_bytes(b"data")
            result = await checker.check_mod_exists("888", [lib])
            assert result is True
        finally:
            import shutil

            shutil.rmtree(mod_dir, ignore_errors=True)


class TestSteamDownloadTrigger:
    """Tests for SteamDownloadTrigger."""

    def test_trigger_download_calls_open_url(self) -> None:
        """trigger_download builds URL and opens it via external_links."""
        url_builder = SteamWorkshopUrlBuilder()
        external_links = MagicMock()
        trigger = SteamDownloadTrigger(external_links, url_builder)

        trigger.trigger_download("12345678")

        external_links.open_url.assert_called_once()
        called_url = external_links.open_url.call_args[0][0]
        assert "12345678" in called_url
        assert "221100" in called_url
        assert called_url.startswith("steam://url/CommunityFilePage/")

    def test_trigger_download_custom_app_id(self) -> None:
        """trigger_download includes app_id in URL."""
        url_builder = SteamWorkshopUrlBuilder(app_id=123456)
        external_links = MagicMock()
        trigger = SteamDownloadTrigger(external_links, url_builder)

        trigger.trigger_download("99999999")

        called_url = external_links.open_url.call_args[0][0]
        assert "99999999" in called_url
        assert "123456" in called_url

    def test_build_launch_commands_uses_url_builder_app_id(self) -> None:
        """Launch commands target the same AppID as the download URLs."""
        url_builder = SteamWorkshopUrlBuilder(app_id=123456)
        trigger = SteamDownloadTrigger(MagicMock(), url_builder)

        commands = trigger.build_launch_commands(["111", "222"])

        assert commands == [
            "+workshop_download_item",
            "123456",
            "111",
            "+workshop_download_item",
            "123456",
            "222",
        ]


class TestSteamWorkshopUrlBuilder:
    """Tests for SteamWorkshopUrlBuilder."""

    def test_build_download_url_format(self) -> None:
        """URL contains mod_id and app_id."""
        builder = SteamWorkshopUrlBuilder()
        url = builder.build_download_url("12345678")
        assert "12345678" in url
        assert "221100" in url

    def test_build_download_url_custom_app_id(self) -> None:
        """URL uses custom app_id."""
        builder = SteamWorkshopUrlBuilder(app_id=999)
        url = builder.build_download_url("12345678")
        assert "999" in url
        assert "221100" not in url

    def test_build_download_url_starts_with_steam(self) -> None:
        """URL starts with steam:// protocol."""
        builder = SteamWorkshopUrlBuilder()
        url = builder.build_download_url("12345678")
        assert url.startswith("steam://")


class TestSteamPathResolver:
    """Tests for SteamPathResolver."""

    @pytest.mark.asyncio
    async def test_get_library_paths_resolves(self) -> None:
        """get_library_paths resolves paths from steam integration."""
        steam = MagicMock()
        steam.get_steam_library_paths = AsyncMock(
            return_value=[Path("/fake/steam"), Path("/fake/steam2")]
        )
        resolver = SteamPathResolver(steam)
        paths = await resolver.get_library_paths()
        assert len(paths) == 2

    @pytest.mark.asyncio
    async def test_get_library_paths_empty(self) -> None:
        """Empty library list returns empty result."""
        steam = MagicMock()
        steam.get_steam_library_paths = AsyncMock(return_value=[])
        resolver = SteamPathResolver(steam)
        paths = await resolver.get_library_paths()
        assert paths == []

    @pytest.mark.asyncio
    async def test_get_library_paths_none(self) -> None:
        """None library list returns empty result."""
        steam = MagicMock()
        steam.get_steam_library_paths = AsyncMock(return_value=None)
        resolver = SteamPathResolver(steam)
        paths = await resolver.get_library_paths()
        assert paths == []

    @pytest.mark.asyncio
    async def test_resolve_mod_path_found(self) -> None:
        """resolve_mod_path returns path when mod exists."""
        steam = MagicMock()
        steam.find_steam_path = AsyncMock(return_value=None)
        resolver = SteamPathResolver(steam)

        lib = Path("/tmp/test_resolve_found")
        lib.mkdir(exist_ok=True)
        try:
            content = lib / "steamapps" / "workshop" / "content" / "221100"
            (content / "123").mkdir(parents=True)
            result = await resolver.resolve_mod_path("123", [lib])
            assert result is not None
            assert result.name == "123"
        finally:
            import shutil

            shutil.rmtree(lib, ignore_errors=True)

    @pytest.mark.asyncio
    async def test_resolve_mod_path_not_found_fallback(self) -> None:
        """resolve_mod_path falls back to primary library when mod not found."""
        steam = MagicMock()
        steam.find_steam_path = AsyncMock(
            return_value=Path("/tmp/test_fallback_primary")
        )
        resolver = SteamPathResolver(steam)

        lib = Path("/tmp/test_resolve_not_found")
        lib.mkdir(exist_ok=True)
        try:
            result = await resolver.resolve_mod_path("999", [lib])
            assert result is not None
            assert "999" in str(result)
        finally:
            import shutil

            shutil.rmtree(lib, ignore_errors=True)

    @pytest.mark.asyncio
    async def test_resolve_mod_path_no_primary(self) -> None:
        """resolve_mod_path returns None when no libraries and no primary path."""
        steam = MagicMock()
        steam.find_steam_path = AsyncMock(return_value=None)
        resolver = SteamPathResolver(steam)

        result = await resolver.resolve_mod_path("999", [])
        assert result is None

    @pytest.mark.asyncio
    @pytest.mark.parametrize("mod_id", ["", "../etc", "12a3"])
    async def test_resolve_mod_path_rejects_invalid_mod_id(self, mod_id: str) -> None:
        """Invalid workshop IDs are rejected before touching the filesystem."""
        steam = MagicMock()
        steam.find_steam_path = AsyncMock(return_value=None)
        resolver = SteamPathResolver(steam)

        result = await resolver.resolve_mod_path(mod_id, [Path("/tmp/lib")])
        assert result is None

    @pytest.mark.asyncio
    async def test_resolve_mod_path_survives_resolve_error(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """A resolve() failure inside the loop returns None."""

        def _raise(self: Path, *args: object, **kwargs: object) -> object:
            raise ValueError("bad path")

        monkeypatch.setattr(Path, "resolve", _raise)
        steam = MagicMock()
        steam.find_steam_path = AsyncMock(return_value=None)
        resolver = SteamPathResolver(steam)

        result = await resolver.resolve_mod_path("123", [Path("/tmp/lib")])
        assert result is None
