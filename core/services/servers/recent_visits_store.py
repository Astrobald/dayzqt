"""Recent-visits store for viewed servers.

Persisted as a schema-versioned JSON document (atomic writes with a
``.bak`` fallback, mirroring the favorites fallback store): one record
per server identity with a visit counter, last-visited timestamp, and a
bounded list of per-visit snapshots (players/map/ping as seen at visit
time). Records expire after a retention window and the whole store is
capped, so the file stays small regardless of browsing habits.

Every field read back from disk is validated and bounded — a corrupt or
hand-edited file degrades to the backup, then to an empty store, never
to a crash or to out-of-range values reaching the UI.
"""

import copy
import json
import threading
import time
from collections.abc import Iterable
from pathlib import Path
from typing import Any, cast

from core.interfaces.server_interfaces import IRecentVisitsStore
from core.types.recent_visits import (
    RecentVisitRecord,
    RecentVisitSnapshot,
    RecentVisitsPayload,
)
from core.utils.exceptions import EXPECTED_ERRORS
from core.utils.file_utils import atomic_write
from core.utils.safe_logging import get_safe_logger

logger = get_safe_logger(__name__)

_SCHEMA_VERSION = 1
_RETENTION_SECONDS = 90 * 24 * 60 * 60
_MAX_RECORDS = 200
_MAX_SNAPSHOTS_PER_RECORD = 20
_MAX_SERVER_ID_LEN = 128


def _bounded_int(value: Any, low: int, high: int) -> int | None:
    """Return ``value`` as an int within range, or None when out of bounds."""
    try:
        ivalue = int(value)
    except (TypeError, ValueError):
        return None
    return ivalue if low <= ivalue <= high else None


def _bounded_text(value: Any, limit: int) -> str:
    """Return ``value`` as text truncated to ``limit`` chars ('' if not str)."""
    return value[:limit] if isinstance(value, str) else ""


