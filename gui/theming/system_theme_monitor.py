"""Real-time OS theme monitoring for the Native theme mode.

Watches the desktop environment for dark/light scheme, accent color and
widget-style changes and reports them back to the theme manager so the
Native theme can be re-applied without a restart. The monitor owns the Qt
objects involved (signal bridge, kdeglobals watcher, style-hint
connections) and runs the blocking subprocess probes on short-lived daemon
threads; the pure detection helpers stay in
:mod:`gui.theme.system_theme_detector`.
"""

import contextlib
import subprocess
import threading
from collections.abc import Callable
from pathlib import Path
from typing import Any, Optional, cast

from PyQt6.QtCore import (
    QCoreApplication,
    QFileSystemWatcher,
    QObject,
    Qt,
    pyqtSignal,
)
from PyQt6.QtWidgets import QApplication

from core.utils.safe_logging import get_safe_logger
from gui.theme.system_theme_detector import (
    detect_system_accent_color,
    probe_system_dark,
    qt_color_scheme_is_dark,
    window_palette_is_dark,
)

logger = get_safe_logger(__name__)

__all__ = ["KDE_GLOBALS_PATHS", "SystemThemeMonitor", "SystemThemeNotifier"]

#: ``kdeglobals`` files watched for live Plasma theme changes: the user
#: config first, then the Look-and-Feel defaults directory.
KDE_GLOBALS_PATHS = (
    Path.home() / ".config" / "kdeglobals",
    Path.home() / ".config" / "kdedefaults" / "kdeglobals",
)


class SystemThemeNotifier(QObject):
    """Internal signal bridge for cross-thread system theme notifications.

    Lets the GNOME GSettings monitor thread notify the GUI thread that the OS
    dark/light scheme changed, without touching Qt widgets from a worker thread.
    The signal is emitted from a background thread and delivered via Qt's queued
    connection mechanism to the GUI thread.
    """

    systemThemeChanged = pyqtSignal(object, object)
    nativeSchemeProbed = pyqtSignal(object, object, object)


