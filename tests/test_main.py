"""Tests for the top-level ``main.py`` entry point.

``main.py`` performs process-wide setup (argv parsing, logging,
exception hooks) inside ``_bootstrap`` so importing the module is
side-effect free; these tests exercise the pure helpers and the
dispatch logic without bootstrapping the process.
"""

from __future__ import annotations

import argparse
import logging
import os
import subprocess
import sys
import types
from pathlib import Path
from typing import Any
from unittest.mock import MagicMock

import pytest

import main as main_mod

REPO_ROOT = Path(__file__).resolve().parents[1]


def _args(**overrides: Any) -> argparse.Namespace:
    base = {
        "frontend": None,
        "verbose": False,
        "trace": False,
        "quiet": False,
        "silent": False,
        "force_x11": False,
        "force_wayland": False,
        "no_wayland": False,
        "log_file": None,
    }
    base.update(overrides)
    return argparse.Namespace(**base)


def _state(
    args: argparse.Namespace | None = None,
    unknown_args: list[str] | None = None,
    log_level_override: int | None = None,
    cli_platform: str | None = None,
) -> main_mod._Bootstrap:
    return main_mod._Bootstrap(
        args=args or _args(),
        unknown_args=unknown_args or [],
        log_level_override=log_level_override,
        cli_platform=cli_platform,
    )


def test_import_does_not_bootstrap() -> None:
    """Importing ``main`` in a fresh interpreter must not bootstrap."""
    result = subprocess.run(
        [
            sys.executable,
            "-c",
            "import main; assert main._BOOTSTRAP is None",
        ],
        cwd=REPO_ROOT,
        capture_output=True,
        text=True,
        timeout=60,
    )
    assert not result.returncode, result.stderr


def test_resolve_frontend_explicit_flag() -> None:
    assert main_mod._resolve_frontend(_args(frontend="cli"), ["x"]) == "cli"


def test_resolve_frontend_normalizes_case() -> None:
    assert main_mod._resolve_frontend(_args(frontend="QT"), []) == "qt"


def test_resolve_frontend_env_var_normalizes_case(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("FRONTEND", " Cli ")
    assert main_mod._resolve_frontend(_args(), []) == "cli"


def test_resolve_frontend_env_var(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("FRONTEND", "cli")
    assert main_mod._resolve_frontend(_args(), []) == "cli"


def test_resolve_frontend_cli_detection() -> None:
    assert main_mod._resolve_frontend(_args(), ["servers", "list"]) == "cli"


def test_resolve_frontend_default_qt() -> None:
    assert main_mod._resolve_frontend(_args(), []) == "qt"


def test_cli_argv_reinjects_verbose() -> None:
    argv = main_mod._cli_argv(_args(verbose=True), ["servers", "list"])
    assert argv == ["-v", "servers", "list"]


def test_cli_argv_trace_also_maps_to_verbose() -> None:
    argv = main_mod._cli_argv(_args(trace=True), ["servers", "list"])
    assert argv == ["-v", "servers", "list"]


def test_cli_argv_no_flag_unchanged() -> None:
    argv = main_mod._cli_argv(_args(), ["servers", "list"])
    assert argv == ["servers", "list"]


def test_cli_argv_does_not_duplicate_flag() -> None:
    argv = main_mod._cli_argv(_args(verbose=True), ["-v", "servers"])
    assert argv == ["-v", "servers"]


def test_main_dispatches_to_cli(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    state = _state(args=_args(frontend="cli"), unknown_args=["servers", "list"])
    monkeypatch.setattr(main_mod, "_bootstrap", lambda argv=None: state)
    cli_main = MagicMock(return_value=0)
    cli_module = types.ModuleType("core.cli.main")
    cli_module.main = cli_main  # type: ignore[attr-defined]
    monkeypatch.setitem(sys.modules, "core.cli.main", cli_module)

    assert not main_mod.main(["ignored"])
    cli_main.assert_called_once_with(["servers", "list"])


def test_main_unknown_frontend_falls_back_to_cli(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    state = _state(args=_args(frontend="bogus"))
    monkeypatch.setattr(main_mod, "_bootstrap", lambda argv=None: state)

    gui_module = types.ModuleType("gui")

    def _resolve(name: str) -> Any:
        raise KeyError(f"Unknown frontend '{name}'")

    gui_module.resolve = _resolve  # type: ignore[attr-defined]
    monkeypatch.setitem(sys.modules, "gui", gui_module)
    cli_main = MagicMock(return_value=0)
    cli_module = types.ModuleType("core.cli.main")
    cli_module.main = cli_main  # type: ignore[attr-defined]
    monkeypatch.setitem(sys.modules, "core.cli.main", cli_module)

    assert not main_mod.main()
    cli_main.assert_called_once_with([])


def test_ensure_stderr_writable_replaces_broken_pipe(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A closed stderr pipe is swapped for devnull instead of raising."""
    broken = MagicMock()
    broken.write.side_effect = BrokenPipeError(32, "Broken pipe")
    broken.flush.side_effect = BrokenPipeError(32, "Broken pipe")
    monkeypatch.setattr(sys, "stderr", broken)

    main_mod._ensure_stderr_writable()

    assert sys.stderr is not broken
    assert sys.stderr is not None
    sys.stderr.write("probe")
    sys.stderr.flush()


def test_ensure_stderr_writable_keeps_working_stderr(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A healthy stderr is left untouched."""
    healthy = MagicMock()
    monkeypatch.setattr(sys, "stderr", healthy)

    main_mod._ensure_stderr_writable()

    assert sys.stderr is healthy


def test_ensure_stderr_writable_handles_missing_stderr(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """sys.stderr=None (windowed pythonw-style launch) falls back to devnull."""
    monkeypatch.setattr(sys, "stderr", None)

    main_mod._ensure_stderr_writable()

    assert sys.stderr is not None
    sys.stderr.write("probe")
    sys.stderr.flush()


def test_ensure_stderr_writable_handles_closed_stderr(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A closed text stream raises ValueError on write -> devnull fallback."""
    import io

    closed = io.StringIO()
    closed.close()
    monkeypatch.setattr(sys, "stderr", closed)

    main_mod._ensure_stderr_writable()

    assert sys.stderr is not closed
    assert sys.stderr is not None
    sys.stderr.write("probe")
    sys.stderr.flush()


def test_bootstrap_normalizes_quoted_qt_platform(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A quoted-but-valid QT_QPA_PLATFORM is written back without quotes."""
    monkeypatch.setattr(main_mod, "_BOOTSTRAP", None)
    monkeypatch.setattr(main_mod, "install_global_excepthooks", lambda: None)
    monkeypatch.setenv("QT_QPA_PLATFORM", '"xcb"')

    main_mod._bootstrap([])

    assert os.environ["QT_QPA_PLATFORM"] == "xcb"


def test_bootstrap_parses_and_caches(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """``_bootstrap`` runs once and exposes the parsed arguments."""
    monkeypatch.setattr(main_mod, "_BOOTSTRAP", None)
    monkeypatch.setattr(main_mod, "install_global_excepthooks", lambda: None)

    state = main_mod._bootstrap(["--verbose", "--frontend", "cli"])
    assert state.args.verbose is True
    assert state.args.frontend == "cli"
    assert not state.unknown_args
    assert state.log_level_override == logging.DEBUG
    assert main_mod._bootstrap([]) is state
