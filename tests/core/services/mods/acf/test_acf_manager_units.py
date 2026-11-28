"""Targeted unit tests for ACFManager methods not covered by the facade tests.

Covers: _validate_acf_after_modification, _get_acf_path, _find_acf_path_from_libraries
        (not-found branch), remove_mods_from_acf_only,
        _get_installed_mod_ids, get_mod_download_progress
        (not-found branches), and delete_mod_folder_with_retry (timeout + retry).
"""

from pathlib import Path
from typing import Any
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from core.async_runtime import async_runtime
from core.services.mods.acf import ACFManager
from tests.mock_factories import make_service_mock


class FakeFuture:
    """Minimal Future stand-in for async_runtime.submit_coroutine."""

    def __init__(self, value: Any) -> None:
        self._v = value

    def result(self, timeout: float | None = None) -> Any:
        return self._v


def _make_submit_coroutine(value: Any) -> MagicMock:
    """Return a MagicMock that mimics submit_coroutine returning *value*."""

    def _factory(_: Any) -> FakeFuture:
        return FakeFuture(value)

    return MagicMock(side_effect=_factory)


@pytest.fixture
def mock_steam_integration() -> MagicMock:
    return make_service_mock(
        get_steam_library_paths=AsyncMock(return_value=[Path("/steam")])
    )


@pytest.fixture
def mock_workshop_api() -> MagicMock:
    return make_service_mock()


@pytest.fixture
def manager(mock_steam_integration: MagicMock) -> ACFManager:
    return ACFManager(
        steam_integration=mock_steam_integration,
        workshop_api_client=None,
        game_app_id="221100",
    )


@pytest.fixture
def manager_with_api(
    mock_steam_integration: MagicMock,
    mock_workshop_api: MagicMock,
) -> ACFManager:
    return ACFManager(
        steam_integration=mock_steam_integration,
        workshop_api_client=mock_workshop_api,
        game_app_id="221100",
    )


# _validate_acf_after_modification


