"""Tests for the SystemThemeMonitor collaborator.

The monitor owns the OS theme monitoring resources of the Native mode; these
tests drive it with injected callbacks and fakes so no real subprocess or
Qt event loop is exercised.
"""

from __future__ import annotations

import time
from pathlib import Path
from typing import Any
from unittest.mock import MagicMock, patch

from PyQt6.QtWidgets import QApplication

from gui.theming.system_theme_monitor import (
    SystemThemeMonitor,
    SystemThemeNotifier,
)


def _make_monitor(
    *,
    native_mode: bool = True,
    style_name: str | None = "Breeze",
    style_candidate: str = "Breeze",
    detected_dark: bool = True,
    detected_accent: str | None = "#3584e4",
    probe_result: tuple[bool | None, str | None] = (True, "#112233"),
    is_kde: bool = False,
) -> tuple[SystemThemeMonitor, dict[str, list[Any]]]:
    """Build a monitor wired to recording callbacks."""
    calls: dict[str, list[Any]] = {"apply": [], "start": []}

    def apply_native(app: QApplication, is_dark: bool, accent: str | None) -> None:
        calls["apply"].append((is_dark, accent))

    def start_monitor(is_dark: bool | None, accent: str | None) -> None:
        calls["start"].append((is_dark, accent))

    monitor = SystemThemeMonitor(
        apply_native=apply_native,
        start_monitor=start_monitor,
        is_native_mode=lambda: native_mode,
        native_style_name=lambda: style_name,
        native_style_candidate=lambda: style_candidate,
        detect_dark=lambda _app: detected_dark,
        detect_accent=lambda: detected_accent,
        probe_subprocesses=lambda: probe_result,
        is_kde=lambda: is_kde,
        on_quit=None,
    )
    return monitor, calls


def test_ensure_system_notifier_created_once(qapp: QApplication) -> None:
    """The cross-thread notifier is created and wired once."""
    monitor, _calls = _make_monitor()
    first = monitor._ensure_system_notifier()
    second = monitor._ensure_system_notifier()
    assert first is second
    assert monitor._system_notifier is first


def test_reapply_skips_when_mode_is_not_native(qapp: QApplication) -> None:
    """Leaving Native mode must suppress any pending re-apply."""
    monitor, calls = _make_monitor(native_mode=False)
    monitor._reapply_native_theme_if_changed(qapp, True, "#112233")
    assert calls["apply"] == []
    assert monitor._last_system_dark is None


def test_reapply_change_key_detects_style_and_scheme(qapp: QApplication) -> None:
    """The change key covers dark/light, accent and the style candidate."""
    state = {"style": "Breeze", "candidate": "Breeze"}
    applied: list[tuple[bool, str | None]] = []
    monitor = SystemThemeMonitor(
        apply_native=lambda _app, is_dark, accent: applied.append((is_dark, accent)),
        start_monitor=lambda _is_dark, _accent: None,
        is_native_mode=lambda: True,
        native_style_name=lambda: state["style"],
        native_style_candidate=lambda: state["candidate"],
        detect_dark=lambda _app: True,
        detect_accent=lambda: "#112233",
        probe_subprocesses=lambda: (True, "#112233"),
        is_kde=lambda: False,
    )

    monitor._last_system_dark = True
    monitor._last_accent_color = "#112233"

    monitor._reapply_native_theme_if_changed(qapp, True, "#112233")
    assert applied == []

    state["candidate"] = "Oxygen"
    monitor._reapply_native_theme_if_changed(qapp, True, "#112233")
    assert applied == [(True, "#112233")]

    state["style"] = "Oxygen"
    monitor._reapply_native_theme_if_changed(qapp, False, "#112233")
    assert applied == [(True, "#112233"), (False, "#112233")]


def test_apply_system_theme_if_changed_uses_detected_accent(
    qapp: QApplication,
) -> None:
    """The Qt colorScheme path re-applies only on a brightness change."""
    monitor, calls = _make_monitor(detected_accent="#abcdef")
    monitor._last_system_dark = False

    monitor._apply_system_theme_if_changed(False)
    assert calls["apply"] == []

    monitor._apply_system_theme_if_changed(True)
    assert calls["apply"] == [(True, "#abcdef")]


