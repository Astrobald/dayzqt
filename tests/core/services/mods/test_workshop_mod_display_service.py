from pathlib import Path
from typing import Any
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from core.interfaces.infrastructure_interfaces import IPreferencesController
from core.interfaces.steam_interfaces import ISteamIntegrationService
from core.services.mods.workshop_mod_display_service import WorkshopModDisplayService
from tests.mock_factories import make_service_mock


@pytest.fixture
def mock_preferences_controller() -> MagicMock:
    """Fixture for a mocked IPreferencesController."""
    return make_service_mock(IPreferencesController)


@pytest.fixture
def mock_steam_integration_service() -> MagicMock:
    """Fixture for a mocked ISteamIntegrationService."""
    return make_service_mock(ISteamIntegrationService)


@pytest.fixture
def service(
    mock_preferences_controller: MagicMock,
    mock_steam_integration_service: MagicMock,
    tmp_path: Path,
) -> WorkshopModDisplayService:
    """Fixture to create a WorkshopModDisplayService with mocked dependencies."""
    # Use tmp_path for a temporary user data directory
    return WorkshopModDisplayService(
        preferences_controller=mock_preferences_controller,
        steam_integration_service=mock_steam_integration_service,
        user_data_dir=tmp_path,
    )


@pytest.mark.asyncio
async def test_get_mods_needing_update_no_updates_needed(
    service: WorkshopModDisplayService, tmp_path: Path
) -> None:
    """
    Test case where all installed mods are up-to-date.
    """
    installed_mods: set[str] = {"1", "2", "3"}

    # Mock API details from Steam
    server_mod_details: dict[str, Any] = {
        "1": {"time_updated": 100},
        "2": {"time_updated": 200},
        "3": {"time_updated": 300},
    }

    # Mock local timestamps file (all timestamps match or are newer)
    versions_file = tmp_path / "workshop_versions.txt"
    versions_file.write_text("1,100\n2,250\n3,300\n")

    # Patch AppConfig.get_workshop_versions_path to use tmp_path
    from core.config.app_config import AppConfig

    with patch.object(
        AppConfig, "get_workshop_versions_path", return_value=versions_file
    ):
        needs_update = await service.get_mods_needing_update(
            installed_mods, server_mod_details
        )

        assert needs_update == []


@pytest.mark.asyncio
async def test_get_mods_needing_update_some_updates_needed(
    service: WorkshopModDisplayService, tmp_path: Path
) -> None:
    """
    Test case where some mods are outdated and need an update.
    """
    installed_mods: set[str] = {"1", "2", "3", "4"}

    # Mock API details from Steam (newer versions available for mod 2)
    server_mod_details: dict[str, Any] = {
        "1": {"time_updated": 100},
        "2": {"time_updated": 300},  # Newer version
        "3": {"time_updated": 300},
        "4": {"time_updated": 400},  # Newer version
    }

    # Mock local timestamps file
    versions_file = tmp_path / "workshop_versions.txt"
    versions_file.write_text(
        "1,100\n2,200\n3,300\n"
    )  # Mod 4 is not in the file, so its timestamp is 0

    from core.config.app_config import AppConfig

    with patch.object(
        AppConfig, "get_workshop_versions_path", return_value=versions_file
    ):
        needs_update = await service.get_mods_needing_update(
            installed_mods, server_mod_details
        )

        # Should identify mod 2 (outdated timestamp) and mod 4 (no local timestamp recorded)
        assert set(needs_update) == {"2", "4"}

        # Timestamp file should not be modified — mod 4 is returned for update
        # rather than silently marked as up-to-date
        updated_timestamps = service.load_local_timestamps(versions_file)
        assert updated_timestamps.get("4") is None


