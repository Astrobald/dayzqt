from typing import Any
from unittest.mock import MagicMock

import pytest

from core.controllers.preferences_controller import PreferencesController
from core.interfaces.infrastructure_interfaces import IConfigStore


@pytest.fixture
def mock_config_store(mocker: Any) -> MagicMock:
    """Provides a mocked IConfigStore."""
    # Create a mock object that simulates the IConfigStore interface
    mock_store = MagicMock(spec=IConfigStore)
    # Set up a default return value for load_config (uppercase keys)
    mock_store.load_config.return_value = {
        "PLAYER_NAME": "TestPlayer",
        "SERVER_IP": "127.0.0.1",
    }
    return mock_store


@pytest.fixture
def preferences_controller(mock_config_store: MagicMock) -> PreferencesController:
    """Provides a PreferencesController instance with a mocked config store."""
    return PreferencesController(config_store=mock_config_store)


def test_init_loads_config(mock_config_store: MagicMock) -> None:
    """Test that the config is loaded from the store upon initialization."""
    PreferencesController(config_store=mock_config_store)
    # Assert that load_config was called exactly once
    mock_config_store.load_config.assert_called_once()


def test_get_config_returns_loaded_config(
    preferences_controller: PreferencesController,
) -> None:
    """Test that get_config() returns the configuration dictionary."""
    config = preferences_controller.get_config()
    assert isinstance(config, dict)
    assert config["PLAYER_NAME"] == "TestPlayer"


def test_get_existing_key(preferences_controller: PreferencesController) -> None:
    """Test retrieving an existing value from the configuration."""
    player_name = preferences_controller.get("PLAYER_NAME")
    assert player_name == "TestPlayer"


def test_get_non_existing_key_with_default(
    preferences_controller: PreferencesController,
) -> None:
    """Test retrieving a non-existing value with a default provided."""
    api_key = preferences_controller.get("API_KEY", "default_key")
    assert api_key == "default_key"


def test_get_non_existing_key_without_default(
    preferences_controller: PreferencesController,
) -> None:
    """Test that retrieving a non-existing value without a default returns None."""
    result = preferences_controller.get("NON_EXISTENT_KEY")
    assert result is None


def test_set_new_value(preferences_controller: PreferencesController) -> None:
    """Test setting a new key-value pair in the configuration."""
    preferences_controller.set("NEW_KEY", "new_value")
    # Verify that the value was set correctly in the internal config dict
    assert preferences_controller.get("NEW_KEY") == "new_value"


def test_set_overwrite_existing_value(
    preferences_controller: PreferencesController,
) -> None:
    """Test overwriting an existing value in the configuration."""
    # Initial value is "TestPlayer"
    assert preferences_controller.get("PLAYER_NAME") == "TestPlayer"
    # Overwrite it
    preferences_controller.set("PLAYER_NAME", "NewPlayer")
    # Verify the new value
    assert preferences_controller.get("PLAYER_NAME") == "NewPlayer"


def test_save_config_calls_store(
    preferences_controller: PreferencesController, mock_config_store: MagicMock
) -> None:
    """Test that save_config() calls the underlying store's save_config method."""
    # Get the current internal config state
    current_config = preferences_controller.get_config()

    # Call the save method
    preferences_controller.save_config()

    # Assert that the store's save_config method was called once with the correct data
    mock_config_store.save_config.assert_called_once_with(current_config)


def test_save_config_after_modification(
    preferences_controller: PreferencesController, mock_config_store: MagicMock
) -> None:
    """Test that save_config() saves the modified configuration."""
    # Modify the config
    preferences_controller.set("SERVER_IP", "192.168.1.1")
    preferences_controller.set("NEW_SETTING", True)

    # Get the modified config
    modified_config = preferences_controller.get_config()

    # Save explicitly (set already saves automatically, but we test explicit save)
    original_call_count = mock_config_store.save_config.call_count
    preferences_controller.save_config()

    # Check that save_config was called again
    assert mock_config_store.save_config.call_count == original_call_count + 1
    # Get the last call (the explicit save call)
    last_call = mock_config_store.save_config.call_args
    assert last_call == ((modified_config,), {})
    assert modified_config["SERVER_IP"] == "192.168.1.1"
    assert modified_config["NEW_SETTING"] is True


def test_unset_existing_key_returns_true(
    preferences_controller: PreferencesController,
) -> None:
    """unset() removes a loaded key (case-insensitive) and reports True."""
    assert preferences_controller.unset("player_name") is True
    assert preferences_controller.get("PLAYER_NAME") is None


def test_unset_missing_key_returns_false(
    preferences_controller: PreferencesController,
) -> None:
    """unset() on an absent key reports False instead of raising."""
    assert preferences_controller.unset("NOPE") is False


def test_get_config_returns_a_copy(
    preferences_controller: PreferencesController,
) -> None:
    """Mutating the returned dict must not leak into internal state."""
    snapshot = preferences_controller.get_config()
    snapshot["PLAYER_NAME"] = "Mutated"
    snapshot["NEW"] = 1
    assert preferences_controller.get("PLAYER_NAME") == "TestPlayer"
    assert preferences_controller.get("NEW") is None


def test_reload_config_picks_up_store_changes(
    preferences_controller: PreferencesController, mock_config_store: MagicMock
) -> None:
    """reload_config() replaces the in-memory cache from the store."""
    mock_config_store.load_config.return_value = {"MODE": "new", "EXTRA": 5}
    preferences_controller.reload_config()
    assert preferences_controller.get("MODE") == "new"
    assert preferences_controller.get("EXTRA") == 5


def test_save_config_emits_only_on_store_success(
    preferences_controller: PreferencesController, mock_config_store: MagicMock
) -> None:
    """config_saved fires only when the store reports success."""
    seen: list[bool] = []
    preferences_controller.config_saved.connect(lambda: seen.append(True))

    mock_config_store.save_config.return_value = False
    assert preferences_controller.save_config() is False
    assert seen == []

    mock_config_store.save_config.return_value = True
    assert preferences_controller.save_config() is True
    assert seen == [True]


def test_first_run_flag_round_trip(
    preferences_controller: PreferencesController, mock_config_store: MagicMock
) -> None:
    """is_first_run defaults True; marking persists through save_config."""
    assert preferences_controller.is_first_run() is True
    preferences_controller.mark_first_run_shown()
    assert preferences_controller.is_first_run() is False
    saved_config = mock_config_store.save_config.call_args.args[0]
    assert saved_config["FIRST_RUN_GUIDE_SHOWN"] is True
