"""Tests for SignalManager improvements (worker limit, shutdown coordination)."""

from collections.abc import Generator

import pytest

from core.utils.signal_manager import SignalManager


class TestWorkerLimit:
    """Tests for concurrent worker limit."""

    @pytest.fixture(autouse=True)
    def reset_signal_manager(self) -> Generator[None, None, None]:
        """Reset SignalManager before each test."""
        SignalManager.reset()
        yield
        SignalManager.reset()

    def test_register_within_limit(self) -> None:
        """Test that workers can be registered within the limit."""
        signal_manager = SignalManager()
        signals = type("Signals", (), {})()

        for i in range(8):
            assert signal_manager.register_signals(f"worker_{i}", signals) is True

        assert signal_manager.active_worker_count() == 8

    def test_register_beyond_limit_rejected(self) -> None:
        """Test that workers beyond the limit are rejected."""
        signal_manager = SignalManager()
        signals = type("Signals", (), {})()

        # Register 8 workers (at limit)
        for i in range(8):
            signal_manager.register_signals(f"worker_{i}", signals)

        # Try to register a 9th worker (should be rejected)
        assert signal_manager.register_signals("worker_8", signals) is False
        assert signal_manager.active_worker_count() == 8

    def test_unregister_frees_slot(self) -> None:
        """Test that unregistering frees a slot for new workers."""
        signal_manager = SignalManager()
        signals = type("Signals", (), {})()

        # Register 8 workers (at limit)
        for i in range(8):
            signal_manager.register_signals(f"worker_{i}", signals)

        # Unregister one
        signal_manager.unregister_signals("worker_0")
        assert signal_manager.active_worker_count() == 7

        # Should be able to register a new worker now
        assert signal_manager.register_signals("worker_8", signals) is True
        assert signal_manager.active_worker_count() == 8

    def test_set_max_concurrent_workers(self) -> None:
        """Test that max concurrent workers can be configured."""
        SignalManager.set_max_concurrent_workers(4)
        assert SignalManager.get_max_concurrent_workers() == 4

        SignalManager.set_max_concurrent_workers(16)
        assert SignalManager.get_max_concurrent_workers() == 16

    def test_set_max_concurrent_workers_invalid(self) -> None:
        """Test that invalid max values are rejected."""
        with pytest.raises(ValueError):
            SignalManager.set_max_concurrent_workers(0)

        with pytest.raises(ValueError):
            SignalManager.set_max_concurrent_workers(-1)


class TestSignalManagerShutdown:
    """Tests for SignalManager shutdown coordination."""

    @pytest.fixture(autouse=True)
    def reset_signal_manager(self) -> Generator[None, None, None]:
        """Reset SignalManager before each test."""
        SignalManager.reset()
        yield
        SignalManager.reset()

    def test_request_shutdown_sets_flag(self) -> None:
        """Test that request_shutdown sets the shutdown flag."""
        signal_manager = SignalManager()
        assert not signal_manager.is_shutdown_requested()

        signal_manager.request_shutdown()
        assert signal_manager.is_shutdown_requested()

    def test_cleanup_clears_registry(self) -> None:
        """Test that cleanup clears the signal registry."""
        signal_manager = SignalManager()
        signals = type("Signals", (), {})()
        signal_manager.register_signals("worker_1", signals)

        assert signal_manager.active_worker_count() == 1

        signal_manager.cleanup()
        assert signal_manager.active_worker_count() == 0