class TestValidateAcfAfterModification:
    """Tests for ACFManager._validate_acf_after_modification()."""

    def test_acf_path_none_returns_true(self, manager: ACFManager) -> None:
        """When _get_acf_path returns None, validation passes (True)."""
        with patch.object(manager, "_get_acf_path", return_value=None):
            assert manager._validate_acf_after_modification() is True

    def test_acf_path_not_exists_returns_true(self, manager: ACFManager) -> None:
        """ACF path returned but file does not exist on disk -> True."""
        fake_path = MagicMock(spec=Path)
        fake_path.exists.return_value = False
        with patch.object(manager, "_get_acf_path", return_value=fake_path):
            assert manager._validate_acf_after_modification() is True

    def test_acf_corrupted_returns_false(self, manager: ACFManager) -> None:
        """read_acf_file returns None -> corrupted -> False."""
        fake_path = MagicMock(spec=Path)
        fake_path.exists.return_value = True
        fake_path.__str__ = lambda self: "/fake/acf.acf"  # type: ignore[method-assign, misc, assignment]  # pyright: ignore[reportAttributeAccessIssue]
        with (
            patch.object(manager, "_get_acf_path", return_value=fake_path),
            patch.object(manager._file_service, "read_acf_file", return_value=None),
        ):
            assert manager._validate_acf_after_modification() is False

    def test_invalid_app_workshop_returns_false(self, manager: ACFManager) -> None:
        """AppWorkshop section is not a dict -> False."""
        fake_path = MagicMock(spec=Path)
        fake_path.exists.return_value = True
        fake_path.__str__ = lambda self: "/fake/acf.acf"  # type: ignore[method-assign, misc, assignment]  # pyright: ignore[reportAttributeAccessIssue]
        bad_data: dict[str, Any] = {"AppWorkshop": "not-a-dict"}
        with (
            patch.object(manager, "_get_acf_path", return_value=fake_path),
            patch.object(manager._file_service, "read_acf_file", return_value=bad_data),
        ):
            assert manager._validate_acf_after_modification() is False

    def test_missing_workshop_items_returns_false(self, manager: ACFManager) -> None:
        """WorkshopItemsInstalled missing -> False."""
        fake_path = MagicMock(spec=Path)
        fake_path.exists.return_value = True
        fake_path.__str__ = lambda self: "/fake/acf.acf"  # type: ignore[method-assign, misc, assignment]  # pyright: ignore[reportAttributeAccessIssue]
        data: dict[str, Any] = {"AppWorkshop": {"Other": {}}}
        with (
            patch.object(manager, "_get_acf_path", return_value=fake_path),
            patch.object(manager._file_service, "read_acf_file", return_value=data),
        ):
            assert manager._validate_acf_after_modification() is False

    def test_valid_acf_returns_true(self, manager: ACFManager) -> None:
        """Valid ACF structure -> True."""
        fake_path = MagicMock(spec=Path)
        fake_path.exists.return_value = True
        fake_path.__str__ = lambda self: "/fake/acf.acf"  # type: ignore[method-assign, misc, assignment]  # pyright: ignore[reportAttributeAccessIssue]
        data: dict[str, Any] = {
            "AppWorkshop": {"WorkshopItemsInstalled": {"123": {"size": 1}}},
        }
        with (
            patch.object(manager, "_get_acf_path", return_value=fake_path),
            patch.object(manager._file_service, "read_acf_file", return_value=data),
        ):
            assert manager._validate_acf_after_modification() is True

    def test_exception_returns_false(self, manager: ACFManager) -> None:
        """OSError during validation -> False."""
        fake_path = MagicMock(spec=Path)
        fake_path.exists.side_effect = OSError("disk error")
        with patch.object(manager, "_get_acf_path", return_value=fake_path):
            assert manager._validate_acf_after_modification() is False

    def test_with_explicit_library_paths(self, manager: ACFManager) -> None:
        """Pass steam_library_paths explicitly to skip _get_acf_path."""
        data: dict[str, Any] = {"AppWorkshop": {"WorkshopItemsInstalled": {}}}
        with patch.object(manager._file_service, "read_acf_file", return_value=data):
            assert (
                manager._validate_acf_after_modification(
                    steam_library_paths=[Path("/steam")]
                )
                is True
            )


# _get_acf_path


class TestGetAcfPath:
    """Tests for ACFManager._get_acf_path()."""

    def test_returns_path_on_success(self, manager: ACFManager) -> None:
        """async_runtime returns library paths; ACF file found -> returns Path."""
        lib_path = Path("/steam")
        acf_file = lib_path / "steamapps" / "workshop" / "appworkshop_221100.acf"
        with (
            patch("pathlib.Path.exists", return_value=True),
            patch.object(
                async_runtime,
                "submit_coroutine",
                _make_submit_coroutine([str(lib_path)]),
            ),
        ):
            result = manager._get_acf_path()
        assert result == acf_file

    def test_no_library_paths_returns_none(self, manager: ACFManager) -> None:
        """async_runtime returns empty list -> None."""
        with patch.object(
            async_runtime,
            "submit_coroutine",
            _make_submit_coroutine([]),
        ):
            assert manager._get_acf_path() is None

    def test_exception_returns_none(self, manager: ACFManager) -> None:
        """async_runtime raises -> None."""
        future = MagicMock()
        future.result.side_effect = TimeoutError("too slow")
        with patch.object(async_runtime, "submit_coroutine", return_value=future):
            assert manager._get_acf_path() is None


# _find_acf_path_from_libraries


