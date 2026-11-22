"""
Tests for ValidationSettingsPage functionality.
"""

import asyncio
from concurrent.futures import Future
from typing import Any
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from PyQt6.QtWidgets import QApplication

from core.services.steam.steam_ownership_verifier import OwnershipStatus
from gui.main.settings.validation_settings_page import ValidationSettingsPage


def _future_with(value: Any) -> Future[Any]:
    """Build a resolved future, as async_runtime would."""
    future: Future[Any] = Future()
    future.set_result(value)
    return future


@pytest.fixture(scope="session")
def qapp() -> Any:
    """Create QApplication instance for tests."""
    app = QApplication.instance()
    if app is None:
        app = QApplication([])
    return app


@pytest.fixture
def mock_preferences_controller() -> MagicMock:
    """Mock preferences controller for testing."""
    mock = MagicMock()
    mock.get.return_value = False  # Default to disabled
    return mock


@pytest.fixture
def mock_services(
    mock_preferences_controller: MagicMock,
) -> dict[str, MagicMock]:
    """Mock services injected into the page.

    The returned mocks are the exact objects the page receives at
    construction, so assertions on them observe runtime calls.
    """
    services: dict[str, MagicMock] = {
        "workshop_api_client": MagicMock(),
        "preferences_controller": mock_preferences_controller,
        "steam_ownership_verifier": MagicMock(),
        "gui_bridge_service": MagicMock(),
    }
    services["workshop_api_client"].validate_mod_id_format.return_value = (True, "")
    services["workshop_api_client"].validate_mod_id_format.side_effect = None
    return services


@pytest.fixture
def validation_page(
    mock_services: dict[str, MagicMock],
    mock_preferences_controller: MagicMock,
    qtbot: Any,
) -> ValidationSettingsPage:
    """Create ValidationSettingsPage instance for testing."""
    page = ValidationSettingsPage(
        mock_preferences_controller,
        workshop_api_client=mock_services["workshop_api_client"],
        steam_ownership_verifier=mock_services["steam_ownership_verifier"],
    )
    qtbot.addWidget(page)
    return page


