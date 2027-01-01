"""Tests for core.utils.network_errors."""

import socket
import urllib.error

from core.utils.network_errors import (
    is_dns_error,
    is_timeout_error,
    iter_exception_chain,
)


def test_iter_exception_chain_follows_cause_and_context() -> None:
    inner = ValueError("inner")
    middle = RuntimeError("middle")
    middle.__cause__ = inner
    outer = KeyError("outer")
    outer.__context__ = middle
    assert list(iter_exception_chain(outer)) == [outer, middle, inner]


def test_is_dns_error_detects_gaierror() -> None:
    assert is_dns_error(socket.gaierror("Name or service not known")) is True


def test_is_dns_error_detects_urlerror_wrapping_gaierror() -> None:
    error = urllib.error.URLError(
        socket.gaierror("Temporary failure in name resolution")
    )
    assert is_dns_error(error) is True


def test_is_dns_error_detects_name_resolution_text() -> None:
    error = ConnectionError(
        "HTTPSConnectionPool: NameResolutionError: getaddrinfo failed"
    )
    assert is_dns_error(error) is True


def test_is_dns_error_detects_plain_text_markers() -> None:
    for message in (
        "Name or service not known",
        "[Errno -2] Name or service not known",
        "nodename nor servname provided, or not known",
        "No address associated with hostname",
        "name resolution failed",
    ):
        assert is_dns_error(ConnectionError(message)) is True, message


def test_is_dns_error_ignores_plain_timeout() -> None:
    error = urllib.error.URLError(TimeoutError("timed out"))
    assert is_dns_error(error) is False


def test_is_timeout_error_detects_timeout_and_urlerror_reason() -> None:
    assert is_timeout_error(TimeoutError("timed out")) is True
    assert is_timeout_error(urllib.error.URLError(TimeoutError("timed out"))) is True


def test_is_timeout_error_detects_message() -> None:
    assert is_timeout_error(OSError("connection timed out")) is True


def test_is_timeout_error_ignores_dns_error() -> None:
    error = urllib.error.URLError(socket.gaierror("Name or service not known"))
    assert is_timeout_error(error) is False
