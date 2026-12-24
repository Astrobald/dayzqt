"""TypedDict shapes for the recent-visits store.

Used by :mod:`core.services.servers.recent_visits_store` to type local
variables that hold parsed JSON records, so pyright can infer precise
types for ``.get()`` access instead of falling back to ``Unknown`` on
plain ``dict[str, Any]``.
"""

from typing import TypedDict


class RecentVisitSnapshot(TypedDict):
    """One per-visit snapshot inside a recent-visits record."""

    ts: float
    players: int | None
    max_players: int | None
    map: str
    ping: int | None


class RecentVisitRecord(TypedDict):
    """One server record in the recent-visits store."""

    id: str
    name: str
    visited_at: float
    visits: int
    snapshots: list[RecentVisitSnapshot]


class RecentVisitsPayload(TypedDict, total=False):
    """Top-level JSON payload of the recent-visits store file."""

    schemaVersion: int
    records: list[RecentVisitRecord]
