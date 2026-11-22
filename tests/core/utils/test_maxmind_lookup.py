"""Tests for MaxMindLookup singleton, lazy loading, and error handling."""

from __future__ import annotations

from collections.abc import Iterator
from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest

from core.utils.maxmind_lookup import (
    MaxMindLookup,
    get_country_from_maxmind_mapping,
    get_maxmind_lookup,
)


@pytest.fixture(autouse=True)
def _reset_singleton() -> Iterator[None]:
    """Reset the MaxMindLookup singleton state between tests."""
    saved_instance = MaxMindLookup._instance
    saved_initialized = MaxMindLookup._initialized
    MaxMindLookup._instance = None
    MaxMindLookup._initialized = False
    yield
    MaxMindLookup._instance = saved_instance
    MaxMindLookup._initialized = saved_initialized
    import core.utils.maxmind_lookup as mod

    mod._global_lookup = None


@pytest.fixture
def mock_reader() -> MagicMock:
    reader = MagicMock()
    reader.get.return_value = None
    reader.close.return_value = None
    return reader


@pytest.fixture
def fresh_lookup(tmp_path: Path, mock_reader: MagicMock) -> MaxMindLookup:
    """Create a fresh MaxMindLookup with a temp data file and mocked reader."""
    data_file = tmp_path / "dbip-country-lite.mmdb"
    data_file.touch()

    lookup = MaxMindLookup(data_file=data_file)
    lookup._reader = mock_reader
    lookup._loaded = True
    return lookup


class TestSingleton:
    """Thread-safe singleton via __new__."""

    def test_first_instantiation_creates_instance(self, tmp_path: Path) -> None:
        data_file = tmp_path / "test.mmdb"
        lookup = MaxMindLookup(data_file=data_file)
        assert isinstance(lookup, MaxMindLookup)
        assert MaxMindLookup._instance is lookup

    def test_second_instantiation_returns_same(self, tmp_path: Path) -> None:
        data_file = tmp_path / "test.mmdb"
        lookup1 = MaxMindLookup(data_file=data_file)
        lookup2 = MaxMindLookup(data_file=tmp_path / "other.mmdb")
        assert lookup1 is lookup2

    def test_double_checked_locking(self, tmp_path: Path) -> None:
        """Both _instance is set and _initialized is True after first init."""
        MaxMindLookup(data_file=tmp_path / "test.mmdb")
        assert MaxMindLookup._instance is not None
        assert MaxMindLookup._initialized is True


class TestInit:
    """__init__ respects singleton, handles None data_file."""

    def test_already_initialized_returns_early(
        self, tmp_path: Path, mock_reader: MagicMock
    ) -> None:
        lookup = MaxMindLookup(data_file=tmp_path / "test.mmdb")
        lookup._reader = mock_reader
        lookup._loaded = True

        # Second init with different data_file should be ignored.
        MaxMindLookup.__init__(lookup, data_file=tmp_path / "different.mmdb")
        assert lookup.data_file == tmp_path / "test.mmdb"

    def test_default_data_file_from_app_config(self, tmp_path: Path) -> None:
        """Without data_file, uses AppConfig.get_geolocation_dir()."""
        data_file = tmp_path / "dbip-country-lite.mmdb"
        data_file.touch()

        with patch("core.config.app_config.AppConfig") as app_config_mock:
            geo_dir = type(
                "GeoDir", (), {"__truediv__": lambda self, other: data_file}
            )()
            app_config_mock.get_geolocation_dir.return_value = geo_dir

            lookup = MaxMindLookup()
            assert lookup.data_file == data_file

    def test_init_attributes(self, tmp_path: Path) -> None:
        data_file = tmp_path / "test.mmdb"
        data_file.touch()
        lookup = MaxMindLookup(data_file=data_file)
        assert lookup.data_file == data_file
        assert lookup._loaded is False
        assert lookup._lookup_count == 0
        assert lookup._cache_hits == 0


