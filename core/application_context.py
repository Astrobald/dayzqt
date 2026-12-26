"""Application context providing explicit dependency injection.

A single, explicit composition root. Services are registered as factories
and resolved lazily, with cycle detection and initialization tracking.

Examples:
    >>> from core.application_context import ApplicationContext
    >>> ctx = ApplicationContext()
    >>> ctx.register("preferences_controller", lambda c: PreferencesController(c.get("config_store")))
    >>> prefs = ctx.get("preferences_controller")

Notes:
    - The ApplicationContext is NOT a singleton by default.
    - Create one instance at application startup in gui/composition_root.py.
    - Pass the context (or resolved services) to components that need them.

"""

from __future__ import annotations

import threading
from collections.abc import Callable
from typing import Any


class CyclicDependencyError(Exception):
    """Raised when a circular dependency is detected during service resolution."""


class _FailedService:
    """Sentinel for a service that failed during initialization.

    Wraps the original exception so subsequent ``get()`` calls can re-raise
    it instead of silently returning a broken object.
    """

    def __init__(self, name: str, exc: BaseException) -> None:
        self.name = name
        self.exc = exc

    def __repr__(self) -> str:
        return f"<FailedService {self.name}: {self.exc!r}>"


class ApplicationContext:
    """Explicit dependency injection container.

    Services are registered with factory functions and resolved lazily.
    Tracks initialization state to detect circular dependencies.

    Attributes:
        _factories: Mapping of service names to factory functions.
        _instances: Cache of initialized service instances.
        _initializing: Set of services currently being initialized
                       (used for cycle detection).

    """

    def __init__(self) -> None:
        """Initialize the ApplicationContext."""
        self._factories: dict[str, Callable[[ApplicationContext], Any]] = {}
        self._instances: dict[str, Any] = {}
        self._initializing: set[str] = set()
        # Guards resolution so concurrent get() calls from two threads
        # cannot both run a factory (duplicate instance) or misread the
        # shared _initializing set as a dependency cycle. RLock because
        # factories legitimately resolve further services via this
        # context on the same thread.
        self._lock = threading.RLock()
        # Names of critical services that failed to initialize during
        # composition, recorded per context (see core.composition_root).
        self.startup_service_errors: list[str] = []

    def register(self, name: str, factory: Callable[[ApplicationContext], Any]) -> None:
        """Register a service factory.

        Args:
            name: Service name.
            factory: Callable that receives this context and returns the service.

        Raises:
            ValueError: If name is empty or factory is not callable.

        """
        if not name:
            raise ValueError("Service name must not be empty.")
        if not callable(factory):
            raise ValueError(f"Factory for '{name}' must be callable.")
        with self._lock:
            self._factories[name] = factory
            # Drop any cached instance so a re-registered service is
            # resolved with the new factory.
            self._instances.pop(name, None)

    def get(self, name: str) -> Any:
        """Resolve a service by name.

        Args:
            name: Registered service name.

        Returns:
            The service instance.

        Raises:
            KeyError: If the service is not registered.
            CyclicDependencyError: If a circular dependency is detected.

        """
        with self._lock:
            if name not in self._factories:
                raise KeyError(
                    f"Service '{name}' is not registered. "
                    f"Registered services: {sorted(self._factories)}"
                )

            if name in self._instances:
                instance = self._instances[name]
                if isinstance(instance, _FailedService):
                    raise instance.exc
                return instance

            if name in self._initializing:
                raise CyclicDependencyError(
                    f"Circular dependency detected while resolving '{name}'. "
                    f"Currently initializing: {sorted(self._initializing)}"
                )

            self._initializing.add(name)
            try:
                instance = self._factories[name](self)
                self._instances[name] = instance
                return instance
            except Exception as exc:  # pylint: disable=broad-exception-caught
                # Cache the exception so subsequent get() calls don't re-run
                # the factory and crash (e.g. critical services that failed
                # during eager init). Re-raise the original exception.
                self._instances[name] = _FailedService(name, exc)
                raise
            finally:
                self._initializing.discard(name)

    def get_initialized(self, name: str) -> Any | None:
        """Return the cached instance, or None if never resolved.

        Unlike ``get()``, this never invokes the factory, so it is safe
        to call during shutdown without instantiating services.
        """
        with self._lock:
            instance = self._instances.get(name)
            if isinstance(instance, _FailedService):
                return None
            return instance

    def has_service(self, name: str) -> bool:
        """Return True if a service with this name is registered."""
        with self._lock:
            return name in self._factories

    def get_service_names(self) -> list[str]:
        """Return all registered service names."""
        with self._lock:
            return list(self._factories.keys())

    def clear_cache(self) -> None:
        """Clear initialized instances (useful in tests)."""
        with self._lock:
            self._instances.clear()

    def reset(self) -> None:
        """Clear all registrations and cached instances."""
        with self._lock:
            self._factories.clear()
            self._instances.clear()
            self._initializing.clear()
            self.startup_service_errors.clear()
