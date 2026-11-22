"""Extended tests for path_auto_detector covering uncovered branches."""

import os
import time
from pathlib import Path
from typing import Any
from unittest.mock import MagicMock

import pytest

from core.services.path_auto_detector import (
    PathAutoDetector,
    PathCache,
    _get_platform_default_paths,
    _is_filesystem_case_sensitive,
    _validate_parsed_path,
)


@pytest.fixture
def detector() -> PathAutoDetector:
    return PathAutoDetector()


class TestValidateParsedPath:
    def test_empty_string_returns_none(self) -> None:
        assert _validate_parsed_path("") is None

    def test_quoted_path_returns_resolved(self, mocker: Any, tmp_path: Path) -> None:
        real_path = tmp_path / "steam"
        real_path.mkdir()
        mocker.patch("pathlib.Path.home", return_value=tmp_path)
        mocker.patch(
            "core.services.path_auto_detector._is_path_accessible",
            return_value=True,
        )
        result = _validate_parsed_path(f'"{real_path}"')
        assert result is not None
        assert result.name == "steam"

    def test_nonexistent_path_returns_none(self, mocker: Any) -> None:
        mocker.patch("pathlib.Path.exists", return_value=False)
        result = _validate_parsed_path("/nonexistent/path")
        assert result is None

    def test_resolve_error_returns_none(self, mocker: Any) -> None:
        mocker.patch("pathlib.Path.resolve", side_effect=OSError("resolve failed"))
        result = _validate_parsed_path("/some/path")
        assert result is None

    def test_relative_path_resolved_to_home(self, mocker: Any, tmp_path: Path) -> None:
        real_path = tmp_path / "relative"
        real_path.mkdir()
        mocker.patch("pathlib.Path.home", return_value=tmp_path)
        mocker.patch(
            "core.services.path_auto_detector._is_path_accessible",
            return_value=True,
        )
        result = _validate_parsed_path("relative")
        assert result is not None
        assert result == real_path

    def test_path_exists_but_not_dir_returns_none(
        self, mocker: Any, tmp_path: Path
    ) -> None:
        real_file = tmp_path / "file.txt"
        real_file.write_text("data")
        mocker.patch(
            "core.services.path_auto_detector._is_path_accessible",
            return_value=True,
        )
        result = _validate_parsed_path(str(real_file))
        assert result is None


class TestGetPlatformDefaultPaths:
    def test_windows(self, mocker: Any) -> None:
        mocker.patch("platform.system", return_value="Windows")
        mocker.patch.dict(os.environ, {"PROGRAMFILES": "C:/PF"})
        paths = _get_platform_default_paths()
        assert len(paths) == 4
        assert Path("C:/PF") / "Steam" in paths

    def test_darwin(self, mocker: Any) -> None:
        mocker.patch("platform.system", return_value="Darwin")
        paths = _get_platform_default_paths()
        assert len(paths) == 2
        assert "Library/Application Support/Steam" in str(paths[0])

    def test_unknown_platform(self, mocker: Any) -> None:
        mocker.patch("platform.system", return_value="FreeBSD")
        paths = _get_platform_default_paths()
        assert len(paths) == 2
        assert ".local/share/Steam" in str(paths[0])


class TestCaseInsensitiveDetection:
    def test_returns_bool(self) -> None:
        result = _is_filesystem_case_sensitive()
        assert isinstance(result, bool)

    def test_os_error_returns_true(self, mocker: Any) -> None:
        mocker.patch("pathlib.Path.mkdir", side_effect=OSError("denied"))
        assert _is_filesystem_case_sensitive() is True


class TestPathCache:
    def test_get_or_compute_cached(self) -> None:
        cache = PathCache(ttl_seconds=60)
        now = time.time()
        cache._cache = {"key": ("value", now)}
        result = cache.get_or_compute("key", lambda: "wrong")
        assert result == "value"

    def test_invalidate_specific_key(self) -> None:
        cache = PathCache(ttl_seconds=60)
        cache._cache = {"key1": ("val1", 1), "key2": ("val2", 1)}
        cache.invalidate("key1")
        assert "key1" not in cache._cache
        assert "key2" in cache._cache

    def test_invalidate_nonexistent_key(self) -> None:
        cache = PathCache(ttl_seconds=60)
        cache._cache = {"key1": ("val1", 1)}
        cache.invalidate("nonexistent")
        assert "key1" in cache._cache

    def test_get_or_compute_cache_miss(self) -> None:
        cache = PathCache(ttl_seconds=60)
        call_count = 0

        def compute() -> str:
            nonlocal call_count
            call_count += 1
            return f"result_{call_count}"

        result = cache.get_or_compute("key", compute)
        assert result == "result_1"
        result2 = cache.get_or_compute("key", compute)
        assert result2 == "result_1"