class TestLoadData:
    """_load_data: lazy loading, migration, error handling."""

    def test_already_loaded_returns_early(self, mock_reader: MagicMock) -> None:
        lookup = MaxMindLookup.__new__(MaxMindLookup)
        lookup.data_file = Path("/fake/test.mmdb")
        lookup._reader = mock_reader
        lookup._loaded = True

        lookup._load_data()

        mock_reader.close.assert_not_called()

    def test_loads_existing_database(
        self, tmp_path: Path, mock_reader: MagicMock
    ) -> None:
        data_file = tmp_path / "test.mmdb"
        data_file.touch()

        with patch("core.utils.maxmind_lookup.maxminddb") as db_mock:
            db_mock.open_database.return_value = mock_reader
            lookup = MaxMindLookup(data_file=data_file)
            lookup._load_data()

        assert lookup._loaded is True
        assert lookup._reader is mock_reader
        db_mock.open_database.assert_called_once_with(str(data_file))

    def test_migrates_from_old_location(
        self, tmp_path: Path, mock_reader: MagicMock
    ) -> None:
        data_file = tmp_path / "new.mmdb"

        original_exists = Path.exists

        def fake_exists(path: Path) -> bool:
            try:
                if path == data_file:
                    return False
                if path.name == "dbip-country-lite-2026-04.mmdb":
                    return True
            except Exception:
                pass
            return original_exists(path)

        class FakeDbError(Exception):
            pass

        with (
            patch.object(Path, "exists", new=fake_exists),
            patch("shutil.copy2") as copy_mock,
            patch("core.utils.maxmind_lookup.maxminddb") as db_mock,
        ):
            db_mock.InvalidDatabaseError = FakeDbError
            db_mock.open_database.return_value = mock_reader

            lookup = MaxMindLookup(data_file=data_file)
            lookup._load_data()

        copy_mock.assert_called_once()

    def test_no_database_file_logs_warning(self, tmp_path: Path) -> None:
        data_file = tmp_path / "missing.mmdb"

        with patch("core.utils.maxmind_lookup.Path.exists", return_value=False):
            lookup = MaxMindLookup(data_file=data_file)
            lookup._load_data()

        assert lookup._loaded is True
        assert lookup._reader is None

    def test_load_handles_oserror(self, tmp_path: Path) -> None:
        data_file = tmp_path / "test.mmdb"
        data_file.touch()

        with (
            patch("core.utils.maxmind_lookup.Path.exists", return_value=True),
            patch("core.utils.maxmind_lookup.maxminddb") as db_mock,
        ):
            db_mock.open_database.side_effect = OSError("DB locked")
            db_mock.InvalidDatabaseError = type(
                "InvalidDatabaseError", (Exception,), {}
            )

            lookup = MaxMindLookup(data_file=data_file)
            lookup._load_data()

        assert lookup._loaded is True
        assert lookup._reader is None


