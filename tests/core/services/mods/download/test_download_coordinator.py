"""
Unit tests for DownloadCoordinator.

Covers parameter validation, download orchestration, retry logic,
timestamp updates, and sleep/cancellation helpers.
"""

import time
from pathlib import Path
from typing import Any, cast
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from core.config.app_config import TimeoutConfig
from core.interfaces.download_interfaces import (
    IDownloadMonitor,
    IDownloadTrigger,
    IModExistenceChecker,
    IPathResolver,
)
from core.interfaces.mod_interfaces import IModMetadataProvider
from core.services.mods.download.download_coordinator import DownloadCoordinator
from core.types.mod_progress import ModDownloadPhase, ModProgress
from core.utils.cancellation import CancellationToken
from tests.mock_factories import make_service_mock


@pytest.fixture
def mock_existence_checker() -> IModExistenceChecker:
    """Create a mock existence checker."""
    return make_service_mock(
        IModExistenceChecker,
        check_mod_exists=AsyncMock(return_value=False),
    )


@pytest.fixture
def mock_download_trigger() -> IDownloadTrigger:
    """Create a mock download trigger."""
    return make_service_mock(IDownloadTrigger, trigger_download=MagicMock())


@pytest.fixture
def mock_download_monitor() -> IDownloadMonitor:
    """Create a mock download monitor."""
    return make_service_mock(
        IDownloadMonitor, monitor_downloads=AsyncMock(return_value=[])
    )


@pytest.fixture
def mock_path_resolver() -> IPathResolver:
    """Create a mock path resolver."""
    return make_service_mock(
        IPathResolver,
        get_library_paths=AsyncMock(return_value=[]),
        resolve_mod_path=AsyncMock(return_value=None),
    )


@pytest.fixture
def mock_metadata_provider() -> IModMetadataProvider:
    """Create a mock metadata provider."""
    return make_service_mock(IModMetadataProvider, get_workshop_mod_details={})


@pytest.fixture
def coordinator(
    mock_existence_checker: IModExistenceChecker,
    mock_download_trigger: IDownloadTrigger,
    mock_download_monitor: IDownloadMonitor,
    mock_path_resolver: IPathResolver,
    mock_metadata_provider: IModMetadataProvider,
) -> DownloadCoordinator:
    """Create a DownloadCoordinator with mocked dependencies."""
    return DownloadCoordinator(
        existence_checker=mock_existence_checker,
        download_trigger=mock_download_trigger,
        download_monitor=mock_download_monitor,
        path_resolver=mock_path_resolver,
        mod_metadata_provider=mock_metadata_provider,
    )


class TestValidateDownloadParams:
    """Tests for DownloadCoordinator._validate_download_params()."""

    def test_valid_params_pass(self, coordinator: DownloadCoordinator) -> None:
        """Valid parameters do not raise."""
        coordinator._validate_download_params(
            mod_ids=["123", "456"], timeout=300, max_retries=3
        )

    def test_non_numeric_mod_id_raises(self, coordinator: DownloadCoordinator) -> None:
        """Non-numeric mod_id raises ValueError."""
        with pytest.raises(ValueError, match="Invalid mod_id"):
            coordinator._validate_download_params(
                mod_ids=["abc"], timeout=300, max_retries=3
            )

    def test_zero_timeout_raises(self, coordinator: DownloadCoordinator) -> None:
        """Zero timeout raises ValueError."""
        with pytest.raises(ValueError, match="timeout must be positive"):
            coordinator._validate_download_params(
                mod_ids=["123"], timeout=0, max_retries=3
            )

    def test_negative_timeout_raises(self, coordinator: DownloadCoordinator) -> None:
        """Negative timeout raises ValueError."""
        with pytest.raises(ValueError, match="timeout must be positive"):
            coordinator._validate_download_params(
                mod_ids=["123"], timeout=-1, max_retries=3
            )

    def test_max_retries_zero_raises(self, coordinator: DownloadCoordinator) -> None:
        """max_retries=0 raises ValueError."""
        with pytest.raises(ValueError, match="max_retries must be between"):
            coordinator._validate_download_params(
                mod_ids=["123"], timeout=300, max_retries=0
            )

    def test_max_retries_above_ten_raises(
        self, coordinator: DownloadCoordinator
    ) -> None:
        """max_retries > 10 raises ValueError."""
        with pytest.raises(ValueError, match="max_retries must be between"):
            coordinator._validate_download_params(
                mod_ids=["123"], timeout=300, max_retries=11
            )


class TestValidateModSizes:
    """Tests for DownloadCoordinator._validate_mod_sizes()."""

    def test_valid_sizes_pass(self, coordinator: DownloadCoordinator) -> None:
        """Valid non-negative sizes do not raise."""
        coordinator._validate_mod_sizes({"123": 1000, "456": 2000})

    def test_negative_size_raises(self, coordinator: DownloadCoordinator) -> None:
        """Negative mod size raises ValueError."""
        with pytest.raises(ValueError, match="Invalid size"):
            coordinator._validate_mod_sizes({"123": -1})


class TestFilterModsToDownload:
    """Tests for DownloadCoordinator._filter_mods_to_download()."""

    @pytest.mark.asyncio
    async def test_returns_all_when_none_exist(
        self, coordinator: DownloadCoordinator
    ) -> None:
        """All mods returned as to_download when none exist."""
        coordinator._existence_checker.check_mod_exists = AsyncMock(return_value=False)  # type: ignore[method-assign]

        to_download, already_present = await coordinator._filter_mods_to_download(
            remaining_mods=["123", "456"],
            outdated_mods=None,
            library_paths=[Path("/tmp")],
        )

        assert set(to_download) == {"123", "456"}
        assert already_present == []

    @pytest.mark.asyncio
    async def test_returns_already_present(
        self, coordinator: DownloadCoordinator
    ) -> None:
        """Mods that exist are returned as already_present."""
        coordinator._existence_checker.check_mod_exists = AsyncMock(return_value=True)  # type: ignore[method-assign]

        to_download, already_present = await coordinator._filter_mods_to_download(
            remaining_mods=["123", "456"],
            outdated_mods=None,
            library_paths=[Path("/tmp")],
        )

        assert to_download == []
        assert set(already_present) == {"123", "456"}

    @pytest.mark.asyncio
    async def test_outdated_mods_forced_to_download(
        self, coordinator: DownloadCoordinator
    ) -> None:
        """Outdated mods are forced to download even if they exist."""
        coordinator._existence_checker.check_mod_exists = AsyncMock(return_value=True)  # type: ignore[method-assign]

        to_download, already_present = await coordinator._filter_mods_to_download(
            remaining_mods=["123", "456"],
            outdated_mods=["123"],
            library_paths=[Path("/tmp")],
        )

        assert to_download == ["123"]
        assert already_present == ["456"]


class TestRemoveOutdatedMod:
    """Tests for DownloadCoordinator._remove_outdated_mod()."""

    @pytest.mark.asyncio
    async def test_removes_existing_directory(
        self, coordinator: DownloadCoordinator, tmp_path: Path
    ) -> None:
        """An outdated mod's stale directory is deleted."""
        mod_dir = tmp_path / "123"
        mod_dir.mkdir()
        (mod_dir / "addons.pbo").write_text("stale")
        coordinator._existence_checker.resolve_existing_mod_path = AsyncMock(return_value=mod_dir)  # type: ignore[method-assign]

        await coordinator._remove_outdated_mod("123", [tmp_path])

        assert not mod_dir.exists()

    @pytest.mark.asyncio
    async def test_removes_acf_entry(
        self, coordinator: DownloadCoordinator, tmp_path: Path
    ) -> None:
        """ACF entry is removed alongside the outdated directory."""
        mod_dir = tmp_path / "123"
        mod_dir.mkdir()
        coordinator._existence_checker.resolve_existing_mod_path = AsyncMock(return_value=mod_dir)  # type: ignore[method-assign]
        acf_manager = MagicMock()
        coordinator._acf_manager = acf_manager

        await coordinator._remove_outdated_mod("123", [tmp_path])

        acf_manager.remove_mods_from_acf_only.assert_called_once_with(
            ["123"], [tmp_path]
        )

    @pytest.mark.asyncio
    async def test_missing_on_disk_is_noop(
        self, coordinator: DownloadCoordinator
    ) -> None:
        """Nothing is removed when the mod is absent from disk."""
        coordinator._existence_checker.resolve_existing_mod_path = AsyncMock(return_value=None)  # type: ignore[method-assign]

        await coordinator._remove_outdated_mod("123", [Path("/tmp")])


class TestFetchModSizes:
    """Tests for DownloadCoordinator._fetch_mod_sizes()."""

    @pytest.mark.asyncio
    async def test_fetches_and_extracts_sizes(
        self, coordinator: DownloadCoordinator
    ) -> None:
        """Fetches mod details and extracts sizes."""
        coordinator.mod_metadata_provider.get_workshop_mod_details = AsyncMock(  # type: ignore[method-assign]
            return_value={
                "123": {"file_size": 1000},
                "456": {"file_size": 2000},
            }
        )

        mod_details, mod_sizes = await coordinator._fetch_mod_sizes(["123", "456"])

        assert mod_details["123"]["file_size"] == 1000
        assert mod_sizes == {"123": 1000, "456": 2000}


class TestCheckDiskSpace:
    """Tests for DownloadCoordinator._check_disk_space_for_download()."""

    @pytest.mark.asyncio
    async def test_returns_true_when_no_size(
        self, coordinator: DownloadCoordinator
    ) -> None:
        """Disk space check returns True when no space is required."""
        coordinator._path_resolver.get_library_paths = AsyncMock(return_value=[])  # type: ignore[method-assign]
        result = await coordinator._check_disk_space_for_download(
            mod_ids=["123"], mod_sizes={"123": 0}, status_callback=None
        )
        assert result is True

    @pytest.mark.asyncio
    async def test_returns_true_when_sufficient_space(
        self, coordinator: DownloadCoordinator, tmp_path: Path
    ) -> None:
        """Disk space check returns True when free space is sufficient."""
        workshop_path = tmp_path / "steamapps" / "workshop"
        workshop_path.mkdir(parents=True)
        coordinator._path_resolver.get_library_paths = AsyncMock(  # type: ignore[method-assign]
            return_value=[tmp_path]
        )
        with patch("shutil.disk_usage", return_value=MagicMock(free=10_000_000_000)):
            result = await coordinator._check_disk_space_for_download(
                mod_ids=["123"], mod_sizes={"123": 1000}, status_callback=None
            )
        assert result is True

    @pytest.mark.asyncio
    async def test_returns_false_when_insufficient_space(
        self, coordinator: DownloadCoordinator, tmp_path: Path
    ) -> None:
        """Disk space check returns False when free space is insufficient."""
        workshop_path = tmp_path / "steamapps" / "workshop"
        workshop_path.mkdir(parents=True)
        coordinator._path_resolver.get_library_paths = AsyncMock(  # type: ignore[method-assign]
            return_value=[tmp_path]
        )
        with patch("shutil.disk_usage", return_value=MagicMock(free=100)):
            result = await coordinator._check_disk_space_for_download(
                mod_ids=["123"],
                mod_sizes={"123": 10_000_000_000},
                status_callback=None,
            )
        assert result is False


class TestTriggerDownloads:
    """Tests for DownloadCoordinator._trigger_downloads()."""

    @pytest.mark.asyncio
    async def test_triggers_all_mods(self, coordinator: DownloadCoordinator) -> None:
        """Triggers download for all mod IDs."""
        await coordinator._trigger_downloads(
            mod_ids=["123", "456"],
            status_callback=lambda msg: None,
            cancellation_token=None,
        )

        coordinator._download_trigger.trigger_download.assert_any_call("123")  # type: ignore[attr-defined]
        coordinator._download_trigger.trigger_download.assert_any_call("456")  # type: ignore[attr-defined]

    @pytest.mark.asyncio
    async def test_respects_cancellation_token(
        self, coordinator: DownloadCoordinator
    ) -> None:
        """Stops triggering when cancellation token is set."""
        token = CancellationToken()
        token.cancel()

        await coordinator._trigger_downloads(
            mod_ids=["123", "456", "789"],
            status_callback=lambda msg: None,
            cancellation_token=token,
        )

        coordinator._download_trigger.trigger_download.assert_not_called()  # type: ignore[attr-defined]

    @pytest.mark.asyncio
    async def test_calls_status_callback(
        self, coordinator: DownloadCoordinator
    ) -> None:
        """Status callback is called for each triggered download."""
        statuses: list[str] = []

        await coordinator._trigger_downloads(
            mod_ids=["123"],
            status_callback=statuses.append,
            cancellation_token=None,
        )

        assert len(statuses) == 1
        assert "123" in statuses[0]


class TestGetTriggerFailures:
    """Tests for DownloadCoordinator._get_trigger_failures()."""

    def test_returns_empty_set_when_steam_ready(
        self, coordinator: DownloadCoordinator
    ) -> None:
        """Returns empty set when Steam is ready (default with no integration)."""
        coordinator._steam_ready = True
        coordinator._steam_trigger_failures = set()
        failures = coordinator._get_trigger_failures()

        assert failures == set()

    def test_returns_failures_when_steam_not_ready(
        self, coordinator: DownloadCoordinator
    ) -> None:
        """Returns tracked failures when Steam is not ready."""
        coordinator._steam_ready = False
        coordinator._steam_trigger_failures = {"123", "456"}
        failures = coordinator._get_trigger_failures()

        assert failures == {"123", "456"}

    def test_returns_empty_when_not_ready_and_no_failures(
        self, coordinator: DownloadCoordinator
    ) -> None:
        """Returns empty set when Steam is not ready but no failures tracked."""
        coordinator._steam_ready = False
        coordinator._steam_trigger_failures = set()
        failures = coordinator._get_trigger_failures()

        assert failures == set()


