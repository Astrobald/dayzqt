"""Tests for the frontend registry in ``gui/__init__.py``."""

from __future__ import annotations

import pytest

from gui import list_frontends, resolve


def test_list_frontends_includes_qt() -> None:
    assert "qt" in list_frontends()


def test_resolve_qt_returns_main_qt() -> None:
    from gui import main_qt

    assert resolve("qt") is main_qt


def test_resolve_unknown_raises_key_error() -> None:
    with pytest.raises(KeyError):
        resolve("does-not-exist")
