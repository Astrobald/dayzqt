import logging
import os
import sys
import tempfile
from collections.abc import Generator, Iterator
from typing import Any, cast

import pytest
from _pytest.main import Session
from PyQt6.QtWidgets import QApplication


@pytest.fixture(autouse=True)
def _reset_dialog_throttle() -> Iterator[None]:
    """Reset DialogFactory throttle before each test."""
    try:
        from gui.common.dialog_factory import DialogFactory

        DialogFactory.reset_throttle()
    except (ImportError, AttributeError):
        pass
    yield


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
def restore_theme_colors() -> Iterator[None]:
    """Restore the installed theme palette after a test.

    The palette is a frozen :class:`ThemePalette`: a theme change swaps the
    whole palette in via ``install_palette``. Under pytest-xdist a worker
    reuses the same interpreter for many tests, so a test that pins a theme
    would otherwise leak into the next one.

    Autouse: isolation must not depend on each test remembering to ask for
    it. Restoring the palette object is one assignment, cheaper than
    snapshotting its 78 fields.
    """
    from gui.theme.colors import current_palette, install_palette

    installed = current_palette()
    try:
        yield
    finally:
        install_palette(installed)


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


def pytest_sessionstart(session: Session) -> None:
    """
    Force Qt to use the 'offscreen' platform on Linux for headless test execution.

    This ensures tests run without displaying any UI elements.
    """
    if "linux" in sys.platform:
        os.environ["QT_QPA_PLATFORM"] = "offscreen"
        os.environ["QT_QPA_PLATFORMTHEME"] = ""
        os.environ["SDL_VIDEODRIVER"] = "offscreen"

    # Redirect XDG directories to a temp directory to prevent tests from
    # modifying the user's real cache/data/config/state directories.
    _test_base = tempfile.mkdtemp(prefix="dayzqt_test_")
    # Force-assign (not setdefault): a developer's exported XDG_* vars must
    # not leak real user directories into the test run.
    os.environ["XDG_CACHE_HOME"] = os.path.join(_test_base, "cache")
    os.environ["XDG_DATA_HOME"] = os.path.join(_test_base, "data")
    os.environ["XDG_CONFIG_HOME"] = os.path.join(_test_base, "config")
    os.environ["XDG_STATE_HOME"] = os.path.join(_test_base, "state")
    os.environ["XDG_RUNTIME_DIR"] = os.path.join(_test_base, "runtime")


def pytest_runtest_teardown(item: Any, nextitem: Any) -> None:
    """Settle pending work between tests so the worker stays stable.

    Deleting widgets here would destroy objects a later test still holds, and
    Qt frees them at interpreter shutdown anyway.
    """
    try:
        from PyQt6.QtWidgets import QApplication

        app = QApplication.instance()
        if app is not None:
            app.processEvents()
    except (ImportError, RuntimeError):
        pass

    # The async runtime is a singleton whose loop drives coroutines that may
    # touch Qt. It is drained after each test but stopped only at the end of
    # the session: stopping it per test would leave the following tests
    # without a loop.
    try:
        from core.services.async_runtime import AsyncRuntime

        runtime = AsyncRuntime()
        if runtime.is_running():
            runtime.drain_pending()
    except (ImportError, RuntimeError, OSError, ValueError, AttributeError):
        pass


def pytest_sessionfinish(session: Session, exitstatus: int) -> None:
    """Stop the async runtime before the worker tears Qt down.

    The loop drives coroutines that may create Qt objects. Once the interpreter
    starts releasing Qt, those threads must already be gone, otherwise the
    worker dies with a segmentation fault and no Python traceback.
    """
    try:
        from core.services.async_runtime import AsyncRuntime

        # Silence routine shutdown logs: they pollute the test output.
        runtime_logger = logging.getLogger("core.services.async_runtime")
        previous_level = runtime_logger.level
        runtime_logger.setLevel(logging.WARNING)
        try:
            AsyncRuntime().stop()
        finally:
            runtime_logger.setLevel(previous_level)
    except (ImportError, RuntimeError, OSError, ValueError, AttributeError):
        pass

    try:
        from PyQt6.QtWidgets import QApplication

        app = QApplication.instance()
        if app is not None:
            app.processEvents()
    except (ImportError, RuntimeError):
        pass


@pytest.fixture(scope="session")
def qapp() -> Generator[QApplication, None, None]:
    """
    Provides a QApplication instance for Qt-based tests.
    This fixture ensures that QApplication is created once per test session.
    """
    app = QApplication.instance()
    if app is None:
        app = QApplication([])
    yield cast(QApplication, app)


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
            ("dayz<script>", "dayzscript"),
            ("mod\x00test", "modtest"),
            ("test\u200b", "test"),  # Zero-width space removed correctly
            ("test\200B", "testB"),  # Some control chars remain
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