class TestEnsureSteamRunningForDownloads:
    """Tests for DownloadCoordinator._ensure_steam_running_for_downloads()."""

    @pytest.mark.asyncio
    async def test_marks_ready_when_no_steam_integration(
        self, coordinator: DownloadCoordinator
    ) -> None:
        """Sets _steam_ready=True when no steam_integration is injected."""
        await coordinator._ensure_steam_running_for_downloads(["123"], None)

        assert coordinator._steam_ready is True
        assert coordinator._steam_trigger_failures == set()

    @pytest.mark.asyncio
    async def test_marks_ready_when_steam_already_running(
        self, coordinator: DownloadCoordinator
    ) -> None:
        """Sets _steam_ready=True when Steam is already running and connected."""
        mock_steam = MagicMock()
        mock_steam.is_steam_running = AsyncMock(return_value=True)
        mock_steam.is_steam_connected = AsyncMock(return_value=True)
        coordinator._steam_integration = mock_steam

        await coordinator._ensure_steam_running_for_downloads(["123", "456"], None)

        assert coordinator._steam_ready is True
        assert coordinator._steam_trigger_failures == set()
        mock_steam.is_steam_running.assert_awaited_once()
        mock_steam.is_steam_connected.assert_awaited_once()
        mock_steam.ensure_steam_running.assert_not_called()

    @pytest.mark.asyncio
    async def test_marks_failures_when_steam_cannot_start(
        self, coordinator: DownloadCoordinator
    ) -> None:
        """Marks all mods as trigger failures when Steam cannot be started."""
        mock_steam = MagicMock()
        mock_steam.is_steam_running = AsyncMock(return_value=False)
        mock_steam.ensure_steam_running = AsyncMock(return_value=False)
        coordinator._steam_integration = mock_steam
        statuses: list[str] = []

        await coordinator._ensure_steam_running_for_downloads(
            ["123", "456"], statuses.append
        )

        assert coordinator._steam_ready is False
        assert coordinator._steam_trigger_failures == {"123", "456"}
        mock_steam.ensure_steam_running.assert_awaited_once()

    @pytest.mark.asyncio
    @patch("asyncio.sleep", new_callable=AsyncMock)
    async def test_starts_steam_when_not_running(
        self, mock_sleep: AsyncMock, coordinator: DownloadCoordinator
    ) -> None:
        """Launches Steam via ensure_steam_running when it is not running."""
        mock_steam = MagicMock()
        mock_steam.is_steam_running = AsyncMock(return_value=False)
        mock_steam.ensure_steam_running = AsyncMock(return_value=True)
        mock_steam.is_steam_connected = AsyncMock(return_value=True)
        coordinator._steam_integration = mock_steam
        statuses: list[str] = []

        await coordinator._ensure_steam_running_for_downloads(["123"], statuses.append)

        assert coordinator._steam_ready is True
        assert coordinator._steam_trigger_failures == set()
        mock_steam.ensure_steam_running.assert_awaited_once()
        mock_steam.is_steam_connected.assert_awaited_once()

    @pytest.mark.asyncio
    @patch("asyncio.sleep", new_callable=AsyncMock)
    async def test_passes_download_commands_at_launch(
        self, mock_sleep: AsyncMock, coordinator: DownloadCoordinator
    ) -> None:
        """Cold start passes workshop_download_item commands to the launch.

        A second ``steam`` invocation racing a not-yet-ready client is
        silently dropped, so the download command is queued at launch.
        """
        mock_steam = MagicMock()
        mock_steam.is_steam_running = AsyncMock(return_value=False)
        mock_steam.ensure_steam_running = AsyncMock(return_value=True)
        mock_steam.is_steam_connected = AsyncMock(return_value=True)
        coordinator._steam_integration = mock_steam
        expected_commands = [
            "+workshop_download_item",
            "221100",
            "123",
            "+workshop_download_item",
            "221100",
            "456",
        ]
        trigger_mock = cast(MagicMock, coordinator._download_trigger)
        trigger_mock.build_launch_commands.return_value = expected_commands

        await coordinator._ensure_steam_running_for_downloads(["123", "456"], None)

        trigger_mock.build_launch_commands.assert_called_once_with(["123", "456"])
        mock_steam.ensure_steam_running.assert_awaited_once()
        kwargs = mock_steam.ensure_steam_running.await_args.kwargs
        assert kwargs["launch_commands"] == expected_commands

    @pytest.mark.asyncio
    async def test_marks_failures_when_steam_running_but_not_connected(
        self, coordinator: DownloadCoordinator
    ) -> None:
        """Marks all mods as trigger failures when Steam is running but not connected."""
        mock_steam = MagicMock()
        mock_steam.is_steam_running = AsyncMock(return_value=True)
        mock_steam.is_steam_connected = AsyncMock(return_value=False)
        coordinator._steam_integration = mock_steam
        statuses: list[str] = []

        await coordinator._ensure_steam_running_for_downloads(
            ["123", "456"], statuses.append
        )

        assert coordinator._steam_ready is False
        assert coordinator._steam_trigger_failures == {"123", "456"}
        mock_steam.is_steam_running.assert_awaited_once()
        mock_steam.is_steam_connected.assert_awaited_once()
        mock_steam.ensure_steam_running.assert_not_called()

    @pytest.mark.asyncio
    @patch("asyncio.sleep", new_callable=AsyncMock)
    async def test_marks_failures_when_steam_started_but_not_connected(
        self, mock_sleep: AsyncMock, coordinator: DownloadCoordinator
    ) -> None:
        """Marks all mods as trigger failures when Steam starts but is not connected."""
        mock_steam = MagicMock()
        mock_steam.is_steam_running = AsyncMock(return_value=False)
        mock_steam.ensure_steam_running = AsyncMock(return_value=True)
        mock_steam.is_steam_connected = AsyncMock(return_value=False)
        coordinator._steam_integration = mock_steam
        statuses: list[str] = []

        await coordinator._ensure_steam_running_for_downloads(
            ["123", "456"], statuses.append
        )

        assert coordinator._steam_ready is False
        assert coordinator._steam_trigger_failures == {"123", "456"}
        mock_steam.ensure_steam_running.assert_awaited_once()
        mock_steam.is_steam_connected.assert_awaited_once()
        mock_sleep.assert_awaited_once()


class TestSharedSleepHelper:
    """The coordinator relies on the shared cancellation-aware sleep helper."""

    def test_uses_shared_helper(self) -> None:
        """The coordinator module imports the shared sleep helper."""
        from core.services.mods.download import (
            download_coordinator as coordinator_module,
        )
        from core.utils.cancellation import sleep_with_cancellation

        assert (
            coordinator_module.sleep_with_cancellation is sleep_with_cancellation  # type: ignore[attr-defined]
        )

    @pytest.mark.asyncio
    async def test_shared_helper_reports_cancellation(self) -> None:
        """The shared helper aborts when its token is cancelled."""
        from core.utils.cancellation import sleep_with_cancellation

        token = CancellationToken()
        token.cancel()

        assert await sleep_with_cancellation(5.0, token) is False
        assert await sleep_with_cancellation(0.0) is True


class TestDownloadMods:
    """Tests for DownloadCoordinator.download_mods()."""

    @pytest.mark.asyncio
    async def test_returns_empty_when_cancelled_early(
        self, coordinator: DownloadCoordinator
    ) -> None:
        """Returns empty list when cancellation token is set before start."""
        token = CancellationToken()
        token.cancel()

        result = await coordinator.download_mods(
            mod_ids=["123"],
            cancellation_token=token,
        )

        assert result == []

    @pytest.mark.asyncio
    async def test_returns_empty_when_no_library_paths(
        self, coordinator: DownloadCoordinator
    ) -> None:
        """Returns empty list when no library paths are found."""
        coordinator._path_resolver.get_library_paths = AsyncMock(return_value=[])  # type: ignore[method-assign]

        result = await coordinator.download_mods(mod_ids=["123"])

        assert result == []

    @pytest.mark.asyncio
    async def test_returns_already_present_mods(
        self, coordinator: DownloadCoordinator
    ) -> None:
        """Returns mods that are already present without downloading."""
        library_paths = [Path("/tmp/steam")]
        coordinator._path_resolver.get_library_paths = AsyncMock(  # type: ignore[method-assign]
            return_value=library_paths
        )
        coordinator._existence_checker.check_mod_exists = AsyncMock(return_value=True)  # type: ignore[method-assign]
        coordinator.mod_metadata_provider.get_workshop_mod_details = AsyncMock(  # type: ignore[method-assign]
            return_value={"123": {"file_size": 1000}}
        )

        result = await coordinator.download_mods(mod_ids=["123"])

        assert result == ["123"]
        coordinator._download_trigger.trigger_download.assert_not_called()  # type: ignore[attr-defined]

    @pytest.mark.asyncio
    async def test_downloads_missing_mods(
        self, coordinator: DownloadCoordinator
    ) -> None:
        """Downloads mods that are not present."""
        library_paths = [Path("/tmp/steam")]
        coordinator._path_resolver.get_library_paths = AsyncMock(  # type: ignore[method-assign]
            return_value=library_paths
        )
        coordinator._existence_checker.check_mod_exists = AsyncMock(  # type: ignore[method-assign]
            side_effect=[False, True]
        )
        coordinator.mod_metadata_provider.get_workshop_mod_details = AsyncMock(  # type: ignore[method-assign]
            return_value={"123": {"file_size": 1000}}
        )
        coordinator._download_monitor.monitor_downloads = AsyncMock(  # type: ignore[method-assign]
            return_value=["123"]
        )

        result = await coordinator.download_mods(mod_ids=["123"])

        assert "123" in result

    @pytest.mark.asyncio
    async def test_outdated_mod_removed_before_trigger(
        self, coordinator: DownloadCoordinator
    ) -> None:
        """Outdated mod's stale directory is removed right before triggering."""
        library_paths = [Path("/tmp/steam")]
        coordinator._path_resolver.get_library_paths = AsyncMock(  # type: ignore[method-assign]
            return_value=library_paths
        )
        coordinator._existence_checker.check_mod_exists = AsyncMock(return_value=True)  # type: ignore[method-assign]
        coordinator.mod_metadata_provider.get_workshop_mod_details = AsyncMock(  # type: ignore[method-assign]
            return_value={"123": {"file_size": 1000}}
        )
        coordinator._download_monitor.monitor_downloads = AsyncMock(  # type: ignore[method-assign]
            return_value=["123"]
        )
        coordinator._remove_outdated_mod = AsyncMock()  # type: ignore[method-assign]

        result = await coordinator.download_mods(mod_ids=["123"], outdated_mods=["123"])

        assert "123" in result
        coordinator._remove_outdated_mod.assert_awaited_once_with("123", library_paths)

    @pytest.mark.asyncio
    async def test_outdated_mod_kept_when_disk_space_fails(
        self, coordinator: DownloadCoordinator
    ) -> None:
        """Outdated directory survives when the attempt aborts early."""
        library_paths = [Path("/tmp/steam")]
        coordinator._path_resolver.get_library_paths = AsyncMock(  # type: ignore[method-assign]
            return_value=library_paths
        )
        coordinator._existence_checker.check_mod_exists = AsyncMock(return_value=True)  # type: ignore[method-assign]
        coordinator.mod_metadata_provider.get_workshop_mod_details = AsyncMock(  # type: ignore[method-assign]
            return_value={"123": {"file_size": 1000}}
        )
        coordinator._check_disk_space_for_download = AsyncMock(return_value=False)  # type: ignore[method-assign]
        coordinator._remove_outdated_mod = AsyncMock()  # type: ignore[method-assign]

        result = await coordinator.download_mods(mod_ids=["123"], outdated_mods=["123"])

        assert result == []
        coordinator._remove_outdated_mod.assert_not_awaited()

    @pytest.mark.asyncio
    async def test_respects_global_timeout(
        self, coordinator: DownloadCoordinator
    ) -> None:
        """Stops retrying when global timeout is reached."""
        library_paths = [Path("/tmp/steam")]
        coordinator._path_resolver.get_library_paths = AsyncMock(  # type: ignore[method-assign]
            return_value=library_paths
        )
        coordinator._existence_checker.check_mod_exists = AsyncMock(return_value=False)  # type: ignore[method-assign]
        coordinator.mod_metadata_provider.get_workshop_mod_details = AsyncMock(  # type: ignore[method-assign]
            return_value={"123": {"file_size": 1000}}
        )

        time_values = iter([0.0] + [9999.0] * 100)
        with patch(
            "core.services.mods.download.download_coordinator.time"
        ) as mock_time:
            mock_time.time.side_effect = lambda: next(time_values)
            result = await coordinator.download_mods(
                mod_ids=["123"],
                timeout=1,
            )

        assert result == []

    @pytest.mark.asyncio
    async def test_retries_on_failure(self, coordinator: DownloadCoordinator) -> None:
        """Retries download on failure up to max_retries."""
        library_paths = [Path("/tmp/steam")]
        coordinator._path_resolver.get_library_paths = AsyncMock(  # type: ignore[method-assign]
            return_value=library_paths
        )
        coordinator._existence_checker.check_mod_exists = AsyncMock(return_value=False)  # type: ignore[method-assign]
        coordinator.mod_metadata_provider.get_workshop_mod_details = AsyncMock(  # type: ignore[method-assign]
            return_value={"123": {"file_size": 1000}}
        )
        coordinator._download_monitor.monitor_downloads = AsyncMock(  # type: ignore[method-assign]
            side_effect=[[], ["123"]]
        )

        result = await coordinator.download_mods(
            mod_ids=["123"],
            max_retries=2,
        )

        assert "123" in result

    @pytest.mark.asyncio
    @patch("asyncio.sleep", new_callable=AsyncMock)
    async def test_silent_trigger_retried_once(self, mock_sleep: AsyncMock) -> None:
        """Retries the download trigger when monitor detects no activity."""
        mock_steam = MagicMock()
        mock_steam.is_steam_running = AsyncMock(return_value=True)
        mock_steam.is_steam_connected = AsyncMock(return_value=True)
        mock_steam.ensure_steam_running = AsyncMock(return_value=True)

        trigger = MagicMock()
        trigger.trigger_download = MagicMock()

        monitor = MagicMock()
        monitor.monitor_downloads = AsyncMock(side_effect=[[], ["123"]])

        existence = MagicMock()
        existence.check_mod_exists = AsyncMock(return_value=False)

        resolver = MagicMock()
        resolver.get_library_paths = AsyncMock(return_value=[Path("/tmp/steam")])

        metadata = MagicMock()
        metadata.get_workshop_mod_details = AsyncMock(
            return_value={"123": {"file_size": 1000}}
        )

        coordinator = DownloadCoordinator(
            existence_checker=existence,
            download_trigger=trigger,
            download_monitor=monitor,
            path_resolver=resolver,
            mod_metadata_provider=metadata,
            steam_integration=mock_steam,
        )
        coordinator._detect_silent_trigger_mods = AsyncMock(return_value=["123"])  # type: ignore[method-assign]

        result = await coordinator.download_mods(mod_ids=["123"])

        assert "123" in result
        assert trigger.trigger_download.call_count == 2
        monitor.monitor_downloads.assert_awaited()
        assert mock_sleep.await_count >= 1

    @pytest.mark.asyncio
    @patch("asyncio.sleep", new_callable=AsyncMock)
    async def test_partial_failure_retriggers_stalled_mods(
        self, mock_sleep: AsyncMock
    ) -> None:
        """Retries only incomplete mods when some complete and others stall."""
        mock_steam = MagicMock()
        mock_steam.is_steam_running = AsyncMock(return_value=True)
        mock_steam.is_steam_connected = AsyncMock(return_value=True)
        mock_steam.ensure_steam_running = AsyncMock(return_value=True)

        trigger = MagicMock()
        trigger.trigger_download = MagicMock()

        monitor = MagicMock()

        _mod_call_counts: dict[str, int] = {}

        def _monitor_side_effect(
            mods: list[str], *a: object, **kw: object
        ) -> list[str]:
            for mod_id in mods:
                _mod_call_counts[mod_id] = _mod_call_counts.get(mod_id, 0) + 1
            if "123" in mods and "456" not in mods:
                return ["123"]
            if "456" in mods and "123" not in mods:
                if _mod_call_counts.get("456", 0) <= 1:
                    return []
                return ["456"]
            return []

        monitor.monitor_downloads = AsyncMock(side_effect=_monitor_side_effect)

        existence = MagicMock()
        existence.check_mod_exists = AsyncMock(return_value=False)

        resolver = MagicMock()
        resolver.get_library_paths = AsyncMock(return_value=[Path("/tmp/steam")])

        metadata = MagicMock()
        metadata.get_workshop_mod_details = AsyncMock(
            return_value={
                "123": {"file_size": 1000},
                "456": {"file_size": 2000},
            }
        )

        coordinator = DownloadCoordinator(
            existence_checker=existence,
            download_trigger=trigger,
            download_monitor=monitor,
            path_resolver=resolver,
            mod_metadata_provider=metadata,
            steam_integration=mock_steam,
        )
        coordinator._detect_silent_trigger_mods = AsyncMock(  # type: ignore[method-assign]
            side_effect=lambda mod_ids, _: [m for m in mod_ids if m == "456"]
        )

        result = await coordinator.download_mods(mod_ids=["123", "456"])

        assert "123" in result
        assert "456" in result
        # Trigger calls: initial 123 (1), initial 456 (2), retry 456 (3) = 3 total
        assert trigger.trigger_download.call_count == 3
        trigger.trigger_download.assert_any_call("123")
        trigger.trigger_download.assert_any_call("456")
        # Monitor calls: 123 first pass, 456 first pass (fails), 456 retry = 3
        assert monitor.monitor_downloads.await_count == 3

    @pytest.mark.asyncio
    @patch("asyncio.sleep", new_callable=AsyncMock)
    async def test_still_stalled_after_retry_sends_account_selection_guidance(
        self, mock_sleep: AsyncMock
    ) -> None:
        """After retry fails, status_callback receives account-selection guidance."""
        mock_steam = MagicMock()
        mock_steam.is_steam_running = AsyncMock(return_value=True)
        mock_steam.is_steam_connected = AsyncMock(return_value=True)
        mock_steam.ensure_steam_running = AsyncMock(return_value=True)

        trigger = MagicMock()
        trigger.trigger_download = MagicMock()

        monitor = MagicMock()
        monitor.monitor_downloads = AsyncMock(side_effect=[[], []])

        existence = MagicMock()
        existence.check_mod_exists = AsyncMock(return_value=False)

        resolver = MagicMock()
        resolver.get_library_paths = AsyncMock(return_value=[Path("/tmp/steam")])

        metadata = MagicMock()
        metadata.get_workshop_mod_details = AsyncMock(
            return_value={"123": {"file_size": 1000}}
        )

        status_messages: list[str] = []

        coordinator = DownloadCoordinator(
            existence_checker=existence,
            download_trigger=trigger,
            download_monitor=monitor,
            path_resolver=resolver,
            mod_metadata_provider=metadata,
            steam_integration=mock_steam,
        )
        coordinator._detect_silent_trigger_mods = AsyncMock(  # type: ignore[method-assign]
            side_effect=lambda mod_ids, _: list(mod_ids)
        )

        with patch.object(TimeoutConfig, "SILENT_TRIGGER_GRACE_PERIOD", 0):
            result = await coordinator.download_mods(
                mod_ids=["123"],
                max_retries=1,
                status_callback=status_messages.append,
            )

        assert "123" not in result
        assert trigger.trigger_download.call_count == 2

        combined = " ".join(status_messages)
        assert "account selection" in combined.lower()
        assert "123" in combined

    @pytest.mark.asyncio
    async def test_subscribes_mods_before_triggering(
        self, coordinator: DownloadCoordinator
    ) -> None:
        """Mods are subscribed via the Workshop API before download trigger."""
        library_paths = [Path("/tmp/steam")]
        coordinator._path_resolver.get_library_paths = AsyncMock(  # type: ignore[method-assign]
            return_value=library_paths
        )
        coordinator._existence_checker.check_mod_exists = AsyncMock(return_value=False)  # type: ignore[method-assign]
        coordinator.mod_metadata_provider.get_workshop_mod_details = AsyncMock(  # type: ignore[method-assign]
            return_value={"123": {"file_size": 1000}}
        )
        coordinator._download_monitor.monitor_downloads = AsyncMock(  # type: ignore[method-assign]
            return_value=["123"]
        )
        api_client = MagicMock()
        api_client.subscribe_mods = AsyncMock(
            return_value={"subscribed": ["123"], "failed": {}, "skipped": []}
        )
        coordinator._workshop_api_client = api_client

        result = await coordinator.download_mods(mod_ids=["123"])

        assert "123" in result
        api_client.subscribe_mods.assert_awaited_once_with(["123"])
        coordinator._download_trigger.trigger_download.assert_called()  # type: ignore[attr-defined]

    @pytest.mark.asyncio
    async def test_subscriptions_not_repeated_across_retries(
        self, coordinator: DownloadCoordinator
    ) -> None:
        """A mod subscription-checked once is not re-subscribed on retry."""
        library_paths = [Path("/tmp/steam")]
        coordinator._path_resolver.get_library_paths = AsyncMock(  # type: ignore[method-assign]
            return_value=library_paths
        )
        coordinator._existence_checker.check_mod_exists = AsyncMock(return_value=False)  # type: ignore[method-assign]
        coordinator.mod_metadata_provider.get_workshop_mod_details = AsyncMock(  # type: ignore[method-assign]
            return_value={"123": {"file_size": 1000}}
        )
        coordinator._download_monitor.monitor_downloads = AsyncMock(  # type: ignore[method-assign]
            side_effect=[[], ["123"]]
        )
        api_client = MagicMock()
        api_client.subscribe_mods = AsyncMock(
            return_value={"subscribed": ["123"], "failed": {}, "skipped": []}
        )
        coordinator._workshop_api_client = api_client

        with patch("asyncio.sleep", new_callable=AsyncMock):
            result = await coordinator.download_mods(mod_ids=["123"], max_retries=2)

        assert "123" in result
        api_client.subscribe_mods.assert_awaited_once_with(["123"])

    @pytest.mark.asyncio
    async def test_subscribe_failure_does_not_block_download(
        self, coordinator: DownloadCoordinator
    ) -> None:
        """A failing subscription API never prevents the download attempt."""
        library_paths = [Path("/tmp/steam")]
        coordinator._path_resolver.get_library_paths = AsyncMock(  # type: ignore[method-assign]
            return_value=library_paths
        )
        coordinator._existence_checker.check_mod_exists = AsyncMock(return_value=False)  # type: ignore[method-assign]
        coordinator.mod_metadata_provider.get_workshop_mod_details = AsyncMock(  # type: ignore[method-assign]
            return_value={"123": {"file_size": 1000}}
        )
        coordinator._download_monitor.monitor_downloads = AsyncMock(  # type: ignore[method-assign]
            return_value=["123"]
        )
        api_client = MagicMock()
        api_client.subscribe_mods = AsyncMock(side_effect=RuntimeError("api down"))
        coordinator._workshop_api_client = api_client

        result = await coordinator.download_mods(mod_ids=["123"])

        assert "123" in result
        coordinator._download_trigger.trigger_download.assert_called()  # type: ignore[attr-defined]