class TestFindAcfPathFromLibraries:
    """Tests for _find_acf_path_from_libraries()."""

    def test_empty_list_returns_none(self, manager: ACFManager) -> None:
        assert manager._find_acf_path_from_libraries([]) is None

    def test_none_returns_none(self, manager: ACFManager) -> None:
        assert manager._find_acf_path_from_libraries(None) is None

    def test_no_acf_found_returns_none(
        self, manager: ACFManager, tmp_path: Path
    ) -> None:
        """Library paths provided but no ACF file exists locally."""
        lib = tmp_path / "SteamLibrary"
        lib.mkdir()
        result = manager._find_acf_path_from_libraries([lib])
        assert result is None


# remove_mods_from_acf_only


class TestRemoveModsFromAcfOnly:
    """Tests for remove_mods_from_acf_only()."""

    def test_empty_mod_ids_returns_true(self, manager: ACFManager) -> None:
        assert manager.remove_mods_from_acf_only([]) is True

    def test_empty_library_paths_returns_false(self, manager: ACFManager) -> None:
        """Library paths become empty after async failure -> False."""
        future = MagicMock()
        future.result.side_effect = OSError("fail")
        with patch.object(async_runtime, "submit_coroutine", return_value=future):
            assert (
                manager.remove_mods_from_acf_only(["111"], steam_library_paths=None)
                is False
            )

    def test_empty_library_paths_explicit(self, manager: ACFManager) -> None:
        """Explicit empty library paths -> False."""
        assert (
            manager.remove_mods_from_acf_only(["111"], steam_library_paths=[]) is False
        )

    def test_queue_timeout_returns_false(self, manager: ACFManager) -> None:
        """Queue does not complete within timeout -> False."""
        lib = Path("/steam")
        with (
            patch("pathlib.Path.exists", return_value=True),
            patch.object(
                async_runtime,
                "submit_coroutine",
                _make_submit_coroutine([str(lib)]),
            ),
            patch.object(
                manager._queue_service,
                "wait_for_completion",
                return_value=False,
            ),
            patch.object(manager._unsubscribe_service, "unsubscribe_from_mods"),
        ):
            assert manager.remove_mods_from_acf_only(["111"]) is False

    def test_validation_fails_returns_false(self, manager: ACFManager) -> None:
        """ACF validation fails after mod removal -> False."""
        lib = Path("/steam")
        with (
            patch("pathlib.Path.exists", return_value=True),
            patch.object(
                async_runtime,
                "submit_coroutine",
                _make_submit_coroutine([str(lib)]),
            ),
            patch.object(
                manager._queue_service,
                "wait_for_completion",
                return_value=True,
            ),
            patch.object(manager._unsubscribe_service, "unsubscribe_from_mods"),
            patch.object(
                manager,
                "_validate_acf_after_modification",
                return_value=False,
            ),
        ):
            assert manager.remove_mods_from_acf_only(["111"]) is False

    def test_queue_slow_logs_warning(self, manager: ACFManager) -> None:
        """Queue wait takes >1s -> warning logged."""
        lib = Path("/steam")
        with (
            patch("pathlib.Path.exists", return_value=True),
            patch.object(
                async_runtime,
                "submit_coroutine",
                _make_submit_coroutine([str(lib)]),
            ),
            patch.object(
                manager._queue_service,
                "wait_for_completion",
                return_value=True,
            ),
            patch.object(manager._unsubscribe_service, "unsubscribe_from_mods"),
            patch("time.monotonic", side_effect=[0.0, 1.5]),
            patch.object(
                manager,
                "_validate_acf_after_modification",
                return_value=True,
            ),
        ):
            assert manager.remove_mods_from_acf_only(["111"]) is True

    def test_full_success_path(
        self, manager: ACFManager, caplog: pytest.LogCaptureFixture
    ) -> None:
        """Full happy path: fetch paths, unsubscribe, queue OK, validation OK."""
        lib = Path("/steam")
        with (
            patch("pathlib.Path.exists", return_value=True),
            patch.object(
                async_runtime,
                "submit_coroutine",
                _make_submit_coroutine([str(lib)]),
            ),
            patch.object(
                manager._queue_service,
                "wait_for_completion",
                return_value=True,
            ),
            patch.object(manager._unsubscribe_service, "unsubscribe_from_mods"),
            patch.object(
                manager,
                "_validate_acf_after_modification",
                return_value=True,
            ),
            patch("time.monotonic", side_effect=[0.0, 0.5]),
            caplog.at_level("INFO"),
        ):
            result = manager.remove_mods_from_acf_only(["111"])
        assert result is True
        assert "Removed 1 mods from ACF files" in caplog.text