class TestFindDayzPath:
    def test_steam_path_none_returns_none(self, detector: PathAutoDetector) -> None:
        assert detector.find_dayz_path(None) is None

    def test_vdf_not_found(
        self, mocker: Any, detector: PathAutoDetector, tmp_path: Path
    ) -> None:
        mocker.patch(
            "core.services.path_auto_detector._is_path_accessible",
            return_value=True,
        )
        mocker.patch("pathlib.Path.exists", return_value=False)
        result = detector.find_dayz_path(tmp_path)
        assert result is None

    def test_vdf_parsing_error(
        self, mocker: Any, detector: PathAutoDetector, tmp_path: Path
    ) -> None:
        vdf_path = tmp_path / "steamapps/libraryfolders.vdf"
        vdf_path.parent.mkdir(parents=True)
        vdf_path.write_text("dummy")

        mocker.patch(
            "core.services.path_auto_detector._is_path_accessible",
            return_value=True,
        )
        mocker.patch("vdf.load", side_effect=ValueError("parse error"))
        mocker.patch("builtins.open", MagicMock())
        result = detector.find_dayz_path(tmp_path)
        assert result is None

    def test_dayz_not_in_vdf(
        self, mocker: Any, detector: PathAutoDetector, tmp_path: Path
    ) -> None:
        vdf_path = tmp_path / "steamapps/libraryfolders.vdf"
        vdf_path.parent.mkdir(parents=True)
        vdf_path.write_text("dummy")

        mocker.patch(
            "core.services.path_auto_detector._is_path_accessible",
            return_value=False,
        )
        mocker.patch("vdf.load", return_value={"libraryfolders": {}})
        mocker.patch("builtins.open", MagicMock())
        result = detector.find_dayz_path(tmp_path)
        assert result is None

    def test_dayz_not_in_any_library(
        self, mocker: Any, detector: PathAutoDetector, tmp_path: Path
    ) -> None:
        steam_path = tmp_path / "steam"
        steam_path.mkdir()

        vdf_path = steam_path / "steamapps/libraryfolders.vdf"
        vdf_path.parent.mkdir(parents=True)
        vdf_path.write_text("dummy")

        lib_path = tmp_path / "lib"
        lib_path.mkdir()
        common_path = lib_path / "steamapps/common"
        common_path.mkdir(parents=True)

        mock_vdf_data = {
            "libraryfolders": {
                "0": {
                    "path": str(lib_path),
                    "apps": {"99999": "Some Other Game"},
                }
            }
        }

        mocker.patch(
            "core.services.path_auto_detector._is_path_accessible",
            return_value=True,
        )
        mocker.patch("vdf.load", return_value=mock_vdf_data)
        mocker.patch("builtins.open", MagicMock())
        # dayz_path = lib_path / "steamapps/common/DayZ" - doesn't exist
        result = detector.find_dayz_path(steam_path)
        assert result is None


class TestCaseInsensitiveDayzLookup:
    def test_case_insensitive_folder_match(
        self, mocker: Any, detector: PathAutoDetector, tmp_path: Path
    ) -> None:
        steam_path = tmp_path / "steam"
        steam_path.mkdir()

        vdf_path = steam_path / "steamapps/libraryfolders.vdf"
        vdf_path.parent.mkdir(parents=True)
        vdf_path.write_text("dummy")

        lib_path = tmp_path / "lib"
        common_path = lib_path / "steamapps/common"
        common_path.mkdir(parents=True)
        # Create only the lowercase dir; mock exists so "DayZ" also appears to exist
        dayz_lower = common_path / "dayz"
        dayz_lower.mkdir()

        mock_vdf_data = {
            "libraryfolders": {
                "0": {
                    "path": str(lib_path),
                    "apps": {"221100": "DayZ"},
                }
            }
        }

        mocker.patch(
            "core.services.path_auto_detector._is_path_accessible",
            return_value=True,
        )
        mocker.patch("vdf.load", return_value=mock_vdf_data)
        mocker.patch("builtins.open", MagicMock())
        mocker.patch("pathlib.Path.exists", return_value=True)
        detector._case_sensitive = False

        result = detector.find_dayz_path(steam_path)
        assert result is not None
        assert result.name.lower() == "dayz"


class TestInvalidateCache:
    def test_invalidate_calls_path_cache(self, mocker: Any) -> None:
        mock_cache = MagicMock()
        mocker.patch("core.services.path_auto_detector._path_cache", mock_cache)
        detector = PathAutoDetector()
        detector.invalidate_cache()
        mock_cache.invalidate.assert_called_once()

    def test_find_steam_path_uses_cache(self, mocker: Any) -> None:
        mock_cache = MagicMock()
        mock_cache.get_or_compute.return_value = Path("/fake/steam")
        mocker.patch("core.services.path_auto_detector._path_cache", mock_cache)
        detector = PathAutoDetector()
        result = detector.find_steam_path()
        assert result == Path("/fake/steam")

    def test_case_sensitive_property_cached(
        self, mocker: Any, detector: PathAutoDetector
    ) -> None:
        mocker.patch(
            "core.services.path_auto_detector._is_filesystem_case_sensitive",
            return_value=False,
        )
        result1 = detector.case_sensitive
        result2 = detector.case_sensitive
        assert result1 is False
        assert result2 is False
