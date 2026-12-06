"""Tests for the extended CLI commands (a2s, filters, ownership, deps)."""

from __future__ import annotations

from typing import Any
from unittest.mock import MagicMock

import pytest

import core.cli.main as cli_main
from core.cli.commands import mods as mods_mod
from core.cli.commands import servers as servers_mod
from core.cli.commands import steam as steam_mod
from core.cli.main import main


def _ctx(services: dict[str, Any]) -> MagicMock:
    ctx = MagicMock()
    ctx.get_service_names.return_value = list(services)
    ctx.get.side_effect = lambda name: services[name]
    return ctx


def test_servers_a2s(monkeypatch: pytest.MonkeyPatch, capsys: Any) -> None:
    a2s = MagicMock()
    a2s.get_server_info_async.return_value = {"ip": "1.2.3.4", "port": 2302}
    monkeypatch.setattr(servers_mod, "run_async", lambda factory: factory())
    monkeypatch.setattr(
        cli_main,
        "create_cli_context",
        lambda: _ctx({"a2s_query_service": a2s, "server_source": MagicMock()}),
    )

    assert main(["servers", "a2s", "1.2.3.4", "2302"]) == 0
    a2s.get_server_info_async.assert_called_once_with("1.2.3.4", 2302)


def test_servers_list_refresh_filter(
    monkeypatch: pytest.MonkeyPatch, capsys: Any
) -> None:
    source = MagicMock()
    source.get_servers_paginated.return_value = iter([])
    monkeypatch.setattr(
        cli_main, "create_cli_context", lambda: _ctx({"server_source": source})
    )

    assert main(["servers", "list", "--refresh", "--filter", "map=Chernarus"]) == 0
    source.get_servers_paginated.assert_called_once_with(
        filters={"map": "Chernarus"}, force_refresh=True
    )


def test_steam_verify_ownership(monkeypatch: pytest.MonkeyPatch, capsys: Any) -> None:
    verifier = MagicMock()
    verifier.verify_dayz_ownership.return_value = "OWNED"
    monkeypatch.setattr(steam_mod, "run_async", lambda factory: factory())
    monkeypatch.setattr(
        cli_main,
        "create_cli_context",
        lambda: _ctx({"steam_ownership_verifier": verifier}),
    )

    assert main(["steam", "verify-ownership", "76561"]) == 0
    verifier.verify_dayz_ownership.assert_called_once_with("76561")


def test_steam_launch_options(monkeypatch: pytest.MonkeyPatch, capsys: Any) -> None:
    prefs = MagicMock()
    prefs.get.return_value = "/tmp/steam"
    service = MagicMock()
    service.read_launch_options.return_value = "-novsync"
    service.write_launch_options.return_value = True
    ctx = _ctx(
        {"preferences_controller": prefs, "steam_launch_options_service": service}
    )
    monkeypatch.setattr(cli_main, "create_cli_context", lambda: ctx)

    assert main(["steam", "launch-options", "get"]) == 0
    assert "-novsync" in capsys.readouterr().out

    assert main(["steam", "launch-options", "set", "--", "-novsync"]) == 0
    service.write_launch_options.assert_called_once()


def test_mods_deps(monkeypatch: pytest.MonkeyPatch, capsys: Any) -> None:
    resolver = MagicMock()
    resolver.get_mod_dependencies.return_value = {"b", "a"}
    monkeypatch.setattr(mods_mod, "run_async", lambda factory: factory())
    monkeypatch.setattr(
        cli_main,
        "create_cli_context",
        lambda: _ctx(
            {"mod_dependency_resolver": resolver, "mod_management_facade": MagicMock()}
        ),
    )

    assert main(["mods", "deps", "123"]) == 0
    resolver.get_mod_dependencies.assert_called_once_with(["123"])
    assert "a" in capsys.readouterr().out


def test_global_json_flag(monkeypatch: pytest.MonkeyPatch, capsys: Any) -> None:
    import json

    from core.cli import render

    manager = MagicMock()
    manager.get_favorite_servers.return_value = [
        {"name": "srv", "ip": "1.2.3.4", "port": 2302}
    ]
    monkeypatch.setattr(
        cli_main,
        "create_cli_context",
        lambda: _ctx({"server_manager_service": manager}),
    )

    try:
        assert main(["--json", "favorites", "list"]) == 0
        data = json.loads(capsys.readouterr().out)
        assert data[0]["name"] == "srv"
    finally:
        render.set_json(False)
