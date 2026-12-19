"""MaxMind IP lookup using .mmdb database files.

Performance-focused implementation for DayZQt using binary
database format for fast lookups with thread-safe singleton pattern.

Classes:
    MaxMindLookup: High-performance MaxMind IP lookup service.

Functions:
    get_maxmind_lookup: Get or create the global MaxMind lookup instance.
    get_country_from_maxmind_mapping: Convenience function.
"""

import contextlib
import threading
from pathlib import Path
from typing import Any, Optional

from core.utils.safe_logging import get_safe_logger

try:
    import maxminddb
except ImportError:  # pragma: no cover - optional dependency
    maxminddb = None  # type: ignore[assignment]


class MaxMindLookup:
    """High-performance MaxMind IP lookup using .mmdb database.

    Features:
    - Binary database format for fast lookups
    - Thread-safe singleton pattern
    - Lazy loading
    - Worldwide coverage
    """

    _instance: Optional["MaxMindLookup"] = None
    _initialized: bool = False
    _lock: threading.Lock = threading.Lock()

    def __new__(cls, data_file: Path | None = None) -> "MaxMindLookup":
        """Thread-safe singleton pattern implementation."""
        if cls._instance is not None:
            return cls._instance

        with cls._lock:
            # Double-check after acquiring lock
            if cls._instance is None:
                cls._instance = super().__new__(cls)
        return cls._instance

    def __init__(self, data_file: Path | None = None) -> None:
        """Initialize the lookup service (thread-safe singleton)."""
        with MaxMindLookup._lock:
            if MaxMindLookup._initialized:
                return

            if data_file is None:
                from core.config.app_config import AppConfig

                geo_dir = AppConfig.get_geolocation_dir()
                data_file = geo_dir / "dbip-country-lite.mmdb"

            self.data_file = data_file
            self.logger = get_safe_logger(__name__)
            self._reader: Any | None = None
            self._loaded: bool = False
            self._lookup_count: int = 0
            self._cache_hits: int = 0
            self._missing_reported: bool = False

            MaxMindLookup._initialized = True
            self.logger.info(
                f"MaxMindLookup initialized with data file: {self.data_file}"
            )

    def _load_data(self) -> None:
        """Load MaxMind database file."""
        if self._loaded:
            return

        # Serialize the load: concurrent first lookups must not open the
        # database twice (the loser would leak its reader).
        with MaxMindLookup._lock:
            if self._loaded:
                return
            self._load_data_unlocked()

    def _load_data_unlocked(self) -> None:
        """Load MaxMind database file; caller must hold ``_lock``."""
        try:
            if not self.data_file.exists():
                # Try to migrate from old location (core/data)
                old_file = (
                    Path(__file__).parent.parent
                    / "data"
                    / "dbip-country-lite-2026-04.mmdb"
                )
                if old_file.exists():
                    self.logger.info(
                        f"Migrating DB-IP database from {old_file} to {self.data_file}"
                    )
                    self.data_file.parent.mkdir(parents=True, exist_ok=True)
                    import shutil

                    shutil.copy2(old_file, self.data_file)
                    self.logger.info(
                        f"Successfully migrated DB-IP database to {self.data_file}"
                    )
                else:
                    self.logger.warning(f"DB-IP data file not found: {self.data_file}")
                    self._loaded = True
                    return

            if maxminddb is None:
                self.logger.warning("maxminddb not installed; geolocation disabled")
                self._loaded = True
                return
            self._reader = maxminddb.open_database(str(self.data_file))
            self._loaded = True
            self._missing_reported = False
            self.logger.info(f"MaxMind database loaded from: {self.data_file}")

        except (OSError, AttributeError) as e:
            self.logger.error(f"Failed to load MaxMind database: {e}")
            self._loaded = True
        except Exception as e:
            self.logger.error(f"Failed to load MaxMind database: {e}")
            self._loaded = True

    def reload(self) -> None:
        """Reload the MaxMind database from disk without restarting.

        Closes the current reader (if any) and re-reads the database file.
        Useful after a database update download.
        """
        with MaxMindLookup._lock:
            # Close existing reader
            if self._reader is not None:
                try:
                    self._reader.close()
                except (
                    AttributeError,
                    RuntimeError,
                    OSError,
                    ValueError,
                    TypeError,
                ) as e:
                    self.logger.debug(f"Error closing MaxMind reader: {e}")
                self._reader = None

            # Reset loaded state
            self._loaded = False
            self._lookup_count = 0
            self._cache_hits = 0

        # Reload (outside lock to avoid deadlock with _load_data)
        self._load_data()
        self.logger.info("MaxMind database reloaded successfully")

    def get_country(self, ip_address: str) -> str | None:
        """Get country code for an IP address.

        Args:
            ip_address: IP address to lookup.

        Returns:
            Two-letter country code or None.

        """
        self._load_data()

        with MaxMindLookup._lock:
            reader = self._reader

        if reader is None:
            if not self._missing_reported:
                self.logger.warning(
                    f"No MaxMind database available for lookup: {ip_address}"
                )
                self._missing_reported = True
            else:
                self.logger.trace(
                    f"No MaxMind database available for lookup: {ip_address}"
                )
            return None

        try:
            with MaxMindLookup._lock:
                self._lookup_count += 1
            result = reader.get(ip_address)

            if result and isinstance(result, dict):
                country_data = result.get("country", {})
                if isinstance(country_data, dict):
                    country = country_data.get("iso_code")
                    if isinstance(country, str):
                        with MaxMindLookup._lock:
                            self._cache_hits += 1
                        self.logger.trace(
                            f"MaxMind lookup success for IP: {ip_address} -> {country}"
                        )
                        return country

            self.logger.trace(
                f"MaxMind lookup failed for IP: {ip_address} (no country data)"
            )
            return None

        except (AttributeError, OSError, ValueError, KeyError, TypeError) as e:
            self.logger.debug(f"MaxMind lookup error for IP {ip_address}: {e}")
            return None

    def get_statistics(self) -> dict[str, Any]:
        """Get lookup statistics.

        Returns:
            Dictionary with statistics.

        """
        return {
            "data_file": str(self.data_file),
            "loaded": self._loaded,
            "lookup_count": self._lookup_count,
            "cache_hits": self._cache_hits,
            "hit_rate": (
                self._cache_hits / self._lookup_count if self._lookup_count > 0 else 0.0
            ),
        }

    def set_data_file(self, data_file: Path) -> None:
        """Change the database file and reload.

        Args:
            data_file: Path to new database file.

        """
        with MaxMindLookup._lock:
            if self._reader is not None:
                try:
                    self._reader.close()
                except (
                    AttributeError,
                    RuntimeError,
                    OSError,
                    ValueError,
                    TypeError,
                ) as e:
                    self.logger.error(f"Error closing MaxMind reader: {e}")
                self._reader = None

            self.data_file = data_file
            self._loaded = False
        self._load_data()
        self.logger.info(f"MaxMind database file changed to: {data_file}")

    def __del__(self) -> None:
        """Clean up database reader on deletion."""
        if self._reader is not None:
            with contextlib.suppress(Exception):
                self._reader.close()


_global_lookup: MaxMindLookup | None = None


def get_maxmind_lookup(data_file: Path | None = None) -> MaxMindLookup:
    """Get or create the global MaxMind lookup instance."""
    global _global_lookup
    if _global_lookup is None:
        _global_lookup = MaxMindLookup(data_file)
    return _global_lookup


def get_country_from_maxmind_mapping(ip_address: str) -> str | None:
    """Get the country for an IP address."""
    lookup = get_maxmind_lookup()
    return lookup.get_country(ip_address)
