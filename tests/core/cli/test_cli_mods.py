"""Tests for the ``mods`` CLI command."""

from __future__ import annotations

from typing import Any
from unittest.mock import MagicMock

import pytest

import core.cli.main as cli_main
from core.cli.commands import mods as mods_mod
from core.cli.main import main


def _ctx(services: dict[str, Any]) -> MagicMock:
    ctx = MagicMock()
    ctx.get_service_names.return_value = list(services)
    ctx.get.side_effect = lambda name: services[name]
    return ctx


@pytest.fixture()
def facade(monkeypatch: pytest.MonkeyPatch) -> MagicMock:
    fake = MagicMock()
    monkeypatch.setattr(mods_mod, "run_async", lambda factory: factory())
    return fake


def test_mods_list(
    monkeypatch: pytest.MonkeyPatch, facade: MagicMock, capsys: Any
) -> None:
    facade.get_installed_mods.return_value = {"2", "1"}
    monkeypatch.setattr(
        cli_main, "create_cli_context", lambda: _ctx({"mod_management_facade": facade})
    )

    assert main(["mods", "list"]) == 0
    assert "1" in capsys.readouterr().out


def test_mods_subscribe(
    monkeypatch: pytest.MonkeyPatch, facade: MagicMock, capsys: Any
) -> None:
    facade.subscribe_to_mod.return_value = True
    monkeypatch.setattr(
        cli_main, "create_cli_context", lambda: _ctx({"mod_management_facade": facade})
    )

    assert main(["mods", "subscribe", "123"]) == 0
    facade.subscribe_to_mod.assert_called_once_with("123")


def test_mods_update(
    monkeypatch: pytest.MonkeyPatch, facade: MagicMock, capsys: Any
) -> None:
    facade.update_all_required_mods.return_value = (2, 0)
    monkeypatch.setattr(
        cli_main, "create_cli_context", lambda: _ctx({"mod_management_facade": facade})
    )

    assert main(["mods", "update"]) == 0
    assert "updated=2" in capsys.readouterr().out