class TestValidationSettingsPage:
    """Test ValidationSettingsPage functionality."""

    def test_initialization(self, validation_page: ValidationSettingsPage) -> None:
        """Test that ValidationSettingsPage initializes correctly."""
        assert validation_page is not None
        assert hasattr(validation_page, "validate_mod_format_checkbox")
        assert hasattr(validation_page, "validate_mod_operations_checkbox")
        assert hasattr(validation_page, "verify_ownership_checkbox")

    def test_load_config_defaults(
        self,
        validation_page: ValidationSettingsPage,
        mock_preferences_controller: MagicMock,
    ) -> None:
        """Test loading default configuration."""
        validation_page.load_config(mock_preferences_controller)

        # Check that preferences controller was called for each setting
        expected_calls = [
            ("validate_mod_format_enabled", True),
            ("validate_mod_operations_enabled", True),
            ("verify_ownership_enabled", True),
        ]

        for key, default in expected_calls:
            mock_preferences_controller.get.assert_any_call(key, default)

    def test_save_config(
        self,
        validation_page: ValidationSettingsPage,
        mock_preferences_controller: MagicMock,
    ) -> None:
        """Test saving configuration."""
        # Block signals to prevent callbacks during test
        validation_page.validate_mod_format_checkbox.blockSignals(True)
        validation_page.verify_ownership_checkbox.blockSignals(True)
        validation_page.validate_mod_operations_checkbox.blockSignals(True)

        try:
            # Set some values
            validation_page.validate_mod_format_checkbox.setChecked(True)
            validation_page.verify_ownership_checkbox.setChecked(True)
            validation_page.save_config(mock_preferences_controller)
        finally:
            # Re-enable signals
            validation_page.validate_mod_format_checkbox.blockSignals(False)
            validation_page.verify_ownership_checkbox.blockSignals(False)
            validation_page.validate_mod_operations_checkbox.blockSignals(False)

        # Check that preferences controller was called to save values
        mock_preferences_controller.set.assert_any_call(
            "validate_mod_format_enabled", True
        )
        mock_preferences_controller.set.assert_any_call(
            "verify_ownership_enabled", True
        )

    @patch.object(ValidationSettingsPage, "_show_message")
    def test_validate_mod_format_callback_enabled(
        self,
        mock_show_message: MagicMock,
        validation_page: ValidationSettingsPage,
        mock_services: dict[str, MagicMock],
    ) -> None:
        """Test mod format validation callback when enabled."""
        services = mock_services

        # Trigger the callback
        validation_page._on_validate_mod_format_toggled(True)

        # Check that workshop client was called
        services["workshop_api_client"].validate_mod_id_format.assert_called_once()

        # No message should be shown for successful validation
        mock_show_message.assert_not_called()

    @patch.object(ValidationSettingsPage, "_show_message")
    def test_validate_mod_format_callback_disabled(
        self, mock_show_message: MagicMock, validation_page: ValidationSettingsPage
    ) -> None:
        """Test mod format validation callback when disabled."""
        # Trigger the callback
        validation_page._on_validate_mod_format_toggled(False)

        # No message should be shown when disabling
        mock_show_message.assert_not_called()

    @patch("gui.main.settings.validation_settings_page.async_runtime")
    @patch.object(ValidationSettingsPage, "_show_validation_message")
    def test_verify_ownership_submits_coroutine_not_call(
        self,
        mock_show_message: MagicMock,
        mock_runtime: MagicMock,
        validation_page: ValidationSettingsPage,
        mock_services: dict[str, MagicMock],
    ) -> None:
        """The verifier must be awaited, never called without ``await``.

        ``verify_dayz_ownership`` is a coroutine function: if the page called it
        without submitting it to the async runtime, the check would silently
        never happen and ownership would never be verified.
        """
        services = mock_services
        mock_prefs = services["preferences_controller"]
        mock_prefs.get.side_effect = lambda key, default="": (
            "76561199645006575" if key == "USER_STEAM_ID" else default
        )
        ownership_verifier = services["steam_ownership_verifier"]
        ownership_verifier.verify_dayz_ownership = AsyncMock(
            return_value=OwnershipStatus.OWNED
        )
        mock_runtime.submit_coroutine.return_value = MagicMock()

        validation_page._on_verify_ownership_toggled(True)

        calls = ownership_verifier.verify_dayz_ownership.call_args_list
        assert calls, "verify_dayz_ownership was never called"
        # The argument passed to submit_coroutine must be a real coroutine.
        submitted = mock_runtime.submit_coroutine.call_args[0][0]
        assert asyncio.iscoroutine(
            submitted
        ), "verify_dayz_ownership must be submitted as an awaitable coroutine"
        submitted.close()

    @patch.object(ValidationSettingsPage, "_show_validation_message")
    def test_verify_ownership_unverifiable_warns(
        self,
        mock_show_message: MagicMock,
        validation_page: ValidationSettingsPage,
    ) -> None:
        """An UNVERIFIABLE status warns instead of failing silently."""
        validation_page._on_ownership_result(
            _future_with(OwnershipStatus.UNVERIFIABLE), "76561199645006575"
        )

        mock_show_message.assert_called_once()
        assert mock_show_message.call_args[0][0] == "Ownership Verification Unavailable"

    @patch.object(ValidationSettingsPage, "_show_validation_message")
    def test_verify_ownership_not_owned_blocks(
        self,
        mock_show_message: MagicMock,
        validation_page: ValidationSettingsPage,
    ) -> None:
        """A NOT_OWNED status is reported as a critical failure."""
        validation_page._on_ownership_result(
            _future_with(OwnershipStatus.NOT_OWNED), "76561199645006575"
        )

        mock_show_message.assert_called_once()
        args = mock_show_message.call_args[0]
        assert args[0] == "Ownership Verification Failed"
        assert args[2] == "critical"

    @patch.object(ValidationSettingsPage, "_show_message")
    def test_deliver_message_off_gui_thread_emits_signal(
        self,
        mock_show_message: MagicMock,
        validation_page: ValidationSettingsPage,
    ) -> None:
        """Off-GUI delivery must emit the queued signal, not recurse."""
        received: list[tuple[str, str, str]] = []
        validation_page._ownership_signals.message_ready.connect(
            lambda title, message, kind: received.append((title, message, kind))
        )
        with patch("PyQt6.QtCore.QThread.currentThread", return_value=MagicMock()):
            validation_page._deliver_message("Title", "Body", "warning")
        assert received == [("Title", "Body", "warning")]
        mock_show_message.assert_called_once_with("Title", "Body", "warning")

    @patch.object(ValidationSettingsPage, "_show_validation_message")
    def test_verify_ownership_callback_enabled_no_steam_id(
        self,
        mock_show_message: MagicMock,
        validation_page: ValidationSettingsPage,
        mock_preferences_controller: MagicMock,
    ) -> None:
        """Test ownership verification callback when enabled but no Steam ID."""
        mock_preferences_controller.get.return_value = ""

        validation_page._on_verify_ownership_toggled(True)

        mock_show_message.assert_called_once()
        args = mock_show_message.call_args
        assert args[0][0] == "Steam ID Required"
        assert "Please set your Steam ID in Steam settings first." in args[0][1]

    def test_reset_to_defaults(
        self,
        validation_page: ValidationSettingsPage,
        mock_preferences_controller: MagicMock,
    ) -> None:
        """Test resetting to the DefaultConfig values."""
        validation_page.reset_to_defaults(mock_preferences_controller)

        # Defaults come from DefaultConfig, not hardcoded True/False values
        assert validation_page.validate_mod_format_checkbox.isChecked()
        assert validation_page.validate_mod_operations_checkbox.isChecked()
        assert validation_page.verify_ownership_checkbox.isChecked()

    def test_removed_options_have_no_widgets(
        self, validation_page: ValidationSettingsPage
    ) -> None:
        """Options removed for having no runtime effect stay absent."""
        for attr in (
            "validate_steam_subscription_checkbox",
            "validation_interval_spin",
            "strict_validation_checkbox",
            "auto_validate_downloads_checkbox",
        ):
            assert not hasattr(validation_page, attr), attr


