"""Game Launch Service.

This module provides a game launch service with essential functions
for launching DayZ with mods. Based on GameLauncher but with optimized architecture
using BaseAsyncService for consistent async patterns.

Classes:
    GameLaunchResult: Result of launch attempt with success status,
                       message, error, launch params, and downloaded mods list.
    GameLaunchService: Launch service with mod validation,
                       download logic, and launch command building.

Note:
    The service uses BaseAsyncService for consistent async patterns, provides
    direct logging for progress, and includes essential mod validation and
    download logic without complex callback chains.

"""

import asyncio
import time
from collections.abc import Callable
from typing import Any

from core.config.app_config import TimeoutConfig
from core.config.default_config import DefaultConfig
from core.i18n import _
from core.services.base_async_service import BaseAsyncService
from core.services.infra.launch.game_launch_context import GameLaunchServicesContext
from core.services.infra.launch.game_launch_models import GameLaunchResult
from core.services.infra.launch.launch_builder import LaunchBuilder
from core.services.infra.launch.launch_downloader import LaunchDownloader
from core.services.infra.launch.launch_executor import LaunchExecutor
from core.services.infra.launch.launch_validator import LaunchValidator
from core.types.mod_progress import ModProgress
from core.types.ownership_status import OwnershipStatus
from core.utils.game_app_id import get_game_app_id
from core.utils.preference_values import pref_int
from core.utils.safe_logging import get_safe_logger

# Re-exported model (defined in core.services.infra.launch.game_launch_models)
__all__ = [
    "GameLaunchResult",
    "GameLaunchService",
]

logger = get_safe_logger(__name__)


def _is_token_cancelled(cancellation_token: Any) -> bool:
    """Read the cancelled state from a token object, callable, or dict."""
    if cancellation_token is None:
        return False
    flag = getattr(cancellation_token, "is_cancelled", None)
    if callable(flag):
        return bool(flag())
    if isinstance(flag, bool):
        return flag
    if isinstance(cancellation_token, dict):
        return bool(
            cancellation_token.get("cancelled")
            or cancellation_token.get("is_cancelled")
        )
    return False


def _is_token_soft_cancelled(cancellation_token: Any) -> bool:
    """Read the graceful-cancellation state from a token object or dict."""
    if cancellation_token is None:
        return False
    flag = getattr(cancellation_token, "is_soft_cancelled", None)
    if callable(flag):
        return bool(flag())
    if isinstance(flag, bool):
        return flag
    if isinstance(cancellation_token, dict):
        return bool(
            cancellation_token.get("soft_cancelled")
            or cancellation_token.get("is_soft_cancelled")
        )
    return False


