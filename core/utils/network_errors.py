"""Classification helpers for transport-level network errors.

``requests`` and ``urllib`` wrap low-level failures (DNS resolution, socket
timeouts) in different exception types, and may nest the original error in
the cause/context chain or in ``URLError.reason``. These helpers walk the
chain and report whether an error is a DNS or timeout failure.
"""

from __future__ import annotations

import socket
from collections.abc import Iterator

_DNS_MARKERS = (
    "nameresolutionerror",
    "getaddrinfo",
    "gaierror",
    "temporary failure in name resolution",
    "name or service not known",
    "nodename nor servname",
    "no address associated with hostname",
    "name resolution failed",
)

_TIMEOUT_MARKERS = (
    "timed out",
    "timeout",
)


def iter_exception_chain(exc: BaseException) -> Iterator[BaseException]:
    """Yield ``exc`` and its cause/context ancestors, guarding cycles."""
    seen: set[int] = set()
    current: BaseException | None = exc
    while current is not None and id(current) not in seen:
        seen.add(id(current))
        yield current
        current = current.__cause__ or current.__context__


def _chain_text(exc: BaseException) -> str:
    """Return a lowercase description of the whole exception chain."""
    parts: list[str] = []
    for item in iter_exception_chain(exc):
        parts.append(f"{type(item).__name__} {item}")
        reason = getattr(item, "reason", None)
        if isinstance(reason, BaseException):
            parts.append(f"{type(reason).__name__} {reason}")
    return " ".join(parts).lower()


def _reason_is(exc: BaseException, exc_type: type[BaseException]) -> bool:
    """Return True if any exception in the chain (or its reason) is ``exc_type``."""
    for item in iter_exception_chain(exc):
        if isinstance(item, exc_type):
            return True
        reason = getattr(item, "reason", None)
        if isinstance(reason, exc_type):
            return True
    return False


def is_dns_error(exc: BaseException) -> bool:
    """Return True if the exception chain describes a DNS resolution failure."""
    if _reason_is(exc, socket.gaierror):
        return True
    text = _chain_text(exc)
    return any(marker in text for marker in _DNS_MARKERS)


def is_timeout_error(exc: BaseException) -> bool:
    """Return True if the exception chain describes a timeout."""
    if _reason_is(exc, TimeoutError):
        return True
    text = _chain_text(exc)
    return any(marker in text for marker in _TIMEOUT_MARKERS)
