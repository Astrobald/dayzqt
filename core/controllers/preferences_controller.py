"""Controller for managing application preferences and settings.

This module provides a controller for managing application preferences through
a configuration store. It supports getting and setting preference values,
persisting changes, and emitting signals when configuration is saved.

Classes:
    PreferencesSignals: QObject containing preference-related signals.
    PreferencesController: Controller for managing user preferences.
"""

from typing import Any

from core.interfaces.infrastructure_interfaces import (
    IConfigStore,
    IPreferencesController,
)
from core.utils.callback_signal import CallbackSignal, Marshal


class PreferencesSignals:
    """Callback signals for preference change notifications.

    Attributes:
        config_saved: Emitted when configuration is successfully saved.
    """

    def __init__(self, marshal: Marshal | None = None) -> None:
        """Initialize the preference signals."""
        self.config_saved = CallbackSignal("config_saved", marshal)


class PreferencesController(IPreferencesController):
    """Manages application preferences by interacting with a configuration store.

    Provides a simple interface for getting and setting preference values,
    persisting changes to disk, and notifying listeners via Qt signals.
    Changes are cached in memory until save_config() is called.

    Attributes:
        config_store: The underlying configuration store for persistence.
        _config: In-memory cache of configuration values.
        _signals: QObject containing Qt signals for change notifications.

    """

    def __init__(
        self,
        config_store: IConfigStore,
        signal_marshal: Marshal | None = None,
    ) -> None:
        """Initialize the PreferencesController.

        Args:
            config_store: The underlying configuration store for persistence.
            signal_marshal: Optional callable marshaling event delivery
                onto another thread (the GUI composition root passes the
                Qt main-thread hop); ``None`` delivers synchronously.

        """
        self._signals = PreferencesSignals(signal_marshal)
        self.config_store = config_store
        self._config = self.config_store.load_config()

    @property
    def config_saved(self) -> Any:
        """Access to the config_saved signal.

        Returns:
            The CallbackSignal emitted when configuration is saved.

        """
        return self._signals.config_saved

    def get(self, key: str, default: Any = None) -> Any:
        """Retrieve a value from the preferences.

        Args:
            key: The key of the preference to retrieve.
            default: The default value to return if the key is not found.

        Returns:
            The value associated with the key, or the default value if not found.

        """
        return self._config.get(key.upper(), default)

    def set(self, key: str, value: Any) -> None:
        """Set a value for a preference.

        Updates the in-memory cache with the new value. Changes are not
        persisted to disk until save_config() is called.

        Args:
            key: The key of the preference to set.
            value: The value to associate with the key.

        Note:
            Changes are not persisted until save_config() is called.

        """
        self._config[key.upper()] = value

    def unset(self, key: str) -> bool:
        """Remove a preference from the in-memory configuration.

        Args:
            key: The key of the preference to remove.

        Returns:
            True if the key existed and was removed, False otherwise.

        Note:
            Changes are not persisted until save_config() is called.

        """
        try:
            del self._config[key.upper()]
        except KeyError:
            return False
        return True

    def save_config(self) -> bool:
        """Save the current preferences to the underlying configuration store.

        Persists all in-memory configuration changes to disk and emits
        the config_saved signal to notify listeners of the change.

        Returns:
            True when the store reports the write succeeded.

        """
        success = self.config_store.save_config(self._config)
        if success:
            self.config_saved.emit()
        return success

    def get_config(self) -> dict[str, Any]:
        """Return the entire configuration dictionary.

        Returns a copy of the complete configuration dictionary to prevent
        external modification of the internal state.

        Returns:
            A copy of the complete configuration dictionary.

        """
        return self._config.copy()

    def reload_config(self) -> None:
        """Reload configuration from the underlying store.

        Invalidates the in-memory cache and reloads the configuration
        from the config store. Useful when the config file may have
        been modified externally.
        """
        self._config = self.config_store.load_config()

    def is_first_run(self) -> bool:
        """Check if this is the first run of the application.

        Returns:
            True if the first-run guide has not been shown yet, False otherwise.
        """
        return not self.get("FIRST_RUN_GUIDE_SHOWN", False)

    def mark_first_run_shown(self) -> None:
        """Mark the first-run guide as shown."""
        self.set("FIRST_RUN_GUIDE_SHOWN", True)
        self.save_config()
