"""End-to-end tests for the dayzqt entry point."""

import urllib.parse
from unittest.mock import AsyncMock, MagicMock

import pytest
from pytest_mock import MockerFixture

from core.config.default_config import DefaultConfig
from core.interfaces.infrastructure_interfaces import IPreferencesController
from core.interfaces.steam_interfaces import ISteamIntegrationService
from core.services.steam.dayzqt import DayZQt
from tests.mock_factories import make_service_mock


@pytest.fixture
def mock_external_link_service() -> MagicMock:
    """Provides a mocked IExternalLinkService."""
    return MagicMock()


@pytest.fixture
def mock_steam_integration_service() -> MagicMock:
    """Provides a mocked ISteamIntegrationService."""
    mock = MagicMock(spec=ISteamIntegrationService)
    # Default to None to trigger URL fallback in existing tests
    mock.find_steam_executable = AsyncMock(return_value=None)
    mock.is_steam_running = AsyncMock(return_value=True)
    mock.is_steam_connected = AsyncMock(return_value=True)
    return mock


@pytest.fixture
def mock_preferences_controller() -> MagicMock:
    """Provides a mocked IPreferencesController."""
    # Default to True to enable direct launch
    return make_service_mock(IPreferencesController, get=True)


@pytest.fixture
def dayzqt(
    mock_external_link_service: MagicMock,
    mock_steam_integration_service: MagicMock,
    mock_preferences_controller: MagicMock,
) -> DayZQt:
    """Provides a DayZQt instance with mocked services."""
    return DayZQt(
        external_link_service=mock_external_link_service,
        steam_integration_service=mock_steam_integration_service,
        preferences_controller=mock_preferences_controller,
    )


