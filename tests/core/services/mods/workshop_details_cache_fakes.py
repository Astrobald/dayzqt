"""Shared fakes/helpers for WorkshopDetailsCache tests."""

import asyncio
import threading
from collections.abc import Callable
from typing import Any, cast

from core.interfaces.infrastructure_interfaces import ICacheService
from core.services.cache.mods_cache_service import ModsCacheService
from core.services.mods.workshop_details_cache import WorkshopDetailsCache

APP_ID = "221100"


class FakeDomainCache(ICacheService):
    """In-memory ICacheService stub keyed by domain and key."""

    def __init__(self) -> None:
        self._d: dict[str, Any] = {}

    def get(self, key: str) -> Any | None:
        return self._d.get(key)

    def set(self, key: str, value: Any, ttl: int | None = None) -> None:
        self._d[key] = value

    def delete(self, key: str) -> None:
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
        return None


class FakeModsCache:
    """In-memory ModsCacheService stub with a controllable clock and TTLs."""

    def __init__(self, clock: Callable[[], float] | None = None) -> None:
        self.now = 0.0
        self._clock = clock or (lambda: self.now)
        self._entries: dict[str, tuple[Any, float | None]] = {}
        self.deleted: list[str] = []
        self.set_batch_calls: list[tuple[dict[str, Any], int]] = []
        self.fail_delete_once: set[str] = set()

    def _expires_at(self, ttl_seconds: int) -> float:
        return self._clock() + ttl_seconds

    def get_mod_data(self, workshop_id: str) -> dict[str, Any] | None:
        entry = self._entries.get(workshop_id)
        if entry is None:
            return None
        value, expires_at = entry
        if expires_at is not None and self._clock() >= expires_at:
            self._entries.pop(workshop_id, None)
            return None
        return cast(dict[str, Any], value)

    def set_mod_data(
        self, workshop_id: str, data: dict[str, Any], ttl_seconds: int = 86400
    ) -> bool:
        self._entries[workshop_id] = (data, self._expires_at(ttl_seconds))
        return True

    def set_mods_batch(
        self, mods_data: dict[str, dict[str, Any]], ttl_seconds: int = 86400
    ) -> dict[str, Any]:
        self.set_batch_calls.append((dict(mods_data), ttl_seconds))
        for key, data in mods_data.items():
            self._entries[key] = (data, self._expires_at(ttl_seconds))
        return {"stored": len(mods_data), "updated": 0, "deleted": 0}

    def delete_mod_data(self, workshop_id: str) -> bool:
        if workshop_id in self.fail_delete_once:
            self.fail_delete_once.discard(workshop_id)
            return False
        self.deleted.append(workshop_id)
        self._entries.pop(workshop_id, None)
        return True


def make_details_cache(
    *,
    cache_enabled: bool = True,
    domain_cache: FakeDomainCache | None = None,
    mods_cache: FakeModsCache | None = None,
) -> WorkshopDetailsCache:
    """Build a cache with in-memory collaborators."""
    domain = domain_cache if domain_cache is not None else FakeDomainCache()
    return WorkshopDetailsCache(
        cache_enabled=lambda: cache_enabled,
        cache_service=lambda: domain,
        mods_cache_service=lambda: cast(ModsCacheService | None, mods_cache),
        cache_lock=asyncio.Lock(),
        cache_lock_sync=threading.Lock(),
    )


def valid_result() -> dict[str, Any]:
    return {
        "valid": True,
        "error_type": None,
        "error_message": None,
        "details": {},
    }


def valid_details(mod_id: str, app_id: str = APP_ID) -> dict[str, Any]:
    return {
        "publishedfileid": mod_id,
        "consumer_app_id": app_id,
        "result": 1,
    }
