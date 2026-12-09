"""Tests for the CLI progress bar renderer."""

from __future__ import annotations

import io

import pytest

from core.cli.progress import ModProgressRenderer, mod_progress_callback, render_bar
from core.types.mod_progress import (
    ModDownloadPhase,
    ModProgress,
)


@pytest.mark.parametrize(
    ("percent", "expected_start", "expected_end"),
    [
        (0, "[", "]"),
        (50, "[", "]"),
        (100, "[", "]"),
    ],
)
def test_render_bar_shape(percent: int, expected_start: str, expected_end: str) -> None:
    """The bar wraps filled/empty characters in brackets."""
    bar = render_bar(percent)
    assert bar.startswith(expected_start)
    assert bar.endswith(expected_end)
    assert len(bar) == 32  # [ + 30 chars + ]


def test_render_bar_full_width() -> None:
    """100 percent fills the entire bar."""
    bar = render_bar(100)
    assert "\u2591" not in bar  # no empty shade
    assert bar.count("\u2588") == 30


def test_render_bar_empty() -> None:
    """0 percent shows only empty shade."""
    bar = render_bar(0)
    assert "\u2588" not in bar  # no filled block
    assert bar.count("\u2591") == 30


def test_render_bar_clamps() -> None:
    """Values outside 0-100 are clamped."""
    assert render_bar(-5) == render_bar(0)
    assert render_bar(150) == render_bar(100)


def test_mod_progress_callback_returns_callable() -> None:
    """mod_progress_callback returns a callable renderer."""
    cb = mod_progress_callback()
    assert callable(cb)


def test_renderer_downloading_writes_bar(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Downloading progress writes a bar with percent and sizes."""
    buf = io.StringIO()
    renderer = ModProgressRenderer(file=buf, width=20)
    renderer(
        ModProgress(
            mod_id="123456",
            phase=ModDownloadPhase.DOWNLOADING,
            percent=42,
            downloaded=500 * 1024 * 1024,
            total=1024 * 1024 * 1024,
        )
    )
    out = buf.getvalue()
    assert "\r" in out
    assert "42%" in out
    assert "500.0 MiB" in out
    assert "1.0 GiB" in out
    assert "Downloading" in out


def test_renderer_completed_moves_to_next_line() -> None:
    """A completed phase ends the line with a newline."""
    buf = io.StringIO()
    renderer = ModProgressRenderer(file=buf, width=20)
    renderer(
        ModProgress(
            mod_id="123456",
            phase=ModDownloadPhase.COMPLETED,
            percent=100,
            downloaded=1024 * 1024 * 1024,
            total=1024 * 1024 * 1024,
        )
    )
    out = buf.getvalue()
    assert out.endswith("\n")
    assert "100%" in out
    assert "Completed" in out


def test_renderer_failed_moves_to_next_line() -> None:
    """A failed phase ends the line with a newline."""
    buf = io.StringIO()
    renderer = ModProgressRenderer(file=buf, width=20)
    renderer(
        ModProgress(
            mod_id="123456",
            phase=ModDownloadPhase.FAILED,
            percent=42,
            downloaded=100 * 1024 * 1024,
            total=1024 * 1024 * 1024,
        )
    )
    out = buf.getvalue()
    assert out.endswith("\n")
    assert "failed" in out


def test_renderer_failure_sentinel_percent_is_clamped() -> None:
    """The -1 failure sentinel renders as 0%, matching the empty bar."""
    buf = io.StringIO()
    renderer = ModProgressRenderer(file=buf, width=20)
    renderer(
        ModProgress(
            mod_id="123456",
            phase=ModDownloadPhase.FAILED,
            percent=-1,
        )
    )
    out = buf.getvalue()
    assert "-1%" not in out
    assert "0%" in out


def test_renderer_custom_message() -> None:
    """A custom message overrides the phase label."""
    buf = io.StringIO()
    renderer = ModProgressRenderer(file=buf, width=20)
    renderer(
        ModProgress(
            mod_id="123456",
            phase=ModDownloadPhase.PREPARING,
            percent=0,
            message="Deleting old files...",
        )
    )
    out = buf.getvalue()
    assert "Deleting old files..." in out