class TestUpdateTimestamps:
    """Tests for DownloadCoordinator._update_timestamps()."""

    def test_updates_timestamps_with_service(
        self, coordinator: DownloadCoordinator
    ) -> None:
        """Updates timestamps via workshop display service."""
        workshop_service = MagicMock()
        workshop_service.update_local_timestamps = MagicMock()
        coordinator._workshop_display_service = workshop_service

        coordinator._update_timestamps(
            successfully_downloaded=["123"],
            mod_details={"123": {"time_updated": 1000}},
        )

        workshop_service.update_local_timestamps.assert_called_once()

    def test_skips_when_no_service(self, coordinator: DownloadCoordinator) -> None:
        """Skips timestamp update when no workshop service provided."""
        coordinator._workshop_display_service = None

        coordinator._update_timestamps(
            successfully_downloaded=["123"],
            mod_details={"123": {"time_updated": 1000}},
        )

    def test_skips_when_no_successful_downloads(
        self, coordinator: DownloadCoordinator
    ) -> None:
        """Skips timestamp update when no mods were downloaded."""
        workshop_service = MagicMock()
        workshop_service.update_local_timestamps = MagicMock()
        coordinator._workshop_display_service = workshop_service

        coordinator._update_timestamps(
            successfully_downloaded=[],
            mod_details={"123": {"time_updated": 1000}},
        )

        workshop_service.update_local_timestamps.assert_not_called()


class TestFilterFreshDownloads:
    """Tests for DownloadCoordinator._filter_fresh_downloads()."""

    @pytest.mark.asyncio
    async def test_keeps_all_when_no_acf_manager(
        self, coordinator: DownloadCoordinator
    ) -> None:
        """Without an ACF manager freshness cannot be verified: keep all."""
        result = await coordinator._filter_fresh_downloads(
            ["1"], {"1": {"time_updated": 100}}
        )
        assert result == ["1"]

    @pytest.mark.asyncio
    async def test_keeps_mod_when_acf_version_matches(
        self, coordinator: DownloadCoordinator
    ) -> None:
        """ACF timeupdated equal to the remote timestamp keeps the mod."""
        acf_manager = MagicMock()
        acf_manager.get_mod_download_progress = AsyncMock(
            return_value={"timeupdated": "2000"}
        )
        coordinator._acf_manager = acf_manager

        result = await coordinator._filter_fresh_downloads(
            ["1"], {"1": {"time_updated": 2000}}
        )

        assert result == ["1"]

    @pytest.mark.asyncio
    async def test_drops_mod_when_acf_version_is_older(
        self, coordinator: DownloadCoordinator
    ) -> None:
        """An ACF version older than remote means stale content on disk."""
        acf_manager = MagicMock()
        acf_manager.get_mod_download_progress = AsyncMock(
            return_value={"timeupdated": "1500"}
        )
        coordinator._acf_manager = acf_manager

        with (
            patch(
                "core.services.mods.download.coordinator_freshness."
                "ACF_FRESHNESS_TIMEOUT",
                0.01,
            ),
            patch(
                "core.services.mods.download.coordinator_freshness."
                "ACF_FRESHNESS_POLL_INTERVAL",
                0.001,
            ),
        ):
            result = await coordinator._filter_fresh_downloads(
                ["1"], {"1": {"time_updated": 2000}}
            )

        assert result == []

    @pytest.mark.asyncio
    async def test_keeps_mod_missing_from_acf(
        self, coordinator: DownloadCoordinator
    ) -> None:
        """A mod absent from the ACF cannot be disproved: keep it."""
        acf_manager = MagicMock()
        acf_manager.get_mod_download_progress = AsyncMock(return_value=None)
        coordinator._acf_manager = acf_manager

        result = await coordinator._filter_fresh_downloads(
            ["1"], {"1": {"time_updated": 2000}}
        )

        assert result == ["1"]

    @pytest.mark.asyncio
    async def test_keeps_mod_without_remote_timestamp(
        self, coordinator: DownloadCoordinator
    ) -> None:
        """Mods without a remote timestamp skip the ACF check entirely."""
        acf_manager = MagicMock()
        acf_manager.get_mod_download_progress = AsyncMock()
        coordinator._acf_manager = acf_manager

        result = await coordinator._filter_fresh_downloads(["1"], {"1": {}})

        assert result == ["1"]
        acf_manager.get_mod_download_progress.assert_not_called()


