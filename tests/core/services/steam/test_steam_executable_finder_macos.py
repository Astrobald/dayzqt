"""Unit tests for SteamExecutableFinderMacOS (macOS-specific detection)."""

from pathlib import Path
from unittest.mock import AsyncMock, patch

import pytest

from core.services.steam.steam_executable_finder_macos import (
    SteamExecutableFinderMacOS,
)


@pytest.fixture
def finder() -> SteamExecutableFinderMacOS:
    """Create a finder instance."""
    return SteamExecutableFinderMacOS()


class _FakeProc:
    """Minimal asyncio subprocess stand-in for pgrep."""

    def __init__(
        self,
        returncode: int = 0,
        communicate_error: Exception | None = None,
    ) -> None:
        self.returncode = returncode
        self._communicate_error = communicate_error
        self.killed = False

    async def communicate(self) -> tuple[bytes, bytes]:
        if self._communicate_error is not None:
            raise self._communicate_error
        return b"", b""

    def kill(self) -> None:
        self.killed = True


class TestFindSteamExecutable:
    """Tests for SteamExecutableFinderMacOS.find_steam_executable."""

    @pytest.mark.asyncio
    async def test_finds_binary_inside_app_bundle(
        self, finder: SteamExecutableFinderMacOS
    ) -> None:
        """A Steam.app bundle with its inner binary is returned."""
        app = Path.home() / "Applications" / "Steam.app"
        binary = app / "Contents" / "MacOS" / "steam"
        existing = {app, binary}

        with (
            patch(
                "core.services.steam.steam_executable_finder_macos.os.path.exists",
                side_effect=lambda p: Path(p) in existing,
            ),
            patch(
                "core.services.steam.steam_executable_finder_macos.shutil.which",
                return_value=None,
            ),
        ):
            result = await finder.find_steam_executable()

        assert result == str(binary)

    @pytest.mark.asyncio
    async def test_app_bundle_without_binary_falls_back_to_path(
        self, finder: SteamExecutableFinderMacOS
    ) -> None:
        """A bundle missing its binary is skipped; PATH is used."""
        app = Path.home() / "Applications" / "Steam.app"

        with (
            patch(
                "core.services.steam.steam_executable_finder_macos.os.path.exists",
                side_effect=lambda p: Path(p) == app,
            ),
            patch(
                "core.services.steam.steam_executable_finder_macos.shutil.which",
                return_value="/usr/local/bin/steam",
            ) as mock_which,
        ):
            result = await finder.find_steam_executable()

        mock_which.assert_called_once_with("steam")
        assert result == "/usr/local/bin/steam"

    @pytest.mark.asyncio
    async def test_path_fallback_returns_absolute_path(
        self, finder: SteamExecutableFinderMacOS
    ) -> None:
        """PATH fallback returns an absolute path (launch_steam requires it)."""
        with (
            patch(
                "core.services.steam.steam_executable_finder_macos.os.path.exists",
                return_value=False,
            ),
            patch(
                "core.services.steam.steam_executable_finder_macos.shutil.which",
                return_value="/opt/steam/bin/steam",
            ),
        ):
            result = await finder.find_steam_executable()

        assert result == "/opt/steam/bin/steam"
        assert Path(result).is_absolute()

    @pytest.mark.asyncio
    async def test_lowercase_steam_app_bundle_is_checked(
        self, finder: SteamExecutableFinderMacOS
    ) -> None:
        """The lowercase 'steam.app' variant is also probed."""
        app = Path("/Applications") / "steam.app"
        binary = app / "Contents" / "MacOS" / "steam"

        with (
            patch(
                "core.services.steam.steam_executable_finder_macos.os.path.exists",
                side_effect=lambda p: Path(p) in {app, binary},
            ),
            patch(
                "core.services.steam.steam_executable_finder_macos.shutil.which",
                return_value=None,
            ),
        ):
            result = await finder.find_steam_executable()

        assert result == str(binary)

    @pytest.mark.asyncio
    async def test_returns_none_when_nothing_found(
        self, finder: SteamExecutableFinderMacOS
    ) -> None:
        """No bundle and no PATH entry yields None."""
        with (
            patch(
                "core.services.steam.steam_executable_finder_macos.os.path.exists",
                return_value=False,
            ),
            patch(
                "core.services.steam.steam_executable_finder_macos.shutil.which",
                return_value=None,
            ),
        ):
            result = await finder.find_steam_executable()

        assert result is None


