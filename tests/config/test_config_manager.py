import json
from pathlib import Path
from typing import Any, cast
from unittest.mock import MagicMock, mock_open

import pytest
from pytest_mock import MockerFixture

from core.config.app_config import AppConfig
from core.interfaces.infrastructure_interfaces import IPathAutoDetector
from core.services.infra.config_manager import ConfigManager


@pytest.fixture
def mock_path_auto_detector() -> MagicMock:
    """Provides a mocked IPathAutoDetector."""
    mock_detector = MagicMock(spec=IPathAutoDetector)
    cast(MagicMock, mock_detector.find_steam_path).return_value = Path("/mock/steam")
    cast(MagicMock, mock_detector.find_dayz_path).return_value = Path(
        "/mock/steam/steamapps/common/DayZ"
    )
    return mock_detector


@pytest.fixture
def mock_config_path_instance(mocker: MockerFixture) -> MagicMock:
    """Mocks the Path instance used by ConfigManager."""
    mock_path = MagicMock(spec=Path)
    mock_path.exists.return_value = True  # Default to existing
    mock_path.__str__ = MagicMock(return_value="mock_config.json")  # type: ignore[method-assign]

    # Configure stat to return a numeric size (avoid MagicMock vs int comparison)
    mock_stat = MagicMock()
    mock_stat.st_size = 100
    mock_path.stat.return_value = mock_stat

    # Patch Path constructor in config_manager module
    mocker.patch("core.services.infra.config_manager.Path", return_value=mock_path)

    # Patch AppConfig.get_config_path to return our mock_path
    mocker.patch.object(AppConfig, "get_config_path", return_value=mock_path)

    return mock_path


def test_load_config_file_exists_and_valid(
    mocker: Any,
    mock_path_auto_detector: MagicMock,
    mock_config_path_instance: MagicMock,
) -> None:
    """Test loading a valid, existing config file."""
    config_data = {
        "GAME_PATH": "/path/to/dayz",
    }
    mocker.patch("builtins.open", mock_open(read_data=json.dumps(config_data)))

    config_manager = ConfigManager(path_auto_detector=mock_path_auto_detector)
    loaded_config = config_manager.load_config()

    assert loaded_config["GAME_PATH"] == "/path/to/dayz"
    mock_config_path_instance.exists.assert_called_once()


def test_load_config_file_not_found_creates_default(
    mocker: Any,
    mock_path_auto_detector: MagicMock,
    mock_config_path_instance: MagicMock,
) -> None:
    """Test that a minimal default config is created if the file doesn't exist."""
    mock_config_path_instance.exists.return_value = False

    mock_file = mock_open()
    mocker.patch("builtins.open", mock_file)
    mock_dump = mocker.patch("json.dump")

    # Disable backup for this test
    mocker.patch(
        "core.config.default_config.DefaultConfig.CONFIG_BACKUP_ENABLED", False
    )

    config_manager = ConfigManager(path_auto_detector=mock_path_auto_detector)
    default_config = config_manager.load_config()

    # Essential fields should be present
    assert default_config["STEAM_PATH"] == "/mock/steam"
    assert default_config["GAME_PATH"] == "/mock/steam/steamapps/common/DayZ"
    assert default_config["MODS"] == []
    assert default_config["STEAM_USERNAME"] is None
    # Default values from DefaultConfig should be merged
    assert "SERVER_SOURCE" in default_config
    assert "LOG_LEVEL" in default_config

    mock_dump.assert_called_once()
    mock_config_path_instance.exists.assert_called_once()


def test_load_config_invalid_json_creates_default(
    mocker: Any,
    mock_path_auto_detector: MagicMock,
    mock_config_path_instance: MagicMock,
) -> None:
    """Test that a minimal default config is created if the JSON is invalid."""
    mock_config_path_instance.exists.return_value = True
    mocker.patch("builtins.open", mock_open(read_data="this is not json"))
    mock_dump = mocker.patch("json.dump")

    # Disable backup for this test
    mocker.patch(
        "core.config.default_config.DefaultConfig.CONFIG_BACKUP_ENABLED", False
    )

    config_manager = ConfigManager(path_auto_detector=mock_path_auto_detector)
    default_config = config_manager.load_config()

    # Essential fields should be present
    assert default_config["STEAM_PATH"] == "/mock/steam"
    assert default_config["GAME_PATH"] == "/mock/steam/steamapps/common/DayZ"
    # Default values from DefaultConfig should be merged
    assert "SERVER_SOURCE" in default_config
    assert "LOG_LEVEL" in default_config

    mock_dump.assert_called_once()
    mock_config_path_instance.exists.assert_called_once()