class TestDayZQt:
    """Test the DayZQt class."""

    @pytest.mark.asyncio
    async def test_launch_dayz_vanilla(
        self, dayzqt: DayZQt, mock_external_link_service: MagicMock
    ) -> None:
        """Test launching DayZ for a vanilla server (no mods) via URL fallback."""
        await dayzqt.launch_dayz(
            ip="127.0.0.1",
            port="2302",
            mod_string="",
            player_name="TestPlayer",
        )
        mock_external_link_service.open_url.assert_called_once()
        call_args = mock_external_link_service.open_url.call_args[0][0]
        assert "steam://run/221100//" in call_args
        assert urllib.parse.quote("-connect=127.0.0.1:2302") in call_args
        assert urllib.parse.quote("-name=TestPlayer") in call_args

    @pytest.mark.asyncio
    async def test_launch_dayz_cancelled_before_url_fallback(
        self, dayzqt: DayZQt, mock_external_link_service: MagicMock
    ) -> None:
        """A Stop during launch preparation must not open the steam:// URL."""
        with pytest.raises(RuntimeError, match="cancelled"):
            await dayzqt.launch_dayz(
                ip="127.0.0.1",
                port="2302",
                mod_string="",
                player_name="TestPlayer",
                is_cancelled=lambda: True,
            )
        mock_external_link_service.open_url.assert_not_called()

    @pytest.mark.asyncio
    async def test_launch_dayz_cancelled_before_subprocess_issues_command(
        self,
        dayzqt: DayZQt,
        mock_steam_integration_service: MagicMock,
        mocker: MockerFixture,
    ) -> None:
        """Cancellation during Steam startup awaits blocks the Steam command."""
        mock_steam_integration_service.find_steam_executable = AsyncMock(
            return_value="/usr/bin/steam"
        )
        mock_popen = mocker.patch("subprocess.Popen")
        checks = {"count": 0}

        def _cancelled_after_entry() -> bool:
            checks["count"] += 1
            return checks["count"] > 1

        with pytest.raises(RuntimeError, match="cancelled"):
            await dayzqt.launch_dayz(
                ip="127.0.0.1",
                port="2302",
                mod_string="",
                player_name="TestPlayer",
                is_cancelled=_cancelled_after_entry,
            )
        mock_popen.assert_not_called()

    @pytest.mark.asyncio
    async def test_launch_dayz_with_mods(
        self, dayzqt: DayZQt, mock_external_link_service: MagicMock
    ) -> None:
        """Test launching DayZ with a mod string via URL fallback."""
        await dayzqt.launch_dayz(
            ip="127.0.0.1",
            port="2302",
            mod_string="-mod=@Mod1;@Mod2",  # mod_string now contains -mod= prefix
            player_name="TestPlayer",
        )
        mock_external_link_service.open_url.assert_called_once()
        call_args = mock_external_link_service.open_url.call_args[0][0]
        assert urllib.parse.quote("-mod=@Mod1;@Mod2") in call_args

    @pytest.mark.asyncio
    async def test_launch_dayz_with_all_options(
        self, dayzqt: DayZQt, mock_external_link_service: MagicMock
    ) -> None:
        """Test launching DayZ with all UI and performance options via URL fallback."""
        ui_options = {"nolauncher": True, "nosplash": True, "skipintro": True}
        performance_options = {
            "cpu_count": 4,
            "exthreads": 5,  # Use a non-default value to ensure it's added
            "malloc_system": True,
            "winxp": True,
            "nologs": True,
        }
        extra_params = "-custom1 -custom2"

        await dayzqt.launch_dayz(
            ip="127.0.0.1",
            port="2302",
            mod_string="",
            player_name="TestPlayer",
            ui_options=ui_options,
            performance_options=performance_options,
            extra_params=extra_params,
        )

        mock_external_link_service.open_url.assert_called_once()
        call_args = mock_external_link_service.open_url.call_args[0][0]

        # Check for all parameters (URL-encoded)
        assert "-nolauncher" in call_args
        assert "-nosplash" in call_args
        assert "-skipintro" in call_args
        assert urllib.parse.quote("-cpuCount=4") in call_args
        assert urllib.parse.quote("-exThreads=5") in call_args
        assert urllib.parse.quote("-malloc=system") in call_args
        assert urllib.parse.quote("-winxp") in call_args
        assert urllib.parse.quote("-nologs") in call_args
        assert urllib.parse.quote("-custom1") in call_args
        assert urllib.parse.quote("-custom2") in call_args

    @pytest.mark.asyncio
    async def test_launch_dayz_direct_subprocess(
        self,
        dayzqt: DayZQt,
        mock_external_link_service: MagicMock,
        mock_steam_integration_service: MagicMock,
        mocker: MockerFixture,
    ) -> None:
        """Test launching DayZ via direct subprocess when Steam executable is found."""
        # Setup
        mock_steam_integration_service.find_steam_executable = AsyncMock(
            return_value="/usr/bin/steam"
        )
        mock_process = mocker.MagicMock()
        mock_process.poll.return_value = None  # Process is running
        mock_process.pid = 12345
        mock_popen = mocker.patch("subprocess.Popen", return_value=mock_process)

        # Execute
        await dayzqt.launch_dayz(
            ip="127.0.0.1",
            port="2302",
            mod_string="-mod=@Mod1",  # mod_string now contains -mod= prefix
            player_name="TestPlayer",
        )

        # Verify
        mock_steam_integration_service.find_steam_executable.assert_called_once()
        mock_popen.assert_called_once()
        mock_steam_integration_service.build_steam_subprocess_env.assert_called_once()

        # Verify command args
        args = mock_popen.call_args[0][0]
        assert args[0] == "/usr/bin/steam"
        assert args[1] == "-applaunch"
        assert args[2] == "221100"
        assert "-connect=127.0.0.1:2302" in args
        assert "-name=TestPlayer" in args
        assert "-mod=@Mod1" in args

        # Verify fallback was NOT used
        mock_external_link_service.open_url.assert_not_called()

    @pytest.mark.asyncio
    async def test_launch_via_subprocess_early_exit_still_success(
        self,
        dayzqt: DayZQt,
        mock_steam_integration_service: MagicMock,
        mocker: MockerFixture,
    ) -> None:
        """An already-set returncode right after Popen does not fail the launch.

        Wrapper scripts may exit quickly after emitting the command, so an
        early exit is ambiguous; only the Popen itself proves emission.
        """
        mock_steam_integration_service.find_steam_executable = AsyncMock(
            return_value="/usr/bin/steam"
        )
        mock_process = mocker.MagicMock()
        mock_process.poll.return_value = 1  # Already exited
        mock_process.pid = 12345
        mocker.patch("subprocess.Popen", return_value=mock_process)

        result = await dayzqt._launch_via_subprocess(
            "221100", ["-connect=1.2.3.4:2302"]
        )

        assert result is True

    @pytest.mark.asyncio
    async def test_launch_dayz_direct_subprocess_steam_not_running(
        self,
        dayzqt: DayZQt,
        mock_external_link_service: MagicMock,
        mock_steam_integration_service: MagicMock,
        mocker: MockerFixture,
    ) -> None:
        """Test launching DayZ when Steam is not running: ensure_steam_running is called then stabilization delay."""
        # Setup: Steam is NOT running initially, then starts
        mock_steam_integration_service.find_steam_executable = AsyncMock(
            return_value="/usr/bin/steam"
        )
        mock_steam_integration_service.is_steam_running = AsyncMock(
            side_effect=[False, True]
        )
        mock_steam_integration_service.ensure_steam_running = AsyncMock(
            return_value=True
        )
        mock_steam_integration_service.is_steam_connected = AsyncMock(return_value=True)
        mock_sleep = mocker.patch("asyncio.sleep", AsyncMock())

        mock_process = mocker.MagicMock()
        mock_process.poll.return_value = None
        mock_process.pid = 12345
        mock_popen = mocker.patch("subprocess.Popen", return_value=mock_process)

        # Execute
        await dayzqt.launch_dayz(
            ip="127.0.0.1",
            port="2302",
            mod_string="-mod=@Mod1",
            player_name="TestPlayer",
        )

        # Verify ensure_steam_running was called
        mock_steam_integration_service.ensure_steam_running.assert_called_once_with(
            timeout=60
        )
        # Verify stabilization delay was applied
        mock_sleep.assert_called_once_with(
            DefaultConfig.STEAM_LAUNCH_STABILIZATION_DELAY
        )
        # Verify launch command was issued
        mock_popen.assert_called_once()
        args = mock_popen.call_args[0][0]
        assert args[0] == "/usr/bin/steam"
        assert args[1] == "-applaunch"

        # Verify fallback was NOT used
        mock_external_link_service.open_url.assert_not_called()

    @pytest.mark.asyncio
    async def test_launch_dayz_flatpak(
        self,
        dayzqt: DayZQt,
        mock_external_link_service: MagicMock,
        mock_steam_integration_service: MagicMock,
        mock_preferences_controller: MagicMock,
        mocker: MockerFixture,
    ) -> None:
        """Test launching DayZ via flatpak command with environment variables."""
        # Setup
        mock_steam_integration_service.find_steam_executable = AsyncMock(
            return_value="flatpak"
        )
        # Pin the display backend so --env flags are emitted regardless of
        # the host session type.
        mock_preferences_controller.get.side_effect = lambda key, default=None: (
            "wayland" if key == "steam_display_backend" else True
        )
        mock_process = mocker.MagicMock()
        mock_process.poll.return_value = None  # Process is running
        mock_process.pid = 12345
        mock_popen = mocker.patch("subprocess.Popen", return_value=mock_process)

        # Execute
        await dayzqt.launch_dayz(
            ip="127.0.0.1",
            port="2302",
            mod_string="",
            player_name="TestPlayer",
        )

        # Verify
        mock_popen.assert_called_once()
        args = mock_popen.call_args[0][0]
        assert args[0] == "flatpak"
        assert args[1] == "run"
        # Environment variables are inserted as --env=KEY=VALUE flags
        # The app ID should appear after all --env flags
        assert any(arg.startswith("--env=") for arg in args[2:])
        # Find the app ID (should be after --env flags)
        app_id_index = next(
            i for i, arg in enumerate(args) if arg == "com.valvesoftware.Steam"
        )
        assert app_id_index > 2  # Should not be at index 2 (was before flatpak changes)
        # Verify the rest of the command after app ID
        assert args[app_id_index + 1] == "-applaunch"
        assert args[app_id_index + 2] == "221100"

        # Verify fallback was NOT used
        mock_external_link_service.open_url.assert_not_called()

    @pytest.mark.asyncio
    async def test_launch_dayz_direct_subprocess_disabled(
        self,
        dayzqt: DayZQt,
        mock_external_link_service: MagicMock,
        mock_steam_integration_service: MagicMock,
        mock_preferences_controller: MagicMock,
        mocker: MockerFixture,
    ) -> None:
        """Test that direct subprocess launch is skipped if disabled in preferences."""
        # Setup
        mock_steam_integration_service.find_steam_executable = AsyncMock(
            return_value="/usr/bin/steam"
        )
        mock_preferences_controller.get.return_value = False  # Disable direct launch
        mock_popen = mocker.patch("subprocess.Popen")

        # Execute
        await dayzqt.launch_dayz(
            ip="127.0.0.1",
            port="2302",
            mod_string="",
            player_name="TestPlayer",
        )

        # Verify
        # Subprocess should NOT be called
        mock_popen.assert_not_called()

        # Fallback URL should be used
        mock_external_link_service.open_url.assert_called_once()

    def test_validate_game_files(
        self, dayzqt: DayZQt, mock_external_link_service: MagicMock
    ) -> None:
        """Test the validate_game_files method."""
        dayzqt.validate_game_files()
        mock_external_link_service.open_url.assert_called_once_with(
            "steam://validate/221100"
        )


