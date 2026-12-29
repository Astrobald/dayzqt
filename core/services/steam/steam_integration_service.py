"""Steam Integration Service Module.

This module provides a service for interacting with Steam, including finding
its executable, locating Steam library paths, identifying the DayZ game
installation path, and managing Steam-related operations.

Classes:
    SteamIntegrationService: Service for Steam integration and library path management.

Note:
    The service includes path validation, permission checks, and support for
    multiple Steam library paths with proper VDF parsing.

"""

import asyncio
import os
import shlex
import subprocess
import sys
import time
from collections.abc import MutableMapping
from dataclasses import dataclass, field
from functools import partial
from pathlib import Path
from typing import Any

import psutil

from core.config.app_config import TimeoutConfig
from core.config.default_config import DefaultConfig
from core.constants.env_vars import (
    GDK_BACKEND,
    LOADER_ENV_VAR_PREFIXES,
    LOADER_ENV_VARS,
    QT_QPA_PLATFORM,
    SDL_VIDEODRIVER,
)
from core.interfaces.infrastructure_interfaces import (
    IPathAutoDetector,
    IPreferencesController,
)
from core.interfaces.steam_interfaces import (
    ISteamExecutableFinder,
    ISteamIntegrationService,
)
from core.services.path_auto_detector import is_path_accessible
from core.services.steam.steam_path_resolver import SteamPathResolver
from core.utils.cancellation import CancellationToken
from core.utils.display_detection import is_wayland_session

# Export the interface for external modules
__all__ = ["ISteamIntegrationService", "SteamIntegrationService"]

# Create a module-level logger with safe sanitization
from core.utils.safe_logging import get_safe_logger

logger = get_safe_logger(__name__)

# Exact process names (basename, lowercase, without ".exe") considered as a
# running Steam client. Exact matching avoids false positives from unrelated
# processes whose names merely contain "steam".
_STEAM_PROCESS_NAMES = frozenset({"steam", "steamwebhelper", "steam_osx"})


def _is_steam_process_name(proc_name: str) -> bool:
    """Return True if a lowercased process name is a Steam client process."""
    base = proc_name.replace("\\", "/").rsplit("/", 1)[-1]
    if base.endswith(".exe"):
        base = base[: -len(".exe")]
    return base in _STEAM_PROCESS_NAMES


@dataclass
class ModScanMetrics:
    """Metrics for a single installed-mods directory scan.

    Exposes timing, counts and classified errors so callers can monitor
    scan health without parsing logs.
    """

    duration_seconds: float = 0.0
    libraries_scanned: int = 0
    mods_found: int = 0
    errors: dict[str, int] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        """Return a plain-dict view of the metrics (JSON-serialisable)."""
        return {
            "duration_seconds": self.duration_seconds,
            "libraries_scanned": self.libraries_scanned,
            "mods_found": self.mods_found,
            "errors": dict(self.errors),
        }


def _strip_loader_env_vars(env: dict[str, str]) -> None:
    """Remove inherited loader variables from ``env`` in place."""
    for key in list(env):
        if key in LOADER_ENV_VARS or key.startswith(LOADER_ENV_VAR_PREFIXES):
            del env[key]


def filter_appimage_ld_paths(env: MutableMapping[str, str]) -> None:
    """Drop AppImage-internal ``LD_LIBRARY_PATH`` entries from ``env``.

    An AppImage runtime points ``LD_LIBRARY_PATH`` at its own bundled
    libraries (e.g. ``<appdir>/usr/share/dayzqt/_internal``). Forwarding them
    into helper processes breaks shell wrappers (foreign libreadline makes
    ``/bin/sh`` fail with ``undefined symbol``) before the command is
    delivered. Genuine GPU/driver setups outside the AppImage are kept.
    """
    appdir = os.environ.get("APPDIR") or ""
    ld_path = env.get("LD_LIBRARY_PATH")
    if not ld_path:
        return
    kept: list[str] = []
    for entry in ld_path.split(os.pathsep):
        entry = entry.strip()
        if not entry:
            continue
        if appdir and (entry == appdir or entry.startswith(appdir + os.sep)):
            continue
        if "/tmp/.mount_" in entry:
            continue
        kept.append(entry)
    if kept:
        env["LD_LIBRARY_PATH"] = os.pathsep.join(kept)
    else:
        env.pop("LD_LIBRARY_PATH", None)


