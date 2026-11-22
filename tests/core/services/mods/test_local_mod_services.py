"""Tests for the LocalModParserService."""

import asyncio
import re
from pathlib import Path
from unittest.mock import AsyncMock

from core.services.mods.local_mod_services import (
    ILocalModParserService,
    LocalModParserService,
)


class TestILocalModParserService:
    """Tests for the parser interface contract."""

    def test_interface_raises_not_implemented(self) -> None:
        """The base interface method is not implemented."""
        interface = ILocalModParserService()

        async def call() -> str:
            return await interface.get_local_mod_name("123")

        try:
            import asyncio

            asyncio.run(call())
        except NotImplementedError:
            return
        raise AssertionError("NotImplementedError was not raised")


class TestLocalModParserService:
    """Tests for extracting mod names from local meta.cpp files."""

    def make_service(self) -> tuple[LocalModParserService, AsyncMock]:
        """Create a service with a mocked steam integration."""
        steam_integration = AsyncMock()
        service = LocalModParserService(steam_integration, app_id="221100")
        return service, steam_integration

    def test_fallback_when_no_steam_path(self) -> None:
        """Without a Steam path, the fallback name is returned."""
        service, steam_integration = self.make_service()
        steam_integration.find_steam_path.return_value = None

        result = asyncio.run(service.get_local_mod_name("12345"))
        assert result == "Mod 12345"

    def test_fallback_when_meta_missing(self, tmp_path: Path) -> None:
        """A missing meta.cpp yields the fallback name."""
        service, steam_integration = self.make_service()
        steam_integration.find_steam_path.return_value = tmp_path

        result = asyncio.run(service.get_local_mod_name("99999"))
        assert result == "Mod 99999"

    def test_extracts_name_from_meta_cpp(self, tmp_path: Path) -> None:
        """The mod name is extracted from a meta.cpp file."""
        mod_dir = tmp_path / "steamapps" / "workshop" / "content" / "221100" / "424242"
        mod_dir.mkdir(parents=True)
        (mod_dir / "meta.cpp").write_text('name = "My Test Mod"\n', encoding="utf-8")

        service, steam_integration = self.make_service()
        steam_integration.find_steam_path.return_value = tmp_path

        result = asyncio.run(service.get_local_mod_name("424242"))
        assert result == "My Test Mod"

    def test_fallback_when_name_not_in_meta(self, tmp_path: Path) -> None:
        """A meta.cpp without a name yields the fallback."""
        mod_dir = tmp_path / "steamapps" / "workshop" / "content" / "221100" / "777"
        mod_dir.mkdir(parents=True)
        (mod_dir / "meta.cpp").write_text("version = 1", encoding="utf-8")

        service, steam_integration = self.make_service()
        steam_integration.find_steam_path.return_value = tmp_path

        result = asyncio.run(service.get_local_mod_name("777"))
        assert result == "Mod 777"

    def test_fallback_on_read_error(self, tmp_path: Path) -> None:
        """A read error on the meta file yields the fallback."""
        service, steam_integration = self.make_service()
        steam_integration.find_steam_path.return_value = tmp_path

        # Point meta_path at a directory so open() raises IsADirectoryError.
        bad_dir = tmp_path / "steamapps" / "workshop" / "content" / "221100" / "5"
        bad_dir.mkdir(parents=True)
        (bad_dir / "meta.cpp").mkdir()

        result = asyncio.run(service.get_local_mod_name("5"))
        assert result == "Mod 5"

    def test_name_regex_matches_padded_whitespace(self, tmp_path: Path) -> None:
        """Whitespace around the extracted name is stripped."""
        mod_dir = tmp_path / "steamapps" / "workshop" / "content" / "221100" / "10"
        mod_dir.mkdir(parents=True)
        (mod_dir / "meta.cpp").write_text('name = "   Padded   "\n', encoding="utf-8")

        service, steam_integration = self.make_service()
        steam_integration.find_steam_path.return_value = tmp_path

        result = asyncio.run(service.get_local_mod_name("10"))
        assert result == "Padded"

    def test_regex_compiles(self) -> None:
        """The meta.cpp name pattern compiles as expected."""
        pattern = re.compile(r'name\s*=\s*"([^"]*)"', re.IGNORECASE)
        assert pattern.search('name = "X"') is not None