def test_create_default_config_without_detector() -> None:
    """Test creating a minimal default config when no path detector is provided."""
    config_manager = ConfigManager(path_auto_detector=None)
    default_config = config_manager._create_default_config()

    # Only essential fields should be present
    assert default_config["STEAM_PATH"] is None
    assert default_config["GAME_PATH"] is None
    assert default_config["STEAMAPPS_PATH"] is None
    assert default_config["MODS"] == []
    assert default_config["STEAM_USERNAME"] is None
    # Should NOT contain all default values from DefaultConfig
    assert "SERVER_SOURCE" not in default_config
    assert "LOG_LEVEL" not in default_config


def test_save_config_writes_to_file(mocker: Any) -> None:
    """Test that save_config correctly writes the minimal config to a file."""
    mock_file = mock_open()
    mocker.patch("builtins.open", mock_file)
    mock_dump = mocker.patch("json.dump")
    mock_replace = mocker.patch("pathlib.Path.replace")

    # Disable backup for this test
    mocker.patch(
        "core.config.default_config.DefaultConfig.CONFIG_BACKUP_ENABLED", False
    )

    config_manager = ConfigManager(config_path="test_config.json")
    config_to_save = {"KEY": "value", "NUMBER": 123}
    config_manager.save_config(config_to_save)

    # config_path is now a Path object, so it will be compared as such.
    # The write goes through a temp file that is atomically renamed.
    mock_file.assert_called_once_with(
        Path("test_config.json.tmp"), "w", encoding="utf-8"
    )
    mock_replace.assert_called_once_with(Path("test_config.json"))
    # Verify that json.dump was called with the minimal config (custom fields only)
    assert mock_dump.call_count == 1
    saved_config = mock_dump.call_args[0][0]
    assert "KEY" in saved_config
    assert "NUMBER" in saved_config


def test_config_manager_does_not_modify_actual_config_file(tmp_path: Path) -> None:
    """
    Test that ConfigManager does not modify a real config.json file on disk
    when mocks are not active for file operations.
    """
    # Create a dummy config.json in a temporary directory
    initial_config_data = {
        "SERVER_IP": "192.168.1.1",
        "SERVER_PORT": 27016,
        "PLAYER_NAME": "OriginalPlayer",
        "BATTLEMETRICS_API_KEY": "ORIGINAL_KEY",
    }
    config_file_path = tmp_path / "config.json"
    with open(config_file_path, "w", encoding="utf-8") as f:
        json.dump(initial_config_data, f, indent=2)

    # Read the initial content to compare later
    initial_content = config_file_path.read_text(encoding="utf-8")

    # Instantiate ConfigManager pointing to the temporary file
    # No mocks for builtins.open or json.dump here, so it interacts with the real file
    config_manager = ConfigManager(config_path=str(config_file_path))

    # Perform some operations that would normally modify the config
    loaded_config = config_manager.load_config()
    loaded_config["PLAYER_NAME"] = "NewPlayer"  # Modify in memory
    loaded_config["NEW_SETTING"] = True
    config_manager.save_config(loaded_config)  # This will write to the file

    # Read the content after operations
    final_content = config_file_path.read_text(encoding="utf-8")

    # The file should have been modified by save_config, so we assert it's different
    assert final_content != initial_content

    # Re-create the file for a new scenario
    config_file_path_no_modify = tmp_path / "config_no_modify.json"
    with open(config_file_path_no_modify, "w", encoding="utf-8") as f:
        json.dump(initial_config_data, f, indent=2)
    initial_content_no_modify = config_file_path_no_modify.read_text(encoding="utf-8")

    config_manager_no_modify = ConfigManager(
        config_path=str(config_file_path_no_modify)
    )
    config_manager_no_modify.load_config()  # This should just read, not write

    final_content_no_modify = config_file_path_no_modify.read_text(encoding="utf-8")
    assert final_content_no_modify == initial_content_no_modify


