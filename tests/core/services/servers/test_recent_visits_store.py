"""Tests for RecentVisitsStore (schema, pruning, corruption recovery)."""

import json
import time
from pathlib import Path

import pytest

from core.services.servers.recent_visits_store import RecentVisitsStore


@pytest.fixture
def store(tmp_path: Path) -> RecentVisitsStore:
    return RecentVisitsStore(tmp_path / "recent_visits.json")


class TestRecordVisit:
    def test_records_mru_order_and_counts(self, store: RecentVisitsStore) -> None:
        store.record_visit("srv1", name="Alpha", players=10, max_players=60)
        store.record_visit("srv2", name="Beta")
        store.record_visit("srv1", name="Alpha", players=12, max_players=60)

        assert store.list_recent_ids() == ["srv1", "srv2"]
        record = store.get_record("srv1")
        assert record is not None
        assert record["visits"] == 2
        assert record["name"] == "Alpha"
        assert len(record["snapshots"]) == 2
        assert record["snapshots"][-1]["players"] == 12

    def test_empty_id_is_ignored(self, store: RecentVisitsStore) -> None:
        store.record_visit("")
        assert store.list_recent_ids() == []

    def test_snapshot_fields_are_bounded(self, store: RecentVisitsStore) -> None:
        store.record_visit(
            "srv1", players=999_999, max_players=-5, ping=999_999, map_name="x" * 500
        )
        record = store.get_record("srv1")
        assert record is not None
        snap = record["snapshots"][-1]
        assert snap["players"] is None
        assert snap["max_players"] is None
        assert snap["ping"] is None
        assert len(snap["map"]) == 100

    def test_persists_across_instances(
        self, store: RecentVisitsStore, tmp_path: Path
    ) -> None:
        store.record_visit("srv9", name="Persisted", players=7)
        reloaded = RecentVisitsStore(tmp_path / "recent_visits.json")
        assert reloaded.list_recent_ids() == ["srv9"]
        record = reloaded.get_record("srv9")
        assert record is not None
        assert record["snapshots"][-1]["players"] == 7

    def test_oversized_id_is_rejected(self, store: RecentVisitsStore) -> None:
        store.record_visit("x" * 200, players=5)
        assert store.list_recent_ids() == []
        assert store.get_record("x" * 200) is None

    def test_visit_without_snapshot_data_records_no_snapshot(
        self, store: RecentVisitsStore
    ) -> None:
        store.record_visit("srv1")
        record = store.get_record("srv1")
        assert record is not None
        assert record["visits"] == 1
        assert record["snapshots"] == []

    def test_zero_players_still_counts_as_snapshot_data(
        self, store: RecentVisitsStore
    ) -> None:
        store.record_visit("srv1", players=0, max_players=60)
        record = store.get_record("srv1")
        assert record is not None
        assert len(record["snapshots"]) == 1
        assert record["snapshots"][0]["players"] == 0


class TestPruning:
    def test_expired_records_dropped_on_load(self, tmp_path: Path) -> None:
        path = tmp_path / "recent_visits.json"
        old_ts = time.time() - 100 * 24 * 3600  # 100 days > 90-day retention
        path.write_text(
            json.dumps(
                {
                    "schemaVersion": 1,
                    "records": [
                        {
                            "id": "old",
                            "name": "Old",
                            "visited_at": old_ts,
                            "visits": 3,
                            "snapshots": [],
                        },
                        {
                            "id": "new",
                            "name": "New",
                            "visited_at": time.time(),
                            "visits": 1,
                            "snapshots": [],
                        },
                    ],
                }
            ),
            encoding="utf-8",
        )
        store = RecentVisitsStore(path)
        assert store.list_recent_ids() == ["new"]

    def test_record_cap_keeps_most_recent(self, tmp_path: Path) -> None:
        base = time.time()
        path = tmp_path / "recent_visits.json"
        path.write_text(
            json.dumps(
                {
                    "schemaVersion": 1,
                    "records": [
                        {
                            "id": f"srv{i}",
                            "name": "",
                            "visited_at": base + i,
                            "visits": 1,
                            "snapshots": [],
                        }
                        for i in range(210)
                    ],
                }
            ),
            encoding="utf-8",
        )
        store = RecentVisitsStore(path)
        ids = store.list_recent_ids()
        assert len(ids) == 200
        assert ids[0] == "srv209"
        assert "srv0" not in ids


class TestCorruptionRecovery:
    def test_corrupt_main_restores_backup(
        self, store: RecentVisitsStore, tmp_path: Path
    ) -> None:
        store.record_visit("srv1", name="Alpha")
        store.record_visit("srv1", name="Alpha")  # second save rotates .bak
        path = tmp_path / "recent_visits.json"
        path.write_text("{not json", encoding="utf-8")

        reloaded = RecentVisitsStore(path)
        assert reloaded.list_recent_ids() == ["srv1"]

    def test_unknown_schema_version_starts_empty(self, tmp_path: Path) -> None:
        path = tmp_path / "recent_visits.json"
        path.write_text(
            json.dumps({"schemaVersion": 99, "records": [{"id": "x"}]}),
            encoding="utf-8",
        )
        store = RecentVisitsStore(path)
        assert store.list_recent_ids() == []

    def test_oversized_id_dropped_on_load(self, tmp_path: Path) -> None:
        path = tmp_path / "recent_visits.json"
        path.write_text(
            json.dumps(
                {
                    "schemaVersion": 1,
                    "records": [
                        {
                            "id": "x" * 200,
                            "name": "",
                            "visited_at": time.time(),
                            "visits": 1,
                            "snapshots": [],
                        },
                        {
                            "id": "ok",
                            "name": "",
                            "visited_at": time.time(),
                            "visits": 1,
                            "snapshots": [],
                        },
                    ],
                }
            ),
            encoding="utf-8",
        )
        store = RecentVisitsStore(path)
        assert store.list_recent_ids() == ["ok"]


class TestSeedFromIds:
    def test_seeds_only_when_empty(self, store: RecentVisitsStore) -> None:
        assert store.seed_from_ids(["a", "b", ""]) == 2
        assert store.list_recent_ids() == ["a", "b"]
        # Second seed never overwrites real history.
        assert store.seed_from_ids(["c"]) == 0
        assert store.list_recent_ids() == ["a", "b"]

    def test_seed_skips_oversized_ids(self, store: RecentVisitsStore) -> None:
        assert store.seed_from_ids(["x" * 200, "ok"]) == 1
        assert store.list_recent_ids() == ["ok"]

    def test_get_record_returns_copy(self, store: RecentVisitsStore) -> None:
        store.record_visit("srv1", players=5)
        record = store.get_record("srv1")
        assert record is not None
        record["snapshots"].append({"ts": 0})
        again = store.get_record("srv1")
        assert again is not None
        assert len(again["snapshots"]) == 1


class TestClear:
    def test_clear_empties_records_and_persists(
        self, store: RecentVisitsStore, tmp_path: Path
    ) -> None:
        store.record_visit("srv1", name="Alpha", players=10)
        store.record_visit("srv2", name="Beta")
        assert store.list_recent_ids() == ["srv2", "srv1"]

        store.clear()

        assert store.list_recent_ids() == []
        assert store.get_record("srv1") is None
        reloaded = RecentVisitsStore(tmp_path / "recent_visits.json")
        assert reloaded.list_recent_ids() == []

    def test_clear_on_empty_store_is_noop(self, store: RecentVisitsStore) -> None:
        store.clear()
        assert store.list_recent_ids() == []
