"""Shared factories for service mocks used across the test suite.

The suite previously redefined near-identical ``MagicMock(spec=...)``
fixtures in ~25 files with drifting defaults. ``make_service_mock``
centralizes mock construction: pass the interface as ``spec`` and each
keyword argument sets ``mock.<name>.return_value``.

Values that are themselves mocks (``Mock``/``MagicMock``/``AsyncMock``
instances) are assigned as attributes instead of return values, which
covers the ``mock.method = AsyncMock(...)`` pattern used for async
collaborators.
"""

from typing import Any, overload
from unittest.mock import MagicMock, Mock, NonCallableMock


@overload
def make_service_mock(
    spec: type | None = None,
    *,
    base: type[MagicMock] = MagicMock,
    **method_returns: Any,
) -> MagicMock: ...


@overload
def make_service_mock(
    spec: type | None = None,
    *,
    base: type[Mock],
    **method_returns: Any,
) -> Mock: ...


@overload
def make_service_mock(
    spec: type | None = None,
    *,
    base: type[NonCallableMock],
    **method_returns: Any,
) -> NonCallableMock: ...


def make_service_mock(
    spec: type | None = None,
    *,
    base: type[NonCallableMock] = MagicMock,
    **method_returns: Any,
) -> NonCallableMock:
    """Build a mock, optionally restricted to an interface.

    Args:
        spec: Interface class the mock must satisfy (e.g.
            ``IPreferencesController``). Child mocks for ``async def``
            members are ``AsyncMock`` automatically.
        base: Mock class to instantiate (``MagicMock`` by default,
            ``Mock`` for tests that need the non-magical variant).
        **method_returns: ``name=value`` sets ``mock.name.return_value``;
            ``name=<Mock instance>`` assigns ``mock.name`` directly.

    Returns:
        The configured mock instance.
    """
    mock = base(spec=spec) if spec is not None else base()
    for name, value in method_returns.items():
        if isinstance(value, NonCallableMock):
            setattr(mock, name, value)
        else:
            getattr(mock, name).return_value = value
    return mock
