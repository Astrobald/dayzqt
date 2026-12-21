from unittest.mock import ANY, AsyncMock, MagicMock

import pytest
from pytest_mock import MockerFixture

from core.interfaces.steam_interfaces import ISteamExecutableFinder
from core.services.infra.external_link_service import ExternalLinkService


@pytest.fixture
def mock_steam_executable_finder() -> MagicMock:
    """Provides a mocked ISteamExecutableFinder."""
    mock = MagicMock(spec=ISteamExecutableFinder)
    mock.find_steam_executable.return_value = "/usr/bin/steam"
    return mock


@pytest.fixture
def mock_subprocess_popen(mocker: MockerFixture) -> MagicMock:
    """Mocks subprocess.Popen."""
    return mocker.patch("subprocess.Popen")


@pytest.fixture
def mock_webbrowser_open(mocker: MockerFixture) -> MagicMock:
    """Mocks webbrowser.open."""
    return mocker.patch("webbrowser.open")


@pytest.fixture
def service(mock_steam_executable_finder: MagicMock) -> ExternalLinkService:
    """Provides an ExternalLinkService instance with mocked dependencies."""
    return ExternalLinkService(steam_executable_finder=mock_steam_executable_finder)


ITEM_ID = "123456789"
MOD_ID = "987654321"


@pytest.mark.parametrize(
    "platform, expected_behavior",
    [
        ("Linux", "use_subprocess"),
        ("Windows", "use_steam_protocol"),
        ("Darwin", "use_steam_protocol"),
    ],
)
def test_open_steam_workshop_item_platform_behavior(
    mocker: MockerFixture,
    service: ExternalLinkService,
    mock_subprocess_popen: MagicMock,
    mock_webbrowser_open: MagicMock,
    platform: str,
    expected_behavior: str,
) -> None:
    """Test that the correct method is used based on the platform."""
    mocker.patch("platform.system", return_value=platform)

    service.open_steam_workshop_item(ITEM_ID)

    if expected_behavior == "use_subprocess":
        mock_subprocess_popen.assert_called_once_with(
            ["xdg-open", f"steam://url/CommunityFilePage/{ITEM_ID}"],
            stdout=ANY,
            stderr=ANY,
            env=ANY,
        )
        mock_webbrowser_open.assert_not_called()
    elif expected_behavior == "use_steam_protocol":
        mock_subprocess_popen.assert_not_called()
        # On non-Linux, we now expect it to try the steam:// protocol directly
        expected_url = f"steam://url/CommunityFilePage/{ITEM_ID}"
        mock_webbrowser_open.assert_called_once_with(expected_url)


def test_open_steam_workshop_item_linux_subprocess_failure_falls_back_to_webbrowser(
    mocker: MockerFixture,
    service: ExternalLinkService,
    mock_subprocess_popen: MagicMock,
    mock_webbrowser_open: MagicMock,
) -> None:
    """Test that on Linux, a subprocess failure correctly falls back to opening a web URL."""
    mocker.patch("platform.system", return_value="Linux")
    # Simulate a failure when trying to run the subprocess
    mock_subprocess_popen.side_effect = FileNotFoundError

    service.open_steam_workshop_item(ITEM_ID)

    # Subprocess should have been attempted
    mock_subprocess_popen.assert_called_once()

    # Webbrowser should be called as a fallback
    expected_fallback_url = (
        f"https://steamcommunity.com/sharedfiles/filedetails/?id={ITEM_ID}"
    )
    mock_webbrowser_open.assert_called_once_with(expected_fallback_url)


def test_open_url_handles_mod_download_url(
    service: ExternalLinkService, mocker: MockerFixture
) -> None:
    """Test that open_url correctly identifies and handles a mod download URL."""
    # Mock the internal method to check if it's called correctly
    mock_internal_method = mocker.patch.object(service, "_open_steam_mod_download")

    mod_url = f"steam://nav/workshop/subscribe/{MOD_ID}"
    service.open_url(mod_url)

    mock_internal_method.assert_called_once_with(MOD_ID)


def test_open_url_handles_workshop_page_url(
    service: ExternalLinkService, mocker: MockerFixture
) -> None:
    """Test that open_url correctly identifies and handles a workshop page URL."""
    mock_internal_method = mocker.patch.object(service, "open_steam_workshop_item")

    workshop_url = f"steam://url/CommunityFilePage/{ITEM_ID}"
    service.open_url(workshop_url)

    mock_internal_method.assert_called_once_with(ITEM_ID)


def test_open_url_handles_generic_web_url(
    service: ExternalLinkService, mock_webbrowser_open: MagicMock
) -> None:
    """Test that open_url correctly handles a standard web URL."""
    generic_url = "https://www.google.com"
    service.open_url(generic_url)

    mock_webbrowser_open.assert_called_once_with(generic_url)


def test_get_steam_command_with_sync_finder(
    mock_steam_executable_finder: MagicMock,
) -> None:
    """A synchronous finder result is used without asyncio.run."""
    service = ExternalLinkService(steam_executable_finder=mock_steam_executable_finder)
    assert service._get_steam_command() == "/usr/bin/steam"


def test_get_steam_command_with_async_finder() -> None:
    """An awaitable finder result is awaited on the I/O executor."""
    mock = MagicMock()
    mock.find_steam_executable = AsyncMock(return_value="/usr/bin/steam")
    service = ExternalLinkService(steam_executable_finder=mock)
    assert service._get_steam_command() == "/usr/bin/steam"