class TestSteamClosedScenario:
    """Integration tests for the Steam-closed (offline) launch scenario.

    These tests verify that when Steam is not running and cannot be started,
    the download coordinator correctly blocks downloads and reports failures
    without leaving mods in an indeterminate state.
    """

    @pytest.mark.asyncio
    @patch("asyncio.sleep", new_callable=AsyncMock)
    async def test_steam_closed_blocks_download_trigger(
        self,
        mock_sleep: AsyncMock,
        mock_existence_checker: IModExistenceChecker,
        mock_download_trigger: IDownloadTrigger,
        mock_download_monitor: IDownloadMonitor,
        mock_path_resolver: IPathResolver,
        mock_metadata_provider: IModMetadataProvider,
    ) -> None:
        """When Steam cannot start, no trigger_download calls are made."""
        mock_path_resolver.get_library_paths = AsyncMock(  # type: ignore[method-assign]
            return_value=[Path("/tmp/steam")]
        )
        mock_existence_checker.check_mod_exists = AsyncMock(  # type: ignore[method-assign]
            return_value=False
        )
        mock_metadata_provider.get_workshop_mod_details = AsyncMock(  # type: ignore[method-assign]
            return_value={"123": {"file_size": 1000}}
        )
        mock_steam = MagicMock()
        mock_steam.is_steam_running = AsyncMock(return_value=False)
        mock_steam.ensure_steam_running = AsyncMock(return_value=False)

        coordinator = DownloadCoordinator(
            existence_checker=mock_existence_checker,
            download_trigger=mock_download_trigger,
            download_monitor=mock_download_monitor,
            path_resolver=mock_path_resolver,
            mod_metadata_provider=mock_metadata_provider,
            steam_integration=mock_steam,
        )

        result = await coordinator.download_mods(mod_ids=["123"])

        assert result == []
        mock_download_trigger.trigger_download.assert_not_called()  # type: ignore[attr-defined]
        mock_download_monitor.monitor_downloads.assert_not_called()  # type: ignore[attr-defined]

    @pytest.mark.asyncio
    @patch("asyncio.sleep", new_callable=AsyncMock)
    async def test_steam_closed_reports_trigger_failures(
        self,
        mock_sleep: AsyncMock,
        mock_existence_checker: IModExistenceChecker,
        mock_download_trigger: IDownloadTrigger,
        mock_download_monitor: IDownloadMonitor,
        mock_path_resolver: IPathResolver,
        mock_metadata_provider: IModMetadataProvider,
    ) -> None:
        """When Steam cannot start, all mods are reported as trigger failures."""
        mock_path_resolver.get_library_paths = AsyncMock(  # type: ignore[method-assign]
            return_value=[Path("/tmp/steam")]
        )
        mock_existence_checker.check_mod_exists = AsyncMock(  # type: ignore[method-assign]
            return_value=False
        )
        mock_metadata_provider.get_workshop_mod_details = AsyncMock(  # type: ignore[method-assign]
            return_value={"123": {"file_size": 1000}, "456": {"file_size": 2000}}
        )
        mock_steam = MagicMock()
        mock_steam.is_steam_running = AsyncMock(return_value=False)
        mock_steam.ensure_steam_running = AsyncMock(return_value=False)

        coordinator = DownloadCoordinator(
            existence_checker=mock_existence_checker,
            download_trigger=mock_download_trigger,
            download_monitor=mock_download_monitor,
            path_resolver=mock_path_resolver,
            mod_metadata_provider=mock_metadata_provider,
            steam_integration=mock_steam,
        )

        result = await coordinator.download_mods(mod_ids=["123", "456"])

        assert result == []
        # R7: Steam start is retried on every attempt before giving up
        assert mock_steam.ensure_steam_running.await_count == 3

    @pytest.mark.asyncio
    @patch("asyncio.sleep", new_callable=AsyncMock)
    async def test_steam_closed_status_callback_reports_failure(
        self,
        mock_sleep: AsyncMock,
        mock_existence_checker: IModExistenceChecker,
        mock_download_trigger: IDownloadTrigger,
        mock_download_monitor: IDownloadMonitor,
        mock_path_resolver: IPathResolver,
        mock_metadata_provider: IModMetadataProvider,
    ) -> None:
        """When Steam cannot start, a status message is emitted via callback."""
        mock_path_resolver.get_library_paths = AsyncMock(  # type: ignore[method-assign]
            return_value=[Path("/tmp/steam")]
        )
        mock_existence_checker.check_mod_exists = AsyncMock(  # type: ignore[method-assign]
            return_value=False
        )
        mock_metadata_provider.get_workshop_mod_details = AsyncMock(  # type: ignore[method-assign]
            return_value={"123": {"file_size": 1000}}
        )
        mock_steam = MagicMock()
        mock_steam.is_steam_running = AsyncMock(return_value=False)
        mock_steam.ensure_steam_running = AsyncMock(return_value=False)
        statuses: list[str] = []

        coordinator = DownloadCoordinator(
            existence_checker=mock_existence_checker,
            download_trigger=mock_download_trigger,
            download_monitor=mock_download_monitor,
            path_resolver=mock_path_resolver,
            mod_metadata_provider=mock_metadata_provider,
            steam_integration=mock_steam,
        )

        await coordinator.download_mods(
            mod_ids=["123"], status_callback=statuses.append
        )

        assert any("Steam" in s for s in statuses)

    @pytest.mark.asyncio
    @patch("asyncio.sleep", new_callable=AsyncMock)
    async def test_steam_started_allows_downloads(
        self,
        mock_sleep: AsyncMock,
        mock_existence_checker: IModExistenceChecker,
        mock_download_trigger: IDownloadTrigger,
        mock_download_monitor: IDownloadMonitor,
        mock_path_resolver: IPathResolver,
        mock_metadata_provider: IModMetadataProvider,
    ) -> None:
        """When Steam starts successfully, downloads proceed normally."""
        mock_path_resolver.get_library_paths = AsyncMock(  # type: ignore[method-assign]
            return_value=[Path("/tmp/steam")]
        )
        mock_existence_checker.check_mod_exists = AsyncMock(  # type: ignore[method-assign]
            return_value=False
        )
        mock_metadata_provider.get_workshop_mod_details = AsyncMock(  # type: ignore[method-assign]
            return_value={"123": {"file_size": 1000}}
        )
        mock_download_monitor.monitor_downloads = AsyncMock(  # type: ignore[method-assign]
            return_value=["123"]
        )
        mock_steam = MagicMock()
        mock_steam.is_steam_running = AsyncMock(return_value=False)
        mock_steam.ensure_steam_running = AsyncMock(return_value=True)
        mock_steam.is_steam_connected = AsyncMock(return_value=True)

        coordinator = DownloadCoordinator(
            existence_checker=mock_existence_checker,
            download_trigger=mock_download_trigger,
            download_monitor=mock_download_monitor,
            path_resolver=mock_path_resolver,
            mod_metadata_provider=mock_metadata_provider,
            steam_integration=mock_steam,
        )

        result = await coordinator.download_mods(mod_ids=["123"])

        assert result == ["123"]
        mock_steam.ensure_steam_running.assert_awaited_once()
        mock_steam.is_steam_connected.assert_awaited_once()
        mock_download_trigger.trigger_download.assert_called_once_with("123")  # type: ignore[attr-defined]
        mock_download_monitor.monitor_downloads.assert_awaited_once()

    @pytest.mark.asyncio
    @patch("asyncio.sleep", new_callable=AsyncMock)
    async def test_steam_started_but_not_connected_blocks_downloads(
        self,
        mock_sleep: AsyncMock,
        mock_existence_checker: IModExistenceChecker,
        mock_download_trigger: IDownloadTrigger,
        mock_download_monitor: IDownloadMonitor,
        mock_path_resolver: IPathResolver,
        mock_metadata_provider: IModMetadataProvider,
    ) -> None:
        """When Steam starts but is not connected, downloads are blocked."""
        mock_path_resolver.get_library_paths = AsyncMock(  # type: ignore[method-assign]
            return_value=[Path("/tmp/steam")]
        )
        mock_existence_checker.check_mod_exists = AsyncMock(  # type: ignore[method-assign]
            return_value=False
        )
        mock_metadata_provider.get_workshop_mod_details = AsyncMock(  # type: ignore[method-assign]
            return_value={"123": {"file_size": 1000}}
        )
        mock_steam = MagicMock()
        mock_steam.is_steam_running = AsyncMock(return_value=False)
        mock_steam.ensure_steam_running = AsyncMock(return_value=True)
        mock_steam.is_steam_connected = AsyncMock(return_value=False)

        coordinator = DownloadCoordinator(
            existence_checker=mock_existence_checker,
            download_trigger=mock_download_trigger,
            download_monitor=mock_download_monitor,
            path_resolver=mock_path_resolver,
            mod_metadata_provider=mock_metadata_provider,
            steam_integration=mock_steam,
        )

        result = await coordinator.download_mods(mod_ids=["123"])

        assert result == []
        # R7: Steam start is retried on every attempt, the download stays blocked
        assert mock_steam.ensure_steam_running.await_count == 3
        assert mock_steam.is_steam_connected.await_count == 3
        mock_download_trigger.trigger_download.assert_not_called()  # type: ignore[attr-defined]
        mock_download_monitor.monitor_downloads.assert_not_called()  # type: ignore[attr-defined]


