"""Tests for the asynchronous CLI commands (launch, servers, steam)."""

from __future__ import annotations

from typing import Any
from unittest.mock import MagicMock

import pytest

import core.cli.main as cli_main
from core.cli.async_util import run as run_async
from core.cli.commands import servers as servers_mod
from core.cli.commands import steam as steam_mod
from core.cli.main import main


def _ctx(services: dict[str, Any]) -> MagicMock:
    ctx = MagicMock()
    ctx.get_service_names.return_value = list(services)
    ctx.get.side_effect = lambda name: services[name]
    ctx.has_service.side_effect = lambda name: name in services
    ctx.get_initialized.side_effect = lambda name: services.get(name)
    return ctx


def test_run_async_rejected_on_loop_thread() -> None:
    import asyncio

    async def _call_from_loop() -> None:
        async def _coro() -> int:
            return 1

        run_async(lambda: _coro())

    with pytest.raises(RuntimeError, match="event loop thread"):
        asyncio.run(_call_from_loop())


def test_launch_success(monkeypatch: pytest.MonkeyPatch, capsys: Any) -> None:
    controller = MagicMock()
    controller.find_server_by_id.return_value = {"name": "srv"}
    result = MagicMock(success=True, message="launched")
    controller.launch_game.return_value = result
    monkeypatch.setattr(servers_mod, "run_async", lambda factory: factory())
    monkeypatch.setattr(
        cli_main,
        "create_cli_context",
        lambda: _ctx(
            {
                "launcher_controller": controller,
                "server_source": MagicMock(),
            }
        ),
    )

    assert main(["launch", "srv1"]) == 0
    controller.launch_game.assert_called_once()


def test_launch_enriches_mods_via_a2s(
    monkeypatch: pytest.MonkeyPatch, capsys: Any
) -> None:
    controller = MagicMock()
    controller.find_server_by_ip_port.return_value = {
        "name": "srv",
        "ip": "1.2.3.4",
        "port": 2302,
    }
    controller.launch_game.return_value = MagicMock(success=True, message="ok")
    mod = MagicMock(workshop_id=12345)
    a2s = MagicMock()
    a2s.get_full_server_data.return_value = ([mod], None, "A2S")
    monkeypatch.setattr(servers_mod, "run_async", lambda factory: factory())
    monkeypatch.setattr(
        cli_main,
        "create_cli_context",
        lambda: _ctx(
            {
                "launcher_controller": controller,
                "server_source": MagicMock(),
                "a2s_query_service": a2s,
            }
        ),
    )

    assert main(["launch", "1.2.3.4:2302"]) == 0
    sent = controller.launch_game.call_args[0][0]
    assert sent["details"]["modIds"] == ["12345"]
    assert sent["mods"] == ["12345"]


def test_launch_enrichment_does_not_pollute_shared_record(
    monkeypatch: pytest.MonkeyPatch, capsys: Any
) -> None:
    shared = {
        "name": "srv",
        "ip": "1.2.3.4",
        "port": 2302,
        "details": {"existing": True},
    }
    controller = MagicMock()
    controller.find_server_by_ip_port.return_value = shared
    controller.launch_game.return_value = MagicMock(success=True, message="ok")
    mod = MagicMock(workshop_id=12345)
    a2s = MagicMock()
    a2s.get_full_server_data.return_value = ([mod], None, "A2S")
    monkeypatch.setattr(servers_mod, "run_async", lambda factory: factory())
    monkeypatch.setattr(
        cli_main,
        "create_cli_context",
        lambda: _ctx(
            {
                "launcher_controller": controller,
                "server_source": MagicMock(),
                "a2s_query_service": a2s,
            }
        ),
    )

    assert main(["launch", "1.2.3.4:2302"]) == 0
    assert shared["details"] == {"existing": True}
    sent = controller.launch_game.call_args[0][0]
    assert sent["details"]["modIds"] == ["12345"]