class SystemThemeMonitor:
    """Own the OS theme monitoring resources of the Native mode.

    The monitor is driven by callbacks so it never reaches into the theme
    manager internals:

    - ``apply_native(app, is_dark, accent_color)`` re-applies the resolved
      Native palette;
    - ``start_monitor(is_dark, accent_color)`` starts live OS monitoring;
    - ``is_native_mode()`` reports whether Native mode is still active;
    - ``native_style_name()`` returns the Qt style name currently applied;
    - ``native_style_candidate()`` returns the style Native mode would select
      right now;
    - ``detect_dark(app)`` / ``detect_accent()`` run the GUI-side detection
      when a probe result is inconclusive;
    - ``probe_subprocesses()`` runs the subprocess-only OS probes;
    - ``is_kde()`` reports whether the session is KDE Plasma;
    - ``on_quit()`` is connected to ``QApplication.aboutToQuit`` while the
      monitor runs.
    """

    def __init__(
        self,
        *,
        apply_native: Callable[[QApplication, bool, str | None], None],
        start_monitor: Callable[[bool | None, str | None], None],
        is_native_mode: Callable[[], bool],
        native_style_name: Callable[[], str | None],
        native_style_candidate: Callable[[], str],
        detect_dark: Callable[[QApplication], bool],
        detect_accent: Callable[[], str | None],
        probe_subprocesses: Callable[[], tuple[bool | None, str | None]],
        is_kde: Callable[[], bool],
        on_quit: Callable[[], None] | None = None,
    ) -> None:
        """Initialize the monitor with its caller-provided callbacks."""
        self._apply_native = apply_native
        self._start_monitor = start_monitor
        self._is_native_mode = is_native_mode
        self._native_style_name = native_style_name
        self._native_style_candidate = native_style_candidate
        self._detect_system_dark = detect_dark
        self._detect_system_accent_color = detect_accent
        self._probe_subprocesses = probe_subprocesses
        self._is_kde = is_kde
        self._on_quit = on_quit
        self._system_notifier: SystemThemeNotifier | None = None
        self._gsettings_thread: threading.Thread | None = None
        self._gsettings_proc: subprocess.Popen[str] | None = None
        self._gsettings_stop: bool = False
        self._kde_watcher: QFileSystemWatcher | None = None
        self._last_system_dark: bool | None = None
        self._last_accent_color: str | None = None
        self._native_probe_id: int = 0

    def cleanup(self) -> None:
        """Release monitoring resources (thread, signal connections).

        Safe to call multiple times and when no monitor is active.
        """
        self._stop_system_monitor()
        if self._system_notifier is not None:
            with contextlib.suppress(TypeError, RuntimeError):
                self._system_notifier.systemThemeChanged.disconnect(
                    self._on_system_theme_changed
                )
                self._system_notifier.nativeSchemeProbed.disconnect(
                    self._on_native_scheme_probed
                )
            self._system_notifier = None
        # Drop any in-flight Native probe so it cannot repaint during shutdown.
        self._native_probe_id += 1

    def _ensure_system_notifier(self) -> SystemThemeNotifier:
        """Return the cross-thread notifier, creating and wiring it once."""
        if self._system_notifier is None:
            notifier = SystemThemeNotifier()
            notifier.systemThemeChanged.connect(self._on_system_theme_changed)
            notifier.nativeSchemeProbed.connect(self._on_native_scheme_probed)
            self._system_notifier = notifier
        return self._system_notifier

    def _apply_provisional_native_theme(self, app: QApplication) -> None:
        """Paint an immediate Qt-only guess before the async probe resolves.

        Without it the first frame uses the platform defaults (e.g. the
        Oxygen browns) and the resolved palette lands a few hundred ms
        later, producing a visible flash. The guess uses style hints and
        the window palette only — no subprocesses — so it is instant; the
        probe result overwrites it when it arrives.
        """
        qt_dark = qt_color_scheme_is_dark(app)
        is_dark = qt_dark if qt_dark is not None else window_palette_is_dark(app)
        self._apply_native(app, is_dark, None)

    def _probe_native_scheme_async(self) -> None:
        """Probe the OS scheme on a worker thread, then apply on the GUI thread.

        The probes spawn ``gsettings``/``kreadconfig`` subprocesses with a
        multi-second timeout each; running them on the GUI thread could freeze
        the interface at startup or when the user switches to Native.
        """
        probe_id = self._native_probe_id
        notifier = self._ensure_system_notifier()
        thread = threading.Thread(
            target=self._native_probe_worker,
            args=(notifier, probe_id),
            name="dayzqt-native-theme-probe",
            daemon=True,
        )
        thread.start()
        logger.debug("Native theme probe started")

    def _native_probe_worker(
        self, notifier: SystemThemeNotifier, probe_id: int
    ) -> None:
        """Worker-thread body: subprocess-only probes, no Qt access."""
        is_dark, accent_color = self._probe_subprocesses()
        notifier.nativeSchemeProbed.emit(probe_id, is_dark, accent_color)

    def _on_native_scheme_probed(
        self, probe_id: int, probed_dark: Any, probed_accent: Any
    ) -> None:
        """Apply the Native palette once the worker-thread probe resolves."""
        if probe_id != self._native_probe_id:
            return
        app: QCoreApplication | None = QApplication.instance()
        if not isinstance(app, QApplication):
            return
        is_dark = (
            probed_dark
            if isinstance(probed_dark, bool)
            else self._detect_system_dark(app)
        )
        accent_color = (
            probed_accent
            if isinstance(probed_accent, str)
            else self._detect_system_accent_color()
        )
        self._apply_native(app, is_dark, accent_color)
        self._start_monitor(is_dark, accent_color)

    def _start_system_monitor(
        self, is_dark: bool | None = None, accent_color: str | None = None
    ) -> None:
        """Start real-time OS theme monitoring (Native mode only).

        Args:
            is_dark: Precomputed dark/light scheme; detected when omitted.
            accent_color: Precomputed accent; detected when omitted.

        """
        app = cast(QApplication, QApplication.instance())
        self._last_system_dark = (
            is_dark if isinstance(is_dark, bool) else self._detect_system_dark(app)
        )
        self._last_accent_color = (
            accent_color
            if isinstance(accent_color, str)
            else self._detect_system_accent_color()
        )

        self._ensure_system_notifier()

        style_hints = app.styleHints()
        if style_hints is not None:
            with contextlib.suppress(TypeError, RuntimeError):
                style_hints.colorSchemeChanged.connect(
                    self._on_qt_color_scheme_changed,
                    Qt.ConnectionType.UniqueConnection,  # type: ignore[call-arg]
                )

        if self._is_kde():
            self._start_kde_watcher()
        elif self._gsettings_thread is None or not self._gsettings_thread.is_alive():
            self._gsettings_stop = False
            self._gsettings_thread = threading.Thread(
                target=self._gsettings_monitor_loop,
                name="dayzqt-gnome-theme-monitor",
                daemon=True,
            )
            self._gsettings_thread.start()
            if self._on_quit is not None:
                with contextlib.suppress(TypeError, RuntimeError):
                    app.aboutToQuit.connect(
                        self._on_quit,
                        Qt.ConnectionType.UniqueConnection,  # type: ignore[call-arg]
                    )
            logger.debug("System theme monitor started (Native mode)")

    def _stop_system_monitor(self) -> None:
        """Stop OS theme monitoring when leaving Native mode."""
        logger.debug("System theme monitor stopping")
        self._gsettings_stop = True
        # Terminate the monitor process so the reader thread sees EOF and
        # exits even when gsettings produces no further events.
        proc = self._gsettings_proc
        if proc is not None:
            with contextlib.suppress(OSError, subprocess.SubprocessError):
                proc.terminate()
            with contextlib.suppress(OSError, subprocess.SubprocessError):
                proc.wait(timeout=1.0)
        app: QCoreApplication | None = QApplication.instance()
        style_hints = app.styleHints() if isinstance(app, QApplication) else None
        if style_hints is not None:
            with contextlib.suppress(TypeError, RuntimeError):
                style_hints.colorSchemeChanged.disconnect(
                    self._on_qt_color_scheme_changed
                )
        thread = self._gsettings_thread
        self._gsettings_thread = None
        self._gsettings_proc = None
        if thread is not None and thread.is_alive():
            thread.join(timeout=1.0)
        watcher = self._kde_watcher
        self._kde_watcher = None
        if watcher is not None:
            with contextlib.suppress(TypeError, RuntimeError):
                watcher.fileChanged.disconnect(self._on_kde_config_changed)
            watcher.deleteLater()
        if isinstance(app, QApplication) and self._on_quit is not None:
            with contextlib.suppress(TypeError, RuntimeError):
                app.aboutToQuit.disconnect(self._on_quit)
        self._last_system_dark = None
        self._last_accent_color = None

    def _on_qt_color_scheme_changed(self, scheme: Optional["Qt.ColorScheme"]) -> None:
        """React to Qt's native color scheme change signal."""
        app = cast(QApplication, QApplication.instance())
        if scheme is not None:
            is_dark = scheme == Qt.ColorScheme.Dark
        else:
            is_dark = self._detect_system_dark(app)
        self._apply_system_theme_if_changed(is_dark)

    def _on_system_theme_changed(
        self, probed_dark: Any = None, probed_accent: Any = None
    ) -> None:
        """React to a GSettings change (color-scheme or accent-color).

        The monitor thread pre-computes both values with subprocess probes;
        ``None`` means the probe was inconclusive and the GUI-side detection
        (which may need ``QApplication``) must run instead.
        """
        app = cast(QApplication, QApplication.instance())
        is_dark = (
            probed_dark
            if isinstance(probed_dark, bool)
            else self._detect_system_dark(app)
        )
        accent_color = (
            probed_accent
            if isinstance(probed_accent, str)
            else self._detect_system_accent_color()
        )
        self._reapply_native_theme_if_changed(app, is_dark, accent_color)

    def _reapply_native_theme_if_changed(
        self, app: QApplication, is_dark: bool, accent_color: str | None
    ) -> None:
        """Re-apply the native theme if brightness or accent changed."""
        if not self._is_native_mode():
            return
        # The style is part of the change key: a Look-and-Feel switch can
        # keep the same dark/light scheme and accent (Breeze Dark ->
        # Oxygen Dark) while widgetStyle — and therefore the derived
        # palette — must still be re-applied.
        style_candidate = self._native_style_candidate()
        if (
            self._last_system_dark == is_dark
            and self._last_accent_color == accent_color
            and self._native_style_name() == style_candidate
        ):
            return
        self._last_system_dark = is_dark
        self._last_accent_color = accent_color
        logger.info(f"System theme changed (dark={is_dark}, accent={accent_color})")
        self._apply_native(app, is_dark, accent_color)

    def _apply_system_theme_if_changed(self, is_dark: bool) -> None:
        """Re-apply the native theme when notified by Qt colorScheme signal."""
        if self._last_system_dark == is_dark:
            return
        app = cast(QApplication, QApplication.instance())
        self._reapply_native_theme_if_changed(
            app, is_dark, self._detect_system_accent_color()
        )

    def _gsettings_monitor_loop(self) -> None:
        """Background thread: stream GNOME interface schema changes via gsettings.

        Monitors the entire org.gnome.desktop.interface schema so that
        color-scheme AND accent-color changes are both caught.
        """
        try:
            proc = subprocess.Popen(
                ["gsettings", "monitor", "org.gnome.desktop.interface"],
                stdout=subprocess.PIPE,
                stderr=subprocess.DEVNULL,
                text=True,
                bufsize=1,
            )
        except (OSError, subprocess.SubprocessError):
            return

        self._gsettings_proc = proc
        try:
            if proc.stdout is not None:
                for _line in proc.stdout:
                    if self._gsettings_stop:
                        break
                    if self._system_notifier is not None:
                        # Probe here, off the GUI thread: each detection step
                        # spawns subprocesses that would otherwise block the
                        # UI on every schema change event.
                        self._system_notifier.systemThemeChanged.emit(
                            probe_system_dark(), detect_system_accent_color()
                        )
        finally:
            if self._gsettings_proc is proc:
                self._gsettings_proc = None
            proc.terminate()
            try:
                proc.wait(timeout=2)
            except subprocess.TimeoutExpired:
                proc.kill()

    def _start_kde_watcher(self) -> None:
        """Watch kdeglobals files so Plasma theme switches are caught live.

        KConfig rewrites ``kdeglobals`` in place on every Look-and-Feel or
        color-scheme change; ``QFileSystemWatcher`` reports each write on
        the GUI thread, and the actual probes run on a short-lived worker
        thread so the UI never blocks on ``kreadconfig``.
        """
        if self._kde_watcher is not None:
            return
        watcher = QFileSystemWatcher()
        for path in KDE_GLOBALS_PATHS:
            if path.is_file():
                watcher.addPath(str(path))
        if not watcher.files():
            logger.debug("No kdeglobals file to watch; KDE live updates off")
            watcher.deleteLater()
            return
        watcher.fileChanged.connect(self._on_kde_config_changed)
        self._kde_watcher = watcher
        logger.debug("KDE theme monitor started (watching %s)", watcher.files())

    def _on_kde_config_changed(self, path: str) -> None:
        """React to a kdeglobals write: re-probe off the GUI thread."""
        watcher = self._kde_watcher
        # QFileSystemWatcher drops paths that were deleted or replaced;
        # re-add so subsequent writes keep being reported.
        if watcher is not None and Path(path).is_file() and path not in watcher.files():
            watcher.addPath(path)
        notifier = self._system_notifier
        if notifier is None:
            return
        thread = threading.Thread(
            target=self._kde_probe_worker,
            args=(notifier,),
            name="dayzqt-kde-theme-probe",
            daemon=True,
        )
        thread.start()

    def _kde_probe_worker(self, notifier: SystemThemeNotifier) -> None:
        """Worker-thread body for kdeglobals change events."""
        is_dark, accent_color = self._probe_subprocesses()
        notifier.systemThemeChanged.emit(is_dark, accent_color)