# _get_installed_mod_ids


class TestGetInstalledModIds:
    """Tests for _get_installed_mod_ids()."""

    def test_success(self, manager: ACFManager, tmp_path: Path) -> None:
        """Successfully reads installed mod IDs from ACF files."""
        lib = tmp_path / "steam"
        content_dir = lib / "steamapps" / "workshop" / "content" / "221100"
        content_dir.mkdir(parents=True)
        acf_file = lib / "steamapps" / "workshop" / "appworkshop_221100.acf"
        acf_file.parent.mkdir(parents=True, exist_ok=True)
        acf_file.write_text("// test")

        acf_data: dict[str, Any] = {
            "AppWorkshop": {
                "WorkshopItemsInstalled": {
                    "111": {"size": "100"},
                    "222": {"size": "200"},
                }
            }
        }
        with (
            patch.object(manager._file_service, "read_acf_file", return_value=acf_data),
            patch.object(
                async_runtime,
                "submit_coroutine",
                _make_submit_coroutine([lib]),
            ),
        ):
            result = manager._get_installed_mod_ids()
        assert result == {"111", "222"}

    def test_runtime_exception_returns_empty(self, manager: ACFManager) -> None:
        """async_runtime raises -> empty set."""
        future = MagicMock()
        future.result.side_effect = RuntimeError("not started")
        with patch.object(async_runtime, "submit_coroutine", return_value=future):
            result = manager._get_installed_mod_ids()
        assert result == set()

    def test_no_content_dir_skipped(self, manager: ACFManager, tmp_path: Path) -> None:
        """Content directory doesn't exist -> skip."""
        lib = tmp_path / "steam"
        acf_file = lib / "steamapps" / "workshop" / "appworkshop_221100.acf"
        acf_file.parent.mkdir(parents=True, exist_ok=True)
        acf_file.write_text("// test")

        with (
            patch.object(manager._file_service, "read_acf_file", return_value={}),
            patch.object(
                async_runtime,
                "submit_coroutine",
                _make_submit_coroutine([lib]),
            ),
        ):
            result = manager._get_installed_mod_ids()
        assert result == set()

    def test_no_acf_file_skipped(self, manager: ACFManager, tmp_path: Path) -> None:
        """ACF file doesn't exist -> skip."""
        lib = tmp_path / "steam"
        content_dir = lib / "steamapps" / "workshop" / "content" / "221100"
        content_dir.mkdir(parents=True)

        with (
            patch.object(manager._file_service, "read_acf_file", return_value={}),
            patch.object(
                async_runtime,
                "submit_coroutine",
                _make_submit_coroutine([lib]),
            ),
        ):
            result = manager._get_installed_mod_ids()
        assert result == set()

    def test_read_error_logged(
        self, manager: ACFManager, tmp_path: Path, caplog: pytest.LogCaptureFixture
    ) -> None:
        """read_acf_file raises -> warning logged, mod skipped."""
        lib = tmp_path / "steam"
        content_dir = lib / "steamapps" / "workshop" / "content" / "221100"
        content_dir.mkdir(parents=True)
        acf_file = lib / "steamapps" / "workshop" / "appworkshop_221100.acf"
        acf_file.parent.mkdir(parents=True, exist_ok=True)
        acf_file.write_text("// test")

        with (
            patch.object(
                manager._file_service,
                "read_acf_file",
                side_effect=OSError("read fail"),
            ),
            caplog.at_level("WARNING"),
            patch.object(
                async_runtime,
                "submit_coroutine",
                _make_submit_coroutine([lib]),
            ),
        ):
            result = manager._get_installed_mod_ids()
        assert result == set()
        assert "Failed to read ACF file" in caplog.text