class RecentVisitsStore(IRecentVisitsStore):
    """Store of recently viewed servers with per-visit snapshots.

    Attributes:
        file_path: Path to the JSON store file.
        backup_file_path: Path to the backup JSON file.

    """

    def __init__(self, file_path: str | Path | None = None) -> None:
        """Initialize the recent-visits store, loading any existing data."""
        from core.config.app_config import AppConfig

        self.file_path = (
            Path(file_path) if file_path else AppConfig.get_recent_visits_path()
        )
        self.backup_file_path = self.file_path.with_suffix(".json.bak")
        self._lock = threading.RLock()
        self._records: dict[str, RecentVisitRecord] = {}
        self.file_path.parent.mkdir(parents=True, exist_ok=True)
        self._load()

    # -- persistence -----------------------------------------------------

    def _load(self) -> None:
        """Load records from disk (main file, else backup, else empty)."""
        for path in (self.file_path, self.backup_file_path):
            records = self._read_store_file(path)
            if records is not None:
                if path is self.backup_file_path:
                    logger.warning(
                        "Restored %d recent-visit record(s) from backup file %s",
                        len(records),
                        path,
                    )
                self._records = records
                return
        logger.debug(
            "No readable recent-visits store at %s; starting empty", self.file_path
        )

    def _read_store_file(self, path: Path) -> dict[str, RecentVisitRecord] | None:
        """Read and normalize one store file, or None if missing/invalid."""
        try:
            raw = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return None
        if not isinstance(raw, dict) or raw.get("schemaVersion") != _SCHEMA_VERSION:
            return None
        payload = cast(RecentVisitsPayload, raw)
        raw_records = payload.get("records")
        if not isinstance(raw_records, list):
            return None
        now = time.time()
        records: dict[str, RecentVisitRecord] = {}
        for entry in raw_records:
            record = self._normalize_record(entry, now)
            if record is not None:
                records[record["id"]] = record
        return self._pruned(records, now)

    @staticmethod
    def _normalize_record(entry: Any, now: float) -> RecentVisitRecord | None:
        """Validate one persisted record; return None when unusable/expired."""
        if not isinstance(entry, dict):
            return None
        server_id = entry.get("id")
        if (
            not isinstance(server_id, str)
            or not server_id
            or len(server_id) > _MAX_SERVER_ID_LEN
        ):
            return None
        visited_at = entry.get("visited_at")
        if not isinstance(visited_at, (int, float)) or visited_at <= 0:
            return None
        if now - float(visited_at) > _RETENTION_SECONDS:
            return None
        visits = _bounded_int(entry.get("visits", 1), 0, 1_000_000)
        if visits is None:
            visits = 1
        snapshots: list[RecentVisitSnapshot] = []
        raw_snapshots = entry.get("snapshots")
        if isinstance(raw_snapshots, list):
            for snap in raw_snapshots:
                normalized = RecentVisitsStore._normalize_snapshot(snap)
                if normalized is not None:
                    snapshots.append(normalized)
        snapshots.sort(key=lambda s: s["ts"])
        return {
            "id": server_id,
            "name": _bounded_text(entry.get("name"), 200),
            "visited_at": float(visited_at),
            "visits": visits,
            "snapshots": snapshots[-_MAX_SNAPSHOTS_PER_RECORD:],
        }

    @staticmethod
    def _normalize_snapshot(snap: Any) -> RecentVisitSnapshot | None:
        """Validate one persisted snapshot; return None when unusable."""
        if not isinstance(snap, dict):
            return None
        ts = snap.get("ts")
        if not isinstance(ts, (int, float)) or ts <= 0:
            return None
        return {
            "ts": float(ts),
            "players": _bounded_int(snap.get("players"), 0, 10_000),
            "max_players": _bounded_int(snap.get("max_players"), 0, 10_000),
            "map": _bounded_text(snap.get("map"), 100),
            "ping": _bounded_int(snap.get("ping"), 0, 60_000),
        }

    @staticmethod
    def _pruned(
        records: dict[str, RecentVisitRecord], now: float
    ) -> dict[str, RecentVisitRecord]:
        """Drop expired records and cap the store, most recent first."""
        cutoff = now - _RETENTION_SECONDS
        fresh = {
            rid: rec for rid, rec in records.items() if rec["visited_at"] >= cutoff
        }
        if len(fresh) <= _MAX_RECORDS:
            return fresh
        keep = sorted(fresh.values(), key=lambda r: r["visited_at"], reverse=True)[
            :_MAX_RECORDS
        ]
        return {rec["id"]: rec for rec in keep}

    def _save(self) -> bool:
        """Persist records atomically (with backup of the previous file)."""
        try:
            if self.file_path.exists():
                import shutil

                shutil.copy2(self.file_path, self.backup_file_path)
        except OSError as e:
            logger.warning(f"Failed to create backup of recent-visits file: {e}")
        payload = {
            "schemaVersion": _SCHEMA_VERSION,
            "records": sorted(
                self._records.values(), key=lambda r: r["visited_at"], reverse=True
            ),
        }
        try:
            atomic_write(self.file_path, payload)
            return True
        except EXPECTED_ERRORS as e:
            logger.error(f"Failed to save recent visits: {e}")
            return False

    # -- public API ------------------------------------------------------

    def record_visit(
        self,
        server_id: str,
        *,
        name: str = "",
        map_name: str = "",
        players: int | None = None,
        max_players: int | None = None,
        ping: int | None = None,
    ) -> None:
        """Record one view of a server (upsert + snapshot, then persist)."""
        if not server_id or len(server_id) > _MAX_SERVER_ID_LEN:
            return
        now = time.time()
        with self._lock:
            record = self._records.get(server_id)
            if record is None:
                record = {
                    "id": server_id,
                    "name": "",
                    "visited_at": now,
                    "visits": 0,
                    "snapshots": [],
                }
                self._records[server_id] = record
            record["visited_at"] = now
            record["visits"] = int(record.get("visits", 0)) + 1
            if name:
                record["name"] = name[:200]
            snapshot_players = _bounded_int(players, 0, 10_000)
            snapshot_max_players = _bounded_int(max_players, 0, 10_000)
            snapshot_ping = _bounded_int(ping, 0, 60_000)
            snapshot_map = map_name[:100]
            if (
                snapshot_players is not None
                or snapshot_max_players is not None
                or snapshot_ping is not None
                or snapshot_map
            ):
                record["snapshots"].append(
                    {
                        "ts": now,
                        "players": snapshot_players,
                        "max_players": snapshot_max_players,
                        "map": snapshot_map,
                        "ping": snapshot_ping,
                    }
                )
                record["snapshots"] = record["snapshots"][-_MAX_SNAPSHOTS_PER_RECORD:]
            self._records = self._pruned(self._records, now)
            self._save()

    def list_recent_ids(self) -> list[str]:
        """Return recorded server identities, most recently visited first."""
        with self._lock:
            ordered = sorted(
                self._records.values(), key=lambda r: r["visited_at"], reverse=True
            )
            return [record["id"] for record in ordered]

    def get_record(self, server_id: str) -> dict[str, Any] | None:
        """Return a deep copy of one record, or None when unknown."""
        with self._lock:
            record = self._records.get(server_id)
            if record is None:
                return None
            return cast(dict[str, Any], copy.deepcopy(record))

    def clear(self) -> None:
        """Remove all records and persist the emptied store."""
        with self._lock:
            self._records = {}
            self._save()

    def seed_from_ids(self, server_ids: Iterable[Any]) -> int:
        """Import legacy recent ids (no snapshots) when the store is empty.

        Returns the number of records created. Existing records win —
        seeding never overwrites real visit history.
        """
        with self._lock:
            if self._records:
                return 0
            now = time.time()
            created = 0
            for server_id in server_ids:
                if (
                    not isinstance(server_id, str)
                    or not server_id
                    or len(server_id) > _MAX_SERVER_ID_LEN
                ):
                    continue
                if server_id in self._records:
                    continue
                self._records[server_id] = {
                    "id": server_id,
                    "name": "",
                    "visited_at": now,
                    "visits": 1,
                    "snapshots": [],
                }
                created += 1
            if created:
                self._save()
            return created