@pytest.mark.asyncio
async def test_get_mods_needing_update_empty_inputs(
    service: WorkshopModDisplayService,
) -> None:
    """
    Test with empty inputs to ensure no errors are raised.
    """
    assert await service.get_mods_needing_update(set(), {}) == []
    assert await service.get_mods_needing_update({"1"}, {}) == []
    assert (
        await service.get_mods_needing_update(set(), {"1": {"time_updated": 100}}) == []
    )


def test_load_local_timestamps_file_not_found(
    service: WorkshopModDisplayService, tmp_path: Path
) -> None:
    """
    Test that loading timestamps returns an empty dict if the file doesn't exist.
    """
    versions_file = tmp_path / "non_existent_file.txt"
    timestamps = service.load_local_timestamps(versions_file)
    assert timestamps == {}


def test_load_local_timestamps_corrupted_file(
    service: WorkshopModDisplayService, tmp_path: Path
) -> None:
    """
    Test that loading timestamps handles corrupted or malformed lines gracefully.
    """
    versions_file = tmp_path / "workshop_versions.txt"
    versions_file.write_text("1,100\ncorrupted_line\n3,300\n4,not_a_number\n")

    timestamps = service.load_local_timestamps(versions_file)

    # Should only load the valid lines
    assert timestamps == {"1": 100, "3": 300}


# --------------------------------------------------------------------- #
# Cache protection (AP #7 in
# docs/2026-08-26_ARCHITECTURAL_ANTIPATTERNS_AUDIT.md)
# --------------------------------------------------------------------- #
class TestInstalledModsCacheProtection:
    """The cache/timestamp pair is protected by a lock and copy-safe."""

    def test_store_then_get_returns_copy(
        self, service: WorkshopModDisplayService
    ) -> None:
        stored = {"101", "102"}
        service._cache_store(stored)
        assert service._cache_get_fresh() == stored
        # Defensive copy: mutating the original must not leak in.
        stored.add("999")
        assert service._cache_get_fresh() == {"101", "102"}

    def test_invalidate_clears_cache(self, service: WorkshopModDisplayService) -> None:
        service._cache_store({"1"})
        assert service._cache_get_fresh() == {"1"}
        service.invalidate_installed_mods_cache()
        assert service._cache_get_fresh() is None

    def test_invalidate_under_concurrent_readers(
        self, service: WorkshopModDisplayService
    ) -> None:
        """Invalidate while readers hammer get: no torn state observed."""
        import threading

        errors: list[BaseException] = []
        service._cache_store({"a"})
        stop = threading.Event()

        def reader() -> None:
            try:
                while not stop.is_set():
                    # Atomic freshness+read: result is either None or
                    # a complete copy, never a torn state.
                    cached = service._cache_get_fresh()
                    if cached is not None:
                        assert isinstance(cached, set)
            except (
                AttributeError,
                RuntimeError,
                OSError,
                ValueError,
                TypeError,
                KeyError,
            ) as exc:
                errors.append(exc)

        readers = [threading.Thread(target=reader) for _ in range(4)]
        for t in readers:
            t.start()
        for _ in range(500):
            service.invalidate_installed_mods_cache()
            service._cache_store({str(_)})
        stop.set()
        for t in readers:
            t.join(timeout=5)
        assert not errors, f"Readers raised: {errors}"


class TestGetInstalledModsWorkshopLogic:
    """Tests for get_installed_mods_workshop_logic()."""

    @pytest.mark.asyncio
    async def test_returns_cached_value_when_fresh(
        self, service: WorkshopModDisplayService
    ) -> None:
        """Returns cached value when cache is fresh."""
        service._cache_store({"101", "102"})

        result = await service.get_installed_mods_workshop_logic()

        assert result == {"101", "102"}

    @pytest.mark.asyncio
    async def test_queries_steam_when_cache_stale(
        self,
        service: WorkshopModDisplayService,
        mock_steam_integration_service: MagicMock,
    ) -> None:
        """Queries steam integration when cache is stale."""
        mock_steam_integration_service.get_installed_mods = AsyncMock(
            return_value={"301", "302"}
        )
        service.invalidate_installed_mods_cache()

        result = await service.get_installed_mods_workshop_logic()

        assert result == {"301", "302"}

    @pytest.mark.asyncio
    async def test_returns_empty_set_without_steam_service(
        self, service: WorkshopModDisplayService
    ) -> None:
        """Returns empty set when no steam service is configured."""
        service.steam_integration_service = None
        service.invalidate_installed_mods_cache()

        result = await service.get_installed_mods_workshop_logic()

        assert result == set()