# get_mod_download_progress (not-found branches)


class TestGetModDownloadProgressBranches:
    """Tests for get_mod_download_progress() edge cases."""

    @pytest.mark.asyncio
    async def test_no_acf_path_in_loop(
        self, manager: ACFManager, tmp_path: Path
    ) -> None:
        """ACF path doesn't exist in the loop -> returns None."""
        lib = tmp_path / "steam"
        with patch.object(
            manager.steam_integration,
            "get_steam_library_paths",
            new=AsyncMock(return_value=[lib]),
        ):
            result = await manager.get_mod_download_progress("12345")
        assert result is None

    @pytest.mark.asyncio
    async def test_no_data_in_loop(self, manager: ACFManager, tmp_path: Path) -> None:
        """ACF file exists but read returns empty -> returns None."""
        lib = tmp_path / "steam"
        acf_file = lib / "steamapps" / "workshop" / "appworkshop_221100.acf"
        acf_file.parent.mkdir(parents=True)
        acf_file.write_text("// test")

        with (
            patch.object(
                manager.steam_integration,
                "get_steam_library_paths",
                new=AsyncMock(return_value=[lib]),
            ),
            patch.object(manager._file_service, "read_acf_file", return_value=None),
        ):
            result = await manager.get_mod_download_progress("12345")
        assert result is None


# delete_mod_folder_with_retry


class TestDeleteModFolderWithRetryBranches:
    """Tests for delete_mod_folder_with_retry() error paths."""

    def test_timeout_returns_false(self, manager: ACFManager) -> None:
        """Global timeout reached -> returns False."""
        mod_path = Path("/fake/nonexistent")
        with (
            patch("pathlib.Path.exists", return_value=True),
            patch("shutil.rmtree", side_effect=OSError("locked")),
            patch("time.monotonic", side_effect=[0.0, 0.1, 200.0, 200.1, 200.2]),
            patch("time.sleep"),
        ):
            result = manager.delete_mod_folder_with_retry(
                mod_path, "12345", max_retries=5, global_timeout=1.0
            )
        assert result is False

    def test_exception_eventually_succeeds(self, manager: ACFManager) -> None:
        """First attempt raises, second succeeds -> returns True."""
        mod_path = Path("/fake/nonexistent")
        call_count = {"n": 0}

        def mock_rmtree(path: Any) -> None:
            call_count["n"] += 1
            if call_count["n"] == 1:
                raise OSError("locked")

        original_exists = Path.exists

        def mock_exists(self: Any) -> bool:
            if str(self) == str(mod_path):
                return call_count["n"] >= 2
            return original_exists(self)

        with (
            patch("pathlib.Path.exists", new=mock_exists),
            patch("shutil.rmtree", side_effect=mock_rmtree),
            patch("time.monotonic", side_effect=[0.0, 0.1, 0.2]),
            patch("time.sleep"),
        ):
            result = manager.delete_mod_folder_with_retry(
                mod_path, "12345", max_retries=3, global_timeout=30.0
            )
        assert result is True

    def test_exception_always_fails(self, manager: ACFManager) -> None:
        """All attempts raise -> returns False."""
        mod_path = Path("/fake/nonexistent")
        with (
            patch("pathlib.Path.exists", return_value=True),
            patch("shutil.rmtree", side_effect=OSError("always")),
            patch("time.monotonic", side_effect=[0.0, 0.1, 0.2, 0.3, 0.4, 0.5]),
            patch("time.sleep"),
        ):
            result = manager.delete_mod_folder_with_retry(
                mod_path, "12345", max_retries=3, global_timeout=30.0
            )
        assert result is False
