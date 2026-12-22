"""External Link Service.

This module provides a service for opening external links, including web URLs,
Steam Workshop items, Steam mod download links, and Steam protocol commands.
Handles platform-specific differences and provides fallback mechanisms.

Classes:
    ExternalLinkService: Service for opening external links with platform-specific
                         handling and Steam protocol support.

Note:
    The service handles Steam protocol URLs (steam://) with platform-specific
    implementations (xdg-open on Linux, webbrowser on Windows/macOS) and provides
    web browser fallbacks when Steam protocol handlers fail.

"""

import asyncio
import inspect
import os
import platform
import shlex
import subprocess
import webbrowser
from concurrent.futures import ThreadPoolExecutor

import requests

from core.interfaces.infrastructure_interfaces import IExternalLinkService
from core.interfaces.steam_interfaces import ISteamExecutableFinder
from core.services.steam.steam_integration_service import (
    build_clean_steam_env,
    filter_appimage_ld_paths,
)
from core.utils.exceptions import EXPECTED_ERRORS
from core.utils.safe_logging import get_safe_logger

# Create a module-level logger
logger = get_safe_logger(__name__)


class ExternalLinkService(IExternalLinkService):
    """Service for opening external links with platform-specific handling.

    Handles web URLs, Steam Workshop items, Steam mod download links, and
    Steam protocol commands with platform-specific implementations and fallbacks.

    Attributes:
        _steam_executable_finder: Service to find the Steam executable.
        _battlemetrics_id_cache: Cache for BattleMetrics server IDs (IP:port -> ID).

    """

    def __init__(self, steam_executable_finder: ISteamExecutableFinder) -> None:
        """Initialize the ExternalLinkService with a Steam executable finder.

        Args:
            steam_executable_finder: Service to find the Steam executable.

        """
        self._steam_executable_finder = steam_executable_finder
        self._battlemetrics_id_cache: dict[str, str] = {}  # IP:port -> BattleMetrics ID
        self._steam_command: str | None = None
        self._steam_command_resolved = False
        # Dedicated executor so blocking HTTP calls in
        # get_battlemetrics_id_from_server_name are offloaded from the caller's
        # thread (Qt thread-pool worker or async worker threads).
        self._io_executor: ThreadPoolExecutor | None = None

    def _get_io_executor(self) -> ThreadPoolExecutor:
        """Lazily-constructed dedicated executor for network I/O."""
        if self._io_executor is None:
            self._io_executor = ThreadPoolExecutor(
                max_workers=4, thread_name_prefix="external_link_io"
            )
        return self._io_executor

    def close(self) -> None:
        """Shut down the lazy I/O executor if it was created.

        Pending work is cancelled so the call returns without
        waiting for in-flight tasks.
        """
        if self._io_executor is not None:
            self._io_executor.shutdown(wait=False, cancel_futures=True)
            self._io_executor = None

    def _get_steam_command(self) -> str | None:
        """Resolve the Steam client launch command, caching the result.

        The finder is async; it runs on the dedicated I/O executor so the
        caller's thread only waits for the (fast) detection result.

        Returns:
            The Steam launch command (e.g. ``/usr/bin/steam`` or
            ``flatpak`` sentinel for Flatpak installs), or None when Steam
            cannot be located.

        """
        if self._steam_command_resolved:
            return self._steam_command
        try:
            finder_result = self._steam_executable_finder.find_steam_executable()
            if inspect.isawaitable(finder_result):
                future = self._get_io_executor().submit(asyncio.run, finder_result)
                self._steam_command = future.result(timeout=15)
            else:
                self._steam_command = finder_result
            self._steam_command_resolved = True
        except (
            OSError,
            RuntimeError,
            ValueError,
            TypeError,
            TimeoutError,
        ) as e:
            logger.warning(f"Could not resolve the Steam executable: {e}")
            self._steam_command = None
            # Do not cache a transient failure: allow retry on next call.
            self._steam_command_resolved = False
        return self._steam_command

    def _trigger_client_workshop_download(self, app_id: str, mod_id: str) -> bool:
        """Ask the Steam client to download a Workshop item directly.

        Runs ``<steam> +workshop_download_item <app_id> <mod_id>`` on the
        Steam client binary, which queues the download without opening any
        Workshop page. This is more reliable than ``steam://`` URLs whose
        ``+workshop_download_item`` suffix is no longer interpreted by the
        client and lands on a Community error page.

        Args:
            app_id: Steam AppID owning the Workshop item.
            mod_id: Workshop published file ID.

        Returns:
            True when the Steam client was invoked, False otherwise.

        """
        steam_command = self._get_steam_command()
        if not steam_command:
            return False
        # The finder returns the "flatpak" sentinel for Flatpak installs;
        # a resolved path is a single argv element (it may contain spaces);
        # anything else is split into argv tokens.
        if steam_command == "flatpak":
            argv = ["flatpak", "run", "com.valvesoftware.Steam"]
        elif os.path.isfile(steam_command):
            argv = [steam_command]
        else:
            argv = shlex.split(steam_command)
        argv += ["+workshop_download_item", app_id, mod_id]
        try:
            subprocess.Popen(  # pylint: disable=consider-using-with  # Detached process - must not be killed by context manager exit
                argv,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                env=build_clean_steam_env(),
            )
            logger.info(
                f"Triggered Workshop download for mod {mod_id} "
                f"via Steam client command: {' '.join(argv)}"
            )
            return True
        except (OSError, ValueError) as e:
            logger.warning(f"Failed to invoke Steam client for mod {mod_id}: {e}")
            return False

    @staticmethod
    def _execute_steam_protocol_command(
        url: str, fallback_web_url: str | None, log_message: str
    ) -> None:
        """Execute a Steam protocol command by letting the OS handle the protocol.

        providing a fallback to opening a web URL.

        Args:
            url (str): The steam:// protocol URL to attempt to open.
            fallback_web_url (Optional[str]): The standard web URL to open if the Steam protocol fails.
                                              If None, no web fallback is attempted.
            log_message (str): A descriptive message for logging the action.

        """
        try:
            logger.info(f"{log_message} using OS handler for URL: {url}")

            # On Linux, webbrowser.open might not handle steam:// protocol correctly
            # Try using xdg-open directly
            if platform.system() == "Linux":
                try:
                    # Use xdg-open for better protocol handling on Linux
                    subprocess.Popen(  # pylint: disable=consider-using-with  # Detached process - must not be killed by context manager exit
                        ["xdg-open", url],
                        stdout=subprocess.DEVNULL,
                        stderr=subprocess.DEVNULL,
                        env=build_clean_steam_env(),
                    )
                    logger.info(f"Successfully passed URL {url} to xdg-open.")
                    return
                except (OSError, RuntimeError, ValueError) as e:
                    logger.warning(f"Linux specific handler (xdg-open) failed: {e}.")
                    if fallback_web_url:
                        logger.info(
                            f"Falling back to web browser with fallback URL: {fallback_web_url}"
                        )
                        ExternalLinkService._open_web_browser(fallback_web_url)

                    else:
                        logger.error("No fallback URL provided, operation failed.")
                    return  # Exit after fallback attempt

            # Use the OS's default handler for the URL scheme via webbrowser module
            # Note: webbrowser.open usually handles custom protocols on Windows/macOS
            try:
                webbrowser.open(url)
                logger.info(f"Passed URL {url} to OS handler via webbrowser.")
            except (OSError, RuntimeError, ValueError) as e:
                logger.warning(f"webbrowser.open failed for protocol URL: {e}")
                if fallback_web_url:
                    logger.info(
                        f"Falling back to web browser with URL: {fallback_web_url}"
                    )
                    ExternalLinkService._open_web_browser(fallback_web_url)

        except (OSError, RuntimeError, ValueError) as e:
            logger.error(f"Failed to open Steam URL via OS handler: {e}.")
            if fallback_web_url:
                logger.info(f"Falling back to web browser with URL: {fallback_web_url}")
                ExternalLinkService._open_web_browser(fallback_web_url)

    def open_steam_workshop_item(self, item_id: str) -> None:
        """Open a Steam Workshop item, attempting to use the Steam client directly.

        via protocol handlers, and falling back to a web browser.

        Args:
            item_id (str): The ID of the Steam Workshop item.

        """
        steam_url = f"steam://url/CommunityFilePage/{item_id}"
        web_url = f"https://steamcommunity.com/sharedfiles/filedetails/?id={item_id}"
        self._execute_steam_protocol_command(
            steam_url, web_url, f"Attempting to open Steam Workshop item {item_id}"
        )

    @staticmethod
    def _open_web_browser(url: str) -> None:
        """Open ``url`` with the default web browser under a clean environment.

        ``webbrowser`` spawns helper processes that inherit the launcher's
        environment; inside an AppImage that environment carries the bundle's
        ``LD_LIBRARY_PATH``, which breaks ``/bin/sh`` wrappers before the
        browser is reached. The AppImage-internal entries are removed for the
        duration of the call and restored afterwards.
        """
        had_ld = "LD_LIBRARY_PATH" in os.environ
        original_ld = os.environ.get("LD_LIBRARY_PATH")
        filter_appimage_ld_paths(os.environ)
        try:
            webbrowser.open(url)
        finally:
            if had_ld:
                os.environ["LD_LIBRARY_PATH"] = original_ld or ""
            else:
                os.environ.pop("LD_LIBRARY_PATH", None)

    def open_url(self, url: str) -> None:
        """Open a generic URL. It specifically handles Steam protocol URLs for.

        workshop item pages and mod subscriptions, otherwise opens the URL
        in the default web browser.

        Args:
            url (str): The URL to open. Can be a standard web URL or a steam:// protocol URL.

        """
        # Handle the special internal command for downloading items
        # Format: steam://url/CommunityFilePage/{mod_id}+workshop_download_item {app_id} {mod_id}
        if "+workshop_download_item" in url:
            parts = url.split("+workshop_download_item")
            mod_id = ""
            app_id = ""
            if len(parts) > 1 and parts[0].startswith("steam://url/CommunityFilePage/"):
                candidate_id = (
                    parts[0].replace("steam://url/CommunityFilePage/", "").strip()
                )
                tail = parts[1].strip().split()
                if candidate_id.isdigit() and tail and tail[0].isdigit():
                    mod_id = candidate_id
                    app_id = tail[0]
            if not mod_id:
                logger.warning(f"Malformed Steam internal download command: {url}")
                self.open_url(url)
                return
            web_url = f"https://steamcommunity.com/sharedfiles/filedetails/?id={mod_id}"
            logger.info(f"Handling Steam internal download command: {url}")
            steam_page_url = f"steam://url/CommunityFilePage/{mod_id}"
            if (
                app_id.isdigit()
                and mod_id.isdigit()
                and self._trigger_client_workshop_download(app_id, mod_id)
            ):
                # Also surface the Workshop page in the Steam client so the
                # user can follow the queued download, mirroring the
                # "Open Mod" action. The raw command URL is never passed to
                # the OS handler: its suffix makes the client land on a
                # Community error page.
                self._execute_steam_protocol_command(
                    steam_page_url,
                    web_url,
                    f"Opening Workshop page for mod {mod_id}",
                )
                return
            # Fallback: open the Workshop page so the user can subscribe
            # manually.
            self._execute_steam_protocol_command(
                steam_page_url,
                web_url,
                f"Attempting to trigger internal Steam download for mod {mod_id}",
            )
        elif url.startswith("steam://nav/workshop/subscribe/"):
            mod_id = url.replace("steam://nav/workshop/subscribe/", "")
            logger.info(f"Handling Steam mod download URL for mod {mod_id}")
            self._open_steam_mod_download(mod_id)
        elif url.startswith("steam://url/CommunityFilePage/"):
            item_id = url.replace("steam://url/CommunityFilePage/", "")
            self.open_steam_workshop_item(item_id)
        elif url.startswith("steam://friends/subscribe/"):
            # Handle direct subscription protocol
            mod_id = url.replace("steam://friends/subscribe/", "")
            web_url = f"https://steamcommunity.com/sharedfiles/filedetails/?id={mod_id}"
            self._execute_steam_protocol_command(
                url, web_url, f"Attempting to subscribe to mod {mod_id}"
            )
        elif url.startswith("steam://validate/"):
            # Handle Steam file integrity verification
            app_id = url.replace("steam://validate/", "")
            logger.info(f"Handling Steam file verification for app {app_id}")
            # No web fallback for validation as it's a Steam client only feature
            self._execute_steam_protocol_command(
                url, None, f"Attempting to validate files for Steam app {app_id}"
            )
        else:
            # For steam:// URLs not handled above, try to open them directly
            if url.startswith("steam://"):
                self._execute_steam_protocol_command(
                    url,
                    "https://store.steampowered.com",
                    f"Attempting to open Steam URL {url}",
                )
            else:
                logger.info(f"Opening generic URL in web browser: {url}")
                ExternalLinkService._open_web_browser(url)

    def _open_steam_mod_download(self, mod_id: str) -> None:
        """Open Steam to trigger the download/subscription of a specific mod.

        using the steam://nav/workshop/subscribe/ protocol.

        Args:
            mod_id (str): The ID of the Steam Workshop mod to subscribe to.

        """
        steam_url = f"steam://nav/workshop/subscribe/{mod_id}"
        web_url = f"https://steamcommunity.com/sharedfiles/filedetails/?id={mod_id}"
        self._execute_steam_protocol_command(
            steam_url, web_url, f"Attempting to trigger Steam download for mod {mod_id}"
        )

    @staticmethod
    def _bm_query(server_name: str, api_key: str | None) -> str | None:
        """Perform a blocking HTTP query in a dedicated executor."""
        params: dict[str, str] = {
            "filter[game]": "dayz",
            "filter[search]": server_name,
        }
        headers: dict[str, str] = {}
        if api_key:
            headers["Authorization"] = f"Bearer {api_key}"

        response = requests.get(
            "https://api.battlemetrics.com/servers",
            params=params,
            headers=headers,
            timeout=5,
        )

        if response.status_code == 200:
            data = response.json()
            servers = data.get("data", [])
            if servers:
                battlemetrics_id = servers[0].get("id")
                if battlemetrics_id:
                    return str(battlemetrics_id)
        return None

    def get_battlemetrics_id_from_server_name(
        self, server_name: str, api_key: str | None = None
    ) -> str | None:
        """Search for a BattleMetrics server ID by server name.

        The actual HTTP call is offloaded to a dedicated ThreadPoolExecutor so
        it never blocks the caller's thread. Cache is still checked
        synchronously, adding minimal overhead.

        Args:
            server_name (str): Server name
            api_key (Optional[str]): BattleMetrics API key (optional for public endpoints)

        Returns:
            Optional[str]: BattleMetrics server ID if found, None otherwise

        """
        cache_key = f"name:{server_name}"
        if cache_key in self._battlemetrics_id_cache:
            logger.debug(f"BattleMetrics ID cache hit for {cache_key}")
            return self._battlemetrics_id_cache[cache_key]

        try:
            future = self._get_io_executor().submit(
                self._bm_query, server_name, api_key
            )
            battlemetrics_id = future.result(timeout=30)

            # BattleMetrics IDs are numeric; reject anything else so a
            # malformed API response cannot inject path segments into the
            # URL opened in the user's browser.
            if battlemetrics_id and str(battlemetrics_id).isdigit():
                logger.info(
                    f"Found BattleMetrics ID {battlemetrics_id} for server name '{server_name}'"
                )
                self._battlemetrics_id_cache[cache_key] = battlemetrics_id
                return battlemetrics_id

            logger.debug(
                f"No BattleMetrics server found for server name '{server_name}'"
            )
            return None

        except EXPECTED_ERRORS as e:
            logger.warning(
                f"Failed to query BattleMetrics API for server name '{server_name}': {e}"
            )
            return None

    @staticmethod
    def _bm_query_server(
        server_name: str,
        ip: str | None,
        game_port: int | None,
        query_port: int | None,
        api_key: str | None,
    ) -> str | None:
        """Blocking BM search matching the exact server by IP and port.

        The search is performed by IP address first, which is far more reliable
        than the server name (DayZ names often contain ``| ' &`` and other
        characters that break ``filter[search]``). The port is then used to pick
        the correct entry when a host runs several servers on one IP. The server
        name is only used as a secondary fallback.
        """
        headers: dict[str, str] = {}
        if api_key:
            headers["Authorization"] = f"Bearer {api_key}"

        wanted_ports = {p for p in (game_port, query_port) if p}

        # IP is the most reliable search term; server name is a last resort.
        search_terms = [term for term in (ip, server_name) if term]

        for term in search_terms:
            params: dict[str, str] = {
                "filter[game]": "dayz",
                "filter[search]": term,
            }
            try:
                response = requests.get(
                    "https://api.battlemetrics.com/servers",
                    params=params,
                    headers=headers,
                    timeout=5,
                )
            except requests.RequestException:
                continue

            if response.status_code != 200:
                continue

            servers = response.json().get("data", [])
            if not servers:
                continue

            if ip:
                ip_matches = [
                    s for s in servers if s.get("attributes", {}).get("ip") == ip
                ]
                # Prefer an exact IP + port match.
                for server in ip_matches:
                    attrs = server.get("attributes", {})
                    server_ports = {attrs.get("port"), attrs.get("portQuery")}
                    if not wanted_ports or (server_ports & wanted_ports):
                        server_id = server.get("id")
                        if server_id:
                            return str(server_id)
                # A single server at this IP is unambiguous, but only
                # when it also satisfies the requested ports.
                if len(ip_matches) == 1:
                    single_attrs = ip_matches[0].get("attributes", {})
                    single_ports = {
                        single_attrs.get("port"),
                        single_attrs.get("portQuery"),
                    }
                    if not wanted_ports or (single_ports & wanted_ports):
                        server_id = ip_matches[0].get("id")
                        if server_id:
                            return str(server_id)

            # Name-search fallback: best-effort first result.
            if term == server_name:
                server_id = servers[0].get("id")
                return str(server_id) if server_id else None

        return None

    def get_battlemetrics_id_for_server(
        self,
        server_name: str,
        ip: str | None = None,
        game_port: int | None = None,
        query_port: int | None = None,
        api_key: str | None = None,
    ) -> str | None:
        """Resolve the numeric BattleMetrics ID for a specific server.

        Unlike :meth:`get_battlemetrics_id_from_server_name`, results are matched
        on IP and port so that servers sharing a name (or a host IP) resolve to
        the correct BattleMetrics page. The blocking HTTP call is offloaded to
        the dedicated executor.

        Args:
            server_name (str): Server name used for the BattleMetrics search.
            ip (Optional[str]): Server IP address used to disambiguate results.
            game_port (Optional[int]): Server game port.
            query_port (Optional[int]): Server query port.
            api_key (Optional[str]): BattleMetrics API key (optional).

        Returns:
            Optional[str]: BattleMetrics server ID if found, None otherwise.

        """
        cache_key = (
            f"addr:{ip}:{query_port or game_port}" if ip else f"name:{server_name}"
        )
        if cache_key in self._battlemetrics_id_cache:
            logger.debug(f"BattleMetrics ID cache hit for {cache_key}")
            return self._battlemetrics_id_cache[cache_key]

        try:
            future = self._get_io_executor().submit(
                self._bm_query_server,
                server_name,
                ip,
                game_port,
                query_port,
                api_key,
            )
            battlemetrics_id = future.result(timeout=30)

            # BattleMetrics IDs are numeric; reject anything else so a
            # malformed API response cannot inject path segments into the
            # URL opened in the user's browser.
            if battlemetrics_id and str(battlemetrics_id).isdigit():
                logger.info(
                    "Resolved BattleMetrics ID %s for server '%s' (%s)",
                    battlemetrics_id,
                    server_name,
                    f"{ip}:{query_port or game_port}",
                )
                self._battlemetrics_id_cache[cache_key] = battlemetrics_id
                return battlemetrics_id

            logger.debug(
                "No BattleMetrics server found for '%s' (%s)",
                server_name,
                f"{ip}:{query_port or game_port}",
            )
            return None

        except (
            AttributeError,
            RuntimeError,
            OSError,
            ValueError,
            TypeError,
        ) as e:  # pylint: disable=broad-exception-caught
            logger.warning(
                "Failed to resolve BattleMetrics ID for '%s': %s", server_name, e
            )
            return None