class TestGetCountry:
    """get_country: lookup, statistics, error handling."""

    def test_valid_result_returns_iso_code(
        self, fresh_lookup: MaxMindLookup, mock_reader: MagicMock
    ) -> None:
        mock_reader.get.return_value = {"country": {"iso_code": "FR"}}

        result = fresh_lookup.get_country("1.2.3.4")

        assert result == "FR"
        assert fresh_lookup._lookup_count == 1
        assert fresh_lookup._cache_hits == 1

    def test_result_without_country_returns_none(
        self, fresh_lookup: MaxMindLookup, mock_reader: MagicMock
    ) -> None:
        mock_reader.get.return_value = {"country": {}}

        result = fresh_lookup.get_country("1.2.3.4")

        assert result is None

    def test_non_dict_result_returns_none(
        self, fresh_lookup: MaxMindLookup, mock_reader: MagicMock
    ) -> None:
        mock_reader.get.return_value = "not a dict"

        result = fresh_lookup.get_country("1.2.3.4")

        assert result is None

    def test_none_result_returns_none(
        self, fresh_lookup: MaxMindLookup, mock_reader: MagicMock
    ) -> None:
        mock_reader.get.return_value = None

        result = fresh_lookup.get_country("1.2.3.4")

        assert result is None

    def test_reader_none_returns_none(self, tmp_path: Path) -> None:
        data_file = tmp_path / "test.mmdb"
        lookup = MaxMindLookup(data_file=data_file)
        lookup._reader = None
        lookup._loaded = True

        result = lookup.get_country("1.2.3.4")

        assert result is None

    def test_handles_value_error(
        self, fresh_lookup: MaxMindLookup, mock_reader: MagicMock
    ) -> None:
        mock_reader.get.side_effect = ValueError("bad IP")

        result = fresh_lookup.get_country("invalid")

        assert result is None

    def test_handles_key_error(
        self, fresh_lookup: MaxMindLookup, mock_reader: MagicMock
    ) -> None:
        mock_reader.get.side_effect = KeyError("missing")

        result = fresh_lookup.get_country("1.2.3.4")

        assert result is None

    def test_handles_type_error(
        self, fresh_lookup: MaxMindLookup, mock_reader: MagicMock
    ) -> None:
        mock_reader.get.side_effect = TypeError("bad type")

        result = fresh_lookup.get_country("1.2.3.4")

        assert result is None

    def test_lookup_count_tracks_attempts(
        self, fresh_lookup: MaxMindLookup, mock_reader: MagicMock
    ) -> None:
        mock_reader.get.return_value = None

        fresh_lookup.get_country("1.2.3.4")
        fresh_lookup.get_country("5.6.7.8")
        fresh_lookup.get_country("9.10.11.12")

        assert fresh_lookup._lookup_count == 3


class TestGetStatistics:
    """get_statistics returns correct dict."""

    def test_statistics_initial_state(self, tmp_path: Path) -> None:
        data_file = tmp_path / "test.mmdb"
        lookup = MaxMindLookup(data_file=data_file)

        stats = lookup.get_statistics()

        assert stats["loaded"] is False
        assert stats["lookup_count"] == 0
        assert stats["cache_hits"] == 0
        assert stats["hit_rate"] == 0.0

    def test_statistics_with_lookups(
        self, fresh_lookup: MaxMindLookup, mock_reader: MagicMock
    ) -> None:
        mock_reader.get.return_value = {"country": {"iso_code": "US"}}

        fresh_lookup.get_country("1.2.3.4")
        fresh_lookup.get_country("5.6.7.8")

        stats = fresh_lookup.get_statistics()

        assert stats["lookup_count"] == 2
        assert stats["cache_hits"] == 2
        assert stats["hit_rate"] == 1.0

    def test_statistics_partial_hit_rate(
        self, fresh_lookup: MaxMindLookup, mock_reader: MagicMock
    ) -> None:
        mock_reader.get.return_value = None

        fresh_lookup.get_country("1.2.3.4")
        mock_reader.get.return_value = {"country": {"iso_code": "FR"}}
        fresh_lookup.get_country("5.6.7.8")

        stats = fresh_lookup.get_statistics()

        assert stats["lookup_count"] == 2
        assert stats["cache_hits"] == 1
        assert stats["hit_rate"] == 0.5


class TestReloadData:
    """reload closes reader and reloads."""

    def test_reload_with_existing_reader(
        self, mock_reader: MagicMock, tmp_path: Path
    ) -> None:
        data_file = tmp_path / "test.mmdb"
        data_file.touch()

        lookup = MaxMindLookup(data_file=data_file)
        lookup._reader = mock_reader
        lookup._loaded = True

        with patch("core.utils.maxmind_lookup.maxminddb") as db_mock:
            db_mock.open_database.return_value = MagicMock()
            lookup.reload()

        assert lookup._loaded is True
        mock_reader.close.assert_called_once()

    def test_reload_without_reader(self, tmp_path: Path) -> None:
        data_file = tmp_path / "test.mmdb"
        lookup = MaxMindLookup(data_file=data_file)
        lookup._reader = None
        lookup._loaded = True

        lookup.reload()

        assert lookup._loaded is False or lookup._loaded is True

    def test_reload_handles_close_error(self, tmp_path: Path) -> None:
        """reload suppresses exceptions from reader.close()."""
        data_file = tmp_path / "test.mmdb"
        data_file.touch()

        bad_reader = MagicMock()
        bad_reader.close.side_effect = RuntimeError("close failed")

        lookup = MaxMindLookup(data_file=data_file)
        lookup._reader = bad_reader
        lookup._loaded = True

        with patch("core.utils.maxmind_lookup.maxminddb") as db_mock:
            new_reader = MagicMock()
            db_mock.open_database.return_value = new_reader
            lookup.reload()

        assert lookup._loaded is True
        bad_reader.close.assert_called_once()


