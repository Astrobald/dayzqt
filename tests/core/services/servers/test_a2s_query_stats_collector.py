"""Unit tests for QueryStatsCollector."""

import logging

import pytest

from core.services.servers.a2s_query_stats_collector import (
    ADAPTIVE_TIMEOUT_MAX,
    ADAPTIVE_TIMEOUT_MIN,
    LATENCY_SAMPLE_LIMIT,
    QUERY_STAT_KEYS,
    QueryStatsCollector,
)

ADDRESS = ("192.168.1.1", 27015)
KEY = "192.168.1.1:27015"


class LoggerSpy:
    """Logger double recording the emitted summary calls."""

    def __init__(self) -> None:
        self.calls: list[tuple[str, tuple[object, ...]]] = []

    def info(self, msg: str, *args: object) -> None:
        self.calls.append((msg, args))


class TestQueryStatsCollectorCounters:
    """Initial counters, shared mapping and copy semantics."""

    def test_starts_with_every_counter_zeroed(self) -> None:
        collector = QueryStatsCollector()
        assert set(collector.stats) == set(QUERY_STAT_KEYS)
        assert all(collector.stats[key] == 0 for key in QUERY_STAT_KEYS)

    def test_uses_injected_mapping_as_shared_stats(self) -> None:
        shared = {"rate_limited": 0}
        collector = QueryStatsCollector(stats=shared)
        assert collector.stats is shared

    def test_increments_are_visible_through_get_stats(self) -> None:
        collector = QueryStatsCollector()
        collector.stats["total_queries"] += 1
        collector.stats["cache_hits"] += 2
        stats = collector.get_stats()
        assert stats["total_queries"] == 1
        assert stats["cache_hits"] == 2

    def test_get_stats_returns_copy(self) -> None:
        collector = QueryStatsCollector()
        stats = collector.get_stats()
        stats["total_queries"] = 999
        assert collector.stats["total_queries"] == 0


class TestQueryStatsCollectorLatency:
    """Latency history recording and adaptive timeout calculation."""

    def test_record_latency_stores_sample_per_address(self) -> None:
        collector = QueryStatsCollector()
        collector.record_latency(ADDRESS, 1.5)
        assert collector.latency_history == {KEY: [1.5]}

    def test_record_latency_keeps_bounded_history(self) -> None:
        collector = QueryStatsCollector()
        for index in range(LATENCY_SAMPLE_LIMIT + 3):
            collector.record_latency(ADDRESS, float(index))
        assert len(collector.latency_history[KEY]) == LATENCY_SAMPLE_LIMIT
        assert collector.latency_history[KEY] == [3.0, 4.0, 5.0, 6.0, 7.0]

    def test_record_latency_is_per_address(self) -> None:
        collector = QueryStatsCollector()
        collector.record_latency(ADDRESS, 1.0)
        collector.record_latency(("10.0.0.1", 27016), 4.0)
        assert collector.latency_history[KEY] == [1.0]
        assert collector.latency_history["10.0.0.1:27016"] == [4.0]

    def test_adaptive_timeout_defaults_to_min_without_history(self) -> None:
        collector = QueryStatsCollector()
        assert collector.calculate_adaptive_timeout(ADDRESS) == ADAPTIVE_TIMEOUT_MIN

    def test_adaptive_timeout_scales_with_average_latency(self) -> None:
        collector = QueryStatsCollector()
        for _ in range(3):
            collector.record_latency(ADDRESS, 2.0)
        assert collector.calculate_adaptive_timeout(ADDRESS) == 6.0

    def test_adaptive_timeout_clamps_to_max(self) -> None:
        collector = QueryStatsCollector()
        for _ in range(5):
            collector.record_latency(ADDRESS, 5.0)
        assert collector.calculate_adaptive_timeout(ADDRESS) == ADAPTIVE_TIMEOUT_MAX

    def test_adaptive_timeout_clamps_to_min_for_low_latency(self) -> None:
        collector = QueryStatsCollector()
        for _ in range(3):
            collector.record_latency(ADDRESS, 0.1)
        assert collector.calculate_adaptive_timeout(ADDRESS) == ADAPTIVE_TIMEOUT_MIN


class TestQueryStatsCollectorLogging:
    """Statistics summary logging."""

    def test_log_stats_with_zero_queries_reports_zero(self) -> None:
        collector = QueryStatsCollector()
        spy = LoggerSpy()
        collector.log_stats(spy)
        assert len(spy.calls) == 1
        msg, args = spy.calls[0]
        assert "%d total" in msg
        assert args == (0, 0, 0, 0, 0)

    def test_log_stats_with_data_reports_hit_rate_and_average(self) -> None:
        collector = QueryStatsCollector()
        collector.stats["total_queries"] = 100
        collector.stats["cache_hits"] = 70
        collector.stats["cache_misses"] = 30
        collector.stats["total_time_ms"] = 7000
        spy = LoggerSpy()
        collector.log_stats(spy)
        msg, args = spy.calls[0]
        assert "%.1f%%" in msg
        assert args == (100, 70, 70.0, 30, 70.0)

    def test_log_stats_uses_module_logger_by_default(
        self, caplog: pytest.LogCaptureFixture
    ) -> None:
        collector = QueryStatsCollector()
        with caplog.at_level(
            logging.INFO,
            logger="core.services.servers.a2s_query_stats_collector",
        ):
            collector.log_stats()
        assert "A2S Query Stats: 0 total" in caplog.text
