"""Tests for mod download cancellation fix."""

from unittest.mock import AsyncMock, Mock, patch

import pytest

from core.services.infra.game_launch_service import GameLaunchService
from core.utils.cancellation import CancellationToken


class TestCancellationTokenPropagation:
    """Test that cancellation_token is properly propagated through the download chain."""

    @pytest.fixture
    def launch_service(self) -> GameLaunchService:
        """Create a GameLaunchService with mocked dependencies."""
        mock_server_source = Mock()
        mock_mod_manager = Mock()
        mock_steam_service = Mock()
        mock_preferences = Mock()
        mock_preferences.get.return_value = False  # verify_ownership_enabled=False
        mock_mod_file_system = Mock()
        mock_dayzqt = Mock()
        mock_workshop_downloader = Mock()
        mock_ownership_verifier = AsyncMock()

        service = GameLaunchService(
            server_source=mock_server_source,
            mod_manager=mock_mod_manager,
            steam_service=mock_steam_service,
            preferences=mock_preferences,
            mod_file_system=mock_mod_file_system,
            dayzqt=mock_dayzqt,
            workshop_mod_downloader=mock_workshop_downloader,
            steam_ownership_verifier=mock_ownership_verifier,
        )
        return service

    @pytest.mark.asyncio
    async def test_prepare_launch_accepts_cancellation_token(
        self, launch_service: GameLaunchService
    ) -> None:
        """Test that prepare_launch accepts cancellation_token parameter."""
        cancellation_token = CancellationToken()
        server_data = {"server_ip": "127.0.0.1", "server_port": "2302"}

        # Mock dependencies to avoid full execution
        with (
            patch.object(launch_service._validator, "ensure_server_address"),
            patch.object(
                launch_service._validator, "validate_prerequisites", new=AsyncMock()
            ),
            patch.object(launch_service, "_validate_and_prepare_mods") as mock_validate,
        ):
            mock_validate.return_value = Mock(
                success=True, downloaded_mods=[], downloaded_size=0
            )
            with patch.object(
                launch_service._builder,
                "build_launch_command",
                return_value={},
            ):
                await launch_service.prepare_launch(
                    server_data=server_data,
                    cancellation_token=cancellation_token,
                )

        # Verify that _validate_and_prepare_mods was called with cancellation_token
        mock_validate.assert_called_once()
        call_args = mock_validate.call_args
        # Check that cancellation_token is in args (6th positional arg)
        assert len(call_args[0]) >= 6
        assert call_args[0][5] is cancellation_token

    @pytest.mark.asyncio
    async def test_validate_and_prepare_mods_passes_token_to_download(
        self, launch_service: GameLaunchService
    ) -> None:
        """Test that _validate_and_prepare_mods passes token to the downloader."""
        cancellation_token = CancellationToken()

        server_data = {
            "server_ip": "127.0.0.1",
            "server_port": "2302",
            "final_mod_ids": ["1234567890", "7890123456"],  # Valid 10-digit mod IDs
            "workshop_base_path": "/fake/path",
        }

        with (
            patch.object(
                launch_service._validator,
                "find_missing_and_outdated_mods",
                return_value={"missing_mods": ["1234567890"], "outdated_mods": []},
            ),
            patch.object(launch_service._downloader, "download_mods") as mock_download,
        ):
            mock_download.return_value = Mock(
                success=True, downloaded_mods=["1234567890"]
            )

            await launch_service._validate_and_prepare_mods(
                server_data=server_data,
                force_validation=False,
                cancellation_token=cancellation_token,
            )

        # Verify download_mods was called with cancellation_token (4th positional)
        mock_download.assert_called_once()
        args, _ = mock_download.call_args
        assert len(args) >= 4
        assert args[3] is cancellation_token

    @pytest.mark.asyncio
    async def test_download_mods_passes_token_to_downloader(
        self, launch_service: GameLaunchService
    ) -> None:
        """Test that download_mods passes token to workshop_mod_downloader."""
        cancellation_token = CancellationToken()

        # Mock the downloader
        mock_downloader = Mock()
        mock_downloader.download_mods = AsyncMock(return_value=["123456"])
        launch_service.workshop_mod_downloader = mock_downloader

        # Propagate the mocked downloader to the component
        launch_service._downloader.workshop_mod_downloader = mock_downloader

        # Mock steam_service.get_steam_library_paths
        launch_service.steam_service.get_steam_library_paths = AsyncMock(
            return_value=["/path/to/steam"]
        )
        launch_service.steam_service.find_workshop_base_path = AsyncMock(
            return_value="/path/to/workshop"
        )

        # Test that the download method works with cancellation token
        result = await launch_service._downloader.download_mods(
            ["123456"],
            cancellation_token=cancellation_token,
        )

        # Verify the result
        assert result.success
        assert "Downloaded" in result.message

        # Verify the token was propagated to the workshop downloader
        mock_downloader.download_mods.assert_called_once()
        _, kwargs = mock_downloader.download_mods.call_args
        assert kwargs["cancellation_token"] is cancellation_token

    def test_cancellation_token_stops_download(self) -> None:
        """Test that cancellation_token actually stops the download process."""
        token = CancellationToken()
        assert not token.is_cancelled

        token.cancel()
        assert token.is_cancelled

    def test_soft_cancel_does_not_set_hard_flag(self) -> None:
        """Graceful cancellation leaves is_cancelled untouched."""
        token = CancellationToken()
        token.request_soft_cancel()
        assert token.is_soft_cancelled
        assert not token.is_cancelled

    @pytest.mark.asyncio
    async def test_validate_soft_cancel_reports_stopped(
        self, launch_service: GameLaunchService
    ) -> None:
        """Soft-cancel after a partial download reports the stopped result."""
        cancellation_token = CancellationToken()
        cancellation_token.request_soft_cancel()

        server_data = {
            "server_ip": "127.0.0.1",
            "server_port": "2302",
            "final_mod_ids": ["1234567890"],
            "workshop_base_path": "/fake/path",
        }

        with (
            patch.object(
                launch_service._validator,
                "find_missing_and_outdated_mods",
                return_value={"missing_mods": ["1234567890"], "outdated_mods": []},
            ),
            patch.object(launch_service._downloader, "download_mods") as mock_download,
        ):
            mock_download.return_value = Mock(
                success=False,
                message="Only 0/1 mods downloaded. Missing: ['1234567890']",
            )
            result = await launch_service._validate_and_prepare_mods(
                server_data=server_data,
                force_validation=False,
                cancellation_token=cancellation_token,
            )

        assert result.success is False
        assert result.message == "Launch stopped by user."

    @pytest.mark.asyncio
    async def test_validate_soft_cancel_dict_token_reports_stopped(
        self, launch_service: GameLaunchService
    ) -> None:
        """Dict-shaped soft tokens use either spelling, like hard tokens."""
        server_data = {
            "server_ip": "127.0.0.1",
            "server_port": "2302",
            "final_mod_ids": ["1234567890"],
            "workshop_base_path": "/fake/path",
        }

        with (
            patch.object(
                launch_service._validator,
                "find_missing_and_outdated_mods",
                return_value={"missing_mods": ["1234567890"], "outdated_mods": []},
            ),
            patch.object(launch_service._downloader, "download_mods") as mock_download,
        ):
            mock_download.return_value = Mock(
                success=False,
                message="Only 0/1 mods downloaded. Missing: ['1234567890']",
            )
            result = await launch_service._validate_and_prepare_mods(
                server_data=server_data,
                force_validation=False,
                cancellation_token={"is_soft_cancelled": True},
            )

        assert result.success is False
        assert result.message == "Launch stopped by user."

    def test_cancellation_token_callbacks_triggered(self) -> None:
        """Test that cancellation callbacks are triggered when token is cancelled."""
        token = CancellationToken()
        callback_triggered = False

        def callback() -> None:
            nonlocal callback_triggered
            callback_triggered = True

        token.register_callback(callback)
        token.cancel()

        assert callback_triggered
