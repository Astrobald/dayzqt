"""Game Launch Executor - Execute Game Launch.

This module handles the execution phase of game launching:
- DayZ process launching via Steam
- PipeWire audio settings preservation and restoration
- Mods file cleanup after launch
"""

import asyncio
import atexit
import os
import re
import subprocess
import sys
import threading
import time
from collections.abc import Callable
from pathlib import Path
from typing import Any, ClassVar

from core.async_runtime import async_runtime
from core.config.app_config import TimeoutConfig
from core.config.default_config import DefaultConfig
from core.i18n import _
from core.services.infra.launch.game_launch_models import GameLaunchResult
from core.services.steam.steam_launch_log_watcher import SteamLaunchLogWatcher
from core.services.steam.steam_launch_options_service import (
    SteamLaunchOptionsService,
)
from core.utils.dayz_log_analyzer import (
    DayzLogAnalysisResult,
    analyze_dayz_logs,
)
from core.utils.dayz_log_cleaner import clean_dayz_logs_on_launch
from core.utils.game_app_id import get_game_app_id
from core.utils.launch_options import build_launch_options
from core.utils.preference_values import pref_bool
from core.utils.safe_logging import get_safe_logger

logger = get_safe_logger(__name__)

# pgrep -f matches an ERE against the full command line: a bare substring
# would also match unrelated processes merely mentioning the executable
# name (editors, log viewers), delaying the PipeWire settings restoration.
# All three executables count as "game running": under Proton the whole
# launch chain (steam-runtime-launch-client, reaper, proton, steam.exe)
# carries DayZLauncher.exe in its command line from the start, while
# DayZ_x64.exe only appears after pressure-vessel and Proton init.
# DayZ_BE.exe covers the BattlEye startup phase.
DAYZ_PROCESS_PATTERN = (
    r"(^|[^A-Za-z0-9_.-])DayZ(_x64|_BE|Launcher)\.exe([^A-Za-z0-9_.-]|$)"
)


