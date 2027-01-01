"""Unit tests for core.config.config_validator.ConfigValidator."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest

from core.config.config_validator import ConfigValidator
from core.utils.exceptions import ConfigError


def _errors(exc: pytest.ExceptionInfo[ConfigError]) -> list[str]:
    """Return the collected error messages of a ConfigError."""
    details = exc.value.details or {}
    errors: list[str] = details.get("errors", [])
    return errors


class TestValidateConfigEnvelope:
    def test_none_config_raises(self) -> None:
        with pytest.raises(ConfigError, match="cannot be None"):
            ConfigValidator.validate_config(None)

    def test_empty_config_is_valid(self) -> None:
        assert ConfigValidator.validate_config({}) is True

    def test_valid_minimal_config(self) -> None:
        config = {
            "steam_path": "/opt/steam",
            "game_path": "/opt/dayz",
            "log_level": "INFO",
            "theme_name": "Dark",
            "player_name": "Survivor",
            "mods": [],
            "main_window_width": 1280,
            "main_window_height": 720,
        }
        assert ConfigValidator.validate_config(config) is True

    def test_keys_are_normalized_to_uppercase(self) -> None:
        with pytest.raises(ConfigError) as exc:
            ConfigValidator.validate_config({"log_level": "VERBOSE"})
        assert any("LOG_LEVEL" in e for e in _errors(exc))

    def test_non_string_key_is_tolerated(self) -> None:
        config: dict[Any, Any] = {1: "x"}
        assert ConfigValidator.validate_config(config) is True

    def test_none_values_are_skipped(self) -> None:
        config = {
            "steam_path": None,
            "player_name": None,
            "theme_name": None,
            "mods": None,
            "main_window_width": None,
        }
        assert ConfigValidator.validate_config(config) is True

    def test_errors_include_config_keys(self) -> None:
        with pytest.raises(ConfigError) as exc:
            ConfigValidator.validate_config({"player_name": ""})
        details = exc.value.details or {}
        assert details.get("config_keys") == ["PLAYER_NAME"]

    def test_multiple_errors_are_accumulated(self) -> None:
        with pytest.raises(ConfigError) as exc:
            ConfigValidator.validate_config(
                {
                    "steam_path": "relative/path",
                    "player_name": 123,
                    "theme_name": "bad theme!",
                    "mods": "notalist",
                    "main_window_width": "wide",
                }
            )
        errors = _errors(exc)
        assert len(errors) >= 5


class TestValidatePathFields:
    def test_absolute_existing_directory_is_accepted(self, tmp_path: Path) -> None:
        install_dir = tmp_path / "dayz"
        install_dir.mkdir()
        assert ConfigValidator.validate_config({"game_path": str(install_dir)}) is True

    def test_absolute_missing_path_is_accepted(self) -> None:
        assert ConfigValidator.validate_config({"steam_path": "/valid"}) is True

    def test_relative_path_is_rejected(self) -> None:
        with pytest.raises(ConfigError) as exc:
            ConfigValidator.validate_config({"steam_path": "relative/path"})
        assert any("STEAM_PATH" in e and "absolute" in e for e in _errors(exc))

    def test_path_traversal_is_rejected(self) -> None:
        with pytest.raises(ConfigError) as exc:
            ConfigValidator.validate_config({"steam_path": "/home/user/../etc"})
        assert any(".." in e for e in _errors(exc))

    def test_wrong_type_is_rejected(self) -> None:
        with pytest.raises(ConfigError) as exc:
            ConfigValidator.validate_config({"steam_path": 123})
        assert any("STEAM_PATH" in e for e in _errors(exc))

    def test_empty_string_means_auto_detection(self) -> None:
        assert ConfigValidator.validate_config({"steam_path": "   "}) is True
        assert ConfigValidator.validate_config({"game_path": ""}) is True

    def test_filesystem_root_is_rejected(self) -> None:
        root = Path("/").resolve()
        with pytest.raises(ConfigError) as exc:
            ConfigValidator.validate_config({"steam_path": str(root)})
        assert any("filesystem root" in e for e in _errors(exc))

    def test_existing_file_is_rejected(self, tmp_path: Path) -> None:
        not_a_dir = tmp_path / "file.txt"
        not_a_dir.write_text("x")
        with pytest.raises(ConfigError) as exc:
            ConfigValidator.validate_config({"steam_path": str(not_a_dir)})
        assert any("not a directory" in e for e in _errors(exc))

    def test_unresolvable_path_is_rejected(self) -> None:
        with pytest.raises(ConfigError) as exc:
            ConfigValidator.validate_config({"steam_path": "bad\x00path"})
        assert any("cannot be resolved" in e for e in _errors(exc))


class TestValidateStringFields:
    def test_valid_strings_are_accepted(self) -> None:
        config = {
            "steam_username": "player",
            "player_name": "Survivor",
            "log_level": "DEBUG",
        }
        assert ConfigValidator.validate_config(config) is True

    def test_non_string_is_rejected(self) -> None:
        with pytest.raises(ConfigError) as exc:
            ConfigValidator.validate_config({"player_name": 42})
        assert any("PLAYER_NAME" in e and "string" in e for e in _errors(exc))

    def test_empty_string_is_rejected(self) -> None:
        with pytest.raises(ConfigError) as exc:
            ConfigValidator.validate_config({"player_name": "   "})
        assert any("PLAYER_NAME" in e and "cannot be empty" in e for e in _errors(exc))

    @pytest.mark.parametrize(
        "level", ["DEBUG", "INFO", "WARNING", "ERROR", "CRITICAL", "TRACE"]
    )
    def test_valid_log_levels_are_accepted(self, level: str) -> None:
        assert ConfigValidator.validate_config({"log_level": level}) is True

    def test_invalid_log_level_is_rejected(self) -> None:
        with pytest.raises(ConfigError) as exc:
            ConfigValidator.validate_config({"log_level": "VERBOSE"})
        assert any("LOG_LEVEL" in e for e in _errors(exc))


class TestValidateTheme:
    @pytest.mark.parametrize("theme", ["Dark", "light_2", "my-theme"])
    def test_valid_theme_names_are_accepted(self, theme: str) -> None:
        assert ConfigValidator.validate_config({"theme_name": theme}) is True

    @pytest.mark.parametrize("theme", ["bad theme!", "../dark", 123])
    def test_invalid_theme_names_are_rejected(self, theme: Any) -> None:
        with pytest.raises(ConfigError) as exc:
            ConfigValidator.validate_config({"theme_name": theme})
        assert any("THEME_NAME" in e for e in _errors(exc))


class TestValidateListFields:
    def test_list_is_accepted(self) -> None:
        assert ConfigValidator.validate_config({"mods": ["@CF"]}) is True

    def test_empty_list_is_accepted(self) -> None:
        assert ConfigValidator.validate_config({"mods": []}) is True

    def test_non_list_is_rejected(self) -> None:
        with pytest.raises(ConfigError) as exc:
            ConfigValidator.validate_config({"mods": "notalist"})
        assert any("MODS" in e and "list" in e for e in _errors(exc))


class TestValidateNumericFields:
    def test_positive_ints_are_accepted(self) -> None:
        config = {
            "main_window_width": 1920,
            "main_window_height": 1080,
            "main_window_min_width": 640,
            "main_window_min_height": 480,
        }
        assert ConfigValidator.validate_config(config) is True

    @pytest.mark.parametrize("value", [True, False])
    def test_booleans_are_rejected(self, value: bool) -> None:
        with pytest.raises(ConfigError) as exc:
            ConfigValidator.validate_config({"MAIN_WINDOW_WIDTH": value})
        assert any("MAIN_WINDOW_WIDTH" in e and "int" in e for e in _errors(exc))

    def test_non_integer_is_rejected(self) -> None:
        with pytest.raises(ConfigError) as exc:
            ConfigValidator.validate_config({"main_window_height": "tall"})
        assert any("MAIN_WINDOW_HEIGHT" in e for e in _errors(exc))

    @pytest.mark.parametrize("value", [0, -5])
    def test_non_positive_values_are_rejected(self, value: int) -> None:
        with pytest.raises(ConfigError) as exc:
            ConfigValidator.validate_config({"main_window_height": value})
        assert any("positive" in e for e in _errors(exc))

    def test_upper_bound_is_enforced_for_window_dimensions(self) -> None:
        with pytest.raises(ConfigError) as exc:
            ConfigValidator.validate_config({"main_window_width": 20000})
        assert any("10000" in e for e in _errors(exc))

    def test_min_dimensions_have_no_upper_bound(self) -> None:
        assert ConfigValidator.validate_config({"main_window_min_width": 20000}) is True
