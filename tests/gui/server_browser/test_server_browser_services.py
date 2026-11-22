"""Tests for ServerBrowserServices.resolve and _try_get."""

from __future__ import annotations

from typing import Any
from unittest.mock import MagicMock

from gui.server_browser.server_browser_services import (
    ServerBrowserServices,
    _try_get,
)


class _Ctx:
    """Context stub backed by a dict; .get raises for missing names."""

    def __init__(self, values: dict[str, Any] | None = None) -> None:
        self._values = values or {}
        self.has_service = MagicMock(side_effect=lambda n: n in self._values)

    def get(self, name: str) -> Any:
        if name not in self._values:
            raise KeyError(name)
        return self._values[name]


class TestTryGet:
    def test_returns_value(self) -> None:
        ctx = _Ctx({"svc": 42})
        assert _try_get(ctx, "svc") == 42

    def test_missing_returns_none(self) -> None:
        ctx = _Ctx({})
        assert _try_get(ctx, "missing") is None

    def test_resolve_errors_swallowed(self) -> None:
        ctx = MagicMock()
        ctx.get.side_effect = RuntimeError("boom")
        assert _try_get(ctx, "svc") is None


class TestResolve:
    def test_none_context_returns_empty(self) -> None:
        services = ServerBrowserServices.resolve(None)
        assert services.ip_geolocation_service is None
        assert services.theme_manager is None

    def test_all_services_resolved(self) -> None:
        values = {
            name: object()
            for name in (
                "ip_geolocation_service",
                "battlemetrics_api_client",
                "servers_cache_service",
                "mod_business_logic_service",
                "mod_list_api_service",
                "workshop_mod_display_service",
                "external_link_service",
                "theme_manager",
                "mod_management_controller",
            )
        }
        values["mod_lock_service"] = object()
        services = ServerBrowserServices.resolve(_Ctx(values))
        for name, expected in values.items():
            assert getattr(services, name) is expected

    def test_partial_context_missing_services(self) -> None:
        services = ServerBrowserServices.resolve(_Ctx({"theme_manager": "tm"}))
        assert services.theme_manager == "tm"
        assert services.ip_geolocation_service is None

    def test_mod_lock_requires_has_service(self) -> None:
        """mod_lock_service is only fetched when has_service confirms it."""
        ctx = _Ctx({"mod_lock_service": "lock"})
        # has_service returns True since key exists
        services = ServerBrowserServices.resolve(ctx)
        assert services.mod_lock_service == "lock"

    def test_mod_lock_skipped_without_has_service(self) -> None:
        """Contexts without has_service never resolve mod_lock_service."""
        ctx = MagicMock()
        ctx.get.side_effect = lambda n: "lock" if n == "mod_lock_service" else None
        del ctx.has_service
        services = ServerBrowserServices.resolve(ctx)
        assert services.mod_lock_service is None