class LaunchExecutor:
    """Execute the game launch process with Steam integration."""

    # Worst case for launch_dayz: a cold Steam start (ensure-running
    # timeout) plus the stabilization delay, plus headroom. Enforced
    # inside the runtime loop with asyncio.wait_for (see
    # _execute_dayz_launch) so expiry actually cancels the launch
    # instead of abandoning a still-running coroutine.
    DAYZ_LAUNCH_TIMEOUT: float = (
        DefaultConfig.STEAM_ENSURE_RUNNING_TIMEOUT
        + DefaultConfig.STEAM_LAUNCH_STABILIZATION_DELAY
        + 15.0
    )
    # Latest PipeWire snapshot, restored once at interpreter exit. A
    # single handler reads this holder so repeated launches cannot stack
    # stale LIFO handlers that overwrite newer settings at exit.
    _pipewire_atexit_snapshot: ClassVar[dict[str, str]] = {}
    _pipewire_atexit_registered: bool = False
    GAME_APPEARANCE_TIMEOUT = TimeoutConfig.GAME_APPEARANCE_TIMEOUT
    GAME_MONITOR_INTERVAL = TimeoutConfig.GAME_MONITOR_INTERVAL
    STEAM_EXIT_GRACE = TimeoutConfig.STEAM_EXIT_GRACE
    GAME_APPEARANCE_POLL_INTERVAL = TimeoutConfig.GAME_APPEARANCE_POLL_INTERVAL
    # The -applaunch request can be silently dropped while the Steam client
    # is still starting (update, account selection): re-issue it when no
    # DayZ process and no LaunchApp activity are seen. With access to the
    # client console log the retry waits for the log grace period; without
    # it a fixed interval is used instead.
    LAUNCH_RETRY_GRACE: float = 15.0
    LAUNCH_FALLBACK_RETRY_INTERVAL: float = 30.0
    LAUNCH_MAX_RETRIES: int = 3
    # If the DayZ process exits within this many seconds of appearing, it is
    # treated as a probable crash and its logs are analyzed. DayZ normally
    # runs for tens of minutes, so an exit under a minute is suspicious.
    CRASH_DETECTION_THRESHOLD: float = 60.0

    def __init__(
        self,
        steam_service: Any,
        preferences: Any,
        dayzqt: Any,
    ) -> None:
        """Initialize the LaunchExecutor.

        Args:
            steam_service: Steam integration service.
            preferences: User preferences controller.
            dayzqt: DayZQt service for launching the game.
        """
        self.steam_service = steam_service
        self.preferences = preferences
        self.dayzqt = dayzqt
        self._launch_options_service = SteamLaunchOptionsService(
            app_id=get_game_app_id(preferences)
        )
        self._status_callback: Callable[[str], None] | None = None
        self._progress_callback: Callable[[str, int], None] | None = None
        self._launch_cancelled = threading.Event()
        self._cancel_generation = 0
        self._cancel_lock = threading.Lock()
        # Crash diagnostic: result of the log analysis performed when the
        # DayZ process exits prematurely after a launch. Populated by the
        # _monitor_dayz_exit background thread.
        self._crash_diagnostic: DayzLogAnalysisResult | None = None
        self._crash_diagnostic_lock = threading.Lock()

    def _set_callbacks(
        self,
        status_callback: Callable[[str], None] | None,
        progress_callback: Callable[[str, int], None] | None,
    ) -> None:
        """Store callbacks for UI feedback during launch."""
        self._status_callback = status_callback
        self._progress_callback = progress_callback

    def _clear_callbacks(self) -> None:
        """Clear stored callbacks."""
        self._status_callback = None
        self._progress_callback = None

    def cancel_launch(self) -> None:
        """Cancel any in-flight launch definitively.

        The current process wait aborts and no further launch command is
        issued for the cancelled attempt.
        """
        with self._cancel_lock:
            self._cancel_generation += 1
            self._launch_cancelled.set()

    def cancel_generation(self) -> int:
        """Return the current cancellation generation counter."""
        with self._cancel_lock:
            return self._cancel_generation

    def reset_cancel_state(self, expected_generation: int | None = None) -> None:
        """Clear a previous cancellation before a new launch attempt.

        When ``expected_generation`` is given (snapshotted before queueing
        on the launch lock), the clear is skipped if a cancellation arrived
        while this attempt was queued, so a queued Stop is not erased.
        """
        with self._cancel_lock:
            if (
                expected_generation is not None
                and self._cancel_generation != expected_generation
            ):
                return
            self._launch_cancelled.clear()

    def _status(self, message: str) -> None:
        """Send status message via callback if available."""
        logger.info(message)
        if self._status_callback:
            self._status_callback(message)

    def _progress(self, message: str, percent: int = 0) -> None:
        """Send progress update via callback if available."""
        logger.debug(f"{percent}%: {message}")
        if self._progress_callback:
            self._progress_callback(message, percent)

    async def _execute_launch(
        self,
        launch_params: dict[str, Any],
        status_callback: Callable[[str], None] | None = None,
        progress_callback: Callable[[str, int], None] | None = None,
    ) -> GameLaunchResult:
        """Execute final Steam launch."""
        self._set_callbacks(status_callback, progress_callback)
        pipewire_settings_applied = False
        original_pipewire_settings: dict[str, str] = {}
        launch_command_accepted = False
        # Reset any stale crash diagnostic from a previous launch: a new
        # attempt starts with a clean diagnostic state.
        with self._crash_diagnostic_lock:
            self._crash_diagnostic = None
        try:
            self._status(
                _("Launching DayZ on {}:{}...").format(
                    launch_params["ip"], launch_params["port"]
                )
            )
            self._progress(_("Cleaning DayZ logs..."), 96)

            await self._clean_dayz_logs_if_enabled()

            pipewire_low_latency = launch_params.get("pipewire_low_latency", False)
            pipewire_quantum = launch_params.get("pipewire_quantum", 512)

            if pipewire_low_latency:
                pipewire_settings_applied, original_pipewire_settings = (
                    await self._apply_low_latency_pipewire(pipewire_quantum)
                )
                if pipewire_settings_applied:
                    self._register_pipewire_atexit_restore(original_pipewire_settings)

            await self._sync_steam_launch_options(
                launch_params.get("audio_env_dict", {})
            )
            self._progress(_("Steam launch options synced"), 97)

            self._status(_("Starting Steam..."))
            steam_already_running = await self.steam_service.is_steam_running()
            steam_running = await self.steam_service.ensure_steam_running(
                timeout=TimeoutConfig.STEAM_ENSURE_RUNNING_TIMEOUT
            )

            if self._launch_cancelled.is_set():
                self._status(_("Launch stopped by user."))
                return GameLaunchResult(False, _("Launch stopped by user."))

            if not steam_running:
                self._status(_("Steam did not start within timeout"))
                logger.warning("Steam did not start within timeout.")
                allow_launch = pref_bool(
                    self.preferences, "allow_launch_without_steam", False
                )
                if not allow_launch:
                    guidance = ""
                    if sys.platform.startswith("linux"):
                        guidance = _(
                            " On Linux, ensure Steam is installed "
                            "(e.g., apt install steam or Flatpak) "
                            "or set 'steam_path' in settings."
                        )
                    return GameLaunchResult(
                        False,
                        _("Steam could not be started \u2014 launch blocked.")
                        + guidance
                        + _(" Set 'allow_launch_without_steam' to override."),
                    )
            else:
                if not steam_already_running:
                    # Steam was cold-started: the process exists well
                    # before the client can honor -applaunch/steam://
                    # requests, which would otherwise be swallowed.
                    self._status(_("Waiting for Steam to initialize..."))
                    await asyncio.sleep(DefaultConfig.STEAM_LAUNCH_STABILIZATION_DELAY)
                self._status(_("Steam is running, launching DayZ..."))

            try:
                if self._launch_cancelled.is_set():
                    self._status(_("Launch stopped by user."))
                    return GameLaunchResult(False, _("Launch stopped by user."))
                launch_watcher = await self._build_launch_watcher()
                success = await asyncio.to_thread(self._launch_dayz, launch_params)

                if not success and self._launch_cancelled.is_set():
                    self._status(_("Launch stopped by user."))
                    return GameLaunchResult(False, _("Launch stopped by user."))

                if not success:
                    self._status(_("DayZ launch execution failed"))
                    self._progress(_("Launch failed"), 100)
                    return GameLaunchResult(False, _("DayZ launch execution failed"))
                launch_command_accepted = True

                # The launch command only means Steam accepted the
                # request: the game process can take a while to appear
                # (Steam startup, account selection, file verification).
                if await self._wait_for_dayz_process(launch_params, launch_watcher):
                    self._status(_("Game launched successfully"))
                    self._progress(_("DayZ launched"), 100)
                    # Start background crash monitoring: if DayZ exits
                    # prematurely, analyze its logs for crash signatures.
                    try:
                        library_paths = (
                            await self.steam_service.get_steam_library_paths()
                        )
                    except (
                        AttributeError,
                        RuntimeError,
                        OSError,
                        ValueError,
                        TypeError,
                    ):
                        library_paths = []
                    app_id = get_game_app_id(self.preferences)
                    thread = threading.Thread(
                        target=self._monitor_dayz_exit,
                        args=(library_paths, app_id),
                        daemon=True,
                        name="dayz-crash-monitor",
                    )
                    thread.start()
                    return GameLaunchResult(True, _("Game launched"))

                if self._launch_cancelled.is_set():
                    self._status(_("Launch stopped by user."))
                    return GameLaunchResult(False, _("Launch stopped by user."))

                self._status(_("DayZ did not start in time"))
                self._progress(_("Launch failed"), 100)
                return GameLaunchResult(
                    False,
                    _(
                        "DayZ did not start — Steam may still be busy "
                        "(account selection, file verification). "
                        "Check the Steam client and try again."
                    ),
                )

            except (OSError, RuntimeError, TimeoutError) as e:
                logger.error(f"Launch execution failed: {e}")
                self._status(_("Launch error: {}").format(e))
                return GameLaunchResult(False, str(e))
        finally:
            mods_file_path = launch_params.get("mods_file_path")
            if launch_command_accepted:
                # DayZ reads the -mod file during startup, which can lag
                # the launch command returning: defer removal until the
                # game process exits instead of racing that read. The
                # deferred cleanup also covers a process that appears
                # after the launch wait timed out.
                self._schedule_mods_file_cleanup(mods_file_path)
            else:
                self._cleanup_mods_file(mods_file_path)
            if pipewire_settings_applied:
                self._schedule_pipewire_restoration(original_pipewire_settings)
            self._clear_callbacks()

    async def _apply_low_latency_pipewire(
        self, pipewire_quantum: int
    ) -> tuple[bool, dict[str, str]]:
        """Apply PipeWire ultra-low latency settings.

        Args:
            pipewire_quantum: Quantum value to apply.

        Returns:
            Tuple of (settings_applied, original_settings). When pw-metadata
            returns no lines, original_settings is empty and restoration
            will reset to 0.
        """
        original_pipewire_settings: dict[str, str] = {}
        applied_settings: list[str] = []

        try:
            result = await asyncio.to_thread(
                subprocess.run,
                ["pw-metadata", "-n", "settings"],
                capture_output=True,
                text=True,
                timeout=TimeoutConfig.SUBPROCESS_TIMEOUT_MEDIUM,
            )

            # pw-metadata dumps properties as
            # "update: id:0 key:'clock.force-rate' value:'0' type:''".
            prop_re = re.compile(
                r"key:'(clock\.force-rate|clock\.force-quantum)'\s+value:'([^']*)'"
            )
            for line in result.stdout.split("\n"):
                match = prop_re.search(line)
                if match:
                    original_pipewire_settings[match.group(1)] = match.group(2)

            await asyncio.to_thread(
                subprocess.run,
                [
                    "pw-metadata",
                    "-n",
                    "settings",
                    "0",
                    "clock.force-rate",
                    "48000",
                ],
                check=True,
                timeout=TimeoutConfig.SUBPROCESS_TIMEOUT_MEDIUM,
            )
            applied_settings.append("clock.force-rate")

            await asyncio.to_thread(
                subprocess.run,
                [
                    "pw-metadata",
                    "-n",
                    "settings",
                    "0",
                    "clock.force-quantum",
                    str(pipewire_quantum),
                ],
                check=True,
                timeout=TimeoutConfig.SUBPROCESS_TIMEOUT_MEDIUM,
            )
            applied_settings.append("clock.force-quantum")
        except (
            AttributeError,
            RuntimeError,
            OSError,
            ValueError,
            TypeError,
            subprocess.CalledProcessError,
            subprocess.TimeoutExpired,
        ) as e:
            # A partially applied configuration must be rolled back,
            # otherwise the session keeps an applied clock.force-rate
            # while reporting the option as unavailable.
            for key in applied_settings:
                self._restore_setting(key, original_pipewire_settings, "0")
            logger.warning(f"Failed to apply PipeWire low latency: {e}")
            self._status(_("PipeWire low-latency unavailable: {}").format(e))
            return False, original_pipewire_settings

        logger.info(
            f"Applied PipeWire ultra-low latency settings "
            f"(48kHz, {pipewire_quantum} samples)"
        )

        self._status(
            _("PipeWire low-latency applied (48kHz, {} samples)").format(
                pipewire_quantum
            )
        )
        return True, original_pipewire_settings

    async def _clean_dayz_logs_if_enabled(self) -> None:
        """Delete DayZ client log files at launch when the option is enabled."""
        try:
            await clean_dayz_logs_on_launch(self.steam_service, self.preferences)
        except (
            AttributeError,
            RuntimeError,
            OSError,
            ValueError,
            TypeError,
        ) as e:
            logger.warning(f"DayZ log cleanup skipped due to error: {e}")

    async def _sync_steam_launch_options(self, env_vars: dict[str, str]) -> None:
        """Sync Steam launch options with environment variables."""
        wrapper_command = self.preferences.get("launch_wrapper_command", "")
        desired = build_launch_options(env_vars, wrapper_command)

        steam_path = await self.steam_service.find_steam_path()
        if steam_path is None:
            self._status(_("Steam path not found; cannot sync Launch Options"))
            logger.warning("Steam path not found; cannot sync Launch Options")
            return

        service = self._launch_options_service
        current = await asyncio.to_thread(service.read_launch_options, steam_path)
        if current is None:
            self._status(_("Could not read current Launch Options"))
            logger.warning(
                "Could not read current Launch Options; leaving them unchanged"
            )
            return
        if current == desired:
            logger.info("Steam Launch Options already up to date")
            return

        last_written = self.preferences.get("steam_launch_options_last_written", "")
        if not desired and current != last_written:
            self._status(_("Launch Options user-managed; leaving unchanged"))
            logger.info(
                "Launch Options are user-managed and no injection is configured; "
                "leaving them untouched"
            )
            return

        logger.info(f"Updating Steam Launch Options to: {desired!r}")
        self._status(_("Syncing Steam Launch Options..."))
        if not await self.steam_service.shutdown_steam_client():
            self._status(_("Steam could not be stopped; Launch Options not updated"))
            logger.warning(
                "Steam could not be stopped; Launch Options not updated "
                "(Steam rewrites localconfig.vdf on exit)"
            )
            return

        written = await asyncio.to_thread(
            service.write_launch_options, steam_path, desired
        )
        if written:
            # Verify by re-reading the file
            verified = await asyncio.to_thread(service.read_launch_options, steam_path)
            if verified == desired:
                self.preferences.set("steam_launch_options_last_written", desired)
                self._status(_("Steam Launch Options synced and verified"))
                logger.info("Steam Launch Options verified: %r", desired)
            else:
                self._status(_("Steam Launch Options written but verification failed"))
                logger.warning(
                    "Steam Launch Options written but verification mismatch: "
                    "desired=%r, read=%r",
                    desired,
                    verified,
                )
        else:
            self._status(_("Failed to write Steam Launch Options"))
            logger.error("Failed to write Steam Launch Options")

    def _launch_dayz(self, launch_params: dict[str, Any]) -> bool:
        """Launch DayZ via Steam.

        Calls ``_execute_dayz_launch`` directly, which enforces
        ``DAYZ_LAUNCH_TIMEOUT`` inside the runtime loop via
        ``asyncio.wait_for`` so a timeout cancels the launch coroutine
        instead of abandoning it.

        Returns:
            True if the launch command was accepted, False on error.
        """
        try:
            return self._execute_dayz_launch(launch_params)
        except TimeoutError as e:
            logger.error(f"DayZ launch timeout: {e}")
            return False
        except (OSError, RuntimeError, ValueError, subprocess.SubprocessError) as e:
            logger.error(f"Failed to launch DayZ: {e}")
            return False

    def _execute_dayz_launch(self, launch_params: dict[str, Any]) -> bool:
        """Execute the actual DayZ launch command."""
        if not self.dayzqt or not hasattr(self.dayzqt, "launch_dayz"):
            raise RuntimeError(
                "DayZQt service not available. "
                "This is a configuration error - the service must be "
                "injected via the application context."
            )

        launch_timeout = self.DAYZ_LAUNCH_TIMEOUT

        async def _launch_with_timeout() -> None:
            await asyncio.wait_for(
                self.dayzqt.launch_dayz(
                    ip=launch_params["ip"],
                    port=launch_params["port"],
                    password=launch_params.get("password") or "",
                    mod_string=launch_params["mod_string"],
                    player_name=launch_params["player_name"],
                    ui_options=launch_params.get("ui_options"),
                    performance_options=launch_params.get("performance_options"),
                    extra_params=launch_params.get("extra_params", ""),
                    is_cancelled=self._launch_cancelled.is_set,
                ),
                timeout=launch_timeout,
            )

        try:
            # The inner wait_for cancels the launch on expiry; the outer
            # result() budget only needs to outlive that cancellation by a
            # cleanup margin (DIALOG_TASK_TIMEOUT).
            async_runtime.submit_coroutine(_launch_with_timeout).result(
                timeout=launch_timeout + DefaultConfig.DIALOG_TASK_TIMEOUT
            )
            return True

        except TimeoutError as e:
            logger.error(f"DayZ launch execution timed out: {e}")
            return False
        except (OSError, RuntimeError, ValueError, subprocess.SubprocessError) as e:
            logger.error(f"DayZ launch execution failed: {e}")
            return False

    async def _build_launch_watcher(self) -> SteamLaunchLogWatcher | None:
        """Best-effort watcher on Steam's console log for launch activity.

        Returns None when the Steam path or the console log cannot be
        found; the launch wait then falls back to timed retries.
        """
        try:
            steam_path = await self.steam_service.find_steam_path()
        except (AttributeError, RuntimeError, OSError, ValueError):
            return None
        return SteamLaunchLogWatcher.create(
            steam_path, get_game_app_id(self.preferences)
        )

    def _should_relaunch(
        self,
        now: float,
        last_issue: float,
        watcher: SteamLaunchLogWatcher | None,
    ) -> bool:
        """Decide whether the launch command should be re-issued.

        With log access, retry only when Steam shows no ``LaunchApp``
        activity for the app after the grace period: any activity means
        the request was received (possibly waiting on a user dialog) and
        a duplicate could start a second game. Without logs, fall back
        to a fixed interval.
        """
        elapsed = now - last_issue
        if watcher is not None:
            if elapsed < self.LAUNCH_RETRY_GRACE:
                return False
            return not watcher.poll()
        return elapsed >= self.LAUNCH_FALLBACK_RETRY_INTERVAL

    async def _wait_for_dayz_process(
        self,
        launch_params: dict[str, Any] | None = None,
        launch_watcher: SteamLaunchLogWatcher | None = None,
    ) -> bool:
        """Wait for the DayZ process to appear after a launch request.

        Polls ``_dayz_process_running`` until ``GAME_APPEARANCE_TIMEOUT``.
        When ``launch_params`` is given, the launch command may be
        re-issued if Steam shows no sign of receiving it (dropped
        ``-applaunch`` while the client was still starting). Returns
        False on timeout or when the launch was cancelled via
        ``cancel_launch``.

        Returns:
            True if the DayZ process appeared within the timeout.

        """
        loop = asyncio.get_running_loop()
        deadline = loop.time() + self.GAME_APPEARANCE_TIMEOUT
        last_launch_issue = loop.time()
        relaunch_count = 0
        self._status(_("Waiting for DayZ to start..."))
        steam_exit_since: float | None = None
        while loop.time() < deadline:
            if self._launch_cancelled.is_set():
                return False
            if await asyncio.to_thread(self._dayz_process_running):
                return True
            if (
                launch_params is not None
                and relaunch_count < self.LAUNCH_MAX_RETRIES
                and self._should_relaunch(
                    loop.time(), last_launch_issue, launch_watcher
                )
            ):
                relaunch_count += 1
                last_launch_issue = loop.time()
                self._status(_("Re-sending launch request to Steam..."))
                logger.warning(
                    "No DayZ process and no Steam launch activity; "
                    "re-issuing launch command (attempt %d/%d)",
                    relaunch_count,
                    self.LAUNCH_MAX_RETRIES,
                )
                issued = await asyncio.to_thread(self._launch_dayz, launch_params)
                if not issued:
                    logger.warning("Launch command re-issue failed")
            # Retries exhausted and Steam never showed launch activity:
            # the last request already had its grace period, so waiting
            # for the full appearance timeout is pointless. Activity
            # seen at any point (e.g. a user dialog) keeps the wait
            # alive until the timeout.
            if (
                launch_params is not None
                and relaunch_count >= self.LAUNCH_MAX_RETRIES
                and loop.time() - last_launch_issue >= self.LAUNCH_RETRY_GRACE
                and (launch_watcher is None or not launch_watcher.poll())
            ):
                logger.warning("Launch retries exhausted with no Steam launch activity")
                return False
            # Closing the Steam account chooser (or a client crash) stops
            # the launch: abort well before the appearance timeout instead
            # of letting the user wait for the fixed window.
            steam_service = getattr(self, "steam_service", None)
            if steam_service is not None:
                steam_alive = await steam_service.is_steam_running()
                if steam_alive:
                    was_cancelling = steam_exit_since is not None
                    steam_exit_since = None
                    if was_cancelling:
                        self._status(_("Waiting for DayZ to start..."))
                else:
                    now = loop.time()
                    if steam_exit_since is None:
                        steam_exit_since = now
                        self._status(
                            _("Cancelling game launch in {seconds} seconds...").format(
                                seconds=self.STEAM_EXIT_GRACE
                            )
                        )
                        logger.warning(
                            "Steam process not detected while waiting for DayZ; "
                            "aborting after %ss grace",
                            self.STEAM_EXIT_GRACE,
                        )
                    elif now - steam_exit_since >= self.STEAM_EXIT_GRACE:
                        logger.warning(
                            "Steam exited while waiting for DayZ; cancelling launch wait"
                        )
                        return False
                    else:
                        remaining_int = self.STEAM_EXIT_GRACE - int(
                            now - steam_exit_since
                        )
                        if remaining_int > 0:
                            self._status(
                                _(
                                    "Cancelling game launch in {seconds} seconds..."
                                ).format(seconds=remaining_int)
                            )
            wait_for: float = float(self.GAME_MONITOR_INTERVAL)
            if steam_exit_since is not None:
                remaining_float = self.STEAM_EXIT_GRACE - (
                    loop.time() - steam_exit_since
                )
                if remaining_float <= 0:
                    remaining_float = 0.0
                wait_for = min(1.0, remaining_float)
            # Wake immediately on cancellation instead of sleeping out
            # the whole polling interval.
            await asyncio.to_thread(self._launch_cancelled.wait, wait_for)
        return False

    @staticmethod
    def _dayz_process_running() -> bool:
        """Return True while a DayZ process or its Proton wrappers exist."""
        try:
            result = subprocess.run(
                ["pgrep", "-f", DAYZ_PROCESS_PATTERN],
                capture_output=True,
                text=True,
                timeout=TimeoutConfig.STEAM_PROCESS_CHECK_TIMEOUT,
            )
            return bool(result.stdout.strip())
        except (OSError, subprocess.CalledProcessError, subprocess.TimeoutExpired):
            return False

    def _schedule_mods_file_cleanup(self, mods_file_path: str | None) -> None:
        """Delete the temporary ``-mod`` file once DayZ has read it.

        DayZ reads the mods file during startup, which can lag the launch
        command returning, so removal is deferred until the game process
        exits. If the process never appears within the appearance
        timeout, the file is deleted anyway — it is only needed at
        process start.
        """
        if not mods_file_path:
            return

        def cleanup_when_game_exits() -> None:
            try:
                deadline = time.monotonic() + self.GAME_APPEARANCE_TIMEOUT
                while time.monotonic() < deadline and not self._dayz_process_running():
                    time.sleep(self.GAME_MONITOR_INTERVAL)

                while self._dayz_process_running():
                    time.sleep(self.GAME_MONITOR_INTERVAL)

                self._cleanup_mods_file(mods_file_path)
            except (
                AttributeError,
                RuntimeError,
                OSError,
                ValueError,
                TypeError,
                subprocess.CalledProcessError,
            ) as e:
                logger.warning(f"Deferred mods file cleanup failed: {e}")
                self._cleanup_mods_file(mods_file_path)

        thread = threading.Thread(
            target=cleanup_when_game_exits,
            daemon=True,
            name="mods-file-cleanup",
        )
        thread.start()
        logger.debug(f"Scheduled deferred cleanup of mods file: {mods_file_path}")

    def _schedule_pipewire_restoration(self, original_settings: dict[str, str]) -> None:
        """Schedule PipeWire settings restoration when game process exits."""

        def restore_when_game_exits() -> None:
            try:
                appeared = False
                deadline = time.monotonic() + self.GAME_APPEARANCE_TIMEOUT
                while time.monotonic() < deadline:
                    if self._dayz_process_running():
                        appeared = True
                        break
                    time.sleep(self.GAME_MONITOR_INTERVAL)

                if appeared:
                    logger.info("DayZ process detected; monitoring until it exits.")
                    while self._dayz_process_running():
                        time.sleep(self.GAME_MONITOR_INTERVAL)
                    logger.info("DayZ process ended, restoring PipeWire settings...")
                else:
                    logger.warning(
                        "DayZ process did not appear within %ds; "
                        "restoring settings now.",
                        self.GAME_APPEARANCE_TIMEOUT,
                    )

                self._restore_setting("clock.force-rate", original_settings, "0")
                self._restore_setting("clock.force-quantum", original_settings, "0")

                logger.info("Restored original PipeWire settings after game session")

            except (
                AttributeError,
                RuntimeError,
                OSError,
                ValueError,
                TypeError,
                subprocess.CalledProcessError,
            ) as e:
                logger.warning(f"Failed to restore PipeWire settings: {e}")

        thread = threading.Thread(
            target=restore_when_game_exits, daemon=True, name="pipewire-restore"
        )
        thread.start()
        logger.info("Started PipeWire settings restoration monitoring")

    @staticmethod
    def _register_pipewire_atexit_restore(original_settings: dict[str, str]) -> None:
        """Restore PipeWire settings at interpreter exit as a safety net.

        The daemon ``pipewire-restore`` thread handles the normal flow
        (game exit), but if the app is killed or crashes before that,
        the daemon-wide clock settings would stay modified. ``atexit``
        restoration is idempotent with the thread-based one.

        Registered once per process: the handler reads the class-level
        snapshot holder, refreshed on every launch, so handlers never
        accumulate and a stale snapshot cannot win at exit.
        """
        LaunchExecutor._pipewire_atexit_snapshot = dict(original_settings)
        if LaunchExecutor._pipewire_atexit_registered:
            return

        def _restore() -> None:
            snapshot = LaunchExecutor._pipewire_atexit_snapshot
            LaunchExecutor._restore_setting("clock.force-rate", snapshot, "0")
            LaunchExecutor._restore_setting("clock.force-quantum", snapshot, "0")

        atexit.register(_restore)
        LaunchExecutor._pipewire_atexit_registered = True

    def _monitor_dayz_exit(self, library_paths: list[Path], app_id: str) -> None:
        """Monitor the DayZ process until it exits.

        If the process exits within ``CRASH_DETECTION_THRESHOLD`` seconds of
        appearing, the DayZ logs are analyzed for crash signatures and the
        result is stored in ``_crash_diagnostic`` for later retrieval.

        Runs as a daemon thread so it does not block launcher shutdown.
        """
        appeared = False
        deadline = time.monotonic() + self.GAME_APPEARANCE_TIMEOUT
        while time.monotonic() < deadline:
            if self._launch_cancelled.is_set():
                return
            if self._dayz_process_running():
                appeared = True
                break
            time.sleep(self.GAME_APPEARANCE_POLL_INTERVAL)
        if not appeared:
            logger.debug("Crash monitor: DayZ process never appeared")
            return

        started_at = time.monotonic()
        while self._dayz_process_running():
            if self._launch_cancelled.is_set():
                return
            time.sleep(self.GAME_MONITOR_INTERVAL)

        # A user-requested stop (Stop DayZ / launch cancel) sets
        # _launch_cancelled via cancel_launch(); the process may have
        # exited between loop iterations, so re-check before treating
        # the exit as a crash.
        if self._launch_cancelled.is_set():
            return

        runtime = time.monotonic() - started_at
        if runtime >= self.CRASH_DETECTION_THRESHOLD:
            logger.info(
                "DayZ ran for %.1fs before exiting — not treated as a crash",
                runtime,
            )
            return

        logger.warning(
            "DayZ exited after %.1fs — analyzing logs for crash signatures",
            runtime,
        )
        try:
            result = analyze_dayz_logs(library_paths, app_id)
        except Exception as exc:  # pylint: disable=broad-exception-caught
            logger.warning("Crash log analysis failed: %s", exc)
            return
        if not result.has_crash_signatures:
            # A fast exit with no crash signature is an ordinary quit
            # (in-game exit, Steam stop): storing a diagnostic would make
            # the crash report claim a crash that never happened.
            logger.info(
                "DayZ exited after %.1fs with no crash signature — clean exit",
                runtime,
            )
            return
        with self._crash_diagnostic_lock:
            self._crash_diagnostic = result
        logger.info(
            "Crash diagnostic stored: %d signature(s) matched across %d file(s)",
            len(result.signatures),
            result.files_inspected,
        )

    @property
    def last_crash_diagnostic(self) -> DayzLogAnalysisResult | None:
        """Most recent crash diagnostic, if any."""
        with self._crash_diagnostic_lock:
            return self._crash_diagnostic

    @staticmethod
    def _restore_setting(
        key: str,
        original_settings: dict[str, str],
        default_value: str,
    ) -> None:
        """Restore a single PipeWire setting, falling back to default."""
        value = original_settings.get(key, default_value)
        try:
            subprocess.run(
                [
                    "pw-metadata",
                    "-n",
                    "settings",
                    "0",
                    key,
                    value,
                ],
                check=True,
                timeout=TimeoutConfig.SUBPROCESS_TIMEOUT_MEDIUM,
            )
        except (
            OSError,
            subprocess.SubprocessError,
            subprocess.TimeoutExpired,
        ) as e:
            logger.warning(f"Failed to restore PipeWire {key}: {e}")

    @staticmethod
    def _cleanup_mods_file(mods_file_path: str | None) -> None:
        """Clean up temporary mods file."""
        if not mods_file_path:
            return

        try:
            if os.path.exists(mods_file_path):
                os.remove(mods_file_path)
                logger.debug(f"Cleaned up mods file: {mods_file_path}")
        except OSError as e:
            logger.error(f"Failed to cleanup mods file {mods_file_path}: {e}")
