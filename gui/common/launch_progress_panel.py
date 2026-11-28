"""Embedded Launch Progress Panel.

This widget provides an embedded (non-modal) view of the game launch process.
It is displayed in the right panel of the server browser, replacing the mods
list while a launch preparation is in progress. It exposes the same update API
as the former ``LaunchProgressDialog`` so the ``LaunchCoordinator`` can drive
it, but contains no action buttons: the single state button is owned by the
surrounding ``ServerModsPanel``.

The layout is intentionally minimal for the narrow right panel:
- a single compact header with the server name,
- a borderless log,
- a progress bar that embeds the current step message (reusing the mods
  installation progress-bar style).
"""

from __future__ import annotations

import asyncio
import platform
import sys
import time
from typing import TYPE_CHECKING, Any

from PyQt6.QtCore import QCoreApplication, QThread, QThreadPool, pyqtSignal
from PyQt6.QtWidgets import (
    QApplication,
    QLabel,
    QProgressBar,
    QTextEdit,
    QVBoxLayout,
    QWidget,
)

from core.async_runtime import AsyncRuntime
from core.config.default_config import DefaultConfig
from core.i18n import _, ngettext
from core.interfaces.mod_interfaces import IModMetadataProvider
from core.interfaces.steam_interfaces import ISteamIntegrationService
from core.types.mod_progress import ModDownloadPhase, ModProgress
from core.utils.launch_options import build_launch_options
from core.utils.safe_logging import get_safe_logger, sanitize_error_message
from gui.common.background_tasks import schedule_and_track
from gui.common.workers import GenericWorker
from gui.theme.colors import current_palette

from .font_utils import get_console_font_css, get_font_manager
from .gui_thread_safe import marshal_to_gui_thread

if TYPE_CHECKING:
    from core.interfaces.mod_interfaces import IWorkshopModDisplayService
from .mod_info_manager import ModInfoManager as CentralModInfoManager
from .progress_manager import translate_download_status

logger = get_safe_logger(__name__)

# Maximum number of log lines retained in the panel
_MAX_LOG_LINES = 1000

# Tooltip + progress bar stylesheet: dark tooltip background with centered
# text for good contrast regardless of the chunk color (green/orange/red).
# ``QProgressBar`` text-align centers the format text inside the bar.
_PROGRESS_BAR_TOOLTIP_STYLE = (
    "QProgressBar {"
    "  text-align: center;"
    "  color: #ffffff;"
    "}"
    "QProgressBar::chunk {"
    "  color: #ffffff;"
    "}"
    "QToolTip {"
    "  background-color: #1e1e1e;"
    "  color: #f0f0f0;"
    "  border: 1px solid #3a3a3a;"
    "  border-radius: 3px;"
    "  padding: 4px 6px;"
    "  text-align: center;"
    "  qproperty-wordWrap: true;"
    "}"
)


