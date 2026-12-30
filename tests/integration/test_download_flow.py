"""Integration tests for the mod download flow.

These tests exercise the real download coordinator with real (non-mocked)
dependencies on a temporary filesystem, validating the complete flow:
filter → trigger → monitor → timestamps.

Only the Steam download trigger is mocked (no Steam client available in CI).
"""

from pathlib import Path
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from core.services.mods.download.download_coordinator import DownloadCoordinator
from core.services.mods.download.download_helpers import ModExistenceChecker
from core.services.mods.download.download_monitor_service import DownloadMonitorService
from core.types.mod_progress import ModDownloadPhase, ModProgress
from gui.server_browser.server_mods_list_widget.progress_model import (
    DownloadProgressModel,
)


class _TempPathResolver:
    """Path resolver backed by a temporary Steam library."""

    def __init__(self, library: Path) -> None:
        self._library = library

    async def get_library_paths(self) -> list[Path]:
        return [self._library]

    async def resolve_mod_path(
        self, mod_id: str, library_paths: list[Path]
    ) -> Path | None:
        for lib in library_paths:
            path = lib / "steamapps" / "workshop" / "content" / "221100" / mod_id
            if path.exists():
                return path
        # Return the path where Steam would create it (for monitoring)
        if library_paths:
            return (
                library_paths[0]
                / "steamapps"
                / "workshop"
                / "content"
                / "221100"
                / mod_id
            )
        return None


def _build_steam_library(tmp_path: Path) -> Path:
    """Create a minimal Steam library layout on disk."""
    lib = tmp_path / "steam_library"
    content = lib / "steamapps" / "workshop" / "content" / "221100"
    content.mkdir(parents=True, exist_ok=True)
    return lib


@pytest.fixture
def steam_library(tmp_path: Path) -> Path:
    """Provide a temporary Steam library."""
    return _build_steam_library(tmp_path)