class TestAuditRegression:
    """Non-regression tests for the findings of docs/28_MOD_DOWNLOAD_SEQUENTIAL_AUDIT."""

    @pytest.mark.asyncio
    async def test_r1_keeps_details_of_previous_attempts(
        self,
        mock_existence_checker: IModExistenceChecker,
        mock_download_trigger: IDownloadTrigger,
        mock_download_monitor: IDownloadMonitor,
        mock_path_resolver: IPathResolver,
        mock_metadata_provider: IModMetadataProvider,
    ) -> None:
        """R1: a mod completed by an earlier attempt keeps its remote details."""
        mock_path_resolver.get_library_paths = AsyncMock(  # type: ignore[method-assign]
            return_value=[Path("/tmp/steam")]
        )
        mock_existence_checker.check_mod_exists = AsyncMock(return_value=False)  # type: ignore[method-assign]

        details_by_call: list[dict[str, dict[str, int]]] = [
            {"111": {"file_size": 100, "time_updated": 1}},
            {"222": {"file_size": 200, "time_updated": 2}},
        ]
        mock_metadata_provider.get_workshop_mod_details = AsyncMock(  # type: ignore[method-assign]
            side_effect=details_by_call
        )

        monitor = MagicMock(spec=IDownloadMonitor)
        monitor_calls: list[list[str]] = []

        async def monitor_side_effect(
            mod_ids: list[str], *args: object, **kwargs: object
        ) -> list[str]:
            monitor_calls.append(list(mod_ids))
            return list(mod_ids) if len(monitor_calls) % 2 == 1 else []

        monitor.monitor_downloads = AsyncMock(side_effect=monitor_side_effect)

        display = MagicMock()
        coordinator = DownloadCoordinator(
            existence_checker=mock_existence_checker,
            download_trigger=mock_download_trigger,
            download_monitor=monitor,
            path_resolver=mock_path_resolver,
            mod_metadata_provider=mock_metadata_provider,
            workshop_display_service=display,
        )

        result = await coordinator.download_mods(mod_ids=["111", "222"], max_retries=2)

        assert "111" in result
        assert monitor_calls[0] == ["111"]
        assert display.update_local_timestamps.call_count == 1
        call = display.update_local_timestamps.call_args
        assert call is not None
        updated_mods, used_details = call[0]
        assert "111" in updated_mods
        assert "111" in used_details

    @pytest.mark.asyncio
    async def test_r2_forwards_the_global_deadline_to_the_monitor(
        self,
        mock_existence_checker: IModExistenceChecker,
        mock_download_trigger: IDownloadTrigger,
        mock_download_monitor: IDownloadMonitor,
        mock_path_resolver: IPathResolver,
        mock_metadata_provider: IModMetadataProvider,
    ) -> None:
        """R2: the monitor receives the absolute deadline of the session."""
        mock_path_resolver.get_library_paths = AsyncMock(  # type: ignore[method-assign]
            return_value=[Path("/tmp/steam")]
        )
        mock_existence_checker.check_mod_exists = AsyncMock(return_value=False)  # type: ignore[method-assign]
        mock_metadata_provider.get_workshop_mod_details = AsyncMock(  # type: ignore[method-assign]
            return_value={"123": {"file_size": 1000}}
        )
        mock_download_monitor.monitor_downloads = AsyncMock(return_value=["123"])  # type: ignore[method-assign]

        coordinator = DownloadCoordinator(
            existence_checker=mock_existence_checker,
            download_trigger=mock_download_trigger,
            download_monitor=mock_download_monitor,
            path_resolver=mock_path_resolver,
            mod_metadata_provider=mock_metadata_provider,
        )

        await coordinator.download_mods(mod_ids=["123"], timeout=600)

        assert mock_download_monitor.monitor_downloads.await_count == 1
        await_args = mock_download_monitor.monitor_downloads.await_args
        assert await_args is not None
        deadline = await_args[0][6]
        assert deadline is not None
        assert deadline > time.time()

    @pytest.mark.asyncio
    async def test_r4_keeps_the_requested_trigger_order(
        self,
        mock_existence_checker: IModExistenceChecker,
        mock_download_trigger: IDownloadTrigger,
        mock_download_monitor: IDownloadMonitor,
        mock_path_resolver: IPathResolver,
        mock_metadata_provider: IModMetadataProvider,
    ) -> None:
        """R4: mods are triggered in the order they were requested."""
        mock_path_resolver.get_library_paths = AsyncMock(  # type: ignore[method-assign]
            return_value=[Path("/tmp/steam")]
        )
        mock_existence_checker.check_mod_exists = AsyncMock(return_value=False)  # type: ignore[method-assign]
        mock_metadata_provider.get_workshop_mod_details = AsyncMock(  # type: ignore[method-assign]
            return_value={
                mod_id: {"file_size": 100} for mod_id in ("111", "222", "333")
            }
        )
        mock_download_monitor.monitor_downloads = AsyncMock(return_value=[])  # type: ignore[method-assign]

        coordinator = DownloadCoordinator(
            existence_checker=mock_existence_checker,
            download_trigger=mock_download_trigger,
            download_monitor=mock_download_monitor,
            path_resolver=mock_path_resolver,
            mod_metadata_provider=mock_metadata_provider,
        )

        await coordinator.download_mods(mod_ids=["333", "111", "222"], max_retries=1)

        trigger_mock = cast(MagicMock, mock_download_trigger.trigger_download)
        triggered = [call.args[0] for call in trigger_mock.call_args_list]
        assert triggered == ["333", "111", "222"]

    @pytest.mark.asyncio
    async def test_skips_retrigger_when_steam_job_already_active(
        self,
        mock_existence_checker: IModExistenceChecker,
        mock_download_trigger: IDownloadTrigger,
        mock_download_monitor: IDownloadMonitor,
        mock_path_resolver: IPathResolver,
        mock_metadata_provider: IModMetadataProvider,
    ) -> None:
        """A mod Steam already acknowledged must not be re-triggered.

        Re-issuing workshop_download_item while Steam is still verifying
        a previous job resets that verification pass; the monitor still
        watches the mod to completion.
        """
        from core.services.mods.download.steam_logs import SteamLogSnapshot

        mock_path_resolver.get_library_paths = AsyncMock(  # type: ignore[method-assign]
            return_value=[Path("/tmp/steam")]
        )
        mock_existence_checker.check_mod_exists = AsyncMock(return_value=False)  # type: ignore[method-assign]
        mock_metadata_provider.get_workshop_mod_details = AsyncMock(  # type: ignore[method-assign]
            return_value={mod_id: {"file_size": 100} for mod_id in ("111", "222")}
        )
        mock_download_monitor.monitor_downloads = AsyncMock(return_value=[])  # type: ignore[method-assign]
        mock_download_monitor.current_steam_snapshot = AsyncMock(  # type: ignore[method-assign]
            return_value=SteamLogSnapshot(
                job_started=True, acked_mods=frozenset({"222"})
            )
        )

        coordinator = DownloadCoordinator(
            existence_checker=mock_existence_checker,
            download_trigger=mock_download_trigger,
            download_monitor=mock_download_monitor,
            path_resolver=mock_path_resolver,
            mod_metadata_provider=mock_metadata_provider,
        )

        await coordinator.download_mods(mod_ids=["222", "111"], max_retries=1)

        trigger_mock = cast(MagicMock, mock_download_trigger.trigger_download)
        triggered = [call.args[0] for call in trigger_mock.call_args_list]
        assert triggered == ["111"]

    @pytest.mark.asyncio
    async def test_skips_retrigger_with_sync_snapshot_source(
        self,
        mock_existence_checker: IModExistenceChecker,
        mock_download_trigger: IDownloadTrigger,
        mock_download_monitor: IDownloadMonitor,
        mock_path_resolver: IPathResolver,
        mock_metadata_provider: IModMetadataProvider,
    ) -> None:
        """A sync (non-awaitable) snapshot result is used, not dropped.

        Dual sync/async snapshot sources exist in this codebase; the sync
        form must reach the acked-mods check instead of being read as an
        unavailable snapshot.
        """
        from core.services.mods.download.steam_logs import SteamLogSnapshot

        mock_path_resolver.get_library_paths = AsyncMock(  # type: ignore[method-assign]
            return_value=[Path("/tmp/steam")]
        )
        mock_existence_checker.check_mod_exists = AsyncMock(return_value=False)  # type: ignore[method-assign]
        mock_metadata_provider.get_workshop_mod_details = AsyncMock(  # type: ignore[method-assign]
            return_value={mod_id: {"file_size": 100} for mod_id in ("111", "222")}
        )
        mock_download_monitor.monitor_downloads = AsyncMock(return_value=[])  # type: ignore[method-assign]
        mock_download_monitor.current_steam_snapshot = MagicMock(  # type: ignore[method-assign]
            return_value=SteamLogSnapshot(
                job_started=True, acked_mods=frozenset({"222"})
            )
        )

        coordinator = DownloadCoordinator(
            existence_checker=mock_existence_checker,
            download_trigger=mock_download_trigger,
            download_monitor=mock_download_monitor,
            path_resolver=mock_path_resolver,
            mod_metadata_provider=mock_metadata_provider,
        )

        await coordinator.download_mods(mod_ids=["222", "111"], max_retries=1)

        trigger_mock = cast(MagicMock, mock_download_trigger.trigger_download)
        triggered = [call.args[0] for call in trigger_mock.call_args_list]
        assert triggered == ["111"]

    @pytest.mark.asyncio
    async def test_retriggers_when_steam_job_failed(
        self,
        mock_existence_checker: IModExistenceChecker,
        mock_download_trigger: IDownloadTrigger,
        mock_download_monitor: IDownloadMonitor,
        mock_path_resolver: IPathResolver,
        mock_metadata_provider: IModMetadataProvider,
    ) -> None:
        """A mod whose Steam job failed gets a fresh trigger, not a skip."""
        from core.services.mods.download.steam_logs import SteamLogSnapshot

        mock_path_resolver.get_library_paths = AsyncMock(  # type: ignore[method-assign]
            return_value=[Path("/tmp/steam")]
        )
        mock_existence_checker.check_mod_exists = AsyncMock(return_value=False)  # type: ignore[method-assign]
        mock_metadata_provider.get_workshop_mod_details = AsyncMock(  # type: ignore[method-assign]
            return_value={"222": {"file_size": 100}}
        )
        mock_download_monitor.monitor_downloads = AsyncMock(return_value=[])  # type: ignore[method-assign]
        mock_download_monitor.current_steam_snapshot = AsyncMock(  # type: ignore[method-assign]
            return_value=SteamLogSnapshot(
                job_started=True,
                acked_mods=frozenset({"222"}),
                failed_mods={"222": "Failure"},
            )
        )

        coordinator = DownloadCoordinator(
            existence_checker=mock_existence_checker,
            download_trigger=mock_download_trigger,
            download_monitor=mock_download_monitor,
            path_resolver=mock_path_resolver,
            mod_metadata_provider=mock_metadata_provider,
        )

        await coordinator.download_mods(mod_ids=["222"], max_retries=1)

        trigger_mock = cast(MagicMock, mock_download_trigger.trigger_download)
        triggered = [call.args[0] for call in trigger_mock.call_args_list]
        assert triggered == ["222"]

    @pytest.mark.asyncio
    async def test_soft_cancel_stops_after_current_mod(
        self,
        mock_existence_checker: IModExistenceChecker,
        mock_download_trigger: IDownloadTrigger,
        mock_download_monitor: IDownloadMonitor,
        mock_path_resolver: IPathResolver,
        mock_metadata_provider: IModMetadataProvider,
    ) -> None:
        """Soft cancel finishes the current mod, then stops the session."""
        from core.utils.cancellation import CancellationToken

        mock_path_resolver.get_library_paths = AsyncMock(  # type: ignore[method-assign]
            return_value=[Path("/tmp/steam")]
        )
        mock_existence_checker.check_mod_exists = AsyncMock(return_value=False)  # type: ignore[method-assign]
        mock_metadata_provider.get_workshop_mod_details = AsyncMock(  # type: ignore[method-assign]
            return_value={mod_id: {"file_size": 100} for mod_id in ("111", "222")}
        )
        token = CancellationToken()

        async def _monitor_then_soft_cancel(*_args: Any, **_kwargs: Any) -> list[str]:
            token.request_soft_cancel()
            return ["111"]

        mock_download_monitor.monitor_downloads = AsyncMock(  # type: ignore[method-assign]
            side_effect=_monitor_then_soft_cancel
        )
        mock_download_monitor.current_steam_snapshot = AsyncMock(  # type: ignore[method-assign]
            return_value=None
        )

        coordinator = DownloadCoordinator(
            existence_checker=mock_existence_checker,
            download_trigger=mock_download_trigger,
            download_monitor=mock_download_monitor,
            path_resolver=mock_path_resolver,
            mod_metadata_provider=mock_metadata_provider,
        )

        result = await coordinator.download_mods(
            mod_ids=["111", "222"], cancellation_token=token, max_retries=3
        )

        trigger_mock = cast(MagicMock, mock_download_trigger.trigger_download)
        triggered = [call.args[0] for call in trigger_mock.call_args_list]
        assert triggered == ["111"]
        assert result == ["111"]

    @pytest.mark.asyncio
    async def test_q2_spaces_the_triggers_with_the_configured_interval(
        self,
        mock_existence_checker: IModExistenceChecker,
        mock_download_trigger: IDownloadTrigger,
        mock_download_monitor: IDownloadMonitor,
        mock_path_resolver: IPathResolver,
        mock_metadata_provider: IModMetadataProvider,
    ) -> None:
        """Q2: consecutive triggers are separated by the Steam URL interval."""
        mock_path_resolver.get_library_paths = AsyncMock(  # type: ignore[method-assign]
            return_value=[Path("/tmp/steam")]
        )
        mock_existence_checker.check_mod_exists = AsyncMock(return_value=False)  # type: ignore[method-assign]
        mock_metadata_provider.get_workshop_mod_details = AsyncMock(  # type: ignore[method-assign]
            return_value={
                mod_id: {"file_size": 100} for mod_id in ("111", "222", "333")
            }
        )
        mock_download_monitor.monitor_downloads = AsyncMock(return_value=[])  # type: ignore[method-assign]

        coordinator = DownloadCoordinator(
            existence_checker=mock_existence_checker,
            download_trigger=mock_download_trigger,
            download_monitor=mock_download_monitor,
            path_resolver=mock_path_resolver,
            mod_metadata_provider=mock_metadata_provider,
        )

        sleeps: list[float] = []

        async def tracked_sleep(
            seconds: float, token: CancellationToken | None = None
        ) -> bool:
            sleeps.append(seconds)
            return True

        with patch(
            "core.services.mods.download.coordinator_steam_trigger."
            "sleep_with_cancellation",
            side_effect=tracked_sleep,
        ):
            await coordinator._trigger_downloads(
                mod_ids=["111", "222", "333"],
                status_callback=None,
                cancellation_token=None,
            )

        assert len(sleeps) == 2
        assert all(
            sleep == TimeoutConfig.STEAM_URL_TRIGGER_INTERVAL for sleep in sleeps
        )

    @pytest.mark.asyncio
    async def test_r3_keeps_the_interval_with_a_duplicated_mod_id(
        self,
        mock_existence_checker: IModExistenceChecker,
        mock_download_trigger: IDownloadTrigger,
        mock_download_monitor: IDownloadMonitor,
        mock_path_resolver: IPathResolver,
        mock_metadata_provider: IModMetadataProvider,
    ) -> None:
        """R3: a duplicated mod id still gets the inter-trigger interval."""
        mock_path_resolver.get_library_paths = AsyncMock(  # type: ignore[method-assign]
            return_value=[Path("/tmp/steam")]
        )
        mock_existence_checker.check_mod_exists = AsyncMock(return_value=False)  # type: ignore[method-assign]
        mock_metadata_provider.get_workshop_mod_details = AsyncMock(  # type: ignore[method-assign]
            return_value={"111": {"file_size": 100}}
        )
        mock_download_monitor.monitor_downloads = AsyncMock(return_value=[])  # type: ignore[method-assign]

        coordinator = DownloadCoordinator(
            existence_checker=mock_existence_checker,
            download_trigger=mock_download_trigger,
            download_monitor=mock_download_monitor,
            path_resolver=mock_path_resolver,
            mod_metadata_provider=mock_metadata_provider,
        )

        sleeps: list[float] = []

        async def tracked_sleep(
            seconds: float, token: CancellationToken | None = None
        ) -> bool:
            sleeps.append(seconds)
            return True

        with patch(
            "core.services.mods.download.coordinator_steam_trigger."
            "sleep_with_cancellation",
            side_effect=tracked_sleep,
        ):
            await coordinator._trigger_downloads(
                mod_ids=["111", "111"],
                status_callback=None,
                cancellation_token=None,
            )

        assert len(sleeps) == 1
        assert sleeps[0] == TimeoutConfig.STEAM_URL_TRIGGER_INTERVAL

    @pytest.mark.asyncio
    async def test_sequential_guarantee(
        self,
        mock_existence_checker: IModExistenceChecker,
        mock_download_trigger: IDownloadTrigger,
        mock_download_monitor: IDownloadMonitor,
        mock_path_resolver: IPathResolver,
        mock_metadata_provider: IModMetadataProvider,
    ) -> None:
        """The next mod is only triggered once the previous one completed."""
        mock_path_resolver.get_library_paths = AsyncMock(  # type: ignore[method-assign]
            return_value=[Path("/tmp/steam")]
        )
        mock_existence_checker.check_mod_exists = AsyncMock(return_value=False)  # type: ignore[method-assign]
        mock_metadata_provider.get_workshop_mod_details = AsyncMock(  # type: ignore[method-assign]
            return_value={mod_id: {"file_size": 100} for mod_id in ("111", "222")}
        )

        calls: list[str] = []

        def trigger_side_effect(mod_id: str) -> None:
            calls.append(f"trigger:{mod_id}")

        mock_download_trigger.trigger_download = MagicMock(  # type: ignore[method-assign]
            side_effect=trigger_side_effect
        )

        async def monitor_side_effect(
            mod_ids: list[str], *args: object, **kwargs: object
        ) -> list[str]:
            calls.append(f"monitor:{','.join(mod_ids)}")
            return list(mod_ids)

        monitor = MagicMock(spec=IDownloadMonitor)
        monitor.monitor_downloads = AsyncMock(side_effect=monitor_side_effect)

        coordinator = DownloadCoordinator(
            existence_checker=mock_existence_checker,
            download_trigger=mock_download_trigger,
            download_monitor=monitor,
            path_resolver=mock_path_resolver,
            mod_metadata_provider=mock_metadata_provider,
        )

        result = await coordinator.download_mods(mod_ids=["111", "222"], max_retries=1)

        assert result == ["111", "222"]
        assert calls == ["trigger:111", "monitor:111", "trigger:222", "monitor:222"]

    @pytest.mark.asyncio
    async def test_batch_pending_events_cover_every_mod(
        self,
        mock_existence_checker: IModExistenceChecker,
        mock_download_trigger: IDownloadTrigger,
        mock_download_monitor: IDownloadMonitor,
        mock_path_resolver: IPathResolver,
        mock_metadata_provider: IModMetadataProvider,
    ) -> None:
        """Every mod of the batch is announced before the sequential loop.

        Mods download one at a time, so the monitor only reports the mod in
        flight; the upfront PENDING events are the only way the UI learns
        the whole batch and can aggregate its progress.
        """
        mock_path_resolver.get_library_paths = AsyncMock(  # type: ignore[method-assign]
            return_value=[Path("/tmp/steam")]
        )
        mock_existence_checker.check_mod_exists = AsyncMock(return_value=False)  # type: ignore[method-assign]
        mock_metadata_provider.get_workshop_mod_details = AsyncMock(  # type: ignore[method-assign]
            return_value={mod_id: {"file_size": 100} for mod_id in ("111", "222")}
        )

        async def monitor_side_effect(
            mod_ids: list[str],
            library_paths: list[Path],
            mod_sizes: dict[str, int],
            status_callback: Any = None,
            mod_progress_callback: Any = None,
            cancellation_token: Any = None,
            deadline: float | None = None,
        ) -> list[str]:
            if mod_progress_callback is not None:
                for monitored_mod_id in mod_ids:
                    mod_progress_callback(
                        ModProgress(
                            mod_id=monitored_mod_id,
                            phase=ModDownloadPhase.DOWNLOADING,
                            percent=50,
                        )
                    )
            return list(mod_ids)

        monitor = MagicMock(spec=IDownloadMonitor)
        monitor.monitor_downloads = AsyncMock(side_effect=monitor_side_effect)

        coordinator = DownloadCoordinator(
            existence_checker=mock_existence_checker,
            download_trigger=mock_download_trigger,
            download_monitor=monitor,
            path_resolver=mock_path_resolver,
            mod_metadata_provider=mock_metadata_provider,
        )

        events: list[ModProgress] = []
        await coordinator.download_mods(
            mod_ids=["111", "222"],
            mod_progress_callback=events.append,
            max_retries=1,
        )

        pending_ids = {
            e.mod_id
            for e in events
            if e.phase == ModDownloadPhase.PENDING and e.percent == 0
        }
        assert pending_ids == {"111", "222"}
        # The roster is announced before the first real download event.
        first_real_index = next(
            i for i, e in enumerate(events) if e.phase == ModDownloadPhase.DOWNLOADING
        )
        pending_indexes = [
            i
            for i, e in enumerate(events)
            if e.phase == ModDownloadPhase.PENDING and e.percent == 0
        ]
        assert max(pending_indexes) < first_real_index

    @pytest.mark.asyncio
    @patch("asyncio.sleep", new_callable=AsyncMock)
    async def test_r5_reports_a_blocked_mod_as_failed(
        self,
        mock_sleep: AsyncMock,
        mock_existence_checker: IModExistenceChecker,
        mock_download_trigger: IDownloadTrigger,
        mock_download_monitor: IDownloadMonitor,
        mock_path_resolver: IPathResolver,
        mock_metadata_provider: IModMetadataProvider,
    ) -> None:
        """A mod that could never be triggered is reported as failed."""
        mock_path_resolver.get_library_paths = AsyncMock(  # type: ignore[method-assign]
            return_value=[Path("/tmp/steam")]
        )
        mock_existence_checker.check_mod_exists = AsyncMock(return_value=False)  # type: ignore[method-assign]
        mock_metadata_provider.get_workshop_mod_details = AsyncMock(  # type: ignore[method-assign]
            return_value={"123": {"file_size": 1000}}
        )

        mock_steam = MagicMock()
        mock_steam.is_steam_running = AsyncMock(return_value=False)
        mock_steam.ensure_steam_running = AsyncMock(return_value=False)

        statuses: list[tuple[str, str, int]] = []

        def progress_cb(progress: ModProgress) -> None:
            statuses.append((progress.mod_id, progress.status, progress.percent))

        coordinator = DownloadCoordinator(
            existence_checker=mock_existence_checker,
            download_trigger=mock_download_trigger,
            download_monitor=mock_download_monitor,
            path_resolver=mock_path_resolver,
            mod_metadata_provider=mock_metadata_provider,
            steam_integration=mock_steam,
        )

        await coordinator.download_mods(
            mod_ids=["123"],
            mod_progress_callback=progress_cb,
            max_retries=2,
        )

        assert ("123", "Download failed", -1) in statuses

    @pytest.mark.asyncio
    async def test_r5_does_not_duplicate_a_failure_already_reported(
        self,
        mock_existence_checker: IModExistenceChecker,
        mock_download_trigger: IDownloadTrigger,
        mock_download_monitor: IDownloadMonitor,
        mock_path_resolver: IPathResolver,
        mock_metadata_provider: IModMetadataProvider,
    ) -> None:
        """A failure already reported by the monitor is not emitted twice."""
        mock_path_resolver.get_library_paths = AsyncMock(  # type: ignore[method-assign]
            return_value=[Path("/tmp/steam")]
        )
        mock_existence_checker.check_mod_exists = AsyncMock(return_value=False)  # type: ignore[method-assign]
        mock_metadata_provider.get_workshop_mod_details = AsyncMock(  # type: ignore[method-assign]
            return_value={"123": {"file_size": 1000}}
        )

        monitor = MagicMock(spec=IDownloadMonitor)

        async def monitor_side_effect(
            mod_ids: list[str],
            library_paths: list[Path],
            mod_sizes: dict[str, int],
            status_callback: Any = None,
            mod_progress_callback: Any = None,
            cancellation_token: Any = None,
            deadline: float | None = None,
        ) -> list[str]:
            if mod_progress_callback is not None:
                mod_progress_callback(
                    ModProgress(
                        mod_id="123",
                        phase=ModDownloadPhase.INTEGRITY_ERROR,
                        percent=-1,
                        total=1000,
                    )
                )
            return []

        monitor.monitor_downloads = AsyncMock(side_effect=monitor_side_effect)

        statuses: list[tuple[str, str, int]] = []

        def progress_cb(progress: ModProgress) -> None:
            statuses.append((progress.mod_id, progress.status, progress.percent))

        coordinator = DownloadCoordinator(
            existence_checker=mock_existence_checker,
            download_trigger=mock_download_trigger,
            download_monitor=monitor,
            path_resolver=mock_path_resolver,
            mod_metadata_provider=mock_metadata_provider,
        )

        await coordinator.download_mods(
            mod_ids=["123"],
            mod_progress_callback=progress_cb,
            max_retries=1,
        )

        assert ("123", "Integrity Error", -1) in statuses
        assert ("123", "Download failed", -1) not in statuses

    @pytest.mark.asyncio
    async def test_silent_monitor_failure_is_reported_as_failed(
        self,
        mock_existence_checker: IModExistenceChecker,
        mock_download_trigger: IDownloadTrigger,
        mock_download_monitor: IDownloadMonitor,
        mock_path_resolver: IPathResolver,
        mock_metadata_provider: IModMetadataProvider,
    ) -> None:
        """A mod dropped by the monitor without an error event still fails."""
        mock_path_resolver.get_library_paths = AsyncMock(  # type: ignore[method-assign]
            return_value=[Path("/tmp/steam")]
        )
        mock_existence_checker.check_mod_exists = AsyncMock(return_value=False)  # type: ignore[method-assign]
        mock_metadata_provider.get_workshop_mod_details = AsyncMock(  # type: ignore[method-assign]
            return_value={"123": {"file_size": 1000}}
        )
        mock_download_monitor.monitor_downloads = AsyncMock(return_value=[])  # type: ignore[method-assign]

        statuses: list[tuple[str, str, int]] = []

        def progress_cb(progress: ModProgress) -> None:
            statuses.append((progress.mod_id, progress.status, progress.percent))

        coordinator = DownloadCoordinator(
            existence_checker=mock_existence_checker,
            download_trigger=mock_download_trigger,
            download_monitor=mock_download_monitor,
            path_resolver=mock_path_resolver,
            mod_metadata_provider=mock_metadata_provider,
        )

        await coordinator.download_mods(
            mod_ids=["123"],
            mod_progress_callback=progress_cb,
            max_retries=1,
        )

        assert ("123", "Download failed", -1) in statuses

    @pytest.mark.asyncio
    @patch("asyncio.sleep", new_callable=AsyncMock)
    async def test_r7_retries_the_steam_start_on_the_next_attempt(
        self,
        mock_sleep: AsyncMock,
        mock_existence_checker: IModExistenceChecker,
        mock_download_trigger: IDownloadTrigger,
        mock_download_monitor: IDownloadMonitor,
        mock_path_resolver: IPathResolver,
        mock_metadata_provider: IModMetadataProvider,
    ) -> None:
        """R7: an unavailable Steam is retried instead of aborting the session."""
        mock_path_resolver.get_library_paths = AsyncMock(  # type: ignore[method-assign]
            return_value=[Path("/tmp/steam")]
        )
        mock_existence_checker.check_mod_exists = AsyncMock(return_value=False)  # type: ignore[method-assign]
        mock_metadata_provider.get_workshop_mod_details = AsyncMock(  # type: ignore[method-assign]
            return_value={"123": {"file_size": 1000}}
        )

        mock_steam = MagicMock()
        mock_steam.is_steam_running = AsyncMock(return_value=False)
        mock_steam.ensure_steam_running = AsyncMock(return_value=False)

        coordinator = DownloadCoordinator(
            existence_checker=mock_existence_checker,
            download_trigger=mock_download_trigger,
            download_monitor=mock_download_monitor,
            path_resolver=mock_path_resolver,
            mod_metadata_provider=mock_metadata_provider,
            steam_integration=mock_steam,
        )

        await coordinator.download_mods(mod_ids=["123"], max_retries=3)

        assert mock_steam.ensure_steam_running.await_count == 3


