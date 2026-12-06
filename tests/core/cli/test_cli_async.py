"""Tests for the asynchronous CLI commands (launch, servers, steam)."""

from __future__ import annotations

from typing import Any
from unittest.mock import MagicMock

import pytest

import core.cli.main as cli_main
from core.cli.commands import launch as launch_mod
from core.cli.commands import steam as steam_mod
from core.cli.main import main


def _ctx(services: dict[str, Any]) -> MagicMock:
    ctx = MagicMock()
    ctx.get_service_names.return_value = list(services)
    ctx.get.side_effect = lambda name: services[name]
    return ctx


def test_launch_success(monkeypatch: pytest.MonkeyPatch, capsys: Any) -> None:
    controller = MagicMock()
    controller.find_server_by_id.return_value = {"name": "srv"}
    result = MagicMock(success=True, message="launched")
    controller.launch_game.return_value = result
    monkeypatch.setattr(launch_mod, "run_async", lambda factory: factory())
    monkeypatch.setattr(
        cli_main,
        "create_cli_context",
        lambda: _ctx({"launcher_controller": controller}),
    )

    assert main(["launch", "srv1"]) == 0
    controller.launch_game.assert_called_once()


def test_launch_not_found(monkeypatch: pytest.MonkeyPatch, capsys: Any) -> None:
    controller = MagicMock()
    controller.find_server_by_id.return_value = None
    monkeypatch.setattr(
        cli_main,
        "create_cli_context",
        lambda: _ctx({"launcher_controller": controller}),
    )

    assert main(["launch", "missing"]) == 1


def test_servers_list(monkeypatch: pytest.MonkeyPatch, capsys: Any) -> None:
    source = MagicMock()
    source.get_servers_paginated.return_value = iter(
        [[{"name": "a", "ip": "1.2.3.4", "port": 2302}]]
    )
    monkeypatch.setattr(
        cli_main, "create_cli_context", lambda: _ctx({"server_source": source})
    )

    assert main(["servers", "list"]) == 0
    assert "1.2.3.4" in capsys.readouterr().out


def test_steam_status(monkeypatch: pytest.MonkeyPatch, capsys: Any) -> None:
    steam = MagicMock()
    steam.is_steam_running.return_value = True
    monkeypatch.setattr(steam_mod, "run_async", lambda factory: factory())
    monkeypatch.setattr(
        cli_main,
        "create_cli_context",
        lambda: _ctx({"steam_integration_service": steam}),
    )

    assert main(["steam", "status"]) == 0
    assert "running" in capsys.readouterr().out