class TestUpdateLocalTimestamps:
    """Tests for update_local_timestamps()."""

    def test_updates_timestamps_for_successful_mods(
        self, service: WorkshopModDisplayService, tmp_path: Path
    ) -> None:
        """Updates timestamps for successfully updated mods."""
        versions_file = tmp_path / "workshop_versions.txt"
        versions_file.write_text("1,100\n")

        from core.config.app_config import AppConfig

        with patch.object(
            AppConfig, "get_workshop_versions_path", return_value=versions_file
        ):
            service.update_local_timestamps(
                successfully_updated_mods=["1"],
                all_mod_details={"1": {"time_updated": 200}},
            )

        timestamps = service.load_local_timestamps(versions_file)
        assert timestamps["1"] == 200

    def test_skips_when_no_successful_mods(
        self, service: WorkshopModDisplayService, tmp_path: Path
    ) -> None:
        """Skips update when no mods were successfully updated."""
        versions_file = tmp_path / "workshop_versions.txt"
        versions_file.write_text("1,100\n")

        from core.config.app_config import AppConfig

        with patch.object(
            AppConfig, "get_workshop_versions_path", return_value=versions_file
        ):
            service.update_local_timestamps(
                successfully_updated_mods=[],
                all_mod_details={"1": {"time_updated": 200}},
            )

        timestamps = service.load_local_timestamps(versions_file)
        assert timestamps["1"] == 100

    def test_skips_mods_not_in_details(
        self, service: WorkshopModDisplayService, tmp_path: Path
    ) -> None:
        """Skips mods not present in all_mod_details."""
        versions_file = tmp_path / "workshop_versions.txt"
        versions_file.write_text("1,100\n")

        from core.config.app_config import AppConfig

        with patch.object(
            AppConfig, "get_workshop_versions_path", return_value=versions_file
        ):
            service.update_local_timestamps(
                successfully_updated_mods=["1", "2"],
                all_mod_details={"1": {"time_updated": 200}},
            )

        timestamps = service.load_local_timestamps(versions_file)
        assert "2" not in timestamps

    def test_handles_oserror_gracefully(
        self, service: WorkshopModDisplayService, tmp_path: Path
    ) -> None:
        """Handles OSError gracefully without raising."""
        versions_file = tmp_path / "workshop_versions.txt"
        versions_file.write_text("1,100\n")

        from core.config.app_config import AppConfig

        with (
            patch.object(
                AppConfig, "get_workshop_versions_path", return_value=versions_file
            ),
            patch("pathlib.Path.mkdir", side_effect=OSError("Permission denied")),
        ):
            service.update_local_timestamps(
                successfully_updated_mods=["1"],
                all_mod_details={"1": {"time_updated": 200}},
            )