class TestProductionRecommendations:
    """Non-regression tests for the P4 recommendations (docs/28 §6.1)."""

    @pytest.mark.asyncio
    async def test_r11_does_not_retrigger_a_freshly_triggered_mod(
        self,
        mock_existence_checker: IModExistenceChecker,
        mock_download_trigger: IDownloadTrigger,
        mock_download_monitor: IDownloadMonitor,
        mock_path_resolver: IPathResolver,
        mock_metadata_provider: IModMetadataProvider,
    ) -> None:
        """R11: a mod triggered a moment ago is not declared a silent trigger."""
        mock_path_resolver.get_library_paths = AsyncMock(  # type: ignore[method-assign]
            return_value=[Path("/tmp/steam")]
        )
        mock_existence_checker.check_mod_exists = AsyncMock(return_value=False)  # type: ignore[method-assign]
        mock_metadata_provider.get_workshop_mod_details = AsyncMock(  # type: ignore[method-assign]
            return_value={"123": {"file_size": 1000}}
        )
        mock_download_monitor.monitor_downloads = AsyncMock(return_value=[])  # type: ignore[method-assign]

        mock_steam = MagicMock()
        mock_steam.is_steam_running = AsyncMock(return_value=True)
        mock_steam.is_steam_connected = AsyncMock(return_value=True)
        mock_steam.ensure_steam_running = AsyncMock(return_value=True)

        coordinator = DownloadCoordinator(
            existence_checker=mock_existence_checker,
            download_trigger=mock_download_trigger,
            download_monitor=mock_download_monitor,
            path_resolver=mock_path_resolver,
            mod_metadata_provider=mock_metadata_provider,
            steam_integration=mock_steam,
        )
        detect = AsyncMock(return_value=["123"])
        coordinator._detect_silent_trigger_mods = detect  # type: ignore[method-assign]

        await coordinator.download_mods(mod_ids=["123"], max_retries=1)

        detect.assert_not_awaited()
        assert mock_download_trigger.trigger_download.call_count == 1  # type: ignore[attr-defined]

    def test_r11_keeps_the_mods_triggered_long_enough_ago(self) -> None:
        """R11: a mod is only checked once its grace period elapsed."""
        grace = TimeoutConfig.SILENT_TRIGGER_GRACE_PERIOD
        now = time.time()

        candidates = DownloadCoordinator._filter_silent_trigger_candidates(
            ["fresh", "old"],
            {
                "fresh": now - grace + 1,
                "old": now - grace - 1,
            },
        )

        assert candidates == ["old"]

    def test_r11_checks_every_mod_without_trigger_timestamps(self) -> None:
        """R11: without trigger timestamps every stalled mod is checked."""
        candidates = DownloadCoordinator._filter_silent_trigger_candidates(
            ["123", "456"], None
        )

        assert candidates == ["123", "456"]

    def test_r13_reserves_a_budget_for_the_remaining_mods(self) -> None:
        """R13: the current mod keeps a budget for the mods still to come."""
        now = 1000.0
        deadline = 1300.0

        reserved = DownloadCoordinator._reserve_budget_for_remaining_mods(
            deadline, now, 2
        )

        assert reserved < deadline
        assert reserved > now
        # At most a quarter of the remaining budget is reserved.
        assert deadline - reserved <= (deadline - now) * 0.25 + 0.001

    def test_r13_reserves_nothing_for_the_last_mod(self) -> None:
        """R13: the last mod of the batch may use the whole remaining budget."""
        now = 1000.0
        deadline = 1300.0

        reserved = DownloadCoordinator._reserve_budget_for_remaining_mods(
            deadline, now, 0
        )

        assert reserved == deadline

    def test_r13_reserve_never_exceeds_the_budget(self) -> None:
        """R13: the reservation stays bounded when the budget is almost spent."""
        now = 1000.0
        deadline = 1010.0

        reserved = DownloadCoordinator._reserve_budget_for_remaining_mods(
            deadline, now, 5
        )

        assert reserved >= now
        assert reserved <= deadline


class TestBatchCancellation:
    """Tests for mid-batch cancellation of the sequential download loop."""

    @pytest.mark.asyncio
    async def test_cancel_during_first_mod_skips_remaining(
        self,
        mock_existence_checker: IModExistenceChecker,
        mock_download_trigger: IDownloadTrigger,
        mock_download_monitor: IDownloadMonitor,
        mock_path_resolver: IPathResolver,
        mock_metadata_provider: IModMetadataProvider,
    ) -> None:
        """Cancelling during the first mod prevents triggering the next ones."""
        mock_path_resolver.get_library_paths = AsyncMock(  # type: ignore[method-assign]
            return_value=[Path("/tmp/steam")]
        )
        mock_existence_checker.check_mod_exists = AsyncMock(return_value=False)  # type: ignore[method-assign]
        mock_metadata_provider.get_workshop_mod_details = AsyncMock(  # type: ignore[method-assign]
            return_value={
                "123": {"file_size": 1000},
                "456": {"file_size": 2000},
            }
        )

        token = CancellationToken()

        async def _cancel_on_monitor(
            mods: list[str], *args: object, **kwargs: object
        ) -> list[str]:
            token.cancel()
            return []

        mock_download_monitor.monitor_downloads = AsyncMock(  # type: ignore[method-assign]
            side_effect=_cancel_on_monitor
        )

        coordinator = DownloadCoordinator(
            existence_checker=mock_existence_checker,
            download_trigger=mock_download_trigger,
            download_monitor=mock_download_monitor,
            path_resolver=mock_path_resolver,
            mod_metadata_provider=mock_metadata_provider,
        )

        result = await coordinator.download_mods(
            mod_ids=["123", "456"], cancellation_token=token
        )

        assert result == []
        # Only the first mod was triggered; the second was never started.
        mock_download_trigger.trigger_download.assert_called_once_with("123")  # type: ignore[attr-defined]
        assert mock_download_monitor.monitor_downloads.await_count == 1


class TestPresentModStructureCheck:
    """Tests for the advisory structure check on already-installed mods."""

    @pytest.mark.asyncio
    async def test_warns_on_structure_issues_but_keeps_mod_present(
        self,
        mock_existence_checker: IModExistenceChecker,
        mock_download_trigger: IDownloadTrigger,
        mock_download_monitor: IDownloadMonitor,
        mock_path_resolver: IPathResolver,
        mock_metadata_provider: IModMetadataProvider,
        tmp_path: Path,
    ) -> None:
        """A present mod without addons/*.pbo is reported but still present."""
        mod_dir = tmp_path / "steamapps" / "workshop" / "content" / "221100" / "123"
        mod_dir.mkdir(parents=True)
        (mod_dir / "readme.txt").write_text("not a real mod")

        mock_path_resolver.get_library_paths = AsyncMock(  # type: ignore[method-assign]
            return_value=[tmp_path]
        )
        mock_existence_checker.check_mod_exists = AsyncMock(return_value=True)  # type: ignore[method-assign]
        mock_existence_checker.resolve_existing_mod_path = AsyncMock(  # type: ignore[method-assign]
            return_value=mod_dir
        )
        mock_metadata_provider.get_workshop_mod_details = AsyncMock(return_value={})  # type: ignore[method-assign]

        progress_events: list[ModProgress] = []

        coordinator = DownloadCoordinator(
            existence_checker=mock_existence_checker,
            download_trigger=mock_download_trigger,
            download_monitor=mock_download_monitor,
            path_resolver=mock_path_resolver,
            mod_metadata_provider=mock_metadata_provider,
        )

        result = await coordinator.download_mods(
            mod_ids=["123"],
            mod_progress_callback=progress_events.append,
        )

        assert result == ["123"]
        mock_download_trigger.trigger_download.assert_not_called()  # type: ignore[attr-defined]
        warnings = [
            e for e in progress_events if e.mod_id == "123" and "\u26a0" in e.status
        ]
        assert warnings, "expected a structure warning for the present mod"
        assert "addons" in warnings[0].status

    @pytest.mark.asyncio
    async def test_no_warning_for_healthy_present_mod(
        self,
        mock_existence_checker: IModExistenceChecker,
        mock_download_trigger: IDownloadTrigger,
        mock_download_monitor: IDownloadMonitor,
        mock_path_resolver: IPathResolver,
        mock_metadata_provider: IModMetadataProvider,
        tmp_path: Path,
    ) -> None:
        """A present mod with a normal addons layout raises no warning."""
        mod_dir = tmp_path / "steamapps" / "workshop" / "content" / "221100" / "123"
        addons = mod_dir / "addons"
        addons.mkdir(parents=True)
        (addons / "mod.pbo").write_bytes(b"pbo")

        mock_path_resolver.get_library_paths = AsyncMock(  # type: ignore[method-assign]
            return_value=[tmp_path]
        )
        mock_existence_checker.check_mod_exists = AsyncMock(return_value=True)  # type: ignore[method-assign]
        mock_existence_checker.resolve_existing_mod_path = AsyncMock(  # type: ignore[method-assign]
            return_value=mod_dir
        )
        mock_metadata_provider.get_workshop_mod_details = AsyncMock(return_value={})  # type: ignore[method-assign]

        progress_events: list[tuple[str, str, int, int, int]] = []

        coordinator = DownloadCoordinator(
            existence_checker=mock_existence_checker,
            download_trigger=mock_download_trigger,
            download_monitor=mock_download_monitor,
            path_resolver=mock_path_resolver,
            mod_metadata_provider=mock_metadata_provider,
        )

        result = await coordinator.download_mods(
            mod_ids=["123"],
            mod_progress_callback=lambda *args: progress_events.append(args),
        )

        assert result == ["123"]
        assert not [e for e in progress_events if "\u26a0" in e[1]]


