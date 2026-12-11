"""
Tests for the launcher controller.
"""

import subprocess
from unittest.mock import AsyncMock, Mock, patch

import pytest

from core.controllers.launcher_controller import LauncherController
from core.services.infra.game_launch_service import GameLaunchResult
from core.services.steam.steam_ownership_verifier import OwnershipStatus


class TestLauncherController:
    """Test the launcher controller implementation."""

    def setup_method(self) -> None:
        """Set up test fixtures."""
        # Configurer les mocks pour les dépendances
        self.mock_server_source = Mock()
        self.mock_preferences_controller = Mock()
        self.mock_server_manager = Mock()
        self.mock_steam_integration = Mock()
        self.mock_game_launcher = Mock()
        self.mock_steam_ownership_verifier = Mock()
        self.mock_steam_ownership_verifier.verify_dayz_ownership = AsyncMock()

        # Créer le controller réel avec les mocks
        self.controller = LauncherController(
            server_source=self.mock_server_source,
            preferences_controller=self.mock_preferences_controller,
            server_manager=self.mock_server_manager,
            steam_integration=self.mock_steam_integration,
            game_launcher=self.mock_game_launcher,
            steam_ownership_verifier=self.mock_steam_ownership_verifier,
        )

    def test_find_server_by_ip_port_success(self) -> None:
        """Test successful server lookup by IP/port."""
        # Setup
        server_data = {"id": "server123", "ip": "127.0.0.1", "port": 2302}
        self.mock_server_source.get_server_by_ip_port.return_value = server_data

        # Execute
        result = self.controller.find_server_by_ip_port("127.0.0.1", 2302)

        # Verify
        assert result == server_data
        self.mock_server_source.get_server_by_ip_port.assert_called_once_with(
            "127.0.0.1", 2302
        )

    def test_find_server_by_ip_port_error(self) -> None:
        """Test server lookup by IP/port with error."""
        # Setup
        self.mock_server_source.get_server_by_ip_port.side_effect = ConnectionError(
            "Network error"
        )

        # Execute
        result = self.controller.find_server_by_ip_port("127.0.0.1", 2302)

        # Verify
        assert result is None
        self.mock_server_source.get_server_by_ip_port.assert_called_once_with(
            "127.0.0.1", 2302
        )

    def test_find_server_by_id_success(self) -> None:
        """Test successful server lookup by ID."""
        # Setup
        server_data = {"id": "server123", "ip": "127.0.0.1", "port": 2302}
        self.mock_server_source.get_server_by_id.return_value = server_data

        # Execute
        result = self.controller.find_server_by_id("server123")

        # Verify
        assert result == server_data
        self.mock_server_source.get_server_by_id.assert_called_once_with("server123")

    def test_find_server_by_id_error(self) -> None:
        """Test server lookup by ID with error."""
        # Setup
        self.mock_server_source.get_server_by_id.side_effect = ValueError("Invalid ID")

        # Execute
        result = self.controller.find_server_by_id("invalid")

        # Verify
        assert result is None
        self.mock_server_source.get_server_by_id.assert_called_once_with("invalid")

    def test_validate_server_selection_true(self) -> None:
        """Test server selection validation when server is selected."""
        # Setup
        self.mock_preferences_controller.get.return_value = "server123"

        # Execute
        result = self.controller.validate_server_selection()

        # Verify
        assert result is True
        self.mock_preferences_controller.get.assert_called_once_with("server_id")

    def test_validate_server_selection_false(self) -> None:
        """Test server selection validation when no server is selected."""
        # Setup
        self.mock_preferences_controller.get.return_value = None

        # Execute
        result = self.controller.validate_server_selection()

        # Verify
        assert result is False
        self.mock_preferences_controller.get.assert_called_once_with("server_id")

    def test_get_game_launcher(self) -> None:
        """Test getting the game launcher."""
        # Execute
        result = self.controller.get_game_launcher()

        # Verify
        assert result == self.mock_game_launcher

    def test_update_selected_server(self) -> None:
        """Test updating selected server."""
        # Setup
        server_data = {
            "id": "server123",
            "name": "Test Server",
            "ip": "127.0.0.1",
            "port": 2302,
        }

        # Execute
        self.controller.update_selected_server(server_data)

        # Verify
        self.mock_preferences_controller.set.assert_any_call("server_id", "server123")
        self.mock_preferences_controller.set.assert_any_call(
            "server_name", "Test Server"
        )
        self.mock_preferences_controller.set.assert_any_call("server_ip", "127.0.0.1")
        self.mock_preferences_controller.set.assert_any_call("server_port", 2302)

    @pytest.mark.asyncio
    async def test_launch_game_success(self) -> None:
        """Test successful game launch."""
        # Setup
        server_data = {"id": "server123", "ip": "127.0.0.1", "port": 2302}
        expected_result = GameLaunchResult(
            success=True, message="Launched successfully"
        )
        self.mock_game_launcher.launch_game = AsyncMock(return_value=expected_result)
        self.mock_preferences_controller.get.return_value = False

        # Execute
        result = await self.controller.launch_game(
            server_data, force_mod_validation=True
        )

        # Verify
        assert result == expected_result
        self.mock_game_launcher.launch_game.assert_called_once_with(
            server_data,
            True,
            progress_callback=None,
            status_callback=None,
            mod_progress_callback=None,
            prepared_launch_params=None,
            cancellation_token=None,
        )

    @pytest.mark.asyncio
    async def test_launch_game_with_ownership_verification_success(self) -> None:
        """Test game launch with successful ownership verification."""
        # Setup
        server_data = {"id": "server123", "ip": "127.0.0.1", "port": 2302}
        expected_result = GameLaunchResult(
            success=True, message="Launched successfully"
        )
        self.mock_game_launcher.launch_game = AsyncMock(return_value=expected_result)
        self.mock_preferences_controller.get.side_effect = lambda key, default=None: {
            "verify_ownership_enabled": True,
            "user_steam_id": "76561198000000000",
        }.get(key, default)
        self.mock_steam_ownership_verifier.verify_dayz_ownership.return_value = (
            OwnershipStatus.OWNED
        )

        # Execute
        result = await self.controller.launch_game(server_data)

        # Verify
        assert result == expected_result
        # Ownership is verified once per launch, inside GameLaunchService.
        self.mock_steam_ownership_verifier.verify_dayz_ownership.assert_not_called()
        self.mock_game_launcher.launch_game.assert_called_once()

    @pytest.mark.asyncio
    async def test_launch_game_ownership_verification_failed(self) -> None:
        """Test game launch with failed ownership verification."""
        # Setup
        server_data = {"id": "server123", "ip": "127.0.0.1", "port": 2302}
        self.mock_game_launcher.launch_game = AsyncMock()
        self.mock_preferences_controller.get.side_effect = lambda key, default=None: {
            "verify_ownership_enabled": True,
            "user_steam_id": "76561198000000000",
        }.get(key, default)
        self.mock_steam_ownership_verifier.verify_dayz_ownership.return_value = (
            OwnershipStatus.NOT_OWNED
        )
        self.mock_game_launcher.launch_game = AsyncMock(
            side_effect=RuntimeError("You must own DayZ on Steam to launch the game.")
        )

        # Execute
        result = await self.controller.launch_game(server_data)

        # Verify: the block is now raised by GameLaunchService
        assert result.success is False
        assert "must own DayZ" in result.message
        self.mock_steam_ownership_verifier.verify_dayz_ownership.assert_not_called()

    @pytest.mark.asyncio
    async def test_launch_game_ownership_verifier_missing(self) -> None:
        """Test game launch when ownership verifier is not injected."""
        # Setup
        server_data = {"id": "server123", "ip": "127.0.0.1", "port": 2302}
        controller_no_verifier = LauncherController(
            server_source=self.mock_server_source,
            preferences_controller=self.mock_preferences_controller,
            server_manager=self.mock_server_manager,
            steam_integration=self.mock_steam_integration,
            game_launcher=self.mock_game_launcher,
        )
        self.mock_preferences_controller.get.side_effect = lambda key, default=None: {
            "verify_ownership_enabled": True,
            "user_steam_id": "76561198000000000",
        }.get(key, default)

        # Execute
        result = await controller_no_verifier.launch_game(server_data)

        # Verify
        assert result.success is False
        assert "ownership_verifier not available" in result.message

    @pytest.mark.asyncio
    async def test_launch_game_no_steam_id(self) -> None:
        """Test game launch when no Steam ID is configured."""
        # Setup
        server_data = {"id": "server123", "ip": "127.0.0.1", "port": 2302}
        expected_result = GameLaunchResult(
            success=True, message="Launched successfully"
        )
        self.mock_game_launcher.launch_game = AsyncMock(return_value=expected_result)
        self.mock_preferences_controller.get.side_effect = lambda key, default=None: {
            "verify_ownership_enabled": True,
            "user_steam_id": "",
        }.get(key, default)

        # Execute
        result = await self.controller.launch_game(server_data)

        # Verify
        assert result == expected_result
        self.mock_steam_ownership_verifier.verify_dayz_ownership.assert_not_called()

    @pytest.mark.asyncio
    async def test_launch_game_error(self) -> None:
        """Test game launch with error."""
        # Setup
        server_data = {"id": "server123", "ip": "127.0.0.1", "port": 2302}
        self.mock_game_launcher.launch_game = AsyncMock(
            side_effect=OSError("Game not found")
        )
        self.mock_preferences_controller.get.return_value = False

        # Execute
        result = await self.controller.launch_game(server_data)

        # Verify
        assert result.success is False
        assert "Game not found" in result.message

    @pytest.mark.asyncio
    async def test_stop_dayz_process_graceful_success(self) -> None:
        """Direct termination confirms the stop; no Steam URL involved."""
        # Setup
        with patch.object(
            self.controller, "_terminate_processes_directly", return_value=True
        ):
            # Execute
            result = await self.controller.stop_dayz_process()

        # Verify
        assert result is True

    @pytest.mark.asyncio
    async def test_stop_dayz_process_cancels_inflight_launch(self) -> None:
        """Stop cancels the in-flight launch before terminating processes."""
        # Setup
        with patch.object(
            self.controller, "_terminate_processes_directly", return_value=True
        ):
            # Execute
            result = await self.controller.stop_dayz_process()

        # Verify
        assert result is True
        self.mock_game_launcher.cancel_launch.assert_called_once_with()

    @pytest.mark.asyncio
    async def test_stop_dayz_process_failure(self) -> None:
        """stop_dayz_process propagates the termination failure."""
        # Setup
        with patch.object(
            self.controller, "_terminate_processes_directly", return_value=False
        ):
            # Execute
            result = await self.controller.stop_dayz_process()

        # Verify
        assert result is False

    @pytest.mark.asyncio
    async def test_stop_dayz_process_error(self) -> None:
        """Test stopping DayZ process with error."""
        # Setup
        with patch.object(
            self.controller,
            "_terminate_processes_directly",
            side_effect=OSError("Steam error"),
        ):
            # Execute
            result = await self.controller.stop_dayz_process()

        # Verify
        assert result is False

    @patch(
        "core.controllers.launcher_controller.LauncherController.check_process_windows",
        return_value=False,
    )
    @patch("core.controllers.launcher_controller.time.sleep")
    @patch("core.controllers.launcher_controller.platform.system")
    def test_terminate_processes_directly_windows(
        self, mock_platform: Mock, mock_sleep: Mock, _mock_check: Mock
    ) -> None:
        """Test direct process termination on Windows."""
        # Setup
        mock_platform.return_value = "Windows"

        with patch("subprocess.run"):
            # Execute
            result = self.controller._terminate_processes_directly()

            # Verify
            assert result is True

    @patch(
        "core.controllers.launcher_controller.LauncherController.check_process_linux",
        return_value=False,
    )
    @patch("core.controllers.launcher_controller.time.sleep")
    @patch("core.controllers.launcher_controller.platform.system")
    def test_terminate_processes_directly_linux(
        self, mock_platform: Mock, mock_sleep: Mock, _mock_check: Mock
    ) -> None:
        """Test direct process termination on Linux."""
        # Setup
        mock_platform.return_value = "Linux"

        with patch("subprocess.run"):
            # Execute
            result = self.controller._terminate_processes_directly()

            # Verify
            assert result is True

    @patch("core.controllers.launcher_controller.platform.system")
    def test_terminate_processes_directly_unsupported(
        self, mock_platform: Mock
    ) -> None:
        """Test direct process termination on unsupported platform."""
        # Setup
        mock_platform.return_value = "FreeBSD"

        # Execute
        result = self.controller._terminate_processes_directly()

        # Verify
        assert result is False

    @patch(
        "core.controllers.launcher_controller.LauncherController.check_process_windows",
        return_value=False,
    )
    @patch("core.controllers.launcher_controller.time.sleep")
    @patch("subprocess.run")
    def test_terminate_windows(
        self, mock_run: Mock, mock_sleep: Mock, _mock_check: Mock
    ) -> None:
        """Test Windows process termination with confirmed stop."""
        # Execute
        result = LauncherController._terminate_windows()

        # Verify
        assert result is True
        assert mock_run.call_count == 2

    @patch(
        "core.controllers.launcher_controller.LauncherController.check_process_linux",
        return_value=False,
    )
    @patch("core.controllers.launcher_controller.time.sleep")
    @patch("subprocess.run")
    def test_terminate_linux(
        self, mock_run: Mock, mock_sleep: Mock, _mock_check: Mock
    ) -> None:
        """Test Linux process termination with confirmed stop."""
        # Execute
        result = LauncherController._terminate_linux()

        # Verify
        assert result is True
        assert mock_run.call_count == 2

    @patch(
        "core.controllers.launcher_controller.LauncherController.check_process_linux",
        return_value=True,
    )
    @patch("core.controllers.launcher_controller.time.sleep")
    @patch("subprocess.run")
    def test_terminate_linux_still_running(
        self, _mock_run: Mock, mock_sleep: Mock, _mock_check: Mock
    ) -> None:
        """Termination returns False when processes survive the kill."""
        # Execute
        result = LauncherController._terminate_linux()

        # Verify
        assert result is False
        # Two confirmation rounds (graceful + forced), each polling
        # _TERMINATE_CONFIRM_ATTEMPTS times before giving up.
        assert (
            mock_sleep.call_count == 2 * LauncherController._TERMINATE_CONFIRM_ATTEMPTS
        )

    @patch("core.controllers.launcher_controller.platform.system")
    @patch("subprocess.check_output")
    def test_is_dayz_running_windows_found(
        self, mock_output: Mock, mock_platform: Mock
    ) -> None:
        """Test DayZ running check on Windows when process is found."""
        # Setup
        mock_platform.return_value = "Windows"
        mock_output.return_value = b"DayZ_x64.exe is running"

        # Execute
        result = self.controller.is_dayz_running()

        # Verify
        assert result is True

    @patch("core.controllers.launcher_controller.platform.system")
    @patch("subprocess.check_output")
    def test_is_dayz_running_windows_not_found(
        self, mock_output: Mock, mock_platform: Mock
    ) -> None:
        """Test DayZ running check on Windows when process is not found."""
        # Setup
        mock_platform.return_value = "Windows"
        mock_output.return_value = b"No process found"

        # Execute
        result = self.controller.is_dayz_running()

        # Verify
        assert result is False

    @patch("core.controllers.launcher_controller.platform.system")
    @patch("subprocess.check_call")
    def test_is_dayz_running_linux_found(
        self, mock_call: Mock, mock_platform: Mock
    ) -> None:
        """Test DayZ running check on Linux when process is found."""
        # Setup
        mock_platform.return_value = "Linux"
        mock_call.return_value = None  # Process found

        # Execute
        result = self.controller.is_dayz_running()

        # Verify
        assert result is True

    @patch("core.controllers.launcher_controller.platform.system")
    @patch("subprocess.check_call")
    def test_is_dayz_running_linux_not_found(
        self, mock_call: Mock, mock_platform: Mock
    ) -> None:
        """Test DayZ running check on Linux when process is not found."""
        # Setup
        mock_platform.return_value = "Linux"
        mock_call.side_effect = subprocess.CalledProcessError(1, "pgrep")

        # Execute
        result = self.controller.is_dayz_running()

        # Verify
        assert result is False

    @patch("core.controllers.launcher_controller.platform.system")
    def test_is_dayz_running_unsupported_platform(self, mock_platform: Mock) -> None:
        """Test DayZ running check on unsupported platform."""
        # Setup
        mock_platform.return_value = "FreeBSD"

        # Execute
        result = self.controller.is_dayz_running()

        # Verify
        assert result is False

    @patch("subprocess.check_output")
    def test_check_process_windows_dayz_x64(self, mock_output: Mock) -> None:
        """Test Windows process check for DayZ_x64.exe."""
        # Setup
        mock_output.return_value = b"DayZ_x64.exe is running"

        # Execute
        result = LauncherController.check_process_windows()

        # Verify
        assert result is True

    @patch("subprocess.check_output")
    def test_check_process_windows_dayz_be(self, mock_output: Mock) -> None:
        """Test Windows process check for DayZ_BE.exe."""
        # Setup
        mock_output.side_effect = [
            b"No DayZ_x64.exe found",
            b"DayZ_BE.exe is running",
        ]

        # Execute
        result = LauncherController.check_process_windows()

        # Verify
        assert result is True

    @patch("subprocess.check_call")
    def test_check_process_linux_dayz_x64(self, mock_call: Mock) -> None:
        """Test Linux process check for DayZ_x64.exe."""
        # Setup
        mock_call.return_value = None

        # Execute
        result = LauncherController.check_process_linux()

        # Verify
        assert result is True

    @patch("subprocess.check_call")
    def test_check_process_linux_dayz_be(self, mock_call: Mock) -> None:
        """Test Linux process check for DayZ_BE.exe."""
        # Setup
        mock_call.side_effect = [
            subprocess.CalledProcessError(1, "pgrep"),
            None,  # Second call succeeds
        ]

        # Execute
        result = LauncherController.check_process_linux()

        # Verify
        assert result is True

    @patch("subprocess.check_call")
    def test_check_process_linux_not_found(self, mock_call: Mock) -> None:
        """Test Linux process check when neither process is found."""
        # Setup
        mock_call.side_effect = subprocess.CalledProcessError(1, "pgrep")

        # Execute
        result = LauncherController.check_process_linux()

        # Verify
        assert result is False