class TestDayZQtValidation:
    """Test the validation methods of DayZQt."""

    def test_validate_launch_params_valid(self, dayzqt: DayZQt) -> None:
        """Test validation with valid parameters."""
        # Should not raise any exception
        dayzqt._validate_launch_params("127.0.0.1", "2302", "TestPlayer")

    def test_validate_launch_params_empty_ip(self, dayzqt: DayZQt) -> None:
        """Test validation with empty IP."""
        with pytest.raises(ValueError, match="IP address or domain cannot be empty"):
            dayzqt._validate_launch_params("", "2302", "TestPlayer")

    def test_validate_launch_params_invalid_ip_format(self, dayzqt: DayZQt) -> None:
        """Test validation with invalid IP format."""
        with pytest.raises(ValueError, match="Invalid server address format"):
            dayzqt._validate_launch_params("invalid", "2302", "TestPlayer")

    def test_validate_launch_params_invalid_ip_octet(self, dayzqt: DayZQt) -> None:
        """Test validation with invalid IP octet."""
        with pytest.raises(ValueError, match="Invalid IPv4 octet"):
            dayzqt._validate_launch_params("256.0.0.1", "2302", "TestPlayer")

    def test_validate_launch_params_ipv6_valid(self, dayzqt: DayZQt) -> None:
        """Test validation with a valid IPv6 address."""
        dayzqt._validate_launch_params("::1", "2302", "TestPlayer")
        dayzqt._validate_launch_params("2001:db8::1", "2302", "TestPlayer")

    def test_validate_launch_params_ipv6_invalid(self, dayzqt: DayZQt) -> None:
        """Test validation with malformed IPv6 addresses."""
        for bad_ip in ("::::", "1:2:3:4:5:6:7:8:9", "gggg::1"):
            with pytest.raises(ValueError, match="Invalid server address format"):
                dayzqt._validate_launch_params(bad_ip, "2302", "TestPlayer")

    def test_validate_launch_params_domain_and_localhost(self, dayzqt: DayZQt) -> None:
        """Test validation with a domain name and localhost."""
        dayzqt._validate_launch_params("dayz.example.com", "2302", "TestPlayer")
        dayzqt._validate_launch_params("localhost", "2302", "TestPlayer")

    def test_validate_launch_params_empty_port(self, dayzqt: DayZQt) -> None:
        """Test validation with empty port."""
        with pytest.raises(ValueError, match="Invalid port number"):
            dayzqt._validate_launch_params("127.0.0.1", "", "TestPlayer")

    def test_validate_launch_params_invalid_port(self, dayzqt: DayZQt) -> None:
        """Test validation with invalid port (not a number)."""
        with pytest.raises(ValueError, match="Invalid port number"):
            dayzqt._validate_launch_params("127.0.0.1", "invalid", "TestPlayer")

    def test_validate_launch_params_port_too_low(self, dayzqt: DayZQt) -> None:
        """Test validation with port too low."""
        with pytest.raises(ValueError, match="Invalid port number"):
            dayzqt._validate_launch_params("127.0.0.1", "0", "TestPlayer")

    def test_validate_launch_params_port_too_high(self, dayzqt: DayZQt) -> None:
        """Test validation with port too high."""
        with pytest.raises(ValueError, match="Invalid port number"):
            dayzqt._validate_launch_params("127.0.0.1", "65536", "TestPlayer")

    def test_validate_launch_params_empty_player_name(self, dayzqt: DayZQt) -> None:
        """Test validation with empty player name."""
        with pytest.raises(ValueError, match="Player name cannot be empty"):
            dayzqt._validate_launch_params("127.0.0.1", "2302", "")

    def test_validate_ui_options_valid(self, dayzqt: DayZQt) -> None:
        """Test validation of valid UI options."""
        ui_options = {"nolauncher": True, "nosplash": False, "skipintro": True}
        result = dayzqt._validate_ui_options(ui_options)
        assert result == ui_options

    def test_validate_ui_options_invalid_key(self, dayzqt: DayZQt) -> None:
        """Test validation with invalid UI option key."""
        ui_options = {"invalid_option": True}
        result = dayzqt._validate_ui_options(ui_options)
        assert result == {}  # Invalid key should be filtered out

    def test_validate_ui_options_invalid_type(self, dayzqt: DayZQt) -> None:
        """Test validation with invalid UI option type."""
        ui_options = {"nolauncher": "not_a_bool"}
        result = dayzqt._validate_ui_options(ui_options)
        assert result == {}  # Invalid type should be filtered out

    def test_validate_ui_options_none(self, dayzqt: DayZQt) -> None:
        """Test validation with None UI options."""
        result = dayzqt._validate_ui_options(None)
        assert result == {}

    def test_validate_performance_options_valid(self, dayzqt: DayZQt) -> None:
        """Test validation of valid performance options."""
        perf_options = {"cpu_count": 4, "exthreads": 5, "malloc_system": True}
        result = dayzqt._validate_performance_options(perf_options)
        assert result == perf_options

    def test_validate_performance_options_invalid_key(self, dayzqt: DayZQt) -> None:
        """Test validation with invalid performance option key."""
        perf_options = {"invalid_option": True}
        result = dayzqt._validate_performance_options(perf_options)
        assert result == {}  # Invalid key should be filtered out

    def test_validate_performance_options_invalid_cpu_count_negative(
        self, dayzqt: DayZQt
    ) -> None:
        """Test validation with negative cpu_count."""
        perf_options = {"cpu_count": -1}
        result = dayzqt._validate_performance_options(perf_options)
        assert result == {}  # Invalid value should be filtered out

    def test_validate_performance_options_invalid_cpu_count_type(
        self, dayzqt: DayZQt
    ) -> None:
        """Test validation with invalid cpu_count type."""
        perf_options = {"cpu_count": "not_a_number"}
        result = dayzqt._validate_performance_options(perf_options)
        assert result == {}  # Invalid type should be filtered out

    def test_validate_performance_options_invalid_malloc_type(
        self, dayzqt: DayZQt
    ) -> None:
        """Test validation with invalid malloc_system type."""
        perf_options = {"malloc_system": "not_a_bool"}
        result = dayzqt._validate_performance_options(perf_options)
        assert result == {}  # Invalid type should be filtered out

    def test_validate_performance_options_none(self, dayzqt: DayZQt) -> None:
        """Test validation with None performance options."""
        result = dayzqt._validate_performance_options(None)
        assert result == {}


