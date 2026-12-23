"""MaxMind Database Download Service.

This module handles automatic download of the MaxMind DB-IP Country Lite
database for IP geolocation. It includes retry logic, progress tracking,
and automatic decompression of gzipped database files.

Classes:
    MaxMindDownloadService: Service for downloading MaxMind database files
                           with retry logic and progress callbacks.

Constants:
    DBIP_BASE_URL: Base URL template for DB-IP database downloads.
    DOWNLOAD_TIMEOUT: Download timeout in seconds (300).
    MAX_RETRIES: Maximum number of download retry attempts (3).

Note:
    The service automatically finds the latest available database by trying
    recent months in reverse chronological order.

"""

import asyncio
import zlib
from collections.abc import Callable
from datetime import datetime
from pathlib import Path

import aiohttp

from core.config.app_config import AppConfig
from core.utils.exceptions import EXPECTED_ERRORS
from core.utils.retry import retry_with_backoff
from core.utils.safe_logging import get_safe_logger

logger = get_safe_logger(__name__)

# DB-IP Country Lite base URL (MaxMind-compatible database)
DBIP_BASE_URL = (
    "https://download.db-ip.com/free/dbip-country-lite-{year}-{month:02d}.mmdb.gz"
)

# Download settings
DOWNLOAD_TIMEOUT = 300  # 5 minutes timeout
MAX_RETRIES = 3

# Safety bounds for remote content: the real DB-IP lite database is tens of
# MiB, so these limits only stop malformed or hostile responses.
MAX_DOWNLOAD_SIZE = 256 * 1024 * 1024  # 256 MiB compressed
MAX_DECOMPRESSED_SIZE = 512 * 1024 * 1024  # 512 MiB
_DECOMPRESS_CHUNK_SIZE = 1024 * 1024


def decompress_gzip(source: Path, target: Path, max_size: int) -> None:
    """Decompress ``source`` to ``target``, raising ``ValueError`` past ``max_size``."""
    import gzip

    written = 0
    with (
        gzip.open(source, "rb") as f_in,
        open(target, "wb") as f_out,
    ):
        while chunk := f_in.read(_DECOMPRESS_CHUNK_SIZE):
            written += len(chunk)
            if written > max_size:
                raise ValueError(f"Decompressed data exceeds limit of {max_size} bytes")
            f_out.write(chunk)