class TestDownloadFlowIntegration:
    """End-to-end tests with real filesystem dependencies."""

    @pytest.mark.asyncio
    async def test_all_mods_already_installed(self, steam_library: Path) -> None:
        """When every mod is already on disk, nothing is downloaded."""
        mod_dir = (
            steam_library / "steamapps" / "workshop" / "content" / "221100" / "111"
        )
        mod_dir.mkdir(parents=True, exist_ok=True)
        (mod_dir / "mod.pbo").write_bytes(b"data" * 100)

        checker = ModExistenceChecker()
        resolver = _TempPathResolver(steam_library)
        monitor = DownloadMonitorService(
            checker, resolver, timeout=5.0, acf_manager=None
        )
        trigger = MagicMock()
        trigger.trigger_download = MagicMock()
        metadata = MagicMock()
        metadata.get_workshop_mod_details = AsyncMock(
            return_value={"111": {"file_size": 400, "time_updated": 1000}}
        )
        display = MagicMock()

        coordinator = DownloadCoordinator(
            existence_checker=checker,
            download_trigger=trigger,
            download_monitor=monitor,
            path_resolver=resolver,
            mod_metadata_provider=metadata,
            workshop_display_service=display,
        )

        result = await coordinator.download_mods(mod_ids=["111"])

        assert result == ["111"]
        trigger.trigger_download.assert_not_called()
        display.update_local_timestamps.assert_not_called()

    @pytest.mark.asyncio
    async def test_sequential_order_with_two_mods(self, steam_library: Path) -> None:
        """Two mods are downloaded one after the other, in order."""
        checker = ModExistenceChecker()
        resolver = _TempPathResolver(steam_library)
        monitor = DownloadMonitorService(
            checker, resolver, timeout=5.0, acf_manager=None
        )
        trigger = MagicMock()
        calls: list[str] = []

        def trigger_side_effect(mod_id: str) -> None:
            calls.append(f"trigger:{mod_id}")
            mod_dir = (
                steam_library / "steamapps" / "workshop" / "content" / "221100" / mod_id
            )
            mod_dir.mkdir(parents=True, exist_ok=True)
            (mod_dir / "mod.pbo").write_bytes(b"data" * 25)

        trigger.trigger_download = MagicMock(side_effect=trigger_side_effect)

        async def monitor_side_effect(
            mod_ids: list[str], *args: object, **kwargs: object
        ) -> list[str]:
            calls.append(f"monitor:{','.join(mod_ids)}")
            return list(mod_ids)

        monitor.monitor_downloads = AsyncMock(  # type: ignore[method-assign]
            side_effect=monitor_side_effect
        )

        metadata = MagicMock()
        metadata.get_workshop_mod_details = AsyncMock(
            return_value={
                "111": {"file_size": 100, "time_updated": 10},
                "222": {"file_size": 100, "time_updated": 20},
            }
        )
        display = MagicMock()

        coordinator = DownloadCoordinator(
            existence_checker=checker,
            download_trigger=trigger,
            download_monitor=monitor,
            path_resolver=resolver,
            mod_metadata_provider=metadata,
            workshop_display_service=display,
        )

        result = await coordinator.download_mods(mod_ids=["111", "222"], max_retries=1)

        assert result == ["111", "222"]
        assert calls == ["trigger:111", "monitor:111", "trigger:222", "monitor:222"]
        display.update_local_timestamps.assert_called_once()

    @pytest.mark.asyncio
    async def test_timestamps_written_after_download(self, steam_library: Path) -> None:
        """Timestamps are written for successfully downloaded mods."""
        checker = ModExistenceChecker()
        resolver = _TempPathResolver(steam_library)
        monitor = DownloadMonitorService(
            checker, resolver, timeout=5.0, acf_manager=None
        )
        trigger = MagicMock()

        def trigger_side_effect(mod_id: str) -> None:
            mod_dir = (
                steam_library / "steamapps" / "workshop" / "content" / "221100" / mod_id
            )
            mod_dir.mkdir(parents=True, exist_ok=True)
            (mod_dir / "mod.pbo").write_bytes(b"data" * 25)

        trigger.trigger_download = MagicMock(side_effect=trigger_side_effect)

        async def monitor_side_effect(
            mod_ids: list[str], *args: object, **kwargs: object
        ) -> list[str]:
            return list(mod_ids)

        monitor.monitor_downloads = AsyncMock(  # type: ignore[method-assign]
            side_effect=monitor_side_effect
        )

        metadata = MagicMock()
        metadata.get_workshop_mod_details = AsyncMock(
            return_value={"999": {"file_size": 100, "time_updated": 42}}
        )
        display = MagicMock()

        coordinator = DownloadCoordinator(
            existence_checker=checker,
            download_trigger=trigger,
            download_monitor=monitor,
            path_resolver=resolver,
            mod_metadata_provider=metadata,
            workshop_display_service=display,
        )

        result = await coordinator.download_mods(mod_ids=["999"], max_retries=1)

        assert result == ["999"]
        display.update_local_timestamps.assert_called_once_with(
            ["999"], {"999": {"file_size": 100, "time_updated": 42}}
        )

    @pytest.mark.asyncio
    async def test_failed_download_does_not_update_timestamps(
        self, steam_library: Path
    ) -> None:
        """Retry failure path: when nothing downloads, no timestamps are recorded.

        Exercises the retry-loop orchestration of ``DownloadCoordinator``
        (historically ~14% covered) with leaf services stubbed so the test stays
        deterministic and free of real sleeps or network/disk I/O.
        """
        checker = ModExistenceChecker()
        resolver = _TempPathResolver(steam_library)
        monitor = MagicMock()
        monitor.monitor_downloads = AsyncMock(return_value=[])
        trigger = MagicMock()
        trigger.trigger_download = MagicMock()
        metadata = MagicMock()
        metadata.get_workshop_mod_details = AsyncMock(
            return_value={"111": {"file_size": 100, "time_updated": 1}}
        )
        display = MagicMock()
        progress = MagicMock()

        coordinator = DownloadCoordinator(
            existence_checker=checker,
            download_trigger=trigger,
            download_monitor=monitor,
            path_resolver=resolver,
            mod_metadata_provider=metadata,
            workshop_display_service=display,
        )

        with (
            patch(
                "core.services.mods.download.download_coordinator."
                "sleep_with_cancellation",
                new_callable=AsyncMock,
            ),
            patch.object(
                DownloadCoordinator,
                "_prepare_attempt",
                new_callable=AsyncMock,
                return_value=(["111"], [], {"111": 100}),
            ),
            patch.object(
                DownloadCoordinator,
                "_download_mods_sequentially",
                new_callable=AsyncMock,
                return_value=[],
            ),
            patch.object(
                DownloadCoordinator,
                "_check_disk_space_for_download",
                new_callable=AsyncMock,
                return_value=True,
            ),
            patch.object(
                DownloadCoordinator,
                "_ensure_steam_running_for_downloads",
                new_callable=AsyncMock,
            ),
        ):
            result = await coordinator.download_mods(
                mod_ids=["111"], max_retries=2, mod_progress_callback=progress
            )

        assert result == []
        # No mod completed -> timestamps must not be recorded.
        display.update_local_timestamps.assert_not_called()
        # Each requested mod is reported as failed to the progress callback.
        progress.assert_any_call(ModProgress("111", ModDownloadPhase.FAILED, -1, 0, 0))

    @pytest.mark.asyncio
    async def test_typed_progress_flows_monitor_to_gui_model(
        self, steam_library: Path
    ) -> None:
        """Weld test: real monitor → coordinator → ModProgress → GUI model.

        Every event reaching the consumer is a typed ``ModProgress`` and the
        GUI-side ``DownloadProgressModel`` ends at 100% for the completed
        mod, mirroring what ``ProgressHandlers`` records per emission.
        """
        mod_id = "777"
        checker = ModExistenceChecker()
        resolver = _TempPathResolver(steam_library)
        monitor = DownloadMonitorService(
            checker, resolver, timeout=10.0, acf_manager=None
        )
        trigger = MagicMock()

        def trigger_side_effect(mid: str) -> None:
            mod_dir = (
                steam_library / "steamapps" / "workshop" / "content" / "221100" / mid
            )
            (mod_dir / "addons").mkdir(parents=True, exist_ok=True)
            (mod_dir / "addons" / "mod.pbo").write_bytes(b"data" * 25)

        trigger.trigger_download = MagicMock(side_effect=trigger_side_effect)
        metadata = MagicMock()
        metadata.get_workshop_mod_details = AsyncMock(
            return_value={mod_id: {"file_size": 100, "time_updated": 1}}
        )
        display = MagicMock()

        coordinator = DownloadCoordinator(
            existence_checker=checker,
            download_trigger=trigger,
            download_monitor=monitor,
            path_resolver=resolver,
            mod_metadata_provider=metadata,
            workshop_display_service=display,
        )

        events: list[ModProgress] = []
        model = DownloadProgressModel()

        def gui_consumer(progress: ModProgress) -> None:
            events.append(progress)
            model.record(
                progress.mod_id,
                progress.percent,
                progress.display_text,
                progress.downloaded,
                progress.total,
            )
            if progress.percent >= 100 and progress.phase == ModDownloadPhase.COMPLETED:
                model.mark_completed(progress.mod_id)

        result = await coordinator.download_mods(
            mod_ids=[mod_id], max_retries=1, mod_progress_callback=gui_consumer
        )

        assert result == [mod_id]
        assert events, "monitor→coordinator→GUI weld emitted no progress event"
        assert all(isinstance(e, ModProgress) for e in events)
        assert ModDownloadPhase.COMPLETED in {e.phase for e in events}
        last = events[-1]
        assert last.phase == ModDownloadPhase.COMPLETED
        assert last.percent == 100
        # The completed mod's cell text comes from the unified display rule.
        assert last.display_text
        assert model.global_progress({mod_id}) == 100