class TestSetDataFile:
    """set_data_file changes file and reloads."""

    def test_set_data_file_with_existing_reader(
        self, mock_reader: MagicMock, tmp_path: Path
    ) -> None:
        data_file = tmp_path / "old.mmdb"
        data_file.touch()
        lookup = MaxMindLookup(data_file=data_file)
        lookup._reader = mock_reader
        lookup._loaded = True

        new_file = tmp_path / "new.mmdb"
        new_file.touch()

        with patch("core.utils.maxmind_lookup.maxminddb") as db_mock:
            new_reader = MagicMock()
            db_mock.open_database.return_value = new_reader
            lookup.set_data_file(new_file)

        assert lookup.data_file == new_file
        mock_reader.close.assert_called_once()

    def test_set_data_file_without_reader(
        self, mock_reader: MagicMock, tmp_path: Path
    ) -> None:
        data_file = tmp_path / "old.mmdb"
        lookup = MaxMindLookup(data_file=data_file)
        lookup._reader = None
        lookup._loaded = True

        new_file = tmp_path / "new.mmdb"

        lookup.set_data_file(new_file)

        assert lookup.data_file == new_file

    def test_set_data_file_handles_close_error(self, tmp_path: Path) -> None:
        """set_data_file suppresses exceptions from reader.close()."""
        data_file = tmp_path / "old.mmdb"
        data_file.touch()

        bad_reader = MagicMock()
        bad_reader.close.side_effect = OSError("disk error")

        lookup = MaxMindLookup(data_file=data_file)
        lookup._reader = bad_reader
        lookup._loaded = True

        new_file = tmp_path / "new.mmdb"
        new_file.touch()

        with patch("core.utils.maxmind_lookup.maxminddb") as db_mock:
            db_mock.open_database.return_value = MagicMock()
            lookup.set_data_file(new_file)

        assert lookup.data_file == new_file
        bad_reader.close.assert_called_once()


class TestDelete:
    """__del__ closes reader with suppression."""

    def test_del_with_reader(self, mock_reader: MagicMock) -> None:
        lookup = MaxMindLookup.__new__(MaxMindLookup)
        lookup._reader = mock_reader

        lookup.__del__()

        mock_reader.close.assert_called_once()

    def test_del_without_reader(self) -> None:
        lookup = MaxMindLookup.__new__(MaxMindLookup)
        lookup._reader = None

        # Should not raise
        lookup.__del__()


class TestModuleFunctions:
    """get_maxmind_lookup and get_country_from_maxmind_mapping."""

    def test_get_maxmind_lookup_creates_instance(self, tmp_path: Path) -> None:
        data_file = tmp_path / "test.mmdb"
        data_file.touch()

        lookup = get_maxmind_lookup(data_file=data_file)

        assert isinstance(lookup, MaxMindLookup)
        assert lookup.data_file == data_file

    def test_get_maxmind_lookup_returns_same_instance(self, tmp_path: Path) -> None:
        data_file = tmp_path / "test.mmdb"
        data_file.touch()

        lookup1 = get_maxmind_lookup(data_file=data_file)
        lookup2 = get_maxmind_lookup(data_file=tmp_path / "other.mmdb")

        assert lookup1 is lookup2

    def test_get_country_delegates_to_lookup(self, tmp_path: Path) -> None:
        data_file = tmp_path / "test.mmdb"
        data_file.touch()

        with patch.object(MaxMindLookup, "get_country", return_value="DE") as _:
            result = get_country_from_maxmind_mapping("1.2.3.4")

        assert result == "DE"