def test_launch_not_found(monkeypatch: pytest.MonkeyPatch, capsys: Any) -> None:
    controller = MagicMock()
    controller.find_server_by_id.return_value = None
    monkeypatch.setattr(
        cli_main,
        "create_cli_context",
        lambda: _ctx(
            {
                "launcher_controller": controller,
                "server_source": MagicMock(),
            }
        ),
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


def test_steam_status_stopped_exits_1(
    monkeypatch: pytest.MonkeyPatch, capsys: Any
) -> None:
    steam = MagicMock()
    steam.is_steam_running.return_value = False
    monkeypatch.setattr(steam_mod, "run_async", lambda factory: factory())
    monkeypatch.setattr(
        cli_main,
        "create_cli_context",
        lambda: _ctx({"steam_integration_service": steam}),
    )

    assert main(["steam", "status"]) == 1
    assert "stopped" in capsys.readouterr().out


def test_launch_by_rank(monkeypatch: pytest.MonkeyPatch, capsys: Any) -> None:
    source = MagicMock()
    source.get_servers_paginated.return_value = iter(
        [
            [
                {"name": "top", "ip": "1.1.1.1", "port": 2302, "players": 50},
                {"name": "second", "ip": "2.2.2.2", "port": 2302, "players": 10},
            ]
        ]
    )
    controller = MagicMock()
    controller.launch_game.return_value = MagicMock(success=True, message="ok")
    monkeypatch.setattr(servers_mod, "run_async", lambda factory: factory())
    monkeypatch.setattr(
        cli_main,
        "create_cli_context",
        lambda: _ctx({"server_source": source, "launcher_controller": controller}),
    )

    assert main(["launch", "2"]) == 0
    sent = controller.launch_game.call_args[0][0]
    assert sent["name"] == "second"
    assert sent["ip"] == "2.2.2.2"


def test_launch_rank_out_of_range(monkeypatch: pytest.MonkeyPatch, capsys: Any) -> None:
    source = MagicMock()
    source.get_servers_paginated.return_value = iter(
        [[{"name": "only", "ip": "1.1.1.1", "port": 2302, "players": 5}]]
    )
    controller = MagicMock()
    controller.find_server_by_id.return_value = None
    monkeypatch.setattr(
        cli_main,
        "create_cli_context",
        lambda: _ctx({"server_source": source, "launcher_controller": controller}),
    )

    assert main(["launch", "99"]) == 1
    assert "rank 99" in capsys.readouterr().err
    controller.launch_game.assert_not_called()


def test_launch_numeric_id_fallback(
    monkeypatch: pytest.MonkeyPatch, capsys: Any
) -> None:
    source = MagicMock()
    source.get_servers_paginated.return_value = iter(
        [[{"name": "only", "ip": "1.1.1.1", "port": 2302, "players": 5}]]
    )
    controller = MagicMock()
    controller.find_server_by_id.return_value = {"name": "bm-srv", "id": "123456"}
    controller.launch_game.return_value = MagicMock(success=True, message="ok")
    monkeypatch.setattr(servers_mod, "run_async", lambda factory: factory())
    monkeypatch.setattr(
        cli_main,
        "create_cli_context",
        lambda: _ctx({"server_source": source, "launcher_controller": controller}),
    )

    assert main(["launch", "123456"]) == 0
    controller.find_server_by_id.assert_called_once_with("123456")


def test_launch_unicode_digit_is_clean_error(
    monkeypatch: pytest.MonkeyPatch, capsys: Any
) -> None:
    controller = MagicMock()
    controller.find_server_by_id.return_value = None
    monkeypatch.setattr(
        cli_main,
        "create_cli_context",
        lambda: _ctx(
            {
                "launcher_controller": controller,
                "server_source": MagicMock(),
            }
        ),
    )

    # "²".isdigit() is True but int("²") raises ValueError.
    assert main(["launch", "\u00b2"]) == 1
    controller.launch_game.assert_not_called()


def test_launch_malformed_port_is_clean_error(
    monkeypatch: pytest.MonkeyPatch, capsys: Any
) -> None:
    controller = MagicMock()
    monkeypatch.setattr(
        cli_main,
        "create_cli_context",
        lambda: _ctx(
            {
                "launcher_controller": controller,
                "server_source": MagicMock(),
            }
        ),
    )

    assert main(["launch", "1.2.3.4:abc"]) == 1
    controller.launch_game.assert_not_called()