class LaunchProgressPanel(QWidget):
    """Embedded view displaying game launch preparation progress."""

    launch_ready = pyqtSignal()  # Preparation complete, ready to connect
    launch_error = pyqtSignal(str)  # Preparation or launch failed
    game_launched = pyqtSignal()  # Final game launch succeeded

    def __init__(
        self,
        mod_metadata_provider: IModMetadataProvider,
        steam_integration_service: ISteamIntegrationService,
        workshop_display_service: IWorkshopModDisplayService,
        parent: QWidget | None = None,
    ) -> None:
        """Initialize the LaunchProgressPanel."""
        super().__init__(parent)
        self.server_name: str = ""
        self.server_address: str = ""
        self._mod_names: dict[str, str] = {}
        self._mod_log_phase: dict[str, str] = {}
        self._mod_side_flags: dict[str, set[str]] = {}
        # Per-mod download timing: (perf_counter, percent) captured when the
        # mod's first active progress event arrives. The ETA is computed from
        # this window so earlier mods' elapsed time does not inflate it.
        self._mod_download_start: dict[str, tuple[float, float]] = {}
        self._downloaded_size: int = 0
        self._downloaded_count: int = 0
        self._phase_start: float = time.perf_counter()
        self._phase_times: dict[str, float] = {}
        self._last_log_message: str | None = None
        self._steam_integration_service = steam_integration_service

        self.mod_info_manager = CentralModInfoManager(
            mod_metadata_provider,
            workshop_display_service,
            steam_integration_service,
            current_palette(),
        )

        self._setup_ui()

    def _setup_ui(self) -> None:
        """Build the panel layout (compact, right-panel sized)."""
        layout = QVBoxLayout(self)
        layout.setContentsMargins(5, 5, 5, 5)
        layout.setSpacing(6)

        font_manager = get_font_manager()

        # Compact header: server name + elapsed time on a single line.
        self.header_label = QLabel(_("\U0001f680 Launching..."))
        header_font = font_manager.create_scaled_font(
            base_size=font_manager.get_header_font_size(), bold=True
        )
        self.header_label.setFont(header_font)
        self.header_label.setWordWrap(True)
        layout.addWidget(self.header_label)

        # Progress bar carrying the current step message in its text
        # (moved to top for immediate visibility of launch status).
        self.progress_bar = QProgressBar()
        self.progress_bar.setRange(0, 100)
        self.progress_bar.setValue(0)
        self.progress_bar.setTextVisible(True)
        self.progress_bar.setFixedHeight(DefaultConfig.PROGRESS_BAR_HEIGHT)
        self.progress_bar.setStyleSheet(_PROGRESS_BAR_TOOLTIP_STYLE)
        self._set_progress_text(_("\U0001f504 Initializing launch process..."))
        layout.addWidget(self.progress_bar)

        # Borderless log (takes remaining vertical space).
        self.log_text = QTextEdit()
        self.log_text.setReadOnly(True)
        console_font_css = get_console_font_css()
        self.log_text.setStyleSheet(f"""
            QTextEdit {{
                {console_font_css};
            }}
            """)
        layout.addWidget(self.log_text, 1)

    # Lifecycle
    def reset(self, server_name: str, server_address: str = "") -> None:
        """Reset the panel for a new launch preparation."""
        self.server_name = server_name
        self.server_address = server_address
        self._mod_names = {}
        self._mod_log_phase = {}
        self._mod_side_flags = {}
        self._mod_download_start = {}
        self._downloaded_size = 0
        self._downloaded_count = 0
        self._phase_start = time.perf_counter()

        self._update_header()
        self.progress_bar.setValue(0)
        self._set_progress_text(_("\U0001f504 Initializing launch process..."))
        self.log_text.setPlainText("")
        self._last_log_message = None
        self._append_log(_("\U0001f680 Launch process started..."))
        if server_name:
            self._append_log(_("\U0001f3f7\ufe0f Server: {}").format(server_name))
        if server_address:
            self._append_log(_("\U0001f310 Target: {}").format(server_address))
        self._append_log(
            _("\U0001f5a5\ufe0f {} · Python {}").format(
                platform.system(), sys.version.split()[0]
            )
        )

    def _update_header(self) -> None:
        """Refresh the compact header (server name)."""
        name = self.server_name or _("server")
        self.header_label.setText(_("\U0001f680 {}").format(name))

    def _set_progress_color(self, color: str) -> None:
        """Apply a color to the progress bar based on status.

        Args:
            color: CSS color name or hex value (e.g. "green", "#22c55e").

        """
        self.progress_bar.setStyleSheet(
            _PROGRESS_BAR_TOOLTIP_STYLE + f"QProgressBar::chunk {{ "
            f"background-color: {color}; "
            f"color: #ffffff; "
            f"}}"
        )

    def _set_progress_text(self, text: str) -> None:
        """Set both the progress bar format and tooltip to the same text.

        Keeping these in sync ensures the tooltip always reflects the
        current status shown in the bar, regardless of which method
        updated it.
        """
        self.progress_bar.setFormat(text)
        self.progress_bar.setToolTip(text)

    def ensure_steam_status_before_mods(self) -> None:
        """Ensure Steam client is running before mod installation/update.

        This should be called at the start of launch preparation, before
        any mod download or verification operations.
        """
        try:
            schedule_and_track(
                self._ensure_steam_running_async(), name="ensure_steam_running"
            )
        except (RuntimeError, AttributeError, OSError) as exc:
            logger.debug("schedule_and_track failed: %s", exc)
            self._append_log(
                _("\u26a0\ufe0f Steam check could not be scheduled (backend busy).")
            )
            try:
                AsyncRuntime().submit_coroutine(self._ensure_steam_running_async())
            except (RuntimeError, AttributeError, OSError) as exc2:
                logger.debug("submit_coroutine failed: %s", exc2)
                self._append_log(
                    _("\u26a0\ufe0f Steam check could not be submitted to runtime.")
                )
                try:
                    # Never asyncio.run() on the GUI thread: the Steam check
                    # can block up to its timeout and freeze the UI.
                    pool: QThreadPool | None = QThreadPool.globalInstance()
                    if pool is not None:
                        pool.start(
                            GenericWorker(
                                asyncio.run, self._ensure_steam_running_async()
                            )
                        )
                except (RuntimeError, OSError) as exc3:
                    logger.debug("worker submission failed: %s", exc3)
                    self._append_log(
                        _(
                            "\u26a0\ufe0f Steam check could not be started. "
                            "Launch may fail if Steam is not running."
                        )
                    )

    async def _ensure_steam_running_async(self) -> None:
        """Async helper to ensure Steam is running and log status."""
        try:
            is_running = await self._steam_integration_service.is_steam_running()
            if is_running:
                is_connected = (
                    await self._steam_integration_service.is_steam_connected()
                )
                status_str = _("running")
                conn_str = _("connected") if is_connected else _("not connected")
                self._append_log(
                    _("\U0001f50c Steam client status: {}, {}").format(
                        status_str, conn_str
                    )
                )
                self._append_log(_("\u2705 Steam client is active, ready to launch."))
            else:
                self._append_log(_("\u23f3 Steam client not running, launching..."))
                is_running = await self._steam_integration_service.ensure_steam_running(
                    timeout=60
                )
                if is_running:
                    self._append_log(_("\u2705 Steam client started successfully."))
                else:
                    self._append_log(
                        _("\u26a0\ufe0f Steam client could not be started.")
                    )
        except (AttributeError, RuntimeError, OSError, ValueError) as e:
            self._append_log(
                _("\u26a0\ufe0f Could not check Steam status: {}").format(e)
            )

    # Update API driven by LaunchCoordinator
    def update_status(self, message: str, percentage: int | None = None) -> None:
        """Update the progress bar and log a status or progress message.

        Args:
            message: Status or progress text to display and log.
            percentage: Optional progress value (0-100). When provided, the
                bar value and percent-formatted text are updated; when None,
                only the status text is shown and the bar value is kept.
        """
        if not message:
            return
        stripped = message.strip()
        if not stripped:
            return
        if percentage is None:
            self._set_progress_text(stripped)
        else:
            if not 0 <= percentage <= 100:
                return
            emoji = self._get_progress_emoji(percentage)
            self.progress_bar.setValue(percentage)
            self._set_progress_text(
                _("{} {} · {}%").format(emoji, stripped, percentage)
            )
        self._append_log(stripped)

    @staticmethod
    def _get_progress_emoji(percentage: int) -> str:
        """Return the emoji matching the given progress percentage."""
        if not percentage:
            return "\U0001f504"
        elif percentage < 30:
            return "\U0001f4e5"
        elif percentage < 70:
            return "\u23f3"
        elif percentage < 100:
            return "\U0001f528"
        else:
            return "\u2705"

    def update_summary(
        self, mods_to_install: list[str], mods_to_update: list[str]
    ) -> None:
        """Append the launch plan to the log (compact, one line per group).

        Nothing is logged when both lists are empty: the coordinator emits an
        empty plan early during preparation, so the authoritative summary is
        produced later by :meth:`show_launch_summary`.
        """
        if not mods_to_install:
            mods_to_install = []
        if not mods_to_update:
            mods_to_update = []

        if mods_to_install:
            mod_names = [str(mod) for mod in mods_to_install if mod]
            if mod_names:
                count = len(mod_names)
                self._append_log(
                    _("\U0001f4e5 {} to install: {}").format(
                        count, ", ".join(mod_names)
                    )
                )
        if mods_to_update:
            mod_names = [str(mod) for mod in mods_to_update if mod]
            if mod_names:
                count = len(mod_names)
                self._append_log(
                    _("\U0001f504 {} to update: {}").format(count, ", ".join(mod_names))
                )

    async def update_server_mods_list(self, mods: list[dict[str, Any]]) -> None:
        """Resolve and store mod display names for log messages."""
        # Fallback names from the raw mod dicts provided by the coordinator
        for mod in mods:
            mod_id = str(mod.get("mod_id", ""))
            if mod_id:
                self._mod_names[mod_id] = str(
                    mod.get("name") or mod.get("mod_name") or _("Mod {}").format(mod_id)
                )

        mod_ids = [mod_id for mod_id in self._mod_names if mod_id]
        if not mod_ids:
            return
        try:
            mod_info_list = await self.mod_info_manager.create_mod_list_info(mod_ids)
            for mod_info in mod_info_list:
                self._mod_names[str(mod_info.id)] = mod_info.name
        except RuntimeError:
            # No event loop available, keep the fallback names
            logger.warning("No event loop for mod info update, using basic mod names")

    @staticmethod
    def _classify_progress(progress: ModProgress) -> str:
        """Map a typed progress event to a coarse logging category.

        The phase carries the semantics; ``message`` only refines the
        warning case (structure issues arrive as COMPLETED events with a
        warning-sign marker).  Returns one of: ``"error"``, ``"warning"``,
        ``"done"``, ``"active"`` or ``"other"``.
        """
        if progress.phase in (
            ModDownloadPhase.FAILED,
            ModDownloadPhase.INTEGRITY_ERROR,
        ):
            return "error"
        if "\u26a0" in progress.message:
            return "warning"
        if progress.phase == ModDownloadPhase.COMPLETED:
            return "done"
        if progress.phase in (
            ModDownloadPhase.PENDING,
            ModDownloadPhase.INITIALIZING,
            ModDownloadPhase.DOWNLOADING,
            ModDownloadPhase.INSTALLING,
        ):
            return "active"
        return "other"

    def _side_flags(self, mod_id: str) -> set[str]:
        """Return (creating if needed) the side-flag set for a mod."""
        return self._mod_side_flags.setdefault(mod_id, set())

    def _show_mod_download_progress(
        self,
        mod_id: str,
        mod_name: str,
        progress: int,
        current_size: int,
        total_size: int,
    ) -> None:
        """P4: reflect the active mod's live download progress in the bar."""
        value = max(0, min(progress, 100))
        self._set_progress_color("#f59e0b")
        self.progress_bar.setValue(value)
        if total_size > 0:
            downloaded = self.format_size(current_size)
            total = self.format_size(total_size)
            eta_str = ""
            # Rate is measured over the current mod's own window: the first
            # active event fixes the baseline percent, so time spent on
            # previous mods or non-download phases does not skew the ETA.
            start = self._mod_download_start.get(mod_id)
            if start is not None:
                start_time, start_percent = start
                elapsed = time.perf_counter() - start_time
                percent_delta = value - start_percent
                if elapsed > 0.5 and percent_delta > 0 and value < 100:
                    pct_per_sec = percent_delta / elapsed
                    remaining_secs = (100 - value) / pct_per_sec
                    if remaining_secs < 60:
                        eta_str = _(" · ~{}s left").format(int(remaining_secs))
                    else:
                        eta_str = _(" · ~{}m {}s left").format(
                            int(remaining_secs // 60), int(remaining_secs % 60)
                        )
            self._set_progress_text(
                _("\U0001f4e5 {} {}/{} · {}%{}").format(
                    mod_name, downloaded, total, value, eta_str
                )
            )
        else:
            self._set_progress_text(_("\U0001f4e5 {} · {}%").format(mod_name, value))

    async def update_mod_progress(self, progress: ModProgress) -> None:
        """Log significant mod progress events using a per-mod state machine.

        State is tracked per ``mod_id`` (not per status) so a mod is
        logged exactly once on start and once on completion regardless of
        the intermediate phases it goes through.
        """
        mod_name = self._mod_names.setdefault(
            progress.mod_id, _("Mod {}").format(progress.mod_id)
        )
        category = self._classify_progress(progress)
        flags = self._side_flags(progress.mod_id)

        if category == "error":
            if "error" not in flags:
                self._append_log(
                    _("\u274c Error with {}: {}").format(
                        mod_name, translate_download_status(progress.status)
                    )
                )
                flags.add("error")
            return

        if category == "warning":
            if "warning" not in flags:
                self._append_log(
                    _("\u26a0\ufe0f Warning for {}: {}").format(
                        mod_name, translate_download_status(progress.status)
                    )
                )
                flags.add("warning")
            return

        phase = self._mod_log_phase.get(progress.mod_id)

        if category == "done":
            if phase != "finished":
                size_str = (
                    self.format_size(progress.total) if progress.total > 0 else ""
                )
                suffix = f" ({size_str})" if size_str else ""
                self._append_log(_("\u2705 Completed: {}{}").format(mod_name, suffix))
                if phase == "started":
                    self._downloaded_count += 1
                    if progress.total > 0:
                        self._downloaded_size += progress.total
                self._mod_log_phase[progress.mod_id] = "finished"
            return

        if category == "active":
            if phase is None:
                size_str = (
                    self.format_size(progress.total)
                    if progress.total > 0
                    else _("Unknown size")
                )
                self._append_log(_("\u2b07\ufe0f {} ({})").format(mod_name, size_str))
                self._mod_log_phase[progress.mod_id] = "started"
                self._mod_download_start[progress.mod_id] = (
                    time.perf_counter(),
                    progress.percent,
                )
            else:
                # PENDING/INITIALIZING events fix the baseline at 0% while
                # the mod still waits in queue; rebase the window the first
                # time real progress arrives so wait time is not counted.
                start = self._mod_download_start.get(progress.mod_id)
                if start is not None and start[1] == 0 and progress.percent > 0:
                    self._mod_download_start[progress.mod_id] = (
                        time.perf_counter(),
                        progress.percent,
                    )
            self._show_mod_download_progress(
                progress.mod_id,
                mod_name,
                progress.percent,
                progress.downloaded,
                progress.total,
            )

    def show_launch_summary(
        self,
        server_name: str,
        server_address: str,
        total_mods: int,
        already_installed: int,
        updated_count: int,
        updated_size: int,
        launch_params: dict[str, Any] | None = None,
    ) -> None:
        """Log a compact one-line launch summary."""
        if not total_mods:
            self._append_log(_("\U0001f4e6 Vanilla (no mods required)"))
            return

        parts = [
            ngettext("\U0001f4e6 %d mod", "\U0001f4e6 %d mods", total_mods) % total_mods
        ]
        if server_address:
            parts.append(_("on {}").format(server_address))
        if already_installed == total_mods and not updated_count:
            parts.append(_("\u2705 {} up to date").format(already_installed))
        else:
            parts.append(_("\u2705 {} installed").format(already_installed))
        if updated_count > 0:
            parts.append(
                _("\U0001f504 {} downloaded ({})").format(
                    updated_count, self.format_size(updated_size)
                )
            )
        new_count = total_mods - already_installed
        if new_count > 0:
            parts.append(_("\u2b07\ufe0f {} new").format(new_count))
        self._append_log(" · ".join(parts))

        if launch_params:
            self._log_ui_options(launch_params)
            self._log_player_name(launch_params)
            self._log_performance_options(launch_params)
            self._log_extra_params(launch_params)
            self._log_pipewire(launch_params)
            self._log_steam_launch_options(launch_params)
            self._log_steam_command(launch_params, server_address)

    def _log_ui_options(self, launch_params: dict[str, Any]) -> None:
        """Log UI launch options (nolauncher, nosplash, skipintro)."""
        ui_opts = launch_params.get("ui_options", {})
        extra_opts = []
        if ui_opts.get("nolauncher"):
            extra_opts.append("nolauncher")
        if ui_opts.get("nosplash"):
            extra_opts.append("nosplash")
        if ui_opts.get("skipintro"):
            extra_opts.append("skipintro")
        if extra_opts:
            opts_str = " ".join(f"-{opt}" for opt in extra_opts)
            self._append_log(_("\u2699\ufe0f Options: {}").format(opts_str))

    def _log_player_name(self, launch_params: dict[str, Any]) -> None:
        """Log the player name."""
        player_name = launch_params.get("player_name", "")
        if player_name:
            self._append_log(_("\U0001f464 Player: {}").format(player_name))

    def _log_performance_options(self, launch_params: dict[str, Any]) -> None:
        """Log performance options (cpu_count, exthreads, malloc, winxp, nologs)."""
        perf_opts = launch_params.get("performance_options", {})
        perf_parts = []
        if perf_opts.get("cpu_count", 0) > 0:
            perf_parts.append(f"cpu_count={perf_opts['cpu_count']}")
        if perf_opts.get("exthreads", 0) > 0:
            perf_parts.append(f"exthreads={perf_opts['exthreads']}")
        if perf_opts.get("malloc_system"):
            perf_parts.append(f"malloc={perf_opts['malloc_system']}")
        if perf_opts.get("winxp"):
            perf_parts.append("winxp")
        if perf_opts.get("nologs"):
            perf_parts.append("nologs")
        if perf_parts:
            self._append_log(_("\u26a1 Performance: {}").format(", ".join(perf_parts)))

    def _log_extra_params(self, launch_params: dict[str, Any]) -> None:
        """Log extra launch parameters."""
        extra_params = launch_params.get("extra_params", "")
        if extra_params:
            self._append_log(_("\U0001f527 Extra params: {}").format(extra_params))

    def _log_pipewire(self, launch_params: dict[str, Any]) -> None:
        """Log PipeWire low-latency settings."""
        if launch_params.get("pipewire_low_latency"):
            quantum = launch_params.get("pipewire_quantum", 512)
            self._append_log(
                _("\U0001f3b5 PipeWire low latency: {} samples").format(quantum)
            )

    def _log_steam_launch_options(self, launch_params: dict[str, Any]) -> None:
        """Log Steam Launch Options (env vars + wrapper command)."""
        env_vars = launch_params.get("audio_env_dict", {})
        wrapper = launch_params.get("launch_wrapper_command", "")
        if env_vars or wrapper:
            launch_options = build_launch_options(env_vars, wrapper)
            if launch_options:
                self._append_log(
                    _("\U0001f310 Steam Launch Options: {}").format(launch_options)
                )

    def _log_steam_command(
        self, launch_params: dict[str, Any], server_address: str
    ) -> None:
        """Log the full Steam launch command."""
        app_id = getattr(self._steam_integration_service, "app_id", "221100")
        mod_ids = sorted(self._mod_names.keys())
        mod_param = ""
        if mod_ids:
            mod_param = f" -mod=@{';@'.join(mod_ids)}"
        connect_param = ""
        if server_address:
            connect_param = f" -connect={server_address}"
        # Recompute extra_opts from launch_params (same logic as _log_ui_options)
        ui_opts = launch_params.get("ui_options", {})
        extra_opts = []
        if ui_opts.get("nolauncher"):
            extra_opts.append("nolauncher")
        if ui_opts.get("nosplash"):
            extra_opts.append("nosplash")
        if ui_opts.get("skipintro"):
            extra_opts.append("skipintro")
        opts_param = ""
        if extra_opts:
            opts_param = " " + " ".join(f"-{opt}" for opt in extra_opts)
        self._append_log(
            _("\U0001f527 steam -applaunch {}{}{}{}").format(
                app_id, connect_param, mod_param, opts_param
            )
        )

    def mark_ready(self) -> None:
        """Mark the preparation as complete and notify the container."""
        elapsed = time.perf_counter() - self._phase_start
        mins = int(elapsed // 60)
        secs = int(elapsed % 60)
        time_str = f"{mins}m {secs}s" if mins > 0 else f"{secs}s"

        # Log download metrics if any downloads occurred
        if self._downloaded_count > 0:
            size_str = self.format_size(self._downloaded_size)
            speed = self._downloaded_size / elapsed if elapsed > 0 else 0
            speed_str = f"{self.format_size(int(speed))}/s"
            self._append_log(
                ngettext(
                    "\U0001f4ca Downloaded: %d mod",
                    "\U0001f4ca Downloaded: %d mods",
                    self._downloaded_count,
                )
                % self._downloaded_count
                + f" · {size_str} · {speed_str}"
            )

        # Log mod error/warning counts
        error_count = sum(
            1 for flags in self._mod_side_flags.values() if "error" in flags
        )
        warning_count = sum(
            1 for flags in self._mod_side_flags.values() if "warning" in flags
        )
        if error_count > 0:
            self._append_log(
                ngettext(
                    "\u274c %d mod with errors",
                    "\u274c %d mods with errors",
                    error_count,
                )
                % error_count
            )
        if warning_count > 0:
            self._append_log(
                ngettext(
                    "\u26a0\ufe0f %d mod with warnings",
                    "\u26a0\ufe0f %d mods with warnings",
                    warning_count,
                )
                % warning_count
            )

        # Log individual mod status summary
        finished_mods = sum(
            1 for phase in self._mod_log_phase.values() if phase == "finished"
        )
        started_mods = sum(
            1 for phase in self._mod_log_phase.values() if phase == "started"
        )
        pending_mods = len(self._mod_log_phase) - finished_mods - started_mods
        if finished_mods > 0 or started_mods > 0:
            self._append_log(
                _(
                    "\U0001f4cb Mod summary: {} completed, {} in progress, {} pending"
                ).format(finished_mods, started_mods, pending_mods)
            )

        # Log detailed mod status by category
        self._log_mod_status_summary()

        self._set_progress_color("#22c55e")
        self.progress_bar.setValue(100)
        self._set_progress_text(_("\u2705 Ready to connect"))
        self._append_log(
            _("\u2705 Preparation completed in {}. Ready to connect!").format(time_str)
        )
        self.launch_ready.emit()

    def _log_mod_status_summary(self) -> None:
        """Log detailed mod status by category (installed, to download, to update)."""
        finished_mods = []
        started_mods = []
        pending_mods = []

        for mod_id, phase in self._mod_log_phase.items():
            mod_name = self._mod_names.get(mod_id, _("Mod {}").format(mod_id))
            if phase == "finished":
                finished_mods.append(mod_name)
            elif phase == "started":
                started_mods.append(mod_name)
            else:
                pending_mods.append(mod_name)

        # Only log if there are mods in each category
        if finished_mods:
            mods_str = ", ".join(finished_mods[:10])
            if len(finished_mods) > 10:
                mods_str += _(" ... (+{} more)").format(len(finished_mods) - 10)
            self._append_log(_("\u2705 Installed: {}").format(mods_str))

        if started_mods:
            mods_str = ", ".join(started_mods[:10])
            if len(started_mods) > 10:
                mods_str += _(" ... (+{} more)").format(len(started_mods) - 10)
            self._append_log(_("\u2b07\ufe0f In progress: {}").format(mods_str))

        if pending_mods:
            mods_str = ", ".join(pending_mods[:10])
            if len(pending_mods) > 10:
                mods_str += _(" ... (+{} more)").format(len(pending_mods) - 10)
            self._append_log(_("\u23f3 Pending: {}").format(mods_str))

    def mark_game_launched(self) -> None:
        """Mark the final game launch as successful and notify the container."""
        self.progress_bar.setValue(100)
        self._set_progress_text(_("\U0001f3ae Game launched"))
        self._append_log(_("\u2705 Game launched successfully."))
        self.game_launched.emit()

    def show_error(self, error_message: str) -> None:
        """Show error message with step context and notify the container."""
        self._set_progress_color("#ef4444")
        self.progress_bar.setValue(0)
        self._set_progress_text(_("\u274c Launch Failed"))

        # Infer the failing step from the error message for better context
        msg_lower = error_message.lower()
        if any(
            key in msg_lower
            for key in ("steam", "workshop", "dayz", "prerequisite", "library")
        ):
            prefix = _("\u274c Prerequisites failed")
        elif any(
            key in msg_lower for key in ("mod", "download", "symlink", "validation")
        ):
            prefix = _("\u274c Mod preparation failed")
        elif any(
            key in msg_lower
            for key in ("timeout", "return code", "launch failed", "steam did not")
        ):
            prefix = _("\u274c Game launch failed")
        else:
            prefix = _("\u274c Launch failed")

        self._append_log(f"{prefix}: {error_message}")
        self.launch_error.emit(error_message)

    async def log_steam_status(self) -> bool:
        """Ensure Steam client is running and log its status before launch.

        This method checks if Steam is running, launches it if needed,
        and logs the final status.

        Returns:
            True if Steam is running, False otherwise.

        """
        try:
            is_running = await self._steam_integration_service.is_steam_running()
            if not is_running:
                self._append_log(_("\u23f3 Steam client not running, launching..."))
                is_running = await self._steam_integration_service.ensure_steam_running(
                    timeout=60
                )

            if is_running:
                is_connected = (
                    await self._steam_integration_service.is_steam_connected()
                )
                status_str = _("running") if is_running else _("not running")
                conn_str = _("connected") if is_connected else _("not connected")
                self._append_log(
                    _("\U0001f50c Steam client status: {}, {}").format(
                        status_str, conn_str
                    )
                )
                self._append_log(_("\u2705 Steam client is active, ready to launch."))
            else:
                self._append_log(_("\u26a0\ufe0f Steam client could not be started"))

            return is_running
        except (AttributeError, RuntimeError, OSError, ValueError, TypeError) as e:
            self._append_log(
                _("\u26a0\ufe0f Could not check Steam status: {}").format(e)
            )
            return False

    def log_connect_requested(self) -> None:
        """Log the final launch request triggered by the user, with Steam status check."""
        self._append_log(_("\U0001f680 Launching game and connecting to server..."))

        try:
            schedule_and_track(self.log_steam_status(), name="log_steam_status")
        except RuntimeError:
            self._append_log(
                _("\u26a0\ufe0f Steam status check could not be scheduled.")
            )
            try:
                AsyncRuntime().submit_coroutine(self.log_steam_status())
            except RuntimeError:
                self._append_log(
                    _(
                        "\u26a0\ufe0f Steam status check could not be submitted. "
                        "Launch may proceed without Steam verification."
                    )
                )
                try:
                    # Never asyncio.run() on the GUI thread: the Steam check
                    # can block up to its timeout and freeze the UI.
                    pool: QThreadPool | None = QThreadPool.globalInstance()
                    if pool is not None:
                        pool.start(GenericWorker(asyncio.run, self.log_steam_status()))
                except RuntimeError:
                    self._append_log(
                        _("\u26a0\ufe0f Steam status check could not be started.")
                    )

    def _append_log(self, message: str) -> None:
        """Append a sanitized message to the log.

        Limits the log to ``_MAX_LOG_LINES`` lines to prevent unbounded
        memory growth during long launch sessions.  Oldest lines are removed
        when the limit is exceeded.

        The Steam-status fallback paths run their coroutine on a
        ``QThreadPool`` worker (``asyncio.run``); widget access from that
        thread is a Qt thread-affinity violation, so off-GUI-thread calls
        are marshalled back to the GUI thread.
        """
        app: QCoreApplication | None = QApplication.instance()
        if app is not None and QThread.currentThread() != app.thread():
            marshal_to_gui_thread(lambda: self._append_log(message))
            return
        try:
            sanitized = sanitize_error_message(message)
        except (AttributeError, RuntimeError, ValueError, TypeError) as exc:
            sanitized = str(message)
            logger.debug("Log sanitization failed, using raw message: %s", exc)
        if sanitized == self._last_log_message:
            return
        self._last_log_message = sanitized
        self.log_text.append(sanitized)

        # Trim oldest lines to prevent unbounded memory growth
        document = self.log_text.document()
        if document is not None and document.blockCount() > _MAX_LOG_LINES:
            cursor = self.log_text.textCursor()
            cursor.movePosition(cursor.MoveOperation.Start)
            cursor.movePosition(
                cursor.MoveOperation.Down,
                cursor.MoveMode.KeepAnchor,
                document.blockCount() - _MAX_LOG_LINES,
            )
            cursor.removeSelectedText()

    @staticmethod
    def format_size(size: int | None) -> str:
        """Format file size for display."""
        return CentralModInfoManager.format_size(size)


__all__ = ["LaunchProgressPanel"]