class TestConfigManagerRemaining:
    """Cover load edge cases, validation, backups and restore."""

    def _manager(self, tmp_path: Path) -> ConfigManager:
        return ConfigManager(config_path=str(tmp_path / "config.json"))

    def test_load_oversized_file_creates_default(
        self, tmp_path: Path, mocker: MockerFixture
    ) -> None:
        from core.config.app_config import SecurityConfig

        mocker.patch.object(SecurityConfig, "MAX_CONFIG_FILE_SIZE", 5)
        config_file = tmp_path / "config.json"
        config_file.write_text('{"A": 1}', encoding="utf-8")
        manager = self._manager(tmp_path)
        config = manager.load_config()
        assert "GAME_PATH" in config  # minimal default was created

    def test_load_lowercase_keys_migrated(
        self, tmp_path: Path, mocker: MockerFixture
    ) -> None:
        migrate = mocker.patch.object(ConfigManager, "_migrate_config")
        config_file = tmp_path / "config.json"
        config_file.write_text('{"game_path": "/x", "OTHER": 1}', encoding="utf-8")
        manager = self._manager(tmp_path)
        config = manager.load_config()
        migrate.assert_called_once()
        assert "GAME_PATH" in config

    def test_load_uppercase_keys_no_migration(
        self, tmp_path: Path, mocker: MockerFixture
    ) -> None:
        migrate = mocker.patch.object(ConfigManager, "_migrate_config")
        config_file = tmp_path / "config.json"
        config_file.write_text('{"GAME_PATH": "/x"}', encoding="utf-8")
        manager = self._manager(tmp_path)
        manager.load_config()
        migrate.assert_not_called()

    def test_config_property_validates_and_caches(
        self, tmp_path: Path, mocker: MockerFixture
    ) -> None:
        validate = mocker.patch.object(AppConfig, "validate_config")
        manager = self._manager(tmp_path)
        first = manager.config
        second = manager.config
        assert first is second
        validate.assert_called_once()

    def test_config_property_does_not_cache_failed_validation(
        self, tmp_path: Path, mocker: MockerFixture
    ) -> None:
        # A failed validation must not populate the cache: subsequent
        # accesses re-validate instead of silently bypassing the check.
        from core.utils.exceptions import ConfigError

        validate = mocker.patch.object(
            AppConfig, "validate_config", side_effect=ConfigError("bad config")
        )
        manager = self._manager(tmp_path)
        with pytest.raises(ConfigError):
            _ = manager.config
        with pytest.raises(ConfigError):
            _ = manager.config
        assert validate.call_count == 2

    def test_validate_config_empty_and_bad_types(self, tmp_path: Path) -> None:
        manager = self._manager(tmp_path)
        assert manager.validate_config({}) is False
        bad = {
            "GAME_PATH": 123,  # PATH_FIELDS bad type
            "SERVER_PAGE_SIZE": "ten",  # int field bad type
            "SERVER_CACHE_ENABLED": "yes",  # bool field bad type
        }
        assert manager.validate_config(bad) is True

    def test_save_config_extracts_api_keys_and_filters_defaults(
        self, tmp_path: Path
    ) -> None:
        manager = self._manager(tmp_path)
        manager._secure_storage = MagicMock()
        config = {
            "GAME_PATH": "/game",
            "STEAM_API_KEY": "secret-key",
            "BATTLEMETRICS_API_KEY": "",
            "SERVER_PAGE_SIZE": 999,  # non-default int -> kept
        }
        manager.save_config(config)
        manager._secure_storage.store_secure_value.assert_any_call(
            "steam_api_key", "secret-key"
        )
        manager._secure_storage.delete_secure_value.assert_called_with(
            "battlemetrics_api_key"
        )
        saved = json.loads((tmp_path / "config.json").read_text())
        assert "STEAM_API_KEY" not in saved
        assert saved["GAME_PATH"] == "/game"
        assert saved["SERVER_PAGE_SIZE"] == 999

    def test_save_config_none_api_key_preserves_secret(self, tmp_path: Path) -> None:
        """None marks 'not read': it must not delete the stored secret."""
        manager = self._manager(tmp_path)
        manager._secure_storage = MagicMock()
        manager.save_config({"STEAM_API_KEY": None})
        manager._secure_storage.delete_secure_value.assert_not_called()
        manager._secure_storage.store_secure_value.assert_not_called()

    def test_save_config_missing_api_key_not_touched(self, tmp_path: Path) -> None:
        manager = self._manager(tmp_path)
        manager._secure_storage = MagicMock()
        manager.save_config({})
        manager._secure_storage.delete_secure_value.assert_not_called()
        manager._secure_storage.store_secure_value.assert_not_called()

    def test_save_config_converts_paths_and_uppercases(self, tmp_path: Path) -> None:
        manager = self._manager(tmp_path)
        manager._secure_storage = MagicMock()
        manager.save_config({"custom_key": Path("/some/dir")})
        saved = json.loads((tmp_path / "config.json").read_text())
        assert saved["CUSTOM_KEY"] == "/some/dir"

    def test_backup_config_no_file(self, tmp_path: Path) -> None:
        manager = self._manager(tmp_path)
        manager._backup_config()  # must not raise

    def test_backup_and_list_and_restore(self, tmp_path: Path) -> None:
        config_file = tmp_path / "config.json"
        config_file.write_text('{"GAME_PATH": "/old"}', encoding="utf-8")
        manager = self._manager(tmp_path)
        backups = manager.list_backups()
        assert backups == []

        manager._backup_config()
        backups = manager.list_backups()
        assert len(backups) == 1
        assert backups[0].startswith("config_")

        assert manager.restore_backup(backups[0]) is True
        assert manager.restore_backup("nonexistent.json") is False

    def test_restore_backup_invalid_json_fails(self, tmp_path: Path) -> None:
        backup_dir = tmp_path / "config_backups"
        backup_dir.mkdir()
        (backup_dir / "config_bad.json").write_text("not json", encoding="utf-8")
        (tmp_path / "config.json").write_text("{}", encoding="utf-8")
        manager = self._manager(tmp_path)
        assert manager.restore_backup("config_bad.json") is False

    def test_restore_backup_non_object_json_fails(self, tmp_path: Path) -> None:
        backup_dir = tmp_path / "config_backups"
        backup_dir.mkdir()
        (backup_dir / "config_array.json").write_text("[1, 2, 3]", encoding="utf-8")
        (tmp_path / "config.json").write_text(
            '{"GAME_PATH": "/keep"}', encoding="utf-8"
        )
        manager = self._manager(tmp_path)
        assert manager.restore_backup("config_array.json") is False
        assert '"GAME_PATH": "/keep"' in (tmp_path / "config.json").read_text(
            encoding="utf-8"
        )

    def test_cleanup_old_backups_keeps_max(self, tmp_path: Path) -> None:
        backup_dir = tmp_path / "config_backups"
        backup_dir.mkdir()
        for i in range(5):
            f = backup_dir / f"config_2024010{i}_000000.json"
            f.write_text("{}", encoding="utf-8")
            # stagger mtimes
            import os

            os.utime(f, (1000 + i, 1000 + i))
        manager = self._manager(tmp_path)
        manager._cleanup_old_backups(backup_dir)
        remaining = list(backup_dir.glob("config_*.json"))
        from core.config.default_config import DefaultConfig

        assert len(remaining) <= DefaultConfig.CONFIG_BACKUP_COUNT

    def test_save_steam_username(self, tmp_path: Path) -> None:
        manager = self._manager(tmp_path)
        manager.save_steam_username("steamuser")
        saved = json.loads((tmp_path / "config.json").read_text())
        assert saved["STEAM_USERNAME"] == "steamuser"

    def test_create_default_config_with_detector(self, tmp_path: Path) -> None:
        detector = MagicMock()
        detector.find_steam_path.return_value = Path("/steam")
        detector.find_dayz_path.return_value = Path("/steam/dayz")
        manager = ConfigManager(
            config_path=str(tmp_path / "config.json"),
            path_auto_detector=detector,
        )
        config = manager._create_default_config()
        assert config["STEAM_PATH"] == "/steam"
        assert config["GAME_PATH"] == "/steam/dayz"

    def test_create_default_config_detector_no_paths(self, tmp_path: Path) -> None:
        detector = MagicMock()
        detector.find_steam_path.return_value = None
        manager = ConfigManager(
            config_path=str(tmp_path / "config.json"),
            path_auto_detector=detector,
        )
        config = manager._create_default_config()
        assert config["STEAM_PATH"] is None
        assert config["GAME_PATH"] is None

    def test_load_empty_secure_storage_sets_empty_keys(self, tmp_path: Path) -> None:
        manager = self._manager(tmp_path)
        manager._secure_storage = MagicMock()
        manager._secure_storage.get_secure_value.return_value = None
        config = manager.load_config()
        # None marks "not read": it must never be treated as an explicit
        # clear, so a failed secure read cannot delete a stored secret.
        assert config["STEAM_API_KEY"] is None
        assert config["BATTLEMETRICS_API_KEY"] is None

    def test_migrate_config_save_failure_logged(
        self, tmp_path: Path, mocker: MockerFixture
    ) -> None:
        mocker.patch.object(ConfigManager, "save_config", side_effect=OSError("disk"))
        manager = self._manager(tmp_path)
        manager._migrate_config({"A": 1})  # must not raise

    def test_backup_config_oserror_swallowed(
        self, tmp_path: Path, mocker: MockerFixture
    ) -> None:
        config_file = tmp_path / "config.json"
        config_file.write_text("{}", encoding="utf-8")
        manager = self._manager(tmp_path)
        mocker.patch("core.services.infra.config_manager.shutil.copy2")
        mocker.patch.object(Path, "mkdir", side_effect=OSError("perm"))
        manager._backup_config()  # must not raise

    def test_cleanup_old_backups_oserror_swallowed(
        self, tmp_path: Path, mocker: MockerFixture
    ) -> None:
        backup_dir = tmp_path / "config_backups"
        backup_dir.mkdir()
        mocker.patch.object(Path, "glob", side_effect=OSError("io"))
        manager = self._manager(tmp_path)
        manager._cleanup_old_backups(backup_dir)  # must not raise

    def test_list_backups_oserror_returns_empty(
        self, tmp_path: Path, mocker: MockerFixture
    ) -> None:
        backup_dir = tmp_path / "config_backups"
        backup_dir.mkdir()
        mocker.patch.object(Path, "glob", side_effect=OSError("io"))
        manager = self._manager(tmp_path)
        assert manager.list_backups() == []


