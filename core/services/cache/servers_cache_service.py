"""Servers Cache Service - SQLite backend for server data.

Backward-compatible facade that combines :class:`ServersReadService`
(read operations) and :class:`ServersWriteService` (write operations).

This module preserves the historical public API so that existing callers,
tests, and external scripts that import ``ServersCacheService`` continue
to work unchanged. The actual logic now lives in the dedicated read and
write service modules for separation of concerns.
"""

from core.interfaces.infrastructure_interfaces import ICacheService
from core.services.cache.servers_read_service import ServersReadService
from core.services.cache.servers_write_service import ServersWriteService

__all__ = ["ServersCacheService"]


class ServersCacheService(ServersReadService, ServersWriteService, ICacheService):
    """High-performance SQLite cache service for server data.

    Combines read and write capabilities into a single service. New code
    should prefer :class:`ServersReadService` or :class:`ServersWriteService`
    directly when only one access pattern is needed.
    """