def build_clean_steam_env() -> dict[str, str]:
    """Return a Steam subprocess environment without AppImage-internal paths."""
    env = os.environ.copy()
    _strip_loader_env_vars(env)
    filter_appimage_ld_paths(env)
    return env


class SteamIntegrationService(ISteamIntegrationService):
    """Service for Steam integration and library path management.

    Interacts with Steam to find its executable, locate Steam library paths,
    identify the DayZ game installation path, validate prerequisites, and
    manage Steam-related operations. Includes path validation, permission
    checks, and support for multiple Steam library paths.

    Attributes:
        _steam_executable_finder: Service for finding Steam executable.
        _preferences_controller: Controller for user preferences.
        _path_auto_detector: Service for auto-detecting paths.
        _is_steam_running_cached: Cached Steam running status.
        _path_resolver: Resolver for Steam library/workshop/game paths.
        _installed_mods_scan_cache: Short-lived cache for installed mods scan.
        _installed_mods_scan_time: Timestamp of the installed mods scan cache.

    """

    def __init__(
        self,
        steam_executable_finder: ISteamExecutableFinder,
        preferences_controller: IPreferencesController,
        path_auto_detector: IPathAutoDetector,
    ):
        """Initialize the SteamIntegrationService with necessary dependencies."""
        self._steam_executable_finder = steam_executable_finder
        self._preferences_controller = preferences_controller
        self._path_auto_detector = path_auto_detector
        self._is_steam_running_cached: bool | None = None
        # Path/library/workshop/game-path resolution is delegated to a dedicated
        # resolver that owns the per-path logging-dedup state.
        self._path_resolver = SteamPathResolver(
            self._preferences_controller, self._path_auto_detector
        )
        # Short-lived cache for the expensive workshop disk scan (see
        # get_installed_mods). Invalidated explicitly after any install or
        # delete operation via invalidate_installed_mods_cache().
        self._installed_mods_scan_cache: set[str] | None = None
        self._installed_mods_scan_time: float = 0.0
        # Metrics from the most recent get_installed_mods() scan.
        self._last_scan_metrics: ModScanMetrics = ModScanMetrics()

    _INSTALLED_MODS_SCAN_TTL_SECONDS = 30.0

    async def shutdown(self) -> None:
        """Gracefully shutdown the service, cancelling any pending async tasks.

        Propagates the shutdown to the steam executable finder.
        """
        logger.debug("Shutting down SteamIntegrationService...")
        await self._steam_executable_finder.shutdown()
        logger.debug("SteamIntegrationService shutdown complete")

    async def find_steam_executable(self) -> str | None:
        """Delegate the task of finding the Steam executable to the injected service."""
        return await self._steam_executable_finder.find_steam_executable()

    @property
    def app_id(self) -> str:
        """Effective Steam Game AppID used to locate workshop content.

        Resolved lazily from preferences so that toggling the experimental
        "Enable custom Game AppID" option takes effect without restarting the
        application. Defaults to DayZ (221100) when the option is disabled/unset.
        """
        return self._path_resolver.app_id

    async def find_steam_path(self) -> Path | None:
        """Delegate Steam path resolution to the path resolver."""
        return await self._path_resolver.find_steam_path()

    async def get_steam_library_paths(self) -> list[Path]:
        """Delegate Steam library path resolution to the path resolver."""
        return await self._path_resolver.get_steam_library_paths()

    async def find_workshop_base_path(
        self, steam_library_paths: list[Path]
    ) -> Path | None:
        """Delegate workshop base path resolution to the path resolver."""
        return await self._path_resolver.find_workshop_base_path(steam_library_paths)

    async def find_dayz_game_path(self, steam_library_paths: list[Path]) -> Path | None:
        """Delegate DayZ game path resolution to the path resolver."""
        return await self._path_resolver.find_dayz_game_path(steam_library_paths)

    async def validate_dayz_prerequisites(self, dayz_game_path: Path) -> dict[str, Any]:
        """Validate that DayZ installation meets prerequisites for launching.

        This method performs proactive checks before launch to prevent confusing
        error messages and provide clear feedback to the user.

        Args:
            dayz_game_path: Path to the DayZ game installation.

        Returns:
            dict: Validation result with keys:
                - 'valid': bool - True if all checks pass
                - 'checks': dict - Individual check results
                - 'errors': List[str] - List of error messages if validation fails

        """
        checks = {}
        errors = []

        # Check 1: Game path exists and is accessible
        if not await asyncio.to_thread(dayz_game_path.exists):
            errors.append(f"DayZ game path does not exist: {dayz_game_path}")
            checks["path_exists"] = False
        elif not await asyncio.to_thread(is_path_accessible, dayz_game_path):
            errors.append(f"DayZ game path is not accessible: {dayz_game_path}")
            checks["path_accessible"] = False
        else:
            checks["path_exists"] = True
            checks["path_accessible"] = True

        # Check 2: Verify key DayZ files exist (Linux doesn't have .exe, check for key files)
        # On Linux, DayZ uses the Steam runtime, so we check for the main directory structure
        found_files = []
        if await asyncio.to_thread(dayz_game_path.exists):
            # The directory can vanish or become unreadable between the
            # accessibility check and this read.
            try:
                items = await asyncio.to_thread(lambda: list(dayz_game_path.iterdir()))
                for item in items:
                    if await asyncio.to_thread(item.is_dir):
                        found_files.append(item.name)
            except OSError:
                pass

        checks["has_content"] = len(found_files) > 0
        if not checks["has_content"]:
            errors.append("DayZ game directory appears to be empty")

        # Check 3: Workshop path exists for mods. Prefer the real Steam
        # library paths: deriving the library root from the game path only
        # works for the standard steamapps/common/DayZ layout and produces a
        # false failure for a user-configured game_path elsewhere.
        steam_library_paths = await self.get_steam_library_paths()
        if steam_library_paths:
            workshop_path = await self.find_workshop_base_path(steam_library_paths)
        else:
            steam_library_root = dayz_game_path.parent.parent.parent
            workshop_path = await self.find_workshop_base_path([steam_library_root])
        checks["workshop_available"] = workshop_path is not None
        if not checks["workshop_available"]:
            errors.append("Workshop path not found - mods may not work")

        # Check 4: Steam is accessible
        steam_exe = await self.find_steam_executable()
        checks["steam_available"] = steam_exe is not None
        if not checks["steam_available"]:
            errors.append("Steam executable not found")

        is_valid = not errors

        if is_valid:
            logger.info("DayZ prerequisites validation passed")
        else:
            logger.warning(f"DayZ prerequisites validation failed: {errors}")

        return {
            "valid": is_valid,
            "checks": checks,
            "errors": errors,
        }

    async def is_steam_running(self) -> bool:
        """Check if the Steam process is currently running."""

        def _check_steam_running() -> bool:
            for proc in psutil.process_iter(["name"]):
                try:
                    proc_name = proc.info["name"].lower()
                    if _is_steam_process_name(proc_name):
                        return True
                except (
                    KeyError,
                    psutil.NoSuchProcess,
                    psutil.AccessDenied,
                    AttributeError,
                ):
                    continue
            return False

        is_running = await asyncio.to_thread(_check_steam_running)

        if is_running != self._is_steam_running_cached:
            if is_running:
                logger.info("Steam process detected as running.")
            else:
                logger.info("Steam process not detected.")
            self._is_steam_running_cached = is_running

        return is_running

    async def launch_steam(self, extra_commands: list[str] | None = None) -> None:
        """Launch the Steam client with the base environment.

        Game-specific environment variables are NOT injected here: they are
        applied through the per-app Launch Options in localconfig.vdf (see
        SteamLaunchOptionsService), the only channel Steam reliably honors.

        Args:
            extra_commands: Optional Steam CLI tokens appended to the launch
                command (e.g. ``+workshop_download_item <app> <mod>``).  When
                Steam is cold-started, passing the command at launch lets the
                client queue it once its IPC is initialised, instead of racing
                a second ``steam`` invocation against a not-yet-ready client.

        """
        steam_executable = await self.find_steam_executable()
        if not steam_executable:
            raise RuntimeError("Could not find Steam executable to launch.")

        # Base environment only (os.environ + Wayland support)
        env = self._build_base_steam_environment()

        # Validate subprocess arguments before execution
        if steam_executable != "flatpak":
            steam_path = Path(steam_executable)
            if not steam_path.is_absolute():
                raise ValueError(
                    f"Steam executable must be an absolute path, got: {steam_executable}"
                )
            # Check that the executable is within an allowed directory
            allowed_parents = [
                Path("/usr/bin"),
                Path("/usr/local/bin"),
                Path("/opt"),
                Path.home() / ".local" / "share" / "Steam",
            ]
            # On Windows, allow Program Files
            if sys.platform.startswith("win"):
                allowed_parents.extend(
                    [
                        Path("C:/Program Files (x86)/Steam"),
                        Path("C:/Program Files/Steam"),
                    ]
                )
            # Check if the executable's parent is in the allowlist
            if not any(
                steam_path.parent == parent or steam_path.parent.is_relative_to(parent)
                for parent in allowed_parents
            ):
                logger.warning(
                    f"Steam executable is outside common installation paths: {steam_path}. "
                    f"This may be a security risk. Ensure you trust this executable."
                )

        logger.info(f"Attempting to launch Steam using command: {steam_executable}")

        # Optional wrapper prefixed to the Steam client command. It may start
        # with VAR=value assignments (shell-like) that are injected into the
        # Steam client environment, and therefore inherited by the game Steam
        # spawns (unless overridden by the per-app Launch Options).
        wrapper = self._preferences_controller.get(
            "steam_client_wrapper", DefaultConfig.STEAM_CLIENT_WRAPPER
        )
        env_overrides, wrapper_prefix = self._parse_client_wrapper(wrapper)
        if env_overrides:
            env.update(env_overrides)
            logger.info(
                f"Client wrapper injects env vars into Steam: {sorted(env_overrides)}"
            )

        try:
            if steam_executable == "flatpak":
                # For flatpak, we need to construct command with --env flags
                cmd = wrapper_prefix + self._build_flatpak_command(
                    env, extra_env_keys=list(env_overrides)
                )
                cmd += extra_commands or []
                logger.info(f"Flatpak command: {cmd}")
                # For flatpak, env dict is ignored, so we pass None
                await asyncio.to_thread(
                    subprocess.Popen,
                    cmd,
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL,
                    start_new_session=True,
                )
            else:
                # Native Steam: use env dict
                command = [*wrapper_prefix, str(steam_executable)]
                command += extra_commands or []
                show_steam_output = self._preferences_controller.get(
                    "show_steam_output", False
                )
                if show_steam_output:
                    await asyncio.to_thread(
                        subprocess.Popen, command, env=env, start_new_session=True
                    )
                    logger.info("Steam launch command issued (output visible).")
                else:
                    await asyncio.to_thread(
                        subprocess.Popen,
                        command,
                        env=env,
                        stdout=subprocess.DEVNULL,
                        stderr=subprocess.DEVNULL,
                        start_new_session=True,
                    )
                    logger.info(
                        "Steam launch command issued (output redirected to null)."
                    )
        except (OSError, RuntimeError, ValueError) as e:
            raise RuntimeError(f"Failed to launch Steam: {e}") from e

    @staticmethod
    def _parse_client_wrapper(wrapper: str) -> tuple[dict[str, str], list[str]]:
        """Split a client wrapper string into env overrides and a command prefix.

        Leading ``VAR=value`` tokens (shell-like) are extracted as environment
        variables to inject into the Steam client process; the first token that
        is not an assignment starts the actual command prefix (e.g. gamescope).

        Examples:
            ``SDL_AUDIODRIVER=alsa QT_QPA_PLATFORM=xcb`` ->
                ({"SDL_AUDIODRIVER": "alsa", "QT_QPA_PLATFORM": "xcb"}, [])
            ``LANG=C gamescope -e --`` ->
                ({"LANG": "C"}, ["gamescope", "-e", "--"])

        A malformed wrapper (unbalanced quotes) is ignored and yields empty
        results.

        """
        if not wrapper:
            return {}, []
        try:
            tokens = shlex.split(wrapper)
        except ValueError as e:
            logger.warning(f"Malformed Steam client wrapper ignored: {e}")
            return {}, []

        env_overrides: dict[str, str] = {}
        index = 0
        for token in tokens:
            key, sep, value = token.partition("=")
            if sep and key.isidentifier():
                env_overrides[key] = value
                index += 1
            else:
                break
        return env_overrides, tokens[index:]

    def _build_base_steam_environment(self) -> dict[str, str]:
        """Build the base Steam environment (current environment + display backend).

        The display backend follows the "steam_display_backend" preference:
        - "auto" (default): Wayland variables only when a Wayland session is
          detected (previous hardcoded behavior);
        - "wayland": force the Wayland trio;
        - "x11": force the X11/XWayland trio.

        Game-specific variables are excluded: they are applied through the
        per-app Launch Options in localconfig.vdf instead.
        """
        # Start with current environment as base
        env = os.environ.copy()

        # Strip inherited loader variables: they would otherwise leak into
        # the Steam subprocess (and from there into the game) even when
        # they only existed for the shell DayZQt was launched from.
        # Variables set explicitly via Launch Options are unaffected.
        for key in list(env):
            if key in LOADER_ENV_VARS or key.startswith(LOADER_ENV_VAR_PREFIXES):
                logger.debug(
                    "Stripping inherited loader variable %s from Steam environment",
                    key,
                )
                del env[key]

        if not sys.platform.startswith("linux"):
            return env

        # An AppImage runtime points LD_LIBRARY_PATH at its own bundled
        # libraries; forwarding them into Steam breaks the SteamRT capsule.
        # Keep genuine GPU/driver setups outside the AppImage.
        filter_appimage_ld_paths(env)

        backend = self._preferences_controller.get(
            "steam_display_backend", DefaultConfig.STEAM_DISPLAY_BACKEND
        )
        if backend == "auto":
            backend = "wayland" if is_wayland_session() else ""

        if backend == "wayland":
            logger.info("Applying Wayland display backend for Steam.")
            # Set SDL_VIDEODRIVER to support both Wayland and XWayland applications
            env[SDL_VIDEODRIVER] = "wayland,x11"
            env[QT_QPA_PLATFORM] = "wayland"
            env[GDK_BACKEND] = "wayland"
        elif backend == "x11":
            logger.info("Applying X11 display backend for Steam.")
            env[SDL_VIDEODRIVER] = "x11"
            env[QT_QPA_PLATFORM] = "xcb"
            env[GDK_BACKEND] = "x11"

        return env

    def build_steam_subprocess_env(self) -> dict[str, str]:
        """Return a Steam subprocess environment without AppImage-internal paths.

        Steam helper commands (e.g. ``steam -applaunch``) are spawned from the
        launcher's own environment; inside an AppImage that environment carries
        the bundle's ``LD_LIBRARY_PATH``, which breaks the Steam wrapper before
        it can forward the command to a running client.
        """
        return build_clean_steam_env()

    def _build_flatpak_command(
        self, env: dict[str, str], extra_env_keys: list[str] | None = None
    ) -> list[str]:
        """Build flatpak command with --env flags for the display backend variables.

        Game-specific variables are not forwarded: they are applied through
        the per-app Launch Options in localconfig.vdf instead. ``extra_env_keys``
        lists additional variables (e.g. those injected via the client wrapper)
        to forward into the Flatpak sandbox, which otherwise ignores the parent
        environment.
        """
        forwarded_keys = [SDL_VIDEODRIVER, QT_QPA_PLATFORM, GDK_BACKEND]
        for key in extra_env_keys or []:
            if key not in forwarded_keys:
                forwarded_keys.append(key)
        cmd = ["flatpak", "run"]
        for key in forwarded_keys:
            if key in env:
                cmd.append(f"--env={key}={env[key]}")
        cmd += ["com.valvesoftware.Steam"]
        return cmd

    async def is_steam_connected(self) -> bool:
        """Delegate the task of checking Steam connection to the injected service."""
        return await self._steam_executable_finder.is_steam_connected()

    async def shutdown_steam_client(self, timeout: int | None = None) -> bool:
        """Ask the Steam client to exit (``steam -shutdown``) and wait until all.

        Steam processes are gone.

        Required before writing Launch Options: Steam rewrites
        localconfig.vdf on exit and would discard external changes.

        Args:
            timeout: Maximum seconds to wait for Steam to stop. If None, uses
                DefaultConfig.STEAM_ENSURE_RUNNING_TIMEOUT.

        Returns:
            True if Steam is stopped (or was not running), False on timeout.

        """
        if timeout is None:
            timeout = DefaultConfig.STEAM_ENSURE_RUNNING_TIMEOUT

        if not await self.is_steam_running():
            return True

        steam_executable = await self.find_steam_executable()
        if not steam_executable:
            logger.error("Could not find Steam executable to request shutdown.")
            return False

        if steam_executable == "flatpak":
            cmd = ["flatpak", "run", "com.valvesoftware.Steam", "-shutdown"]
        else:
            cmd = [str(steam_executable), "-shutdown"]

        logger.info("Requesting Steam client shutdown (steam -shutdown)...")
        try:
            await asyncio.to_thread(
                subprocess.run,
                cmd,
                check=False,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                timeout=TimeoutConfig.SUBPROCESS_TIMEOUT_MEDIUM,
                env=self.build_steam_subprocess_env(),
            )
        except (OSError, subprocess.SubprocessError) as e:
            logger.error(f"Failed to issue Steam shutdown command: {e}")
            return False

        loop = asyncio.get_running_loop()
        start_time = loop.time()
        while loop.time() - start_time < timeout:
            if not await self.is_steam_running():
                logger.info("Steam client stopped.")
                return True
            await asyncio.sleep(1)

        logger.warning(f"Steam did not stop within {timeout} seconds")
        return False

    async def ensure_steam_running(
        self,
        timeout: int | None = None,
        launch_commands: list[str] | None = None,
    ) -> bool:
        """Ensure Steam is running, launching it if necessary and waiting for it to start.

        Args:
            timeout: Maximum time to wait for Steam to start in seconds.
                If None, uses DefaultConfig.STEAM_ENSURE_RUNNING_TIMEOUT (60s).
            launch_commands: Optional Steam CLI tokens appended to the launch
                command when Steam is not already running (e.g.
                ``+workshop_download_item <app> <mod>``).  Passing the command
                at launch avoids the race where a second ``steam`` invocation
                reaches a client whose IPC is not yet initialised and is
                silently dropped.

        Returns:
            bool: True if Steam is running, False otherwise.

        """
        if timeout is None:
            timeout = DefaultConfig.STEAM_ENSURE_RUNNING_TIMEOUT

        if await self.is_steam_running():
            return True

        try:
            await self.launch_steam(extra_commands=launch_commands)
            # Wait for Steam to start with timeout
            loop = asyncio.get_running_loop()
            start_time = loop.time()
            while loop.time() - start_time < timeout:
                if await self.is_steam_running():
                    return True
                await asyncio.sleep(1)  # Check every second

            logger.warning(f"Steam did not start within {timeout} seconds")
            return False
        except (OSError, RuntimeError, ValueError) as e:
            logger.error(f"Failed to launch Steam: {e}")
            return False

    @staticmethod
    def _is_mod_content_valid(mod_dir: Path) -> bool:
        """Validate the mod directory is not just an empty shell.

        A mod is considered valid if it contains meta.cpp, a non-empty addons folder,
        or at least one file in its root.
        """
        if not mod_dir.is_dir():
            return False

        # Check for meta.cpp (case-insensitive for Linux)
        try:
            items = list(mod_dir.iterdir())
            for item in items:
                if item.is_file() and item.name.lower() == "meta.cpp":
                    return True
        except OSError as e:
            # Ignore permission errors etc. during check
            logger.debug(f"Permission error checking mod content in {mod_dir}: {e}")

        # Check for addons folder with content
        addons_dir = mod_dir / "addons"
        if addons_dir.exists() and addons_dir.is_dir():
            try:
                addons_items = list(addons_dir.iterdir())
                if any(addons_items):
                    return True
            except OSError as e:
                logger.debug(f"Permission error checking addons in {addons_dir}: {e}")

        # Fallback: just check if there are any files at all in the root
        try:
            root_items = list(mod_dir.iterdir())
            return any(f.is_file() for f in root_items)
        except OSError as e:
            logger.debug(f"Permission error checking root files in {mod_dir}: {e}")
            return False

    async def get_installed_mods(
        self, cancellation_token: CancellationToken | None = None
    ) -> set[str]:
        """Get set of installed mod IDs from Steam Workshop.

        Scans all Steam library paths for valid mod directories in the workshop
        content folder. The scan hits the disk for every mod directory (meta.cpp
        / addons validation), so results are cached for
        ``_INSTALLED_MODS_SCAN_TTL_SECONDS`` and invalidated explicitly after
        install/delete operations.

        Args:
            cancellation_token: Optional token polled between library scans;
                when cancellation is requested the scan stops early and returns
                the mods collected so far.

        Returns:
            Set of installed mod IDs.

        """
        cached = self._get_fresh_installed_mods_scan()
        if cached is not None:
            return set(cached)

        steam_library_paths = await self.get_steam_library_paths()
        all_installed_mod_ids: set[str] = set()

        metrics = ModScanMetrics()
        start_time = time.monotonic()
        cancelled = False

        for library_path in steam_library_paths:
            # Abort early if cancellation was requested. Partial results are
            # intentionally NOT cached so a cancelled scan cannot poison the
            # TTL cache with an incomplete (or empty) mod list.
            if cancellation_token is not None and cancellation_token.is_cancelled:
                cancelled = True
                logger.warning(
                    "Installed-mods scan cancelled after %d libraries / %d mods",
                    metrics.libraries_scanned,
                    len(all_installed_mod_ids),
                )
                break

            workshop_dir = (
                library_path / "steamapps" / "workshop" / "content" / self.app_id
            )

            if await asyncio.to_thread(workshop_dir.exists):
                logger.info(f"Scanning for mods in: {workshop_dir}")
                metrics.libraries_scanned += 1

                installed_in_lib: set[str] = set()
                try:
                    # Use asyncio.to_thread for the synchronous directory iteration
                    items: list[Path] = await asyncio.to_thread(
                        partial(list, workshop_dir.iterdir())
                    )
                    for item in items:
                        # Path guard: only numeric directory names are treated
                        # as mod IDs. This rejects traversal-style or non-numeric
                        # names before they reach any filesystem operation.
                        if not item.name.isdigit():
                            continue
                        # A mod is only "installed" if its directory is valid
                        # (not an empty shell).
                        if await asyncio.to_thread(
                            item.is_dir
                        ) and await asyncio.to_thread(self._is_mod_content_valid, item):
                            installed_in_lib.add(item.name)
                except OSError as e:
                    error_cls = type(e).__name__
                    metrics.errors[error_cls] = metrics.errors.get(error_cls, 0) + 1
                    logger.error(
                        f"Error reading workshop directory {workshop_dir}: {e}"
                    )
                    continue

                if installed_in_lib:
                    logger.info(
                        f"Found {len(installed_in_lib)} installed and valid mods in {library_path}"
                    )
                    all_installed_mod_ids.update(installed_in_lib)

        metrics.duration_seconds = time.monotonic() - start_time
        metrics.mods_found = len(all_installed_mod_ids)
        self._last_scan_metrics = metrics

        if not all_installed_mod_ids:
            logger.info("No valid installed mods found in any Steam library.")

        # Only cache a *complete* scan. A cancelled scan returns its partial
        # results to the caller but leaves the cache untouched, so the next
        # call within TTL rescans the disk instead of serving stale data.
        if not cancelled:
            self._installed_mods_scan_cache = set(all_installed_mod_ids)
            self._installed_mods_scan_time = time.monotonic()
        return set(all_installed_mod_ids)

    def _get_fresh_installed_mods_scan(self) -> set[str] | None:
        """Return a fresh copy of the cached scan, or None if stale/absent."""
        cache = self._installed_mods_scan_cache
        if (
            cache is not None
            and time.monotonic() - self._installed_mods_scan_time
            < self._INSTALLED_MODS_SCAN_TTL_SECONDS
        ):
            return set(cache)
        return None

    def invalidate_installed_mods_cache(self) -> None:
        """Force the next installed-mods lookup to rescan the disk.

        Must be called after any operation that adds or removes mod folders
        (download, delete, repair), otherwise the cache keeps returning a
        stale mod list until its TTL expires.
        """
        self._installed_mods_scan_cache = None
        self._installed_mods_scan_time = 0.0

    @property
    def last_scan_metrics(self) -> ModScanMetrics:
        """Metrics from the most recent ``get_installed_mods()`` scan.

        Returns a defensive copy so callers cannot mutate internal state.
        """
        return ModScanMetrics(
            duration_seconds=self._last_scan_metrics.duration_seconds,
            libraries_scanned=self._last_scan_metrics.libraries_scanned,
            mods_found=self._last_scan_metrics.mods_found,
            errors=dict(self._last_scan_metrics.errors),
        )