def test_save_config_oserror_logged(tmp_path: Path) -> None:
    """OSError during config write is logged, not raised."""
    # config_path pointing at a directory -> open(..., "w") raises IsADirectoryError
    manager = ConfigManager(config_path=str(tmp_path))
    manager.save_config({"STEAM_PATH": "/x"})  # must not raise


def test_cleanup_old_backups_actually_unlinks(tmp_path: Path) -> None:
    """Backups beyond CONFIG_BACKUP_COUNT are removed."""
    from core.config.default_config import DefaultConfig

    backup_dir = tmp_path / "config_backups"
    backup_dir.mkdir()
    total = DefaultConfig.CONFIG_BACKUP_COUNT + 2
    for i in range(total):
        f = backup_dir / f"config_202401{i:02d}_000000.json"
        f.write_text("{}", encoding="utf-8")
        import os

        os.utime(f, (1000 + i, 1000 + i))
    manager = ConfigManager(config_path=str(tmp_path / "config.json"))
    manager._cleanup_old_backups(backup_dir)
    remaining = list(backup_dir.glob("config_*.json"))
    assert len(remaining) == DefaultConfig.CONFIG_BACKUP_COUNT
    # Oldest two removed
    names = {p.name for p in remaining}
    assert "config_20240100_000000.json" not in names
    assert "config_20240101_000000.json" not in names


def test_load_config_empty_object_is_kept(
    mocker: Any,
    mock_path_auto_detector: MagicMock,
    mock_config_path_instance: MagicMock,
) -> None:
    """A config file containing {} is a valid empty config, not a missing one."""
    mock_config_path_instance.exists.return_value = True
    mocker.patch("builtins.open", mock_open(read_data="{}"))
    mock_dump = mocker.patch("json.dump")

    config_manager = ConfigManager(path_auto_detector=mock_path_auto_detector)
    config_manager.load_config()

    mock_dump.assert_not_called()