class TestDayZQtPassword:
    """Test server password propagation and log masking."""

    @pytest.mark.asyncio
    async def test_launch_dayz_with_password_via_url(
        self, dayzqt: DayZQt, mock_external_link_service: MagicMock
    ) -> None:
        """Password is appended to the -connect parameter."""
        await dayzqt.launch_dayz(
            ip="127.0.0.1",
            port="2302",
            mod_string="",
            player_name="TestPlayer",
            password="s3cret",
        )
        mock_external_link_service.open_url.assert_called_once()
        call_args = mock_external_link_service.open_url.call_args[0][0]
        assert (
            urllib.parse.quote("-connect=127.0.0.1:2302?password=s3cret") in call_args
        )

    @pytest.mark.asyncio
    async def test_launch_dayz_without_password_unchanged(
        self, dayzqt: DayZQt, mock_external_link_service: MagicMock
    ) -> None:
        """No password → connect param stays bare ip:port."""
        await dayzqt.launch_dayz(
            ip="127.0.0.1",
            port="2302",
            mod_string="",
            player_name="TestPlayer",
        )
        call_args = mock_external_link_service.open_url.call_args[0][0]
        assert urllib.parse.quote("-connect=127.0.0.1:2302") in call_args
        assert "password" not in call_args

    @pytest.mark.asyncio
    async def test_launch_dayz_password_in_subprocess_args(
        self,
        dayzqt: DayZQt,
        mock_steam_integration_service: MagicMock,
        mocker: MockerFixture,
    ) -> None:
        """Direct subprocess launch receives the password in argv."""
        mock_steam_integration_service.find_steam_executable = AsyncMock(
            return_value="/usr/bin/steam"
        )
        mock_process = mocker.MagicMock()
        mock_process.poll.return_value = None
        mock_process.pid = 12345
        mock_popen = mocker.patch("subprocess.Popen", return_value=mock_process)

        await dayzqt.launch_dayz(
            ip="127.0.0.1",
            port="2302",
            mod_string="",
            player_name="TestPlayer",
            password="s3cret",
        )

        args = mock_popen.call_args[0][0]
        assert "-connect=127.0.0.1:2302?password=s3cret" in args

    @pytest.mark.asyncio
    async def test_launch_dayz_password_masked_in_subprocess_log(
        self,
        dayzqt: DayZQt,
        mock_steam_integration_service: MagicMock,
        mocker: MockerFixture,
        caplog: pytest.LogCaptureFixture,
    ) -> None:
        """The server password must never appear in logs."""
        import logging

        mock_steam_integration_service.find_steam_executable = AsyncMock(
            return_value="/usr/bin/steam"
        )
        mock_process = mocker.MagicMock()
        mock_process.poll.return_value = None
        mock_process.pid = 12345
        mocker.patch("subprocess.Popen", return_value=mock_process)

        with caplog.at_level(logging.INFO):
            await dayzqt.launch_dayz(
                ip="127.0.0.1",
                port="2302",
                mod_string="",
                player_name="TestPlayer",
                password="s3cret",
            )

        assert "s3cret" not in caplog.text
        # Masked either by _mask_password_in_params ("***") or by the
        # safe_logging redaction filter ("[REDACTED]") depending on
        # whether the filter is active in the test session.
        assert "?password=" in caplog.text

    @pytest.mark.asyncio
    async def test_launch_dayz_password_masked_in_url_log(
        self,
        dayzqt: DayZQt,
        mock_external_link_service: MagicMock,
        caplog: pytest.LogCaptureFixture,
    ) -> None:
        """The logged steam:// URL must not carry the server password."""
        import logging

        with caplog.at_level(logging.INFO):
            await dayzqt.launch_dayz(
                ip="127.0.0.1",
                port="2302",
                mod_string="",
                player_name="TestPlayer",
                password="s3cret",
            )

        assert "s3cret" not in caplog.text
        assert "password" not in caplog.text
        # The logged connect target stays bare ip:port.
        assert "-connect%3D127.0.0.1%3A2302" in caplog.text

    def test_mask_password_in_params(self, dayzqt: DayZQt) -> None:
        """_mask_password_in_params masks only the password value."""
        params = [
            "-connect=1.2.3.4:2302?password=topsecret",
            "-name=Player",
            "-mod=@123",
        ]
        masked = DayZQt._mask_password_in_params(params)
        assert masked[0] == "-connect=1.2.3.4:2302?password=***"
        assert masked[1] == "-name=Player"
        assert masked[2] == "-mod=@123"


class TestBuildLaunchParams:
    """Tests for DayZQt._build_launch_params."""

    def test_exthreads_none_is_ignored(self) -> None:
        """exthreads=None must not emit -exThreads=None."""
        params = DayZQt._build_launch_params(
            "127.0.0.1:2302",
            "",
            "Player",
            performance_options={"exthreads": None},
        )
        assert not any(param.startswith("-exThreads") for param in params)

    def test_exthreads_value_is_used(self) -> None:
        """A valid exthreads value emits -exThreads=N."""
        params = DayZQt._build_launch_params(
            "127.0.0.1:2302",
            "",
            "Player",
            performance_options={"exthreads": 4},
        )
        assert "-exThreads=4" in params
