"""Tests for SignalManager improvements (registry, shutdown coordination)."""

from collections.abc import Generator

import pytest

from core.utils.signal_manager import SignalManager


class TestWorkerRegistry:
    """Tests for worker signal registration and tracking."""

    @pytest.fixture(autouse=True)
    def reset_signal_manager(self) -> Generator[None, None, None]:
        """Reset SignalManager before each test."""
        SignalManager.reset()
        yield
        SignalManager.reset()

    def test_register_multiple_workers(self) -> None:
        """Registration always succeeds and tracks every worker."""
        signal_manager = SignalManager()
        signals = type("Signals", (), {})()

        for i in range(12):
            signal_manager.register_signals(f"worker_{i}", signals)

        assert signal_manager.active_worker_count() == 12
        assert len(signal_manager.list_active_workers()) == 12

    def test_unregister_frees_slot(self) -> None:
        """Unregistering removes the worker from the registry."""
        signal_manager = SignalManager()
        signals = type("Signals", (), {})()

        for i in range(8):
            signal_manager.register_signals(f"worker_{i}", signals)

        signal_manager.unregister_signals("worker_0")
        assert signal_manager.active_worker_count() == 7
        assert "worker_0" not in signal_manager.list_active_workers()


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
