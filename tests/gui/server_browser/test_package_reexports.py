"""Tests for the lazy re-exports of the gui.server_browser package."""

from __future__ import annotations

import pytest

import gui.server_browser as server_browser_pkg


def test_all_exports_resolve() -> None:
    """Every name in __all__ is resolvable through the package."""
    for name in server_browser_pkg.__all__:
        assert getattr(server_browser_pkg, name) is not None


def test_unknown_attribute_raises_attribute_error() -> None:
    """Unknown attributes raise AttributeError instead of ImportError."""
    unknown_name = "NoSuchName"
    with pytest.raises(AttributeError):
        getattr(server_browser_pkg, unknown_name)
