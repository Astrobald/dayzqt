# pyright: reportUnusedFunction=false
# Pytest hooks and fixtures are invoked by the framework, never by name,
# so they always look unused to static analysis.
"""Qt lifecycle plugin for the test suite.

Owns the process-wide machinery that keeps Qt stable under pytest:
headless platform selection, XDG/temp isolation, the ``QTimer.singleShot``
receiver guard, top-level widget cleanup between tests, the shared
``qapp`` fixture, and async-runtime draining.

Loaded via ``pytest_plugins`` in ``tests/conftest.py``.
"""

import contextlib
import logging
import os
import shutil
import sys
import tempfile
from collections.abc import Callable, Generator
from typing import Any, cast

import pytest
from _pytest.main import Session
from PyQt6.QtCore import QCoreApplication
from PyQt6.QtWidgets import QApplication


def _collect_qobject_refs(func: Callable[..., Any]) -> list[Any]:
    """Collect the QObject instances a callable can reach.

    Covers bound methods (``__self__``), closure cells, and
    ``functools.partial`` targets/arguments — the usual shapes of
    ``QTimer.singleShot`` callbacks in this codebase.
    """
    from PyQt6.QtCore import QObject

    refs: list[Any] = []
    candidates: list[Any] = [func]
    partial_func = getattr(func, "func", None)
    if partial_func is not None:
        candidates.append(partial_func)
        candidates.extend(getattr(func, "args", ()))
    for candidate in candidates:
        if isinstance(candidate, QObject):
            refs.append(candidate)
            continue
        bound_self = getattr(candidate, "__self__", None)
        if isinstance(bound_self, QObject):
            refs.append(bound_self)
        for cell in getattr(candidate, "__closure__", None) or ():
            try:
                value = cell.cell_contents
            except ValueError:
                continue
            if isinstance(value, QObject):
                refs.append(value)
    return refs


def _install_single_shot_guard() -> None:
    """Guard ``QTimer.singleShot`` against stale QObject receivers.

    PyQt6 only exposes the context-free ``singleShot(msec, functor)``
    overload: the timer fires even when the widget a bound method or
    closure belongs to has been destroyed, and invoking the callable then
    segfaults the worker inside ``QTimer::timeout`` delivery. This wrapper
    keeps the original call untouched for tests that patch
    ``QTimer.singleShot`` themselves, and otherwise skips the callback when
    any QObject it can reach was deleted meanwhile.
    """
    from PyQt6 import sip
    from PyQt6.QtCore import QTimer

    try:
        from gui.common.gui_thread_safe import qobject_references
    except Exception:  # pylint: disable=broad-exception-caught
        qobject_references = _collect_qobject_refs

    original = QTimer.singleShot

    def _guarded(msec: int, *args: Any) -> None:
        slot: Any = args[-1] if args else None
        refs = qobject_references(slot) if callable(slot) else []
        if not refs:
            original(msec, *args)
            return

        def _run() -> None:
            if all(not sip.isdeleted(ref) for ref in refs):
                slot()

        if len(args) == 2:
            original(msec, args[0], _run)
        else:
            original(msec, _run)

    QTimer.singleShot = staticmethod(_guarded)  # type: ignore[assignment]


with contextlib.suppress(Exception):  # pylint: disable=broad-exception-caught
    _install_single_shot_guard()


_ROOT_LOGGING_SNAPSHOT: tuple[int, list[logging.Handler]] | None = None
_WIDGET_SNAPSHOT_KEY = "dayzqt_toplevel_widget_snapshot"
_WIDGET_FIXTURE_SCOPES_KEY = "dayzqt_fixture_widget_scopes"
_TEST_BASE_DIR: str | None = None


@pytest.hookimpl(wrapper=True)
def pytest_fixture_setup(fixturedef: Any, request: Any) -> Generator[Any, None, None]:
    """Record which top-level widgets each fixture creates, with its scope.

    Function-scoped fixture widgets are recreated per test, so they are
    safe to collect at teardown; module/session ones must survive. The
    marks live in the item's stash, so they die with the test.

    Uses the module-level ``QApplication``: tests patching
    ``PyQt6.QtWidgets.QApplication`` would otherwise hand us a mock here.
    """
    instance = QApplication.instance()
    qapp = instance if isinstance(instance, QApplication) else None
    before = set(qapp.topLevelWidgets()) if qapp is not None else set()
    result = yield
    try:
        node_stash = getattr(request.node, "stash", None)
        if qapp is not None and node_stash is not None:
            scopes = node_stash.get(_WIDGET_FIXTURE_SCOPES_KEY, None)
            if scopes is None:
                scopes = {}
                node_stash[_WIDGET_FIXTURE_SCOPES_KEY] = scopes
            for widget in qapp.topLevelWidgets():
                if widget not in before:
                    scopes[widget] = fixturedef.scope
    except (AttributeError, RuntimeError, TypeError):
        pass
    return result


@pytest.hookimpl(trylast=True)
def pytest_runtest_setup(item: Any) -> None:
    """Snapshot top-level widgets once fixtures are set up.

    Runs after fixture setup so widgets owned by session/module-scoped
    fixtures are part of the baseline and never collected by the teardown
    diff.
    """
    try:
        instance = QApplication.instance()
        app = instance if isinstance(instance, QApplication) else None
        item.stash[_WIDGET_SNAPSHOT_KEY] = (
            set(app.topLevelWidgets()) if app is not None else set()
        )
    except (ImportError, RuntimeError, AttributeError):
        item.stash[_WIDGET_SNAPSHOT_KEY] = set()