class GameLaunchService(BaseAsyncService):
    """Game launch service with essential functions.

    Based on GameLauncher but with optimized architecture using BaseAsyncService
    for consistent async patterns. Provides mod validation, download logic, and
    launch command building without complex callback chains.

    Attributes:
        server_source: Service for fetching server data.
        mod_manager: Service for managing mods.
        steam_service: Service for Steam operations.
        preferences: User preferences.
        mod_file_system: Optional mod file system service.
        dayzqt: Optional DayZQt service.
        workshop_mod_downloader: Optional workshop mod downloader.
        mod_metadata_provider: Optional mod metadata provider for mod details.
        _launch_lock: Lock to prevent concurrent launches.

    """

    def __init__(
        self,
        context: GameLaunchServicesContext | None = None,
        server_source: Any = None,
        mod_manager: Any = None,
        steam_service: Any = None,
        preferences: Any = None,
        **kwargs: Any,
    ):
        """Initialize the GameLaunchService."""
        super().__init__(default_timeout=TimeoutConfig.DEFAULT_SERVICE_TIMEOUT)
        if context is not None:
            self.server_source = context.server_source
            self.mod_manager = context.mod_manager
            self.steam_service = context.steam_service
            self.preferences = context.preferences
            self.mod_file_system = context.mod_file_system
            self.dayzqt = context.dayzqt
            self.workshop_mod_downloader = context.workshop_mod_downloader
            self._mod_metadata_provider = context.mod_metadata_provider
            self._steam_ownership_verifier = context.steam_ownership_verifier
            # Explicit arguments override the context when provided.
            if server_source is not None:
                self.server_source = server_source
            if mod_manager is not None:
                self.mod_manager = mod_manager
            if steam_service is not None:
                self.steam_service = steam_service
            if preferences is not None:
                self.preferences = preferences
            if kwargs.get("mod_file_system") is not None:
                self.mod_file_system = kwargs["mod_file_system"]
            if kwargs.get("dayzqt") is not None:
                self.dayzqt = kwargs["dayzqt"]
            if kwargs.get("workshop_mod_downloader") is not None:
                self.workshop_mod_downloader = kwargs["workshop_mod_downloader"]
            if kwargs.get("mod_metadata_provider") is not None:
                self._mod_metadata_provider = kwargs["mod_metadata_provider"]
            if kwargs.get("steam_ownership_verifier") is not None:
                self._steam_ownership_verifier = kwargs["steam_ownership_verifier"]
        else:
            self.server_source = server_source
            self.mod_manager = mod_manager
            self.steam_service = steam_service
            self.preferences = preferences
            self.mod_file_system = kwargs.get("mod_file_system")
            self.dayzqt = kwargs.get("dayzqt")
            self.workshop_mod_downloader = kwargs.get("workshop_mod_downloader")
            self._mod_metadata_provider = kwargs.get("mod_metadata_provider")
            self._steam_ownership_verifier = kwargs.get("steam_ownership_verifier")
        self._launch_lock = asyncio.Lock()

        # Initialize component services
        app_id_value = kwargs.get("app_id")
        app_id = (
            str(app_id_value) if app_id_value else get_game_app_id(self.preferences)
        )
        self._validator = LaunchValidator(
            server_source=self.server_source,
            steam_service=self.steam_service,
            mod_manager=self.mod_manager,
            mod_metadata_provider=self._mod_metadata_provider,
            workshop_mod_downloader=self.workshop_mod_downloader,
            app_id=app_id,
        )
        self._downloader = LaunchDownloader(
            steam_service=self.steam_service,
            workshop_mod_downloader=self.workshop_mod_downloader,
        )
        self._builder = LaunchBuilder(
            mod_file_system=self.mod_file_system,
            preferences=self.preferences,
        )
        self._executor = LaunchExecutor(
            steam_service=self.steam_service,
            preferences=self.preferences,
            dayzqt=self.dayzqt,
        )

    async def _acquire_launch_lock(
        self, status_callback: Callable[[str], None] | None
    ) -> None:
        """Acquire the launch lock, announcing only a real wait.

        The acquire runs as its own task given one loop pass: the fast
        path (free lock, no queue) completes within that pass, while a
        contended acquire suspends on its waiter future. Only in the
        latter case is the lock genuinely held ahead of us, so only
        then is "Waiting..." emitted — no check-then-acquire race on
        ``locked()``, and no reliance on ``wait_for(timeout=0)``, which
        expires before the probe coroutine even runs.
        """
        acquire_task = asyncio.ensure_future(self._launch_lock.acquire())
        try:
            await asyncio.sleep(0)
        except asyncio.CancelledError:
            acquire_task.cancel()
            if (
                acquire_task.done()
                and not acquire_task.cancelled()
                and acquire_task.exception() is None
            ):
                # The fast path already took the lock during the yield;
                # nobody else will release it, so do it here.
                self._launch_lock.release()
            raise
        if not acquire_task.done() and status_callback is not None:
            try:
                status_callback(_("Waiting for another launch to finish..."))
            except Exception:  # pylint: disable=broad-exception-caught
                # A failing UI callback must not orphan acquire_task: it
                # would take the lock later with nobody to release it.
                logger.warning("Launch-wait status callback failed", exc_info=True)
        await acquire_task

    async def prepare_launch(
        self,
        server_data: dict[str, Any],
        force_validation: bool = False,
        progress_callback: Callable[[str, int], None] | None = None,
        status_callback: Callable[[str], None] | None = None,
        mod_progress_callback: Callable[[ModProgress], None] | None = None,
        cancellation_token: Any | None = None,
    ) -> GameLaunchResult:
        """Prepare launch without executing it (see ``_prepare_launch_locked``)."""
        cancel_generation = self._executor.cancel_generation()
        await self._acquire_launch_lock(status_callback)
        try:
            # Install callbacks only under the lock: installing before
            # acquiring it lets a queued/cancelled waiter clobber the
            # running operation's callbacks (and lose its own on clear).
            self._executor.reset_cancel_state(cancel_generation)
            self._set_callbacks(status_callback, progress_callback)
            try:
                return await self._prepare_launch_locked(
                    server_data,
                    force_validation,
                    progress_callback,
                    status_callback,
                    mod_progress_callback,
                    cancellation_token,
                )
            finally:
                self._clear_callbacks()
        finally:
            self._launch_lock.release()

    async def _prepare_launch_locked(
        self,
        server_data: dict[str, Any],
        force_validation: bool = False,
        progress_callback: Callable[[str, int], None] | None = None,
        status_callback: Callable[[str], None] | None = None,
        mod_progress_callback: Callable[[ModProgress], None] | None = None,
        cancellation_token: Any | None = None,
    ) -> GameLaunchResult:
        """Prepare launch without executing it.

        Steps 1-4 only, for use when user confirmation is required before launch.

        Steps:
        1. Ensure server address is resolved
        2. Validate prerequisites (Steam, DayZ, paths)
        3. Validate and prepare mods
        4. Build launch command
        """
        try:
            prep_start = time.time()
            logger.info(
                "prepare_launch start server=%s",
                server_data.get("server_id")
                or server_data.get("id")
                or server_data.get("ip"),
            )
            self._status(_("\U0001f680 Initializing launch process..."))

            logger.debug("\U0001f680 Preparing launch (no execution)...")

            prep_result = await self._prepare_launch_steps(
                server_data,
                force_validation,
                status_callback,
                progress_callback,
                mod_progress_callback,
                cancellation_token,
            )
            if not prep_result.success:
                logger.info(
                    "prepare_launch finished success=False "
                    "reason=prepare elapsed=%.1fs",
                    time.time() - prep_start,
                )
                return prep_result

            # NOTE: Step 5 (Execute launch) is NOT called here; the caller
            # starts the final launch automatically once preparation
            # completes (one-step Play DayZ flow).
            self._status(_("\u2705 Launch prepared"))
            return GameLaunchResult(
                True,
                _("Launch prepared"),
                launch_params=prep_result.launch_params,
            )

        except Exception as e:
            logger.error(f"Launch preparation failed: {e}")
            return GameLaunchResult(False, str(e))

    async def launch_game(
        self,
        server_data: dict[str, Any],
        force_validation: bool = False,
        progress_callback: Callable[[str, int], None] | None = None,
        status_callback: Callable[[str], None] | None = None,
        mod_progress_callback: Callable[[ModProgress], None] | None = None,
        prepared_launch_params: dict[str, Any] | None = None,
        cancellation_token: Any | None = None,
    ) -> GameLaunchResult:
        """Launch the game (see ``_launch_game_locked``)."""
        cancel_generation = self._executor.cancel_generation()
        await self._acquire_launch_lock(status_callback)
        try:
            # Full launches start a fresh attempt here unless a Stop
            # arrived while queueing on the lock. Prepared launches keep
            # any cancellation requested during preparation.
            if prepared_launch_params is None:
                self._executor.reset_cancel_state(cancel_generation)
            self._set_callbacks(status_callback, progress_callback)
            try:
                return await self._launch_game_locked(
                    server_data,
                    force_validation,
                    progress_callback,
                    status_callback,
                    mod_progress_callback,
                    prepared_launch_params,
                    cancellation_token,
                )
            finally:
                self._clear_callbacks()
        finally:
            self._launch_lock.release()

    def cancel_launch(self) -> None:
        """Cancel any in-flight game launch definitively.

        The pending launch attempt aborts without issuing further launch
        commands. Terminating DayZ processes that already started remains
        the responsibility of the launcher controller's stop operation.
        """
        self._executor.cancel_launch()

    async def _launch_game_locked(
        self,
        server_data: dict[str, Any],
        force_validation: bool = False,
        progress_callback: Callable[[str, int], None] | None = None,
        status_callback: Callable[[str], None] | None = None,
        mod_progress_callback: Callable[[ModProgress], None] | None = None,
        prepared_launch_params: dict[str, Any] | None = None,
        cancellation_token: Any | None = None,
    ) -> GameLaunchResult:
        """Launch the game.

        Steps:
        1. Ensure server address is resolved (skipped if prepared_launch_params provided)
        2. Validate prerequisites (Steam, DayZ, paths) (skipped if prepared_launch_params provided)
        3. Validate and prepare mods (skipped if prepared_launch_params provided)
        4. Build launch command (skipped if prepared_launch_params provided)
        5. Execute launch
        """
        try:
            launch_start = time.time()
            if prepared_launch_params is not None:
                # Use prepared parameters, skip validation
                if not self._launch_params_match_server(
                    server_data, prepared_launch_params
                ):
                    logger.info(
                        "launch_session finished success=False "
                        "reason=param_mismatch elapsed=%.1fs",
                        time.time() - launch_start,
                    )
                    return GameLaunchResult(
                        False,
                        _(
                            "Prepared launch parameters do not match "
                            "the selected server"
                        ),
                    )
                self._status(_("\U0001f680 Launching game..."))
                self._progress(_("Launching..."), 95)
                logger.debug(
                    "\U0001f680 Starting game launch (using prepared parameters)..."
                )
                # X10: Revalidate prerequisites and mods before final launch
                # to catch stale state between preparation and connection.
                revalidation_result = await self._revalidate_for_final_launch(
                    server_data, prepared_launch_params, status_callback
                )
                if not revalidation_result.success:
                    logger.info(
                        "launch_session finished success=False "
                        "reason=revalidation elapsed=%.1fs",
                        time.time() - launch_start,
                    )
                    return revalidation_result
                launch_result = await self._executor._execute_launch(
                    prepared_launch_params,
                    status_callback=status_callback,
                    progress_callback=progress_callback,
                )
                if launch_result.success:
                    self._status(_("\u2705 Game launched"))
                    logger.info(
                        "launch_session finished success=True "
                        "mode=prepared elapsed=%.1fs",
                        time.time() - launch_start,
                    )
                    return GameLaunchResult(
                        True,
                        _("Game launched"),
                        launch_params=prepared_launch_params,
                    )
                else:
                    # The executor already reported a user stop via status;
                    # only generic failures get the failure status here.
                    if launch_result.message != _("Launch stopped by user."):
                        self._status(_("\u274c Launch failed"))
                    logger.info(
                        "launch_session finished success=False "
                        "mode=prepared elapsed=%.1fs",
                        time.time() - launch_start,
                    )
                    return GameLaunchResult(
                        False,
                        launch_result.message or _("Launch failed"),
                        launch_params=prepared_launch_params,
                    )

            # Full validation and launch
            self._status(_("\U0001f680 Initializing launch process..."))

            logger.debug("\U0001f680 Starting game launch...")

            prep_result = await self._prepare_launch_steps(
                server_data,
                force_validation,
                status_callback,
                progress_callback,
                mod_progress_callback,
                cancellation_token,
            )
            if not prep_result.success:
                return prep_result
            launch_params = prep_result.launch_params or {}

            # Step 5: Execute launch
            launch_result = await self._executor._execute_launch(
                launch_params,
                status_callback=status_callback,
                progress_callback=progress_callback,
            )

            if launch_result.success:
                # Note: mod_info is already added above for LaunchCoordinator
                self._status(_("\u2705 Game launched"))
                logger.info(
                    "launch_session finished success=True mode=full elapsed=%.1fs",
                    time.time() - launch_start,
                )
                return GameLaunchResult(
                    True, _("Game launched"), launch_params=launch_params
                )
            else:
                if launch_result.message != _("Launch stopped by user."):
                    self._status(_("\u274c Launch failed"))
                logger.info(
                    "launch_session finished success=False mode=full elapsed=%.1fs",
                    time.time() - launch_start,
                )
                return GameLaunchResult(
                    False,
                    launch_result.message or _("Launch failed"),
                    launch_params=launch_params,
                )

        except Exception as e:
            logger.error(f"Launch failed: {e}")
            return GameLaunchResult(False, str(e))

    async def _prepare_launch_steps(
        self,
        server_data: dict[str, Any],
        force_validation: bool,
        status_callback: Callable[[str], None] | None,
        progress_callback: Callable[[str, int], None] | None,
        mod_progress_callback: Callable[[ModProgress], None] | None,
        cancellation_token: Any | None,
    ) -> GameLaunchResult:
        """Run launch preparation steps 1-4 and return launch_params on success.

        Steps:
        1. Ensure server address is resolved
        2. Validate prerequisites (Steam, DayZ, paths)
        3. Validate DayZ ownership and prepare mods
        4. Build launch command and attach mod_info
        """

        def _cancelled_result() -> GameLaunchResult | None:
            if _is_token_cancelled(cancellation_token) or _is_token_soft_cancelled(
                cancellation_token
            ):
                return GameLaunchResult(False, _("Launch stopped by user."))
            return None

        # Step 1: Ensure server address
        await asyncio.to_thread(self._validator.ensure_server_address, server_data)
        logger.info("\u2705 Server address resolved")

        if (cancelled := _cancelled_result()) is not None:
            return cancelled

        # Step 2: Validate prerequisites with detailed logging
        # (status messages owned by launch_validator via status_callback)
        await self._validator.validate_prerequisites(server_data, status_callback)

        if (cancelled := _cancelled_result()) is not None:
            return cancelled

        await self._verify_dayz_ownership(status_callback)
        self._progress(_("Ownership verified"), 20)

        if (cancelled := _cancelled_result()) is not None:
            return cancelled

        # Step 3: Validate and prepare mods with proper detection
        mod_result = await self._validate_and_prepare_mods(
            server_data,
            force_validation,
            status_callback,
            progress_callback,
            mod_progress_callback,
            cancellation_token,
        )
        if not mod_result.success:
            return mod_result
        self._progress(_("Mods verified"), 80)

        if (cancelled := _cancelled_result()) is not None:
            return cancelled

        # Step 4: Build launch command
        mod_ids = server_data.get("final_mod_ids", [])
        launch_params = self._builder.build_launch_command(server_data, mod_ids)
        logger.info("\u2705 Launch command built")

        missing_mod_sources = launch_params.get("missing_mod_sources") or []
        if missing_mod_sources:
            self._status(
                _("Warning: {} mod(s) have no local files and will be missing").format(
                    len(missing_mod_sources)
                )
            )

        self._progress(_("Launch command ready"), 95)

        # Add mod info to launch_params for LaunchCoordinator
        total_mods = len(mod_ids)
        downloaded_mods = mod_result.downloaded_mods
        updated_count = len(downloaded_mods)
        launch_params["mod_info"] = {
            "total_mods": total_mods,
            "already_installed": max(0, total_mods - updated_count),
            "updated_count": updated_count,
            "updated_size": mod_result.downloaded_size,
        }

        return GameLaunchResult(
            True, _("Launch parameters ready"), launch_params=launch_params
        )

    @staticmethod
    def _launch_params_match_server(
        server_data: dict[str, Any], launch_params: dict[str, Any]
    ) -> bool:
        """Return True when prepared params target the same server as server_data.

        Compares ip/port and mod sets: a server whose mods changed since
        preparation must not be launched with the stale ``-mod=`` string.
        Missing mod information cannot be verified and does not block,
        but an explicitly empty server list against prepared mods (or
        the reverse) is a mismatch.
        """
        params_ip = launch_params.get("ip") or launch_params.get("server_ip")
        params_port = launch_params.get("port") or launch_params.get("server_port")
        data_ip = server_data.get("ip") or server_data.get("server_ip")
        data_port = server_data.get("port") or server_data.get("server_port")
        if not (params_ip and params_port and data_ip and data_port):
            return True
        if str(params_ip) != str(data_ip) or str(params_port) != str(data_port):
            return False

        params_mods = launch_params.get("final_mod_ids")
        if params_mods is None:
            params_mods = launch_params.get("mod_ids")
        try:
            data_mods = LaunchValidator.get_server_mod_list(server_data)
        except ValueError:
            # Server declares only invalid mod IDs: refuse the launch.
            return False
        if params_mods is not None and data_mods:
            return {str(m) for m in params_mods} == {str(m) for m in data_mods}
        if params_mods:
            details = server_data.get("details")
            server_declares_empty = (
                isinstance(details, dict)
                and isinstance(details.get("modIds"), list)
                and not details.get("modIds")
            )
            if server_declares_empty:
                return False
        return True

    async def _revalidate_for_final_launch(
        self,
        server_data: dict[str, Any],
        prepared_launch_params: dict[str, Any],
        status_callback: Callable[[str], None] | None = None,
    ) -> GameLaunchResult:
        """Revalidate prerequisites and mod freshness before final launch.

        Catches stale state that may have changed between preparation and
        connection (Steam closed, mods removed, server changed). The
        outdated-mods check reuses the workshop metadata cached during
        preparation instead of forcing a full API refetch on every launch.
        """
        try:
            if status_callback:
                status_callback(_("Revalidating prerequisites..."))

            await asyncio.to_thread(self._validator.ensure_server_address, server_data)
            await self._validator.validate_prerequisites(server_data, status_callback)

            workshop_base_path = server_data.get("workshop_base_path")
            if not workshop_base_path:
                return GameLaunchResult(False, _("Workshop path no longer available"))

            mod_ids = prepared_launch_params.get(
                "final_mod_ids", prepared_launch_params.get("mod_ids", [])
            )
            if mod_ids:
                validation_result = (
                    await self._validator.find_missing_and_outdated_mods(
                        mod_ids,
                        workshop_base_path,
                        status_callback=status_callback,
                    )
                )
                missing = validation_result.get("missing_mods", [])
                if missing:
                    return GameLaunchResult(
                        False,
                        _("Mods missing since preparation: {}").format(missing),
                    )
                outdated = validation_result.get("outdated_mods", [])
                if outdated:
                    threshold = pref_int(
                        self.preferences, "block_launch_outdated_threshold", 0
                    )
                    if len(outdated) > threshold:
                        logger.warning(
                            f"Mods outdated since preparation: {outdated}; "
                            f"blocking launch (threshold: {threshold})"
                        )
                        return GameLaunchResult(
                            False,
                            _(
                                "{} mods became outdated since preparation "
                                "(threshold: {})"
                            ).format(len(outdated), threshold),
                        )
                    logger.warning(
                        f"Mods outdated since preparation: {outdated}; "
                        f"proceeding (within threshold: {threshold})"
                    )

            if status_callback:
                status_callback(_("Revalidation passed"))

        except (KeyError, RuntimeError, ValueError, OSError) as e:
            logger.warning(f"Revalidation failed: {e}")
            return GameLaunchResult(False, _("Revalidation failed: {}").format(e))

        return GameLaunchResult(True, "OK")

    async def _validate_and_prepare_mods(
        self,
        server_data: dict[str, Any],
        force_validation: bool,
        status_callback: Callable[[str], None] | None = None,
        progress_callback: Callable[[str, int], None] | None = None,
        mod_progress_callback: Callable[[ModProgress], None] | None = None,
        cancellation_token: Any | None = None,
    ) -> GameLaunchResult:
        """Validate server mods and download missing/outdated mods with proper detection."""
        if _is_token_cancelled(cancellation_token):
            return GameLaunchResult(False, _("Launch stopped by user."))
        server_ip = server_data.get("server_ip")
        server_port = server_data.get("server_port")

        if not server_ip or not server_port:
            return GameLaunchResult(False, _("Server IP/port not available"))

        logger.info(f"Validating mods for {server_ip}:{server_port}...")
        if status_callback:
            if force_validation:
                status_callback(
                    _(
                        "Force verification: Fetching fresh mod data "
                        "from Steam Workshop..."
                    )
                )
            else:
                status_callback(_("Checking for mod updates..."))
        if progress_callback:
            progress_callback(_("Checking mod versions..."), 30)

        logger.info("Getting mod list from server data...")
        mod_ids = self._validator.get_server_mod_list(server_data)
        logger.info(f"Retrieved {len(mod_ids)} mod IDs from server data")

        if not mod_ids:
            logger.info("No mods required for this server")
            # Clear any stale list from a previous launch on this dict.
            server_data["final_mod_ids"] = []
            if status_callback:
                status_callback(_("No mods required for this server"))
            return GameLaunchResult(True, _("No mods required"))

        conflict_result = await self._check_mod_conflicts(mod_ids)
        if not conflict_result["success"]:
            return GameLaunchResult(False, conflict_result["message"])

        for warning in conflict_result.get("warnings", []):
            logger.warning(warning)
            if status_callback:
                status_callback(_("Warning: {}").format(warning))

        ordered_mod_ids = self._order_mods_for_install(mod_ids)
        server_data["final_mod_ids"] = ordered_mod_ids
        logger.info("Mod installation order: %s", ", ".join(ordered_mod_ids))

        workshop_base_path = server_data.get("workshop_base_path")
        logger.debug("Workshop base path resolved for mod validation")
        if not workshop_base_path:
            return GameLaunchResult(False, _("Workshop path not available"))

        downloaded_mods: list[str] = []
        downloaded_size: int = 0
        try:
            logger.info("Finding missing and outdated mods...")
            validation_result: dict[str, list[str]] = (
                await self._validator.find_missing_and_outdated_mods(
                    mod_ids,
                    workshop_base_path,
                    force_validation,
                    status_callback,
                )
            )
            missing_mods = validation_result.get("missing_mods", [])
            outdated_mods = validation_result.get("outdated_mods", [])
            logger.info(
                f"Found {len(missing_mods)} missing and {len(outdated_mods)} outdated mods"
            )
        except (OSError, RuntimeError, ValueError) as e:
            logger.error(f"Error finding missing/outdated mods: {e}")
            return GameLaunchResult(False, _("Mod validation failed: {}").format(e))

        if missing_mods or outdated_mods:
            all_mods_to_download = list(set(missing_mods + outdated_mods))
            logger.info(
                f"Downloading {len(all_mods_to_download)} mods (missing + outdated)..."
            )
            if status_callback:
                status_callback(
                    _("Downloading {} mods...").format(len(all_mods_to_download))
                )

            download_result = await self._downloader.download_mods(
                all_mods_to_download,
                mod_progress_callback,
                outdated_mods,
                cancellation_token,
            )
            if _is_token_soft_cancelled(cancellation_token):
                # Graceful stop: the mod in flight completed cleanly;
                # report the stop instead of the partial-download failure.
                return GameLaunchResult(False, _("Launch stopped by user."))
            if not download_result.success:
                return download_result

            downloaded_mods = download_result.downloaded_mods
            downloaded_size = download_result.downloaded_size

            if outdated_mods:
                logger.info(f"Updating local timestamps for {len(outdated_mods)} mods")
        else:
            logger.info("All mods are present and up-to-date.")
            if status_callback:
                status_callback(_("All mods are up-to-date."))

        return GameLaunchResult(
            True,
            _("Mods ready - {} total").format(len(mod_ids)),
            downloaded_mods=downloaded_mods,
            downloaded_size=downloaded_size,
        )

    async def _check_mod_conflicts(self, mod_ids: list[str]) -> dict[str, Any]:
        """Check for mod conflicts before installation.

        Checks for duplicate mod IDs and tag-based conflicts (e.g. overhaul
        vs vanilla, pve vs pvp). Tag-based conflicts are reported as
        warnings but do not block the launch.

        Args:
            mod_ids: List of mod IDs to check.

        Returns:
            Dictionary with 'success', 'message' and 'warnings' keys.
        """
        if not mod_ids:
            return {"success": True, "message": "", "warnings": []}

        seen: dict[str, int] = {}
        for mod_id in mod_ids:
            seen[mod_id] = seen.get(mod_id, 0) + 1

        duplicates = {mod_id: count for mod_id, count in seen.items() if count > 1}
        if duplicates:
            conflict_list = ", ".join(
                f"{mod_id} ({count}x)" for mod_id, count in duplicates.items()
            )
            message = _(
                "Duplicate mods detected: {}. Please remove duplicates before launching."
            ).format(conflict_list)
            logger.warning(message)
            return {"success": False, "message": message, "warnings": []}

        # Tag-based conflict detection (heuristic, non-blocking)
        warnings: list[str] = []
        metadata_provider = self._mod_metadata_provider
        if metadata_provider is not None:
            try:
                mod_metadata = (
                    await metadata_provider.get_workshop_mod_details(
                        mod_ids, force_refresh=False
                    )
                    if hasattr(metadata_provider, "get_workshop_mod_details")
                    else {}
                )
                if mod_metadata:
                    from core.services.mods.mod_business_logic_service.validation_section import (
                        ValidationSection,
                    )

                    conflicts = ValidationSection.detect_mod_conflicts(
                        set(mod_ids), mod_metadata
                    )
                    if conflicts:
                        for mod_id, conflicting_mods in conflicts.items():
                            warning_msg = _(
                                "Potential conflict: mod {} conflicts with {}"
                            ).format(mod_id, ", ".join(conflicting_mods))
                            logger.warning(warning_msg)
                            warnings.append(warning_msg)
            except (OSError, RuntimeError, ValueError, TypeError, KeyError) as e:
                logger.debug(f"Could not check tag-based mod conflicts: {e}")
                warnings.append(_("Could not check mod conflicts; launching anyway"))

        return {"success": True, "message": "", "warnings": warnings}

    async def _verify_dayz_ownership(
        self, status_callback: Callable[[str], None] | None = None
    ) -> None:
        """Verify the user owns DayZ on Steam before launching.

        Ownership is checked once per launch. An UNVERIFIABLE status (no API
        key, transport error, empty response) is a warning, not a block, so a
        transient Steam API failure cannot prevent a legitimate launch.

        Raises:
            RuntimeError: If ownership verification is enabled and the Steam
                account does not own DayZ, or the verifier is unavailable.
        """
        verify_ownership = self.preferences.get(
            "verify_ownership_enabled", DefaultConfig.VERIFY_OWNERSHIP_ENABLED
        )
        if not verify_ownership:
            logger.debug("DayZ ownership verification disabled by preference")
            return

        if self._steam_ownership_verifier is None:
            raise RuntimeError(
                "DayZ ownership verification failed: ownership_verifier not available."
            )

        steam_id = self.preferences.get("user_steam_id", "")
        if not steam_id:
            logger.warning("No Steam ID configured for ownership verification")
            if status_callback:
                status_callback(_("Ownership check skipped: no Steam ID configured"))
            return

        if status_callback:
            status_callback(_("Verifying DayZ ownership..."))
        status = await self._steam_ownership_verifier.verify_dayz_ownership(steam_id)
        if status is OwnershipStatus.NOT_OWNED:
            error_msg = (
                f"DayZ ownership verification failed for Steam ID: "
                f"{steam_id[:8]}..."
            )
            logger.error(error_msg)
            raise RuntimeError(_("You must own DayZ on Steam to launch the game."))
        if status is OwnershipStatus.UNVERIFIABLE:
            logger.warning(
                "DayZ ownership could not be verified for Steam ID %s...; "
                "launch is allowed",
                steam_id[:8],
            )

    def _order_mods_for_install(self, mod_ids: list[str]) -> list[str]:
        """Preserve the server-declared mod order, removing duplicates.

        The server's mod list order is the load order for ``-mod=``;
        sorting would silently change override priority between mods.

        Args:
            mod_ids: List of mod IDs to order.

        Returns:
            Unique mod IDs in server-declared order.
        """
        if not mod_ids:
            return []

        seen: set[str] = set()
        unique_ordered: list[str] = []
        for mod_id in mod_ids:
            if mod_id not in seen:
                seen.add(mod_id)
                unique_ordered.append(mod_id)

        return unique_ordered