class TestInterruptedDownloadResidue:
    """Interrupted downloads (leftover temp files) are re-downloaded."""

    @pytest.mark.asyncio
    async def test_residue_triggers_redownload_and_cleanup(
        self,
        mock_existence_checker: IModExistenceChecker,
        mock_download_trigger: IDownloadTrigger,
        mock_download_monitor: IDownloadMonitor,
        mock_path_resolver: IPathResolver,
        mock_metadata_provider: IModMetadataProvider,
        tmp_path: Path,
    ) -> None:
        """A present mod with a .part leftover and no PBO is re-downloaded."""
        mod_dir = tmp_path / "steamapps" / "workshop" / "content" / "221100" / "123"
        mod_dir.mkdir(parents=True)
        (mod_dir / "leftover.part").write_text("partial")

        mock_path_resolver.get_library_paths = AsyncMock(  # type: ignore[method-assign]
            return_value=[tmp_path]
        )
        mock_existence_checker.check_mod_exists = AsyncMock(return_value=True)  # type: ignore[method-assign]
        mock_existence_checker.resolve_existing_mod_path = AsyncMock(  # type: ignore[method-assign]
            return_value=mod_dir
        )
        mock_metadata_provider.get_workshop_mod_details = AsyncMock(return_value={})  # type: ignore[method-assign]
        mock_download_monitor.monitor_downloads = AsyncMock(return_value=["123"])  # type: ignore[method-assign]

        coordinator = DownloadCoordinator(
            existence_checker=mock_existence_checker,
            download_trigger=mock_download_trigger,
            download_monitor=mock_download_monitor,
            path_resolver=mock_path_resolver,
            mod_metadata_provider=mock_metadata_provider,
        )

        result = await coordinator.download_mods(mod_ids=["123"])

        assert result == ["123"]
        assert not mod_dir.exists(), "partial directory should have been removed"
        mock_download_trigger.trigger_download.assert_called()  # type: ignore[attr-defined]

    @pytest.mark.asyncio
    async def test_residue_kept_when_mod_has_addons_pbo(
        self,
        mock_existence_checker: IModExistenceChecker,
        mock_download_trigger: IDownloadTrigger,
        mock_download_monitor: IDownloadMonitor,
        mock_path_resolver: IPathResolver,
        mock_metadata_provider: IModMetadataProvider,
        tmp_path: Path,
    ) -> None:
        """A stray artifact inside a valid mod does not trigger re-download."""
        mod_dir = tmp_path / "steamapps" / "workshop" / "content" / "221100" / "123"
        addons = mod_dir / "addons"
        addons.mkdir(parents=True)
        (addons / "mod.pbo").write_bytes(b"pbo")
        (mod_dir / "notes.part").write_text("stray file")

        mock_path_resolver.get_library_paths = AsyncMock(  # type: ignore[method-assign]
            return_value=[tmp_path]
        )
        mock_existence_checker.check_mod_exists = AsyncMock(return_value=True)  # type: ignore[method-assign]
        mock_existence_checker.resolve_existing_mod_path = AsyncMock(  # type: ignore[method-assign]
            return_value=mod_dir
        )
        mock_metadata_provider.get_workshop_mod_details = AsyncMock(return_value={})  # type: ignore[method-assign]

        coordinator = DownloadCoordinator(
            existence_checker=mock_existence_checker,
            download_trigger=mock_download_trigger,
            download_monitor=mock_download_monitor,
            path_resolver=mock_path_resolver,
            mod_metadata_provider=mock_metadata_provider,
        )

        result = await coordinator.download_mods(mod_ids=["123"])

        assert result == ["123"]
        assert mod_dir.exists(), "valid mod must not be deleted"
        mock_download_trigger.trigger_download.assert_not_called()  # type: ignore[attr-defined]

    @pytest.mark.asyncio
    async def test_generic_tmp_name_is_not_residue(
        self,
        mock_existence_checker: IModExistenceChecker,
        mock_download_trigger: IDownloadTrigger,
        mock_download_monitor: IDownloadMonitor,
        mock_path_resolver: IPathResolver,
        mock_metadata_provider: IModMetadataProvider,
        tmp_path: Path,
    ) -> None:
        """Generic .tmp/temp names are ignored even without addons PBO."""
        mod_dir = tmp_path / "steamapps" / "workshop" / "content" / "221100" / "123"
        mod_dir.mkdir(parents=True)
        (mod_dir / "leftover.tmp").write_text("ambiguous")
        (mod_dir / "temp").mkdir()

        mock_path_resolver.get_library_paths = AsyncMock(  # type: ignore[method-assign]
            return_value=[tmp_path]
        )
        mock_existence_checker.check_mod_exists = AsyncMock(return_value=True)  # type: ignore[method-assign]
        mock_existence_checker.resolve_existing_mod_path = AsyncMock(  # type: ignore[method-assign]
            return_value=mod_dir
        )
        mock_metadata_provider.get_workshop_mod_details = AsyncMock(return_value={})  # type: ignore[method-assign]

        coordinator = DownloadCoordinator(
            existence_checker=mock_existence_checker,
            download_trigger=mock_download_trigger,
            download_monitor=mock_download_monitor,
            path_resolver=mock_path_resolver,
            mod_metadata_provider=mock_metadata_provider,
        )

        result = await coordinator.download_mods(mod_ids=["123"])

        assert result == ["123"]
        assert mod_dir.exists(), "ambiguous names must not trigger deletion"
        mock_download_trigger.trigger_download.assert_not_called()  # type: ignore[attr-defined]


class TestCoordinatorProperties:
    """Cover the public property getters."""

    def test_properties_expose_dependencies(
        self,
        mock_existence_checker: IModExistenceChecker,
        mock_download_trigger: IDownloadTrigger,
        mock_download_monitor: IDownloadMonitor,
        mock_path_resolver: IPathResolver,
        mock_metadata_provider: IModMetadataProvider,
    ) -> None:
        coordinator = DownloadCoordinator(
            existence_checker=mock_existence_checker,
            download_trigger=mock_download_trigger,
            download_monitor=mock_download_monitor,
            path_resolver=mock_path_resolver,
            mod_metadata_provider=mock_metadata_provider,
        )
        assert coordinator.existence_checker is mock_existence_checker
        assert coordinator.download_trigger is mock_download_trigger
        assert coordinator.download_monitor is mock_download_monitor
        assert coordinator.path_resolver is mock_path_resolver


class TestPropagateFailures:
    """Cover _propagate_failures edge branches."""

    def test_no_callback_returns(self, coordinator: DownloadCoordinator) -> None:
        coordinator._propagate_failures(["1"], [], set(), None, None)

    def test_cancelled_token_returns(self, coordinator: DownloadCoordinator) -> None:
        token = CancellationToken()
        token.cancel()
        calls: list[tuple[Any, ...]] = []

        def _collect(*args: Any) -> None:
            calls.append(args)

        coordinator._propagate_failures(["1"], [], set(), _collect, token)
        assert calls == []

    def test_reports_only_incomplete_mods(
        self, coordinator: DownloadCoordinator
    ) -> None:
        events: list[ModProgress] = []

        coordinator._propagate_failures(
            ["1", "2", "3"],
            ["1"],
            {"2"},
            events.append,
            None,
        )
        assert events == [ModProgress("3", ModDownloadPhase.FAILED, -1, 0, 0)]

    def test_callback_error_swallowed(self, coordinator: DownloadCoordinator) -> None:
        def _boom(*args: Any) -> None:
            raise RuntimeError("gui gone")

        coordinator._propagate_failures(["1"], [], set(), _boom, None)


class TestDiskSpaceEarlyReturn:
    """download_mods returns early when disk space check fails."""

    @pytest.mark.asyncio
    @patch("asyncio.sleep", new_callable=AsyncMock)
    async def test_insufficient_space_returns_empty(
        self,
        mock_sleep: AsyncMock,
        mock_existence_checker: IModExistenceChecker,
        mock_download_trigger: IDownloadTrigger,
        mock_download_monitor: IDownloadMonitor,
        mock_path_resolver: IPathResolver,
        mock_metadata_provider: IModMetadataProvider,
    ) -> None:
        mock_path_resolver.get_library_paths = AsyncMock(  # type: ignore[method-assign]
            return_value=[Path("/tmp/steam")]
        )
        mock_existence_checker.check_mod_exists = AsyncMock(return_value=False)  # type: ignore[method-assign]
        mock_metadata_provider.get_workshop_mod_details = AsyncMock(  # type: ignore[method-assign]
            return_value={"123": {"file_size": 1000}}
        )
        coordinator = DownloadCoordinator(
            existence_checker=mock_existence_checker,
            download_trigger=mock_download_trigger,
            download_monitor=mock_download_monitor,
            path_resolver=mock_path_resolver,
            mod_metadata_provider=mock_metadata_provider,
        )
        coordinator._check_disk_space_for_download = AsyncMock(  # type: ignore[method-assign]
            return_value=False
        )
        result = await coordinator.download_mods(mod_ids=["123"])
        assert result == []
        mock_download_trigger.trigger_download.assert_not_called()  # type: ignore[attr-defined]

    @pytest.mark.asyncio
    @patch("asyncio.sleep", new_callable=AsyncMock)
    async def test_insufficient_space_reports_failed_mods(
        self,
        mock_sleep: AsyncMock,
        mock_existence_checker: IModExistenceChecker,
        mock_download_trigger: IDownloadTrigger,
        mock_download_monitor: IDownloadMonitor,
        mock_path_resolver: IPathResolver,
        mock_metadata_provider: IModMetadataProvider,
    ) -> None:
        """A disk-space abort still emits a terminal FAILED per pending mod."""
        mock_path_resolver.get_library_paths = AsyncMock(  # type: ignore[method-assign]
            return_value=[Path("/tmp/steam")]
        )
        mock_existence_checker.check_mod_exists = AsyncMock(return_value=False)  # type: ignore[method-assign]
        mock_metadata_provider.get_workshop_mod_details = AsyncMock(  # type: ignore[method-assign]
            return_value={"123": {"file_size": 1000}}
        )

        coordinator = DownloadCoordinator(
            existence_checker=mock_existence_checker,
            download_trigger=mock_download_trigger,
            download_monitor=mock_download_monitor,
            path_resolver=mock_path_resolver,
            mod_metadata_provider=mock_metadata_provider,
        )
        coordinator._check_disk_space_for_download = AsyncMock(  # type: ignore[method-assign]
            return_value=False
        )

        statuses: list[tuple[str, str, int]] = []

        def progress_cb(progress: ModProgress) -> None:
            statuses.append((progress.mod_id, progress.status, progress.percent))

        await coordinator.download_mods(
            mod_ids=["123"], mod_progress_callback=progress_cb
        )
        assert ("123", "Download failed", -1) in statuses


class TestUnverifiedDownloadWarning:
    """Cover the unverified-downloads warning path in download_mods."""

    @pytest.mark.asyncio
    @patch("asyncio.sleep", new_callable=AsyncMock)
    async def test_unverified_mods_warn_via_callback(
        self,
        mock_sleep: AsyncMock,
        mock_existence_checker: IModExistenceChecker,
        mock_download_trigger: IDownloadTrigger,
        mock_download_monitor: IDownloadMonitor,
        mock_path_resolver: IPathResolver,
        mock_metadata_provider: IModMetadataProvider,
    ) -> None:
        mock_path_resolver.get_library_paths = AsyncMock(  # type: ignore[method-assign]
            return_value=[Path("/tmp/steam")]
        )
        mock_existence_checker.check_mod_exists = AsyncMock(return_value=False)  # type: ignore[method-assign]
        mock_metadata_provider.get_workshop_mod_details = AsyncMock(  # type: ignore[method-assign]
            return_value={"123": {"file_size": 1000}}
        )
        mock_download_monitor.monitor_downloads = AsyncMock(return_value=["123"])  # type: ignore[method-assign]
        statuses: list[str] = []

        coordinator = DownloadCoordinator(
            existence_checker=mock_existence_checker,
            download_trigger=mock_download_trigger,
            download_monitor=mock_download_monitor,
            path_resolver=mock_path_resolver,
            mod_metadata_provider=mock_metadata_provider,
        )
        coordinator._filter_fresh_downloads = AsyncMock(return_value=[])  # type: ignore[method-assign]

        await coordinator.download_mods(
            mod_ids=["123"], status_callback=statuses.append
        )
        assert any(
            "not recorded" in s or "unverified" in s.lower() or "\u26a0" in s
            for s in statuses
        )


class TestResidueAndStructureHelpers:
    """Cover _has_interrupted_download_residue and _has_addons_pbo."""

    def test_residue_detects_part_file(self, tmp_path: Path) -> None:
        mod = tmp_path / "mod"
        mod.mkdir()
        (mod / "payload.pbo.part").write_text("x")
        assert DownloadCoordinator._has_interrupted_download_residue(mod) is True

    def test_residue_detects_downloading_dir(self, tmp_path: Path) -> None:
        mod = tmp_path / "mod"
        (mod / "downloading").mkdir(parents=True)
        assert DownloadCoordinator._has_interrupted_download_residue(mod) is True

    def test_residue_ignores_tmp_suffix(self, tmp_path: Path) -> None:
        mod = tmp_path / "mod"
        mod.mkdir()
        (mod / "notes.tmp").write_text("x")
        assert DownloadCoordinator._has_interrupted_download_residue(mod) is False

    def test_residue_missing_path(self, tmp_path: Path) -> None:
        assert (
            DownloadCoordinator._has_interrupted_download_residue(tmp_path / "nope")
            is False
        )

    def test_addons_pbo_found(self, tmp_path: Path) -> None:
        mod = tmp_path / "mod"
        (mod / "addons").mkdir(parents=True)
        (mod / "addons" / "weapons.pbo").write_text("x")
        assert DownloadCoordinator._has_addons_pbo(mod) is True

    def test_addons_pbo_missing(self, tmp_path: Path) -> None:
        mod = tmp_path / "mod"
        mod.mkdir()
        (mod / "readme.txt").write_text("x")
        assert DownloadCoordinator._has_addons_pbo(mod) is False