def pytest_sessionstart(session: Session) -> None:
    """
    Force Qt to use the 'offscreen' platform on Linux for headless test execution.

    This ensures tests run without displaying any UI elements.
    """
    global _ROOT_LOGGING_SNAPSHOT
    root_logger = logging.getLogger()
    _ROOT_LOGGING_SNAPSHOT = (root_logger.level, list(root_logger.handlers))

    # Mute application logging during the test session: some GUI tests call
    # setup_logging() which installs a SafeStreamHandler on the root logger
    # writing to stdout, polluting the pytest output with INFO/DEBUG records.
    for handler in root_logger.handlers[:]:
        root_logger.removeHandler(handler)
    root_logger.setLevel(logging.WARNING)
    if "linux" in sys.platform:
        os.environ["QT_QPA_PLATFORM"] = "offscreen"
        os.environ["QT_QPA_PLATFORMTHEME"] = ""
        os.environ["SDL_VIDEODRIVER"] = "offscreen"

    global _TEST_BASE_DIR
    # Redirect XDG directories to a temp directory to prevent tests from
    # modifying the user's real cache/data/config/state directories.
    _TEST_BASE_DIR = tempfile.mkdtemp(prefix="dayzqt_test_")
    _test_base = _TEST_BASE_DIR
    # Force-assign (not setdefault): a developer's exported XDG_* vars must
    # not leak real user directories into the test run.
    os.environ["XDG_CACHE_HOME"] = os.path.join(_test_base, "cache")
    os.environ["XDG_DATA_HOME"] = os.path.join(_test_base, "data")
    os.environ["XDG_CONFIG_HOME"] = os.path.join(_test_base, "config")
    os.environ["XDG_STATE_HOME"] = os.path.join(_test_base, "state")
    os.environ["XDG_RUNTIME_DIR"] = os.path.join(_test_base, "runtime")


@pytest.hookimpl(trylast=True)
def pytest_runtest_teardown(item: Any, nextitem: Any) -> None:
    """Settle pending work between tests so the worker stays stable.

    Deleting widgets here would destroy objects a later test still holds, and
    Qt frees them at interpreter shutdown anyway.
    """
    try:
        app: QCoreApplication | None = QApplication.instance()
        if app is not None:
            app.processEvents()
    except (ImportError, RuntimeError):
        pass

    # The async runtime is a singleton whose loop drives coroutines that may
    # touch Qt. It is drained after each test but stopped only at the end of
    # the session: stopping it per test would leave the following tests
    # without a loop.
    try:
        from core.async_runtime import AsyncRuntime

        runtime = AsyncRuntime()
        if runtime.is_running():
            runtime.drain_pending()
    except (ImportError, RuntimeError, OSError, ValueError, AttributeError):
        pass

    # Delete top-level widgets created during this test. Widgets abandoned by
    # a test stay alive forever otherwise, and any later global repaint —
    # e.g. ``QApplication.setStyleSheet`` — polishes them and can segfault on
    # stale state. The snapshot diff keeps widgets owned by session/module
    # fixtures and anything a later test could still reference.
    before = item.stash.get(_WIDGET_SNAPSHOT_KEY, None)
    if before is None:
        return
    try:
        from PyQt6.QtCore import QEvent

        instance = QApplication.instance()
        qapp = instance if isinstance(instance, QApplication) else None
        if qapp is None:
            return
        fixture_scopes = item.stash.get(_WIDGET_FIXTURE_SCOPES_KEY, None) or {}
        deleted = False
        for widget in qapp.topLevelWidgets():
            # Test-body widgets are outside the setup snapshot; function-
            # scoped fixture widgets are recreated per test. Module/session
            # fixture widgets are neither and stay protected.
            if widget not in before or fixture_scopes.get(widget) == "function":
                widget.deleteLater()
                deleted = True
        if deleted:
            qapp.sendPostedEvents(None, QEvent.Type.DeferredDelete)
            qapp.processEvents()
    except (ImportError, RuntimeError, AttributeError):
        pass


def pytest_sessionfinish(session: Session, exitstatus: int) -> None:
    """Stop the async runtime before the worker tears Qt down.

    The loop drives coroutines that may create Qt objects. Once the interpreter
    starts releasing Qt, those threads must already be gone, otherwise the
    worker dies with a segmentation fault and no Python traceback.
    """
    global _ROOT_LOGGING_SNAPSHOT
    if _ROOT_LOGGING_SNAPSHOT is not None:
        root_logger = logging.getLogger()
        for handler in root_logger.handlers[:]:
            root_logger.removeHandler(handler)
        root_logger.level, handlers = _ROOT_LOGGING_SNAPSHOT
        for handler in handlers:
            root_logger.addHandler(handler)
        _ROOT_LOGGING_SNAPSHOT = None
    try:
        from core.async_runtime import AsyncRuntime

        # Silence routine shutdown logs: they pollute the test output.
        runtime_logger = logging.getLogger("core.async_runtime")
        previous_level = runtime_logger.level
        runtime_logger.setLevel(logging.WARNING)
        try:
            AsyncRuntime().stop()
        finally:
            runtime_logger.setLevel(previous_level)
    except (ImportError, RuntimeError, OSError, ValueError, AttributeError):
        pass

    try:
        app: QCoreApplication | None = QApplication.instance()
        if app is not None:
            app.processEvents()
    except (ImportError, RuntimeError):
        pass

    global _TEST_BASE_DIR
    if _TEST_BASE_DIR is not None:
        shutil.rmtree(_TEST_BASE_DIR, ignore_errors=True)
        _TEST_BASE_DIR = None


@pytest.fixture(scope="session")
def qapp() -> Generator[QApplication, None, None]:
    """
    Provides a QApplication instance for Qt-based tests.
    This fixture ensures that QApplication is created once per test session.
    """
    app: QCoreApplication | None = QApplication.instance()
    if app is None:
        app = QApplication([])
    yield cast(QApplication, app)