class TestIsSteamRunning:
    """Tests for SteamExecutableFinderMacOS.is_steam_running."""

    @pytest.mark.asyncio
    async def test_running_when_pgrep_finds_process(
        self, finder: SteamExecutableFinderMacOS
    ) -> None:
        """returncode 0 from pgrep means Steam is running."""
        proc = _FakeProc(returncode=0)
        with patch(
            "core.services.steam.steam_executable_finder_macos.asyncio."
            "create_subprocess_exec",
            new=AsyncMock(return_value=proc),
        ):
            assert await finder.is_steam_running() is True

    @pytest.mark.asyncio
    async def test_not_running_when_pgrep_finds_nothing(
        self, finder: SteamExecutableFinderMacOS
    ) -> None:
        """A non-zero pgrep returncode means Steam is not running."""
        proc = _FakeProc(returncode=1)
        with patch(
            "core.services.steam.steam_executable_finder_macos.asyncio."
            "create_subprocess_exec",
            new=AsyncMock(return_value=proc),
        ):
            assert await finder.is_steam_running() is False

    @pytest.mark.asyncio
    async def test_timeout_kills_process_and_returns_false(
        self, finder: SteamExecutableFinderMacOS
    ) -> None:
        """A pgrep timeout kills the process and reports not-running."""
        proc = _FakeProc(communicate_error=TimeoutError())
        with patch(
            "core.services.steam.steam_executable_finder_macos.asyncio."
            "create_subprocess_exec",
            new=AsyncMock(return_value=proc),
        ):
            assert await finder.is_steam_running() is False
        assert proc.killed is True

    @pytest.mark.asyncio
    async def test_missing_pgrep_returns_false(
        self, finder: SteamExecutableFinderMacOS
    ) -> None:
        """FileNotFoundError (no pgrep) safely reports not-running."""
        with patch(
            "core.services.steam.steam_executable_finder_macos.asyncio."
            "create_subprocess_exec",
            new=AsyncMock(side_effect=FileNotFoundError("pgrep")),
        ):
            assert await finder.is_steam_running() is False

    @pytest.mark.asyncio
    async def test_os_error_returns_false(
        self, finder: SteamExecutableFinderMacOS
    ) -> None:
        """Other OSErrors during the check report not-running."""
        with patch(
            "core.services.steam.steam_executable_finder_macos.asyncio."
            "create_subprocess_exec",
            new=AsyncMock(side_effect=OSError("boom")),
        ):
            assert await finder.is_steam_running() is False


class TestIsSteamConnectedAndShutdown:
    """Tests for connectivity check and shutdown delegation."""

    @pytest.mark.asyncio
    async def test_is_steam_connected_delegates(
        self, finder: SteamExecutableFinderMacOS
    ) -> None:
        """is_steam_connected forwards to the shared connectivity check."""
        with patch(
            "core.services.steam.steam_executable_finder_macos."
            "check_steam_connectivity",
            new=AsyncMock(return_value=True),
        ) as mock_check:
            assert await finder.is_steam_connected() is True
        mock_check.assert_awaited_once()

    @pytest.mark.asyncio
    async def test_shutdown_delegates_to_task_manager(
        self, finder: SteamExecutableFinderMacOS
    ) -> None:
        """shutdown() awaits the internal task manager shutdown."""
        finder._task_manager.shutdown = AsyncMock()  # type: ignore[method-assign]
        await finder.shutdown()
        finder._task_manager.shutdown.assert_awaited_once()
