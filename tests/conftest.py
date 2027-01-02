"""Pytest fixtures and hook implementations for the test suite."""

# pyright: reportUnusedFunction=false
# Pytest fixtures and hook implementations are invoked by the framework,
# never by name, so they always look unused to static analysis.
import logging
from collections.abc import Iterator
from typing import Any

import pytest

pytest_plugins = ["tests.qt_lifecycle"]


@pytest.fixture(autouse=True)
def _clear_app_config_cache() -> Iterator[None]:
    """Clear AppConfig lru_cache before each test to pick up env changes."""
    try:
        from core.config.app_config import AppConfig

        for method_name in (
            "get_user_config_dir",
            "get_user_data_dir",
            "get_user_cache_dir",
            "get_user_state_dir",
            "get_user_runtime_dir",
        ):
            method = getattr(AppConfig, method_name, None)
            if method is not None and hasattr(method, "cache_clear"):
                method.cache_clear()
    except (ImportError, AttributeError):
        pass
    yield


@pytest.fixture(autouse=True)
def _mock_keyring(monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    """Neutralize the system keyring backend in tests.

    Without this, ``SecureConfigStorage._init_keyring`` probes the real
    keyring, which can block on a D-Bus unlock prompt in headless
    environments. The fake keeps a per-test dict so store/get round-trips
    behave like a working keyring.
    """
    import keyring

    store: dict[tuple[str, str], str] = {}

    def _set(service: str, username: str, password: str) -> None:
        store[(service, username)] = password

    def _get(service: str, username: str) -> str | None:
        return store.get((service, username))

    def _delete(service: str, username: str) -> None:
        store.pop((service, username), None)

    monkeypatch.setattr(keyring, "set_password", _set)
    monkeypatch.setattr(keyring, "delete_password", _delete)
    monkeypatch.setattr(keyring, "get_password", _get)
    yield


@pytest.fixture(autouse=True)
def _reset_i18n_state() -> Iterator[None]:
    """Restore the English fallback catalog after each test.

    ``setup_i18n`` mutates process-wide gettext state. Under pytest-xdist a
    worker reuses the same interpreter for many tests, so a test that
    activates another language — e.g. the GUI bootstrap resolving the French
    system locale — would otherwise leak translations into unrelated tests.
    """
    yield
    try:
        from core.i18n import SOURCE_LANGUAGE, setup_i18n

        setup_i18n(SOURCE_LANGUAGE)
    except (ImportError, AttributeError, RuntimeError):
        pass


@pytest.fixture(autouse=True)
def _mute_root_logger_after_test() -> Iterator[None]:
    """Keep the root logger quiet between tests.

    Some GUI tests call ``gui:setup_logging`` or ``main_qt`` which install a
    ``SafeStreamHandler`` on the root logger writing to stdout. That pollutes
    the pytest output with applicative INFO/DEBUG records (e.g. server
    refresh logs) for every subsequent test. After each test, strip such
    handlers and reset the level to WARNING so the CI log stays readable.
    ``caplog`` manages its own handler and tears it down independently, so
    this cleanup does not interfere with log capture assertions.
    """
    root_logger = logging.getLogger()
    yield
    for handler in root_logger.handlers[:]:
        if isinstance(handler, logging.StreamHandler):
            root_logger.removeHandler(handler)
    root_logger.setLevel(logging.WARNING)


@pytest.fixture(autouse=True)
def _reset_signal_manager() -> Iterator[None]:
    """Reset the SignalManager singleton around each test.

    ``SignalManager`` is a process-wide singleton whose shutdown flag and
    worker registry are mutated by ``Worker`` lifecycle and ``cleanup()``
    paths. Under pytest-xdist a worker reuses the interpreter across tests,
    so a test that requests shutdown would otherwise silently disable every
    later ``Worker`` in the same process.
    """
    try:
        from core.utils.signal_manager import SignalManager

        SignalManager.reset()
    except (ImportError, AttributeError, RuntimeError, ValueError):
        pass
    yield
    try:
        from core.utils.signal_manager import SignalManager

        SignalManager.reset()
    except (ImportError, AttributeError, RuntimeError, ValueError):
        pass


@pytest.fixture
def sample_search_inputs() -> dict[str, Any]:
    """Sample search inputs for testing."""
    return {
        "valid": [
            "dayz",
            "DayZ Expansion",
            "mod_123",
            "test@mod.com",
            "search[123]",
            "test-mod_name",
            "12345",
            "   spaced   ",
        ],
        "sanitized": [
            ("dayz<script>", "dayz<script>"),
            ("mod\x00test", "modtest"),
            ("test\u200b", "test"),  # Zero-width space removed correctly
            ("test\200B", "testB"),  # \x80 control char removed
        ],
        "length_limited": [
            ("a" * 100, "a" * 100, True),  # Exactly at limit
            ("a" * 101, "a" * 100, False),  # Over limit
            ("a" * 1000, "a" * 100, False),  # Way over limit
        ],
        "edge_cases": [
            ("", "", True),  # Empty
            ("   ", "", False),  # Only spaces
            ("___", "___", True),  # Only underscores
            ("---", "---", True),  # Only dashes
        ],
    }


@pytest.fixture
def sample_password_inputs() -> dict[str, Any]:
    """Sample password inputs for testing."""
    return {
        "valid": [
            "password123",
            "P@ssw0rd!",
            "my_secure_password",
            "complex-p@ss_w0rd#123",
        ],
        "sanitized": [
            ("pass\x00word", "password"),
            ("test\x08backspace", "testbackspace"),
            ("test\x1bescape", "testescape"),
            ("pass\x7fdelete", "passdelete"),
        ],
        "length_limited": [
            ("a" * 128, "a" * 128, True),  # Exactly at limit
            ("a" * 129, "a" * 128, False),  # Over limit
        ],
        "control_chars": [
            ("password\n\r", "password"),
            ("test\ttab", "testtab"),
            ("line1\nline2", "line1line2"),
        ],
    }


@pytest.fixture
def dos_attack_inputs() -> dict[str, str]:
    """Sample DoS attack inputs for testing."""
    return {
        "very_long": "a" * 10000,
        "many_special": "!@#$%^&*()[]{}<>?/\\|`~;:'\"" * 100,
        "mixed_attack": "a" * 5000 + "\x00" * 100 + "<script>" * 50,
        "unicode_heavy": "\u200b\u200c\u200d\ufeff" * 1000 + "test" * 100,
    }