class TestValidationSettingsPageExtra:
    """Cover remaining branches of ValidationSettingsPage."""

    @pytest.fixture
    def page(
        self,
        mock_preferences_controller: MagicMock,
        qtbot: Any,
    ) -> ValidationSettingsPage:
        page = ValidationSettingsPage(mock_preferences_controller)
        qtbot.addWidget(page)
        return page

    def test_connect_signals_idempotent(self, page: ValidationSettingsPage) -> None:
        page._connect_signals()
        assert page._signals_connected is True
        # Second call returns early without error
        page._connect_signals()

    @patch.object(ValidationSettingsPage, "_show_message")
    def test_mod_format_no_client_warns(
        self,
        mock_show: MagicMock,
        page: ValidationSettingsPage,
    ) -> None:
        page._on_validate_mod_format_toggled(True)
        mock_show.assert_called_once()
        assert mock_show.call_args[0][0] == "Service not available"

    @patch.object(ValidationSettingsPage, "_show_validation_message")
    def test_mod_format_invalid_shows_critical(
        self,
        mock_show: MagicMock,
        page: ValidationSettingsPage,
        mock_services: dict[str, MagicMock],
    ) -> None:
        page._workshop_api_client = mock_services["workshop_api_client"]
        mock_services["workshop_api_client"].validate_mod_id_format.return_value = (
            False,
            "bad id",
        )
        page._on_validate_mod_format_toggled(True)
        mock_show.assert_called_once()
        assert mock_show.call_args[0][0] == "Validation Test Failed"
        assert mock_show.call_args[0][2] == "critical"

    @patch.object(ValidationSettingsPage, "_show_message")
    def test_mod_operations_no_client_warns(
        self,
        mock_show: MagicMock,
        page: ValidationSettingsPage,
    ) -> None:
        page._on_validate_mod_operations_toggled(True)
        mock_show.assert_called_once()
        assert mock_show.call_args[0][0] == "Service not available"

    @patch.object(ValidationSettingsPage, "_show_validation_message")
    def test_mod_operations_invalid_shows_critical(
        self,
        mock_show: MagicMock,
        page: ValidationSettingsPage,
        mock_services: dict[str, MagicMock],
    ) -> None:
        page._workshop_api_client = mock_services["workshop_api_client"]
        mock_services["workshop_api_client"].validate_mod_id_format.return_value = (
            False,
            "bad op",
        )
        page._on_validate_mod_operations_toggled(True)
        mock_show.assert_called_once()
        assert mock_show.call_args[0][0] == "Validation Test Failed"

    @patch.object(ValidationSettingsPage, "_show_message")
    def test_verify_ownership_no_verifier_warns(
        self,
        mock_show: MagicMock,
        page: ValidationSettingsPage,
        mock_preferences_controller: MagicMock,
    ) -> None:
        mock_preferences_controller.get.return_value = "76561198000000000"
        page._on_verify_ownership_toggled(True)
        mock_show.assert_called_once()
        assert mock_show.call_args[0][0] == "Service not available"

    @patch("gui.main.settings.validation_settings_page.async_runtime")
    def test_verify_ownership_submit_error_logged(
        self,
        mock_runtime: MagicMock,
        page: ValidationSettingsPage,
        mock_preferences_controller: MagicMock,
        mock_services: dict[str, MagicMock],
    ) -> None:
        mock_preferences_controller.get.return_value = "76561198000000000"
        page._steam_ownership_verifier = mock_services["steam_ownership_verifier"]
        mock_runtime.submit_coroutine.side_effect = RuntimeError("no loop")
        page._on_verify_ownership_toggled(True)
        # Error swallowed, no exception propagated

    @patch.object(ValidationSettingsPage, "_show_validation_message")
    def test_ownership_result_cancelled_returns(
        self,
        mock_show: MagicMock,
        page: ValidationSettingsPage,
    ) -> None:
        future: Future[Any] = Future()
        future.cancel()
        page._on_ownership_result(future, "76561198000000000")
        mock_show.assert_not_called()

    @patch.object(ValidationSettingsPage, "_show_validation_message")
    def test_ownership_result_exception_warns(
        self,
        mock_show: MagicMock,
        page: ValidationSettingsPage,
    ) -> None:
        future: Future[Any] = Future()
        future.set_exception(RuntimeError("api down"))
        page._on_ownership_result(future, "76561198000000000")
        mock_show.assert_called_once()
        assert mock_show.call_args[0][0] == "Ownership Verification Unavailable"

    @patch.object(ValidationSettingsPage, "_show_validation_message")
    def test_ownership_result_owned_no_message(
        self,
        mock_show: MagicMock,
        page: ValidationSettingsPage,
    ) -> None:
        page._on_ownership_result(
            _future_with(OwnershipStatus.OWNED), "76561198000000000"
        )
        mock_show.assert_not_called()

    @patch("gui.main.settings.validation_settings_page.DialogFactory")
    def test_show_message_warning(
        self,
        mock_factory: MagicMock,
        page: ValidationSettingsPage,
        mock_preferences_controller: MagicMock,
    ) -> None:
        page._show_message("T", "M", "warning")
        mock_factory.warning.assert_called_once()

    @patch("gui.main.settings.validation_settings_page.DialogFactory")
    def test_show_message_error(
        self,
        mock_factory: MagicMock,
        page: ValidationSettingsPage,
        mock_preferences_controller: MagicMock,
    ) -> None:
        page._show_message("T", "M", "error")
        mock_factory.critical.assert_called_once()

    @patch("gui.main.settings.validation_settings_page.DialogFactory")
    def test_show_message_information(
        self,
        mock_factory: MagicMock,
        page: ValidationSettingsPage,
        mock_preferences_controller: MagicMock,
    ) -> None:
        page._show_message("T", "M", "information")
        mock_factory.information.assert_called_once()

    @patch.object(ValidationSettingsPage, "_show_message")
    def test_mod_operations_unchecked_returns(
        self,
        mock_show: MagicMock,
        page: ValidationSettingsPage,
    ) -> None:
        page._on_validate_mod_operations_toggled(False)
        mock_show.assert_not_called()

    @patch.object(ValidationSettingsPage, "_show_validation_message")
    def test_verify_ownership_unchecked_returns(
        self,
        mock_show: MagicMock,
        page: ValidationSettingsPage,
    ) -> None:
        page._on_verify_ownership_toggled(False)
        mock_show.assert_not_called()

    @patch.object(ValidationSettingsPage, "_show_message")
    def test_show_validation_message_delegates(
        self,
        mock_show: MagicMock,
        page: ValidationSettingsPage,
    ) -> None:
        page._show_validation_message("T", "M", "warning")
        mock_show.assert_called_once_with("T", "M", "warning")
