"""Download-related Protocols for DayZQt.

This module defines Protocols (structural subtyping) for the mod download
subsystem. These interfaces enable dependency injection and testability.

Protocols:
    IModExistenceChecker: Check if a mod exists on disk
    IDownloadTrigger: Trigger a Steam Workshop download
    IDownloadMonitor: Monitor active downloads to completion
    IWorkshopUrlBuilder: Build Steam Workshop URLs
    IPathResolver: Resolve Steam library and mod paths

Note:
    These are structural Protocols (no inheritance required) using typing.Protocol.

"""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path
from typing import TYPE_CHECKING, Protocol

from core.types.mod_progress import ModProgress
from core.utils.cancellation import CancellationToken

if TYPE_CHECKING:
    from core.services.mods.download.steam_logs import SteamLogSnapshot


class IModExistenceChecker(Protocol):
    """Protocol for checking if a mod exists in Steam libraries."""

    async def check_mod_exists(self, mod_id: str, library_paths: list[Path]) -> bool:
        """Check whether a mod exists in any of the given library paths."""
        ...

    async def resolve_existing_mod_path(
        self, mod_id: str, library_paths: list[Path]
    ) -> Path | None:
        """Resolve the on-disk path of an installed mod, if present."""
        ...


class IDownloadTrigger(Protocol):
    """Protocol for triggering Steam Workshop downloads."""

    def trigger_download(self, mod_id: str) -> None:
        """Trigger a Steam Workshop download for the given mod."""
        ...

    def build_launch_commands(self, mod_ids: list[str]) -> list[str]:
        """Build Steam CLI tokens queueing downloads at client launch.

        Args:
            mod_ids: Mod IDs to queue.

        Returns:
            Steam CLI tokens (e.g. ``+workshop_download_item`` triples).

        """
        ...


class IDownloadMonitor(Protocol):
    """Protocol for monitoring download progress until completion."""

    async def current_steam_snapshot(self) -> SteamLogSnapshot | None:
        """Return the latest Steam workshop activity snapshot, if available.

        Implementations monitoring Steam client logs override this so
        callers can tell whether Steam already has an active job for a
        mod instead of re-triggering its download.

        Returns:
            The latest snapshot, or None when unavailable.

        """
        return None

    async def monitor_downloads(
        self,
        mod_ids: list[str],
        library_paths: list[Path],
        mod_sizes: dict[str, int],
        status_callback: Callable[[str], None] | None = None,
        mod_progress_callback: Callable[[ModProgress], None] | None = None,
        cancellation_token: CancellationToken | None = None,
        deadline: float | None = None,
    ) -> list[str]:
        """Monitor downloads until completion and return the finished mod IDs.

        Args:
            mod_ids: Mod IDs to watch.
            library_paths: Steam library paths holding the workshop content.
            mod_sizes: Expected download size per mod ID.
            status_callback: Optional general status callback.
            mod_progress_callback: Optional per-mod progress callback.
            cancellation_token: Optional token aborting the monitoring session.
            deadline: Optional absolute timestamp (``time.time()`` based) after
                which the session must stop.  When omitted, the monitor's own
                session timeout applies.

        Returns:
            The mod IDs whose download completed during the session.

        """
        ...


class IWorkshopUrlBuilder(Protocol):
    """Protocol for building Steam Workshop download URLs."""

    app_id: int
    """Steam AppID the built URLs and launch commands target."""

    def build_download_url(self, mod_id: str) -> str:
        """Build the Steam Workshop download URL for the given mod."""
        ...


class IPathResolver(Protocol):
    """Protocol for resolving Steam library and mod paths."""

    async def get_library_paths(self) -> list[Path]:
        """Return the detected Steam library paths."""
        ...

    async def resolve_mod_path(
        self, mod_id: str, library_paths: list[Path]
    ) -> Path | None:
        """Resolve the install path of a mod within the given libraries."""
        ...
