"""Reentrancy tests for DownloadCoordinator.

Verifies that repeated or concurrent invocations do not crash or corrupt
internal state, and that cancellation mid-flight leaves a coherent result.
"""

from pathlib import Path
from unittest.mock import AsyncMock, MagicMock

import pytest

from core.interfaces.download_interfaces import (
    IDownloadMonitor,
    IDownloadTrigger,
    IModExistenceChecker,
    IPathResolver,
)
from core.interfaces.mod_interfaces import IModMetadataProvider
from core.services.mods.download.download_coordinator import DownloadCoordinator
from core.utils.cancellation import CancellationToken
from tests.mock_factories import make_service_mock


@pytest.fixture
def mock_existence_checker() -> IModExistenceChecker:
    return make_service_mock(
        IModExistenceChecker,
        check_mod_exists=AsyncMock(return_value=False),
    )


@pytest.fixture
def mock_download_trigger() -> IDownloadTrigger:
    return make_service_mock(IDownloadTrigger, trigger_download=MagicMock())


@pytest.fixture
def mock_download_monitor() -> IDownloadMonitor:
    return make_service_mock(
        IDownloadMonitor, monitor_downloads=AsyncMock(return_value=[])
    )


@pytest.fixture
def mock_path_resolver() -> IPathResolver:
    return make_service_mock(
        IPathResolver,
        get_library_paths=AsyncMock(return_value=[]),
        resolve_mod_path=AsyncMock(return_value=None),
    )


@pytest.fixture
def mock_metadata_provider() -> IModMetadataProvider:
    return make_service_mock(IModMetadataProvider, get_workshop_mod_details={})


@pytest.fixture
def coordinator(
    mock_existence_checker: IModExistenceChecker,
    mock_download_trigger: IDownloadTrigger,
    mock_download_monitor: IDownloadMonitor,
    mock_path_resolver: IPathResolver,
    mock_metadata_provider: IModMetadataProvider,
) -> DownloadCoordinator:
    return DownloadCoordinator(
        existence_checker=mock_existence_checker,
        download_trigger=mock_download_trigger,
        download_monitor=mock_download_monitor,
        path_resolver=mock_path_resolver,
        mod_metadata_provider=mock_metadata_provider,
    )


@pytest.mark.asyncio
async def test_repeated_download_does_not_crash(
    coordinator: DownloadCoordinator,
) -> None:
    """Calling download_mods twice in a row returns without error."""
    coordinator._path_resolver.get_library_paths = AsyncMock(return_value=[])  # type: ignore[method-assign]

    first = await coordinator.download_mods(mod_ids=["123"])
    second = await coordinator.download_mods(mod_ids=["123"])

    assert first == []
    assert second == []


@pytest.mark.asyncio
async def test_cancelled_download_returns_list(
    coordinator: DownloadCoordinator,
) -> None:
    """A cancelled token yields a list without exception."""
    token = CancellationToken()
    token.cancel()
    coordinator._path_resolver.get_library_paths = AsyncMock(  # type: ignore[method-assign]
        return_value=[Path("/tmp/steam")]
    )

    result = await coordinator.download_mods(mod_ids=["123"], cancellation_token=token)

    assert isinstance(result, list)


@pytest.mark.asyncio
async def test_partial_failure_then_retry(coordinator: DownloadCoordinator) -> None:
    """A failed first attempt does not poison a subsequent retry."""
    library_paths = [Path("/tmp/steam")]
    coordinator._path_resolver.get_library_paths = AsyncMock(  # type: ignore[method-assign]
        return_value=library_paths
    )
    coordinator._existence_checker.check_mod_exists = AsyncMock(  # type: ignore[method-assign]
        return_value=False
    )
    coordinator.mod_metadata_provider.get_workshop_mod_details = AsyncMock(  # type: ignore[method-assign]
        return_value={"123": {"file_size": 1000}}
    )
    coordinator._download_monitor.monitor_downloads = AsyncMock(  # type: ignore[method-assign]
        return_value=[]
    )
    first = await coordinator.download_mods(mod_ids=["123"])
    assert "123" not in first

    coordinator._download_monitor.monitor_downloads = AsyncMock(  # type: ignore[method-assign]
        return_value=["123"]
    )
    coordinator._existence_checker.check_mod_exists = AsyncMock(  # type: ignore[method-assign]
        side_effect=[False, True]
    )
    second = await coordinator.download_mods(mod_ids=["123"])
    assert isinstance(second, list)
