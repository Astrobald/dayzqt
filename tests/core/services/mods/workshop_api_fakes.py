"""Shared fakes/helpers for WorkshopAPIClient tests."""

from typing import Any

from core.interfaces.infrastructure_interfaces import (
    ICacheService,
    IPreferencesController,
)
from core.services.mods.workshop_api_client import WorkshopAPIClient


class FakePrefs(IPreferencesController):
    """In-memory IPreferencesController stub."""

    def __init__(self, data: dict[str, Any] | None = None) -> None:
        self._d: dict[str, Any] = data or {}

    @property
    def config_saved(self) -> Any:
        return None

    def get(self, key: str, default: Any = None) -> Any:
        return self._d.get(key, default)

    def set(self, key: str, value: Any) -> None:
        self._d[key] = value

    def save_config(self) -> bool:
        pass

        return True

    def get_config(self) -> dict[str, Any]:
        return self._d

    def is_first_run(self) -> bool:
        return False

    def mark_first_run_shown(self) -> None:
        pass


class FakeCache(ICacheService):
    """In-memory ICacheService stub that records deletes."""

    def __init__(self) -> None:
        self._d: dict[str, Any] = {}
        self.deleted: list[str] = []

    def get(self, key: str) -> Any | None:
        return self._d.get(key)

    def set(self, key: str, value: Any, ttl: int | None = None) -> None:
        self._d[key] = value

    def delete(self, key: str) -> None:
        self.deleted.append(key)
        self._d.pop(key, None)

    def get_domain(
        self,
        domain: str,
        key: str,
        include_expired: bool = False,
        delete_expired: bool = True,
    ) -> Any | None:
        return self._d.get(f"{domain}:{key}")

    def set_domain(
        self,
        domain: str,
        key: str,
        value: Any,
        ttl: int | None = None,
        auto_save: bool = True,
    ) -> None:
        self._d[f"{domain}:{key}"] = value

    def get_cache_age(self, cache_key: str) -> int | None:
        """Stub matching the ICacheService interface."""
        return None


class FakeResponse:
    """Minimal stand-in for an HTTP response object."""

    def __init__(self, json_data: Any, status_code: int = 200) -> None:
        self.json = json_data
        self.status_code = status_code


def make_workshop_client(**kwargs: Any) -> WorkshopAPIClient:
    return WorkshopAPIClient(
        preferences_controller=kwargs.get("prefs", FakePrefs()),
        cache_service=kwargs.get("cache", FakeCache()),
        http_client=kwargs.get("http_client"),
        mods_cache_service=kwargs.get("mods_cache"),
    )