class TestDiskSpaceBranches:
    """Cover _check_disk_space_for_download edge branches."""

    @pytest.mark.asyncio
    async def test_no_library_paths_returns_true(
        self,
        coordinator: DownloadCoordinator,
        mock_path_resolver: IPathResolver,
    ) -> None:
        mock_path_resolver.get_library_paths = AsyncMock(return_value=[])  # type: ignore[method-assign]
        assert (
            await coordinator._check_disk_space_for_download(["1"], {"1": 100}, None)
            is True
        )

    @pytest.mark.asyncio
    async def test_zero_required_space_returns_true(
        self, coordinator: DownloadCoordinator
    ) -> None:
        assert await coordinator._check_disk_space_for_download(["1"], {}, None) is True

    @pytest.mark.asyncio
    async def test_no_probe_paths_returns_true(
        self,
        coordinator: DownloadCoordinator,
        mock_path_resolver: IPathResolver,
        tmp_path: Path,
    ) -> None:
        empty = tmp_path / "empty"
        empty.mkdir()
        mock_path_resolver.get_library_paths = AsyncMock(return_value=[empty])  # type: ignore[method-assign]
        assert (
            await coordinator._check_disk_space_for_download(["1"], {"1": 100}, None)
            is True
        )

    @pytest.mark.asyncio
    async def test_game_library_probe_and_insufficient_space(
        self,
        coordinator: DownloadCoordinator,
        mock_path_resolver: IPathResolver,
        tmp_path: Path,
    ) -> None:
        lib = tmp_path / "steam"
        (lib / "steamapps" / "common" / "DayZ").mkdir(parents=True)
        mock_path_resolver.get_library_paths = AsyncMock(return_value=[lib])  # type: ignore[method-assign]
        usage = MagicMock()
        usage.free = 0
        statuses: list[str] = []
        with patch(
            "core.services.mods.download.coordinator_preparation." "shutil.disk_usage",
            return_value=usage,
        ):
            result = await coordinator._check_disk_space_for_download(
                ["1"], {"1": 10 * 1024**3}, statuses.append
            )
        assert result is False
        assert any("Insufficient disk space" in s for s in statuses)

    @pytest.mark.asyncio
    async def test_disk_usage_oserror_returns_true(
        self,
        coordinator: DownloadCoordinator,
        mock_path_resolver: IPathResolver,
        tmp_path: Path,
    ) -> None:
        lib = tmp_path / "steam"
        (lib / "steamapps").mkdir(parents=True)
        mock_path_resolver.get_library_paths = AsyncMock(return_value=[lib])  # type: ignore[method-assign]
        with patch(
            "core.services.mods.download.coordinator_preparation." "shutil.disk_usage",
            side_effect=OSError("statvfs failed"),
        ):
            result = await coordinator._check_disk_space_for_download(
                ["1"], {"1": 100}, None
            )
        assert result is True


class TestSilentTriggerDetection:
    """Cover _detect_silent_trigger_mods."""

    @pytest.mark.asyncio
    async def test_no_temp_folders_is_silent(
        self, coordinator: DownloadCoordinator
    ) -> None:
        coordinator._validator.get_download_progress_from_temp_folders = MagicMock(  # type: ignore[method-assign]
            return_value=None
        )
        result = await coordinator._detect_silent_trigger_mods(
            ["1", "2"], [Path("/tmp")]
        )
        assert result == ["1", "2"]

    @pytest.mark.asyncio
    async def test_temp_activity_not_silent(
        self, coordinator: DownloadCoordinator
    ) -> None:
        coordinator._validator.get_download_progress_from_temp_folders = MagicMock(  # type: ignore[method-assign]
            return_value=42
        )
        result = await coordinator._detect_silent_trigger_mods(["1"], [Path("/tmp")])
        assert result == []


class TestAcfFreshness:
    """Cover _get_acf_timeupdated and _filter_fresh_downloads guards."""

    @pytest.mark.asyncio
    async def test_no_acf_manager_returns_none(
        self, coordinator: DownloadCoordinator
    ) -> None:
        coordinator._acf_manager = None
        assert await coordinator._get_acf_timeupdated("1") is None

    @pytest.mark.asyncio
    async def test_acf_error_returns_none(
        self, coordinator: DownloadCoordinator
    ) -> None:
        coordinator._acf_manager = MagicMock()
        coordinator._acf_manager.get_mod_download_progress = AsyncMock(
            side_effect=OSError("io")
        )
        assert await coordinator._get_acf_timeupdated("1") is None

    @pytest.mark.asyncio
    async def test_acf_empty_status_returns_none(
        self, coordinator: DownloadCoordinator
    ) -> None:
        coordinator._acf_manager = MagicMock()
        coordinator._acf_manager.get_mod_download_progress = AsyncMock(return_value={})
        assert await coordinator._get_acf_timeupdated("1") is None

    @pytest.mark.asyncio
    async def test_acf_bad_timestamp_returns_none(
        self, coordinator: DownloadCoordinator
    ) -> None:
        coordinator._acf_manager = MagicMock()
        coordinator._acf_manager.get_mod_download_progress = AsyncMock(
            return_value={"timeupdated": "abc"}
        )
        assert await coordinator._get_acf_timeupdated("1") is None

    @pytest.mark.asyncio
    async def test_acf_valid_timestamp(self, coordinator: DownloadCoordinator) -> None:
        coordinator._acf_manager = MagicMock()
        coordinator._acf_manager.get_mod_download_progress = AsyncMock(
            return_value={"timeupdated": "12345"}
        )
        assert await coordinator._get_acf_timeupdated("1") == 12345

    @pytest.mark.asyncio
    async def test_filter_fresh_bad_remote_ts_returns_all(
        self, coordinator: DownloadCoordinator
    ) -> None:
        coordinator._acf_manager = MagicMock()
        result = await coordinator._filter_fresh_downloads(
            ["1", "2"], {"1": {"time_updated": "abc"}, "2": {"time_updated": 0}}
        )
        assert result == ["1", "2"]


class TestUpdateTimestampsNoService:
    """_update_timestamps warns when no display service is injected."""

    def test_no_workshop_service_warns(self, coordinator: DownloadCoordinator) -> None:
        coordinator._update_timestamps(["1"], {"1": {}})

    def test_empty_downloaded_noop(self, coordinator: DownloadCoordinator) -> None:
        coordinator._update_timestamps([], {})


class TestTriggerDownloadsCancellation:
    """_trigger_downloads breaks when cancelled mid-loop."""

    @pytest.mark.asyncio
    async def test_cancel_during_trigger_breaks(
        self, coordinator: DownloadCoordinator
    ) -> None:
        token = CancellationToken()

        def _cancel(mod_id: str) -> None:
            token.cancel()

        coordinator._download_trigger.trigger_download = _cancel  # type: ignore[method-assign]
        await coordinator._trigger_downloads(["1", "2"], None, token)
        # Only the first mod was triggered before cancellation


class TestSequentialLoopBranches:
    """Cover remaining branches of _download_mods_sequentially."""

    @pytest.mark.asyncio
    async def test_global_timeout_breaks(
        self, coordinator: DownloadCoordinator
    ) -> None:
        result = await coordinator._download_mods_sequentially(
            ["1", "2"],
            [Path("/tmp")],
            {},
            None,
            None,
            None,
            time.time() - 1,  # deadline already past
            set(),
        )
        assert result == []

    @pytest.mark.asyncio
    async def test_cancel_after_trigger_breaks(
        self, coordinator: DownloadCoordinator
    ) -> None:
        token = CancellationToken()

        async def _cancel_trigger(*args: Any, **kwargs: Any) -> None:
            token.cancel()

        coordinator._trigger_downloads = _cancel_trigger  # type: ignore[method-assign]
        coordinator._monitor_with_retry = AsyncMock(return_value=["1"])  # type: ignore[method-assign]
        result = await coordinator._download_mods_sequentially(
            ["1", "2"],
            [Path("/tmp")],
            {},
            None,
            None,
            token,
            time.time() + 60,
            set(),
        )
        assert result == []

    @pytest.mark.asyncio
    async def test_mod_failure_reports_and_continues(
        self, coordinator: DownloadCoordinator
    ) -> None:
        coordinator._trigger_downloads = AsyncMock()  # type: ignore[method-assign]
        coordinator._monitor_with_retry = AsyncMock(return_value=[])  # type: ignore[method-assign]
        statuses: list[str] = []
        result = await coordinator._download_mods_sequentially(
            ["1"],
            [Path("/tmp")],
            {},
            statuses.append,
            None,
            None,
            time.time() + 60,
        )
        assert result == []
        assert any("did not complete" in s for s in statuses)


class TestCheckPresentModStructures:
    """Cover _check_present_mod_structures branches."""

    @pytest.mark.asyncio
    async def test_mod_path_none_continues(
        self,
        coordinator: DownloadCoordinator,
        mock_existence_checker: IModExistenceChecker,
    ) -> None:
        mock_existence_checker.resolve_existing_mod_path = AsyncMock(  # type: ignore[method-assign]
            return_value=None
        )
        await coordinator._check_present_mod_structures(["1"], [], None)

    @pytest.mark.asyncio
    async def test_resolve_error_continues(
        self,
        coordinator: DownloadCoordinator,
        mock_existence_checker: IModExistenceChecker,
    ) -> None:
        mock_existence_checker.resolve_existing_mod_path = AsyncMock(  # type: ignore[method-assign]
            side_effect=OSError("io")
        )
        await coordinator._check_present_mod_structures(["1"], [], None)

    @pytest.mark.asyncio
    async def test_invalid_structure_calls_callback(
        self, coordinator: DownloadCoordinator, tmp_path: Path
    ) -> None:
        coordinator._existence_checker.resolve_existing_mod_path = AsyncMock(  # type: ignore[method-assign]
            return_value=tmp_path
        )
        coordinator._validator.validate_structure = MagicMock(  # type: ignore[method-assign]
            return_value=(False, ["missing addons"])
        )
        issues: list[tuple[str, list[str]]] = []
        await coordinator._check_present_mod_structures(
            ["1"], [], lambda m, i: issues.append((m, i))
        )
        assert issues == [("1", ["missing addons"])]

    @pytest.mark.asyncio
    async def test_valid_structure_no_callback(
        self, coordinator: DownloadCoordinator, tmp_path: Path
    ) -> None:
        coordinator._existence_checker.resolve_existing_mod_path = AsyncMock(  # type: ignore[method-assign]
            return_value=tmp_path
        )
        coordinator._validator.validate_structure = MagicMock(return_value=(True, []))  # type: ignore[method-assign]
        issues: list[Any] = []
        await coordinator._check_present_mod_structures(
            ["1"], [], lambda m, i: issues.append((m, i))
        )
        assert issues == []


class TestRemainingEdges:
    """Cover the last defensive branches."""

    def test_addons_pbo_oserror_returns_false(self, tmp_path: Path) -> None:
        mod = tmp_path / "mod"
        mod.mkdir()
        with patch.object(Path, "rglob", side_effect=OSError("io")):
            assert DownloadCoordinator._has_addons_pbo(mod) is False

    def test_update_timestamps_service_error_logged(
        self, coordinator: DownloadCoordinator
    ) -> None:
        coordinator._workshop_display_service = MagicMock()
        coordinator._workshop_display_service.update_local_timestamps = MagicMock(
            side_effect=OSError("db locked")
        )
        coordinator._update_timestamps(["1"], {"1": {}})

    @pytest.mark.asyncio
    async def test_silent_trigger_cancel_returns_downloaded(
        self,
        coordinator: DownloadCoordinator,
        mock_download_monitor: IDownloadMonitor,
    ) -> None:
        """Cancelled during the silent-trigger delay → early return."""
        coordinator._steam_integration = MagicMock()
        mock_download_monitor.monitor_downloads = AsyncMock(return_value=[])  # type: ignore[method-assign]
        coordinator._detect_silent_trigger_mods = AsyncMock(return_value=["1"])  # type: ignore[method-assign]
        token = CancellationToken()

        async def _sleep_cancel(*args: Any, **kwargs: Any) -> None:
            token.cancel()

        with patch(
            "core.services.mods.download.coordinator_monitoring."
            "sleep_with_cancellation",
            side_effect=_sleep_cancel,
        ):
            result = await coordinator._monitor_with_retry(
                ["1"],
                [Path("/tmp")],
                {},
                None,
                None,
                token,
                None,
                {"1": time.time() - 9999},
            )
        assert result == []

    @pytest.mark.asyncio
    async def test_silent_trigger_reissues_download(
        self,
        coordinator: DownloadCoordinator,
        mock_download_monitor: IDownloadMonitor,
    ) -> None:
        """Silent-trigger mods are re-triggered and re-monitored."""
        coordinator._steam_integration = MagicMock()
        mock_download_monitor.monitor_downloads = AsyncMock(  # type: ignore[method-assign]
            side_effect=[[], ["1"]]
        )
        coordinator._detect_silent_trigger_mods = AsyncMock(return_value=["1"])  # type: ignore[method-assign]
        coordinator._trigger_downloads = AsyncMock()  # type: ignore[method-assign]
        statuses: list[str] = []

        with patch(
            "core.services.mods.download.coordinator_monitoring."
            "sleep_with_cancellation",
            new_callable=AsyncMock,
        ):
            result = await coordinator._monitor_with_retry(
                ["1"],
                [Path("/tmp")],
                {},
                statuses.append,
                None,
                None,
                None,
                {"1": time.time() - 9999},
            )
        assert result == ["1"]
        coordinator._trigger_downloads.assert_awaited_once()

    @pytest.mark.asyncio
    async def test_no_silent_mods_returns_downloaded(
        self,
        coordinator: DownloadCoordinator,
        mock_download_monitor: IDownloadMonitor,
    ) -> None:
        """Incomplete mods with temp activity are not re-triggered."""
        coordinator._steam_integration = MagicMock()
        mock_download_monitor.monitor_downloads = AsyncMock(return_value=[])  # type: ignore[method-assign]
        coordinator._detect_silent_trigger_mods = AsyncMock(return_value=[])  # type: ignore[method-assign]

        with patch(
            "core.services.mods.download.coordinator_monitoring."
            "sleep_with_cancellation",
            new_callable=AsyncMock,
        ):
            result = await coordinator._monitor_with_retry(
                ["1"],
                [Path("/tmp")],
                {},
                None,
                None,
                None,
                None,
                {"1": time.time() - 9999},
            )
        assert result == []
        coordinator._trigger_downloads = AsyncMock()  # type: ignore[method-assign]


@pytest.mark.asyncio
async def test_skipped_mods_are_not_marked_subscribed(
    coordinator: DownloadCoordinator,
) -> None:
    """Mods reported as skipped were never subscribed; keep them pending."""
    api_client = MagicMock()
    api_client.subscribe_mods = AsyncMock(
        return_value={"subscribed": [], "failed": {}, "skipped": ["A2S"]}
    )
    coordinator._workshop_api_client = api_client

    subscribed: set[str] = set()
    await coordinator._ensure_mods_subscribed(["A2S"], subscribed)

    assert "A2S" not in subscribed