class TestLauncherControllerGaps:
    """Cover remaining branches of LauncherController."""

    def setup_method(self) -> None:
        self.controller = LauncherController(
            server_source=Mock(),
            preferences_controller=Mock(),
            server_manager=Mock(),
            steam_integration=Mock(),
            game_launcher=Mock(),
        )

    @patch(
        "core.controllers.launcher_controller.LauncherController."
        "check_process_windows",
        side_effect=[True] * 6 + [False],
    )
    @patch("core.controllers.launcher_controller.time.sleep")
    @patch("subprocess.run")
    def test_terminate_windows_forced_kill_success(
        self, _mock_run: Mock, _mock_sleep: Mock, _mock_check: Mock
    ) -> None:
        """Graceful stop fails → taskkill /F → confirmed stopped."""
        assert LauncherController._terminate_windows() is True

    @patch(
        "core.controllers.launcher_controller.LauncherController."
        "check_process_windows",
        return_value=True,
    )
    @patch("core.controllers.launcher_controller.time.sleep")
    @patch("subprocess.run")
    def test_terminate_windows_still_running(
        self, _mock_run: Mock, _mock_sleep: Mock, _mock_check: Mock
    ) -> None:
        """Returns False when processes survive even forced kill."""
        assert LauncherController._terminate_windows() is False

    @patch("subprocess.run")
    def test_terminate_linux_uses_bounded_patterns(self, mock_run: Mock) -> None:
        """pkill patterns must match the exe name as a whole token only.

        Bare substrings like "DayZ_x64.exe" would also match unrelated
        processes merely mentioning the name in their command line (an
        editor, a log viewer) and kill them on "Stop DayZ".
        """
        with (
            patch(
                "core.controllers.launcher_controller.LauncherController."
                "check_process_linux",
                side_effect=[True] * 6 + [False],
            ),
            patch("core.controllers.launcher_controller.time.sleep"),
        ):
            LauncherController._terminate_linux()

        patterns = [call.args[0][-1] for call in mock_run.call_args_list]
        assert len(patterns) == 4
        for pattern in patterns:
            assert pattern.startswith("(^|[^A-Za-z0-9_.-])")
            assert pattern.endswith("([^A-Za-z0-9_.-]|$)")
            assert "\\.exe" in pattern

    @patch("subprocess.check_call")
    def test_check_process_linux_uses_bounded_patterns(self, mock_call: Mock) -> None:
        """pgrep patterns share the same whole-token boundaries as pkill."""
        mock_call.side_effect = subprocess.CalledProcessError(1, "pgrep")
        LauncherController.check_process_linux()

        patterns = [call.args[0][-1] for call in mock_call.call_args_list]
        assert len(patterns) == 2
        for pattern in patterns:
            assert pattern.startswith("(^|[^A-Za-z0-9_.-])")
            assert pattern.endswith("([^A-Za-z0-9_.-]|$)")

    @patch(
        "core.controllers.launcher_controller.LauncherController."
        "check_process_linux",
        side_effect=[True] * 6 + [False],
    )
    @patch("core.controllers.launcher_controller.time.sleep")
    @patch("subprocess.run")
    def test_terminate_linux_sigkill_success(
        self, _mock_run: Mock, _mock_sleep: Mock, _mock_check: Mock
    ) -> None:
        """SIGTERM fails → SIGKILL → confirmed stopped."""
        assert LauncherController._terminate_linux() is True

    @patch("core.controllers.launcher_controller.platform.system")
    @patch(
        "core.controllers.launcher_controller.LauncherController."
        "check_process_linux",
        side_effect=OSError("pgrep failed"),
    )
    def test_is_dayz_running_linux_error(
        self, _mock_check: Mock, mock_platform: Mock
    ) -> None:
        """Process check errors are swallowed → False."""
        mock_platform.return_value = "Linux"
        assert self.controller.is_dayz_running() is False