class MaxMindDownloadService:
    """Service for downloading MaxMind database files.

    Handles automatic download of the DB-IP Country Lite database with retry
    logic, progress tracking, and automatic decompression of gzipped files.

    Attributes:
        geo_dir: Directory for geolocation database files.
        target_file: Path to the target database file.

    """

    def __init__(self) -> None:
        """Initialize the download service."""
        self.geo_dir = AppConfig.get_geolocation_dir()
        self.target_file = self.geo_dir / "dbip-country-lite.mmdb"

    async def _find_latest_download_url(self) -> str | None:
        """Find the latest available DB-IP database URL by trying recent months.

        Returns:
            URL of the latest available database or None if not found.

        """
        current_date = datetime.now()
        max_months_back = 12  # Try up to 12 months back

        for month_offset in range(max_months_back):
            total_month = current_date.year * 12 + current_date.month - 1 - month_offset
            year = total_month // 12
            month = total_month % 12 + 1

            url = DBIP_BASE_URL.format(year=year, month=month)
            logger.debug(f"Trying URL: {url}")

            try:
                async with (
                    aiohttp.ClientSession() as session,
                    session.head(
                        url, timeout=aiohttp.ClientTimeout(total=10)
                    ) as response,
                ):
                    if response.status == 200:
                        logger.info(f"Found latest DB-IP database: {url}")
                        return url
            except (TimeoutError, aiohttp.ClientError):
                continue

        logger.error("Could not find any available DB-IP database")
        return None

    async def download_database(
        self,
        progress_callback: Callable[[int, int, str], None] | None = None,
        on_complete: Callable[[], None] | None = None,
    ) -> tuple[bool, str]:
        """Download the MaxMind database file asynchronously with aiohttp.

        Args:
            progress_callback: Optional callback function for progress updates.
                Signature: callback(downloaded_bytes, total_bytes, message)
            on_complete: Optional callback invoked after a successful download.
                Signature: callback()

        Returns:
            Tuple of (success, message).

        """
        if progress_callback:
            progress_callback(0, 0, "Finding latest database version...")

        # Find the latest available database URL
        download_url = await self._find_latest_download_url()
        if not download_url:
            return False, "Could not find any available DB-IP database"

        if progress_callback:
            progress_callback(0, 0, "Preparing download...")

        logger.info(
            f"Starting DB-IP database download from {download_url} to {self.target_file}"
        )

        # Create temporary files for download
        # Since DB-IP URLs always end with .gz, we download to a .gz file then decompress
        temp_gz = self.geo_dir / "dbip-country-lite.mmdb.gz"
        temp_final = self.geo_dir / "dbip-country-lite.mmdb.tmp"

        def _on_retry(attempt: int, error: BaseException, delay: float) -> None:
            logger.warning(
                "Retrying DB-IP download after attempt %d/%d in %.1fs: %s",
                attempt,
                MAX_RETRIES,
                delay,
                error,
            )

        try:
            message = await retry_with_backoff(
                lambda attempt: self._attempt_download(
                    download_url,
                    temp_gz,
                    temp_final,
                    progress_callback,
                    attempt,
                ),
                max_attempts=MAX_RETRIES,
                base_delay=1.0,
                retryable=(
                    TimeoutError,
                    aiohttp.ClientError,
                    OSError,
                    EOFError,
                    zlib.error,
                ),
                on_retry=_on_retry,
            )
        except TimeoutError:
            error_msg = f"Failed to download DB-IP database after {MAX_RETRIES} attempts (timeout)"
            logger.error(error_msg)
            return False, error_msg
        except aiohttp.ClientError as e:
            error_msg = (
                f"Failed to download DB-IP database after {MAX_RETRIES} attempts: {e}"
            )
            logger.error(error_msg)
            return False, error_msg
        except EXPECTED_ERRORS as e:
            error_msg = f"Unexpected error downloading DB-IP database: {e}"
            logger.error(error_msg)
            return False, error_msg

        if on_complete is not None:
            try:
                on_complete()
            except (OSError, RuntimeError, ValueError, TypeError) as e:
                logger.warning(f"on_complete callback failed: {e}")

        return True, message

    async def _attempt_download(
        self,
        download_url: str,
        temp_gz: Path,
        temp_final: Path,
        progress_callback: Callable[[int, int, str], None] | None,
        attempt: int,
    ) -> str:
        """Run a single download attempt; raise on failure.

        Returns the success message. Retryable failures raise
        ``TimeoutError`` or ``aiohttp.ClientError``; any other error
        propagates unchanged.
        """
        try:
            if progress_callback:
                progress_callback(
                    0,
                    0,
                    f"Downloading (attempt {attempt + 1}/{MAX_RETRIES})...",
                )

            # Use aiohttp for async download
            async with (
                aiohttp.ClientSession() as session,
                session.get(
                    download_url,
                    timeout=aiohttp.ClientTimeout(total=DOWNLOAD_TIMEOUT),
                ) as response,
            ):
                response.raise_for_status()

                total_size = int(response.headers.get("content-length", 0))
                downloaded = 0

                if progress_callback:
                    progress_callback(
                        downloaded,
                        total_size,
                        f"Downloading (attempt {attempt + 1}/{MAX_RETRIES})...",
                    )

                # Download to .gz file
                with open(temp_gz, "wb") as f:
                    async for chunk in response.content.iter_chunked(8192):
                        f.write(chunk)
                        downloaded += len(chunk)
                        if downloaded > MAX_DOWNLOAD_SIZE:
                            raise ValueError(
                                "Downloaded data exceeds size limit of "
                                f"{MAX_DOWNLOAD_SIZE} bytes"
                            )

                        if progress_callback and total_size > 0:
                            progress_callback(
                                downloaded,
                                total_size,
                                f"Downloading (attempt {attempt + 1}/{MAX_RETRIES})...",
                            )

            # Decompress the .gz file (blocking I/O off the event loop)
            if progress_callback:
                progress_callback(downloaded, total_size, "Decompressing...")

            await asyncio.to_thread(
                decompress_gzip, temp_gz, temp_final, MAX_DECOMPRESSED_SIZE
            )

            # Move decompressed file to final location
            temp_final.rename(self.target_file)

            logger.info(f"Successfully downloaded DB-IP database to {self.target_file}")
            return f"Database downloaded successfully to {self.target_file}"

        finally:
            temp_gz.unlink(missing_ok=True)
            temp_final.unlink(missing_ok=True)

    def is_database_available(self) -> bool:
        """Check if the MaxMind database file exists.

        Returns:
            True if the database file exists, False otherwise.

        """
        return self.target_file.exists()

    def get_database_path(self) -> Path:
        """Get the path to the MaxMind database file.

        Returns:
            Path to the database file.

        """
        return self.target_file
