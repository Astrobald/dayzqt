"""Tests for ApplicationContext DI container."""

import threading
import time

import pytest

from core.application_context import ApplicationContext, CyclicDependencyError


class TestApplicationContext:
    """Test suite for ApplicationContext."""

    def test_register_and_get(self) -> None:
        """Test basic register and get cycle."""
        ctx = ApplicationContext()
        ctx.register("test_service", lambda c: "test_value")
        assert ctx.get("test_service") == "test_value"

    def test_get_caches_instance(self) -> None:
        """Test that get caches instances."""
        ctx = ApplicationContext()
        call_count = 0

        def factory(c: ApplicationContext) -> str:
            nonlocal call_count
            call_count += 1
            return f"value_{call_count}"

        ctx.register("cached_service", factory)
        assert ctx.get("cached_service") == "value_1"
        assert ctx.get("cached_service") == "value_1"
        assert call_count == 1

    def test_register_empty_name_raises(self) -> None:
        """Test that registering with empty name raises ValueError."""
        ctx = ApplicationContext()
        with pytest.raises(ValueError, match="Service name must not be empty"):
            ctx.register("", lambda c: "value")

    def test_register_non_callable_raises(self) -> None:
        """Test that registering non-callable factory raises ValueError."""
        ctx = ApplicationContext()
        with pytest.raises(ValueError, match="must be callable"):
            ctx.register("bad_service", "not_a_callable")  # type: ignore[arg-type]

    def test_get_unregistered_raises(self) -> None:
        """Test that getting unregistered service raises KeyError."""
        ctx = ApplicationContext()
        with pytest.raises(KeyError, match="is not registered"):
            ctx.get("nonexistent_service")

    def test_circular_dependency_detection(self) -> None:
        """Test that circular dependencies are detected."""
        ctx = ApplicationContext()

        def factory_a(c: ApplicationContext) -> str:
            c.get("service_b")
            return "a"

        def factory_b(c: ApplicationContext) -> str:
            c.get("service_a")
            return "b"

        ctx.register("service_a", factory_a)
        ctx.register("service_b", factory_b)

        with pytest.raises(CyclicDependencyError, match="Circular dependency"):
            ctx.get("service_a")

    def test_has_service(self) -> None:
        """Test has_service method."""
        ctx = ApplicationContext()
        assert not ctx.has_service("unregistered")
        ctx.register("registered", lambda c: "value")
        assert ctx.has_service("registered")

    def test_get_service_names(self) -> None:
        """Test get_service_names method."""
        ctx = ApplicationContext()
        ctx.register("service_a", lambda c: "a")
        ctx.register("service_b", lambda c: "b")
        names = ctx.get_service_names()
        assert "service_a" in names
        assert "service_b" in names
        assert len(names) == 2

    def test_clear_cache(self) -> None:
        """Test clear_cache method."""
        ctx = ApplicationContext()
        call_count = 0

        def factory(c: ApplicationContext) -> str:
            nonlocal call_count
            call_count += 1
            return f"value_{call_count}"

        ctx.register("service", factory)
        ctx.get("service")
        ctx.get("service")
        assert call_count == 1

        ctx.clear_cache()
        ctx.get("service")
        assert call_count == 2

    def test_reset(self) -> None:
        """Test reset method clears all registrations."""
        ctx = ApplicationContext()
        ctx.register("service", lambda c: "value")
        ctx.get("service")

        ctx.reset()
        assert not ctx.has_service("service")
        assert ctx.get_service_names() == []

    def test_factory_receives_context(self) -> None:
        """Test that factory receives the context as argument."""
        ctx = ApplicationContext()
        ctx.register("inner", lambda c: "inner_value")
        ctx.register(
            "outer",
            lambda c: f"outer_{c.get('inner')}",
        )
        assert ctx.get("outer") == "outer_inner_value"

    def test_concurrent_get_resolves_once(self) -> None:
        """Concurrent get() shares one instance, no false cycle error."""
        ctx = ApplicationContext()
        calls = 0
        calls_lock = threading.Lock()

        def factory(c: ApplicationContext) -> object:
            nonlocal calls
            with calls_lock:
                calls += 1
            time.sleep(0.05)
            return object()

        ctx.register("service", factory)
        results: list[object] = []
        errors: list[BaseException] = []

        def resolve() -> None:
            try:
                results.append(ctx.get("service"))
            except BaseException as exc:
                errors.append(exc)

        threads = [threading.Thread(target=resolve) for _ in range(4)]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join(timeout=5)

        assert errors == []
        assert calls == 1
        assert len(results) == 4
        assert all(result is results[0] for result in results)

    def test_reregister_invalidates_cached_instance(self) -> None:
        """Re-registering a service drops the cached instance."""
        ctx = ApplicationContext()
        ctx.register("service", lambda c: "value_1")
        assert ctx.get("service") == "value_1"
        ctx.register("service", lambda c: "value_2")
        assert ctx.get("service") == "value_2"