class TestInitializeVersionsFile:
    """Tests for _initialize_versions_file()."""

    def test_creates_file_when_missing(
        self, service: WorkshopModDisplayService, tmp_path: Path
    ) -> None:
        """Creates workshop_versions.txt when it doesn't exist."""
        versions_file = tmp_path / "workshop_versions.txt"
        assert not versions_file.exists()

        from core.config.app_config import AppConfig

        with patch.object(
            AppConfig, "get_workshop_versions_path", return_value=versions_file
        ):
            service._initialize_versions_file()

        assert versions_file.exists()

    def test_does_not_overwrite_existing_file(
        self, service: WorkshopModDisplayService, tmp_path: Path
    ) -> None:
        """Does not overwrite existing workshop_versions.txt."""
        versions_file = tmp_path / "workshop_versions.txt"
        versions_file.write_text("existing_content")

        from core.config.app_config import AppConfig

        with patch.object(
            AppConfig, "get_workshop_versions_path", return_value=versions_file
        ):
            service._initialize_versions_file()

        assert versions_file.read_text() == "existing_content"

    def test_handles_oserror_gracefully(
        self, service: WorkshopModDisplayService
    ) -> None:
        """Handles OSError gracefully."""
        from core.config.app_config import AppConfig

        with patch.object(
            AppConfig, "get_workshop_versions_path", side_effect=OSError("Error")
        ):
            service._initialize_versions_file()

    def test_handles_attribute_error_gracefully(
        self, service: WorkshopModDisplayService
    ) -> None:
        """Handles AttributeError gracefully."""
        from core.config.app_config import AppConfig

        with patch.object(
            AppConfig, "get_workshop_versions_path", side_effect=AttributeError("Error")
        ):
            service._initialize_versions_file()


class TestRemainingBranches:
    """Cover remaining uncovered branches."""

    def test_update_local_timestamps_stale_warning(
        self, service: WorkshopModDisplayService, tmp_path: Path
    ) -> None:
        """Local timestamp newer than remote logs stale warning (413)."""
        versions_file = tmp_path / "workshop_versions.txt"
        versions_file.write_text("1,999\n")

        from core.config.app_config import AppConfig

        with patch.object(
            AppConfig, "get_workshop_versions_path", return_value=versions_file
        ):
            service.update_local_timestamps(
                successfully_updated_mods=["1"],
                all_mod_details={"1": {"time_updated": 200}},
            )

        timestamps = service.load_local_timestamps(versions_file)
        # Remote (200) overwrites the newer local (999) per implementation.
        assert timestamps["1"] == 200

    def test_update_timestamps_missing_file_logged(
        self, service: WorkshopModDisplayService, tmp_path: Path
    ) -> None:
        """Versions file absent after write logs error (432)."""
        versions_file = tmp_path / "workshop_versions.txt"
        versions_file.write_text("1,100\n")
        real_exists = Path.exists

        def fake_exists(self: Path) -> bool:
            if self == versions_file:
                return False
            return real_exists(self)

        from core.config.app_config import AppConfig

        with (
            patch.object(
                AppConfig, "get_workshop_versions_path", return_value=versions_file
            ),
            patch.object(Path, "exists", fake_exists),
        ):
            service.update_local_timestamps(
                successfully_updated_mods=["1"],
                all_mod_details={"1": {"time_updated": 200}},
            )
        # No exception; error path exercised.

    def test_load_local_timestamps_skips_blank_lines(
        self, service: WorkshopModDisplayService, tmp_path: Path
    ) -> None:
        """Blank lines in versions file are skipped (line 466)."""
        versions_file = tmp_path / "workshop_versions.txt"
        versions_file.write_text("\n1,100\n\n\n2,200\n")

        timestamps = service.load_local_timestamps(versions_file)
        assert timestamps == {"1": 100, "2": 200}

    def test_load_local_timestamps_oserror(
        self, service: WorkshopModDisplayService, tmp_path: Path
    ) -> None:
        """OSError while reading versions file is caught (475-476)."""
        versions_file = tmp_path / "workshop_versions.txt"
        versions_file.write_text("1,100\n")

        real_open = open

        def fake_open(file: Any, *args: Any, **kwargs: Any) -> Any:
            if file == versions_file or str(file) == str(versions_file):
                raise OSError("read denied")
            return real_open(file, *args, **kwargs)

        with patch("builtins.open", fake_open):
            timestamps = service.load_local_timestamps(versions_file)
        assert timestamps == {}
