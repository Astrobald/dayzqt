"""A2S Query Statistics Collector Module.

Collaborator of :class:`A2SQueryOrchestrator` owning the query counters and
the per-server latency history used to derive adaptive query timeouts.

Classes:
    QueryStatsCollector: Query counters, latency history and adaptive
        timeout calculation for A2S queries.

Note:
    The collector is pure logic with no Qt dependency and the orchestrator
    delegates to it, so counters and adaptive timeouts stay testable
    without a network query.

"""

from typing import Any, Protocol, cast

from core.utils.safe_logging import get_safe_logger

logger = get_safe_logger(__name__)

__all__ = [
    "ADAPTIVE_TIMEOUT_LATENCY_FACTOR",
    "ADAPTIVE_TIMEOUT_MAX",
    "ADAPTIVE_TIMEOUT_MIN",
    "LATENCY_SAMPLE_LIMIT",
    "QUERY_STAT_KEYS",
    "QueryStatsCollector",
    "StatsLogger",
]


class StatsLogger(Protocol):
    """Minimal logger interface used to emit the statistics summary."""

    def info(self, msg: str, *args: Any) -> None:
        """Log a message at info level."""
        ...


# Counter names tracked for every orchestrated A2S query session.
QUERY_STAT_KEYS: tuple[str, ...] = (
    "total_queries",
    "cache_hits",
    "cache_misses",
    "non_modded_servers",
    "a2s_failures",
    "total_time_ms",
    "rate_limited",
    "info_queries",
    "rules_queries",
)

# Number of latency samples kept per server for the average calculation.
LATENCY_SAMPLE_LIMIT = 5

# Bounds applied to the adaptive timeout, in seconds.
ADAPTIVE_TIMEOUT_MIN = 5.0
ADAPTIVE_TIMEOUT_MAX = 10.0

# Multiplier applied to the average latency to obtain the adaptive timeout.
ADAPTIVE_TIMEOUT_LATENCY_FACTOR = 3.0


class QueryStatsCollector:
    """Track A2S query counters and the latency history behind adaptive timeouts.

    Attributes:
        stats: Counter mapping shared with the query rate limiter; every
            query counter starts at zero.
        latency_history: Recent latency samples in seconds, keyed by
            ``"ip:port"``.

    """

    def __init__(self, stats: dict[str, int] | None = None) -> None:
        """Initialize the collector.

        Args:
            stats: Counter mapping to use as the authoritative statistics;
                a zeroed mapping holding every query counter is built when
                omitted.

        """
        self.stats: dict[str, int] = (
            dict.fromkeys(QUERY_STAT_KEYS, 0) if stats is None else stats
        )
        self.latency_history: dict[str, list[float]] = {}

    def get_stats(self) -> dict[str, int]:
        """Return a copy of the query counters.

        Returns:
            Copy of the stats dictionary; mutating it leaves the collector
            unchanged.

        """
        return self.stats.copy()

    def record_latency(self, address: tuple[str, int], latency: float) -> None:
        """Record a latency sample for adaptive timeout calculation.

        Only the most recent samples for a server are kept.

        Args:
            address: Server (ip, port) tuple.
            latency: Latency in seconds.

        """
        key = f"{address[0]}:{address[1]}"
        samples = self.latency_history.setdefault(key, [])
        samples.append(latency)
        if len(samples) > LATENCY_SAMPLE_LIMIT:
            samples.pop(0)

    def calculate_adaptive_timeout(self, address: tuple[str, int]) -> float:
        """Calculate the adaptive timeout of a server from its latency history.

        Args:
            address: Server (ip, port) tuple.

        Returns:
            Timeout in seconds: the average latency scaled by the timeout
            factor and clamped to the adaptive timeout bounds, or the
            minimum timeout when the server has no latency sample.

        """
        key = f"{address[0]}:{address[1]}"
        samples = self.latency_history.get(key)
        if samples:
            avg_latency = sum(samples) / len(samples)
            return max(
                ADAPTIVE_TIMEOUT_MIN,
                min(
                    ADAPTIVE_TIMEOUT_MAX, avg_latency * ADAPTIVE_TIMEOUT_LATENCY_FACTOR
                ),
            )
        return ADAPTIVE_TIMEOUT_MIN

    def log_stats(self, target: StatsLogger | None = None) -> None:
        """Log the cache hit rate and average query time.

        Args:
            target: Logger receiving the summary; the module logger when
                omitted.

        """
        sink = target if target is not None else cast(StatsLogger, logger)
        stats = self.stats
        hit_rate = (
            (stats["cache_hits"] / stats["total_queries"] * 100)
            if stats["total_queries"] > 0
            else 0
        )
        avg_time = (
            (stats["total_time_ms"] / stats["total_queries"])
            if stats["total_queries"] > 0
            else 0
        )
        sink.info(
            "A2S Query Stats: %d total, %d hits (%.1f%%), %d misses, avg %.1fms",
            stats["total_queries"],
            stats["cache_hits"],
            hit_rate,
            stats["cache_misses"],
            avg_time,
        )