def test_on_native_scheme_probed_ignores_stale_probe_id(
    qapp: QApplication,
) -> None:
    """A probe id superseded by a newer request is dropped."""
    monitor, calls = _make_monitor()
    monitor._native_probe_id = 2

    monitor._on_native_scheme_probed(1, True, "#112233")
    assert calls["apply"] == []
    assert calls["start"] == []

    monitor._on_native_scheme_probed(2, True, "#112233")
    assert calls["apply"] == [(True, "#112233")]
    assert calls["start"] == [(True, "#112233")]


def test_gsettings_loop_emits_probed_values() -> None:
    """Each gsettings event is probed off-thread and forwarded to notifier."""
    monitor, _calls = _make_monitor()
    notifier = SystemThemeNotifier()
    events: list[tuple[Any, Any]] = []
    notifier.systemThemeChanged.connect(
        lambda dark, accent: events.append((dark, accent))
    )
    monitor._system_notifier = notifier

    class _Lines:
        def __iter__(self) -> Any:
            yield "color-scheme\n"
            yield "accent-color\n"

    fake_proc = MagicMock()
    fake_proc.stdout = _Lines()
    with (
        patch(
            "gui.theming.system_theme_monitor.subprocess.Popen",
            return_value=fake_proc,
        ),
        patch("gui.theming.system_theme_monitor.probe_system_dark", return_value=True),
        patch(
            "gui.theming.system_theme_monitor.detect_system_accent_color",
            return_value="#112233",
        ),
    ):
        monitor._gsettings_monitor_loop()

    assert events == [(True, "#112233"), (True, "#112233")]
    assert fake_proc.terminate.called
    assert monitor._gsettings_proc is None


def test_gsettings_loop_honours_stop_flag() -> None:
    """The stop flag makes the reader exit before emitting events."""
    monitor, _calls = _make_monitor()
    events: list[tuple[Any, Any]] = []
    notifier = SystemThemeNotifier()
    notifier.systemThemeChanged.connect(
        lambda dark, accent: events.append((dark, accent))
    )
    monitor._system_notifier = notifier
    monitor._gsettings_stop = True

    class _Lines:
        def __iter__(self) -> Any:
            yield "color-scheme\n"

    fake_proc = MagicMock()
    fake_proc.stdout = _Lines()
    with patch(
        "gui.theming.system_theme_monitor.subprocess.Popen", return_value=fake_proc
    ):
        monitor._gsettings_monitor_loop()

    assert events == []
    assert fake_proc.terminate.called


def test_on_kde_config_changed_readds_missing_path(
    qapp: QApplication, tmp_path: Path
) -> None:
    """A kdeglobals write re-adds a dropped path and re-probes off-thread."""
    monitor, calls = _make_monitor(probe_result=(True, "#112233"))
    notifier = SystemThemeNotifier()
    events: list[tuple[Any, Any]] = []
    notifier.systemThemeChanged.connect(
        lambda dark, accent: events.append((dark, accent))
    )
    monitor._system_notifier = notifier
    watcher = MagicMock()
    watcher.files.return_value = []
    monitor._kde_watcher = watcher

    config = tmp_path / "kdeglobals"
    config.write_text("[General]\n", encoding="utf-8")

    monitor._on_kde_config_changed(str(config))

    watcher.addPath.assert_called_once_with(str(config))
    deadline = 5.0
    start = time.monotonic()
    while not events and time.monotonic() - start < deadline:
        QApplication.processEvents()
        time.sleep(0.01)
    assert events == [(True, "#112233")]
    assert calls["apply"] == []


def test_on_kde_config_changed_without_notifier_returns(
    qapp: QApplication, tmp_path: Path
) -> None:
    """No notifier means the write is ignored after re-adding the path."""
    monitor, _calls = _make_monitor()
    watcher = MagicMock()
    watcher.files.return_value = []
    monitor._kde_watcher = watcher
    config = tmp_path / "kdeglobals"
    config.write_text("[General]\n", encoding="utf-8")

    monitor._on_kde_config_changed(str(config))

    watcher.addPath.assert_called_once_with(str(config))


def test_cleanup_is_twice_safe(qapp: QApplication) -> None:
    """cleanup() releases the notifier and invalidates probes every time."""
    monitor, _calls = _make_monitor()
    monitor._ensure_system_notifier()
    before = monitor._native_probe_id

    monitor.cleanup()
    assert monitor._system_notifier is None
    assert monitor._native_probe_id == before + 1

    monitor.cleanup()
    assert monitor._system_notifier is None
    assert monitor._native_probe_id == before + 2
