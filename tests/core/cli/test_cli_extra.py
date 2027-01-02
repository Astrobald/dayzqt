"""Tests for the extended CLI commands (a2s, filters, ownership, deps)."""

from __future__ import annotations

import argparse
import json
from typing import Any
from unittest.mock import MagicMock

import pytest

import core.cli.main as cli_main
from core.cli import favorite_prompt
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
    filter_service = MagicMock()
    filter_service.filter_servers.return_value = []
    monkeypatch.setattr(
        cli_main,
        "create_cli_context",
        lambda: _ctx(
            {"server_source": source, "server_filter_service": filter_service}
        ),
    )

    assert main(["servers", "list", "--refresh", "--filter", "map=Chernarus"]) == 0
    source.get_servers_paginated.assert_called_once_with(
        filters={"map": "Chernarus"}, force_refresh=True
    )


def test_steam_verify_ownership(monkeypatch: pytest.MonkeyPatch, capsys: Any) -> None:
    from core.types.ownership_status import OwnershipStatus

    verifier = MagicMock()
    verifier.verify_dayz_ownership.return_value = OwnershipStatus.OWNED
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


def test_steam_verify_ownership_uses_configured_id(
    monkeypatch: pytest.MonkeyPatch, capsys: Any
) -> None:
    from core.types.ownership_status import OwnershipStatus

    prefs = MagicMock()
    prefs.get.side_effect = lambda key, default="": (
        "76561198000000000" if key == "USER_STEAM_ID" else default
    )
    verifier = MagicMock()
    verifier.verify_dayz_ownership.return_value = OwnershipStatus.OWNED
    monkeypatch.setattr(steam_mod, "run_async", lambda factory: factory())
    monkeypatch.setattr(
        cli_main,
        "create_cli_context",
        lambda: _ctx(
            {"steam_ownership_verifier": verifier, "preferences_controller": prefs}
        ),
    )

    assert main(["steam", "verify-ownership"]) == 0
    verifier.verify_dayz_ownership.assert_called_once_with("76561198000000000")


def test_steam_launch_options_non_string_path_pref(
    monkeypatch: pytest.MonkeyPatch, capsys: Any
) -> None:
    prefs = MagicMock()
    prefs.get.return_value = 123
    service = MagicMock()
    service.read_launch_options.return_value = "-novsync"
    ctx = _ctx(
        {"preferences_controller": prefs, "steam_launch_options_service": service}
    )
    monkeypatch.setattr(cli_main, "create_cli_context", lambda: ctx)

    assert main(["steam", "launch-options", "get"]) == 0
    assert "-novsync" in capsys.readouterr().out


def test_servers_list_output_unwritable_path(
    monkeypatch: pytest.MonkeyPatch, capsys: Any
) -> None:
    source = MagicMock()
    source.get_servers_paginated.return_value = iter(
        [[{"name": "srv", "ip": "1.1.1.1", "port": 2302}]]
    )
    monkeypatch.setattr(
        cli_main, "create_cli_context", lambda: _ctx({"server_source": source})
    )

    assert main(["servers", "list", "--output", "/nonexistent-dir-xyz/out.csv"]) == 1
    assert "could not open output" in capsys.readouterr().err


def test_servers_a2s_port_range_validated() -> None:
    import argparse

    assert servers_mod._port("2302") == 2302
    with pytest.raises(argparse.ArgumentTypeError):
        servers_mod._port("99999")
    with pytest.raises(argparse.ArgumentTypeError):
        servers_mod._port("0")


def test_favorite_prompt_manager_attribute_error_does_not_abort(
    monkeypatch: pytest.MonkeyPatch, capsys: Any
) -> None:
    manager = MagicMock()
    manager.is_favorite.return_value = False
    manager.add_favorite_server.side_effect = AttributeError("name is None")
    ctx = _ctx({"server_manager_service": manager})

    # Must not raise: the prompt contract is "never abort the launch".
    favorite_prompt.maybe_prompt_add_favorite(
        ctx, {"ip": "1.2.3.4", "port": 2302, "name": "Srv"}, force=True
    )


def test_steam_launch_options_get_failure_is_error(
    monkeypatch: pytest.MonkeyPatch, capsys: Any
) -> None:
    prefs = MagicMock()
    prefs.get.return_value = "/tmp/steam"
    service = MagicMock()
    service.read_launch_options.return_value = None
    ctx = _ctx(
        {"preferences_controller": prefs, "steam_launch_options_service": service}
    )
    monkeypatch.setattr(steam_mod, "run_async", lambda factory: factory())
    monkeypatch.setattr(cli_main, "create_cli_context", lambda: ctx)

    assert main(["steam", "launch-options", "get"]) == 1
    assert capsys.readouterr().out == ""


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


def test_sort_rows_missing_values_last_on_desc() -> None:
    """``None`` values stay last whatever the sort direction."""
    rows: list[dict[str, Any]] = [
        {"name": "B"},
        {"name": None},
        {"name": "A"},
        {"name": "C"},
    ]

    asc = servers_mod._sort_rows(rows, [("name", False)])
    assert [r["name"] for r in asc] == ["A", "B", "C", None]

    desc = servers_mod._sort_rows(rows, [("name", True)])
    assert [r["name"] for r in desc] == ["C", "B", "A", None]


def test_servers_list_rejects_conflicting_flags(
    monkeypatch: pytest.MonkeyPatch, capsys: Any
) -> None:
    source = MagicMock()
    monkeypatch.setattr(
        cli_main,
        "create_cli_context",
        lambda: _ctx({"server_source": source}),
    )

    assert main(["servers", "list", "--modded", "--vanilla"]) == 1
    assert "mutually exclusive" in capsys.readouterr().err
    source.get_servers_paginated.assert_not_called()

    assert main(["servers", "list", "--online-only", "--empty"]) == 1
    assert "mutually exclusive" in capsys.readouterr().err
    source.get_servers_paginated.assert_not_called()


def test_servers_list_json_honors_columns(
    monkeypatch: pytest.MonkeyPatch, capsys: Any
) -> None:
    source = MagicMock()
    source.get_servers_paginated.return_value = iter(
        [[{"name": "srv", "ip": "1.2.3.4", "port": 2302, "players": 5}]]
    )
    monkeypatch.setattr(
        cli_main,
        "create_cli_context",
        lambda: _ctx({"server_source": source}),
    )

    assert main(["servers", "list", "--format", "json", "--columns", "name,ip"]) == 0
    out = capsys.readouterr().out
    # L'en-tête de pagination précède le JSON : on parse à partir du '['
    data = json.loads(out[out.index("[") :])
    assert data == [{"name": "srv", "ip": "1.2.3.4"}]


def test_servers_list_output_sends_header_to_stderr(
    monkeypatch: pytest.MonkeyPatch, capsys: Any, tmp_path: Any
) -> None:
    source = MagicMock()
    source.get_servers_paginated.return_value = iter(
        [[{"name": "srv", "ip": "1.2.3.4", "port": 2302, "players": 5}]]
    )
    monkeypatch.setattr(
        cli_main,
        "create_cli_context",
        lambda: _ctx({"server_source": source}),
    )

    out_file = tmp_path / "servers.csv"
    assert main(["servers", "list", "--output", str(out_file)]) == 0

    captured = capsys.readouterr()
    assert captured.out == ""
    assert "Page 1 of 1" in captured.err
    assert "srv" in out_file.read_text(encoding="utf-8")


def _fake_stdin(is_tty: bool) -> Any:
    stdin = MagicMock()
    stdin.isatty.return_value = is_tty
    return stdin


def test_favorite_prompt_force_adds_without_asking(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    manager = MagicMock()
    manager.is_favorite.return_value = False
    manager.add_favorite_server.return_value = True
    ctx = _ctx({"server_manager_service": manager})

    favorite_prompt.maybe_prompt_add_favorite(
        ctx, {"ip": "1.2.3.4", "port": 2302, "name": "Srv"}, force=True
    )
    manager.add_favorite_server.assert_called_once()


def test_favorite_prompt_yes_on_tty_adds(
    monkeypatch: pytest.MonkeyPatch, capsys: Any
) -> None:
    manager = MagicMock()
    manager.is_favorite.return_value = False
    manager.add_favorite_server.return_value = True
    ctx = _ctx({"server_manager_service": manager})

    monkeypatch.setattr("sys.stdin", _fake_stdin(True))
    monkeypatch.setattr("builtins.input", lambda prompt="": "y")
    favorite_prompt.maybe_prompt_add_favorite(
        ctx, {"ip": "1.2.3.4", "port": 2302, "name": "Srv"}
    )
    manager.add_favorite_server.assert_called_once()
    assert "favorites" in capsys.readouterr().out


def test_favorite_prompt_no_on_tty_skips(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    manager = MagicMock()
    manager.is_favorite.return_value = False
    ctx = _ctx({"server_manager_service": manager})

    monkeypatch.setattr("sys.stdin", _fake_stdin(True))
    monkeypatch.setattr("builtins.input", lambda prompt="": "n")
    favorite_prompt.maybe_prompt_add_favorite(
        ctx, {"ip": "1.2.3.4", "port": 2302, "name": "Srv"}
    )
    manager.add_favorite_server.assert_not_called()


def test_favorite_prompt_skips_when_not_tty(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    manager = MagicMock()
    manager.is_favorite.return_value = False
    ctx = _ctx({"server_manager_service": manager})

    def _fail_input(prompt: str = "") -> str:
        raise AssertionError("input() must not be called off-TTY")

    monkeypatch.setattr("sys.stdin", _fake_stdin(False))
    monkeypatch.setattr("builtins.input", _fail_input)
    favorite_prompt.maybe_prompt_add_favorite(
        ctx, {"ip": "1.2.3.4", "port": 2302, "name": "Srv"}
    )
    manager.add_favorite_server.assert_not_called()


def test_favorite_prompt_skips_existing_favorite() -> None:
    manager = MagicMock()
    manager.is_favorite.return_value = True
    ctx = _ctx({"server_manager_service": manager})

    favorite_prompt.maybe_prompt_add_favorite(
        ctx, {"ip": "1.2.3.4", "port": 2302, "name": "Srv"}, force=True
    )
    manager.add_favorite_server.assert_not_called()


def test_favorite_prompt_keyboard_interrupt_propagates(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    manager = MagicMock()
    manager.is_favorite.return_value = False
    ctx = _ctx({"server_manager_service": manager})

    def _interrupt(prompt: str = "") -> str:
        raise KeyboardInterrupt

    monkeypatch.setattr("sys.stdin", _fake_stdin(True))
    monkeypatch.setattr("builtins.input", _interrupt)
    with pytest.raises(KeyboardInterrupt):
        favorite_prompt.maybe_prompt_add_favorite(
            ctx, {"ip": "1.2.3.4", "port": 2302, "name": "Srv"}
        )
    manager.add_favorite_server.assert_not_called()


def test_launch_add_favorite_flag(monkeypatch: pytest.MonkeyPatch, capsys: Any) -> None:
    manager = MagicMock()
    manager.is_favorite.return_value = False
    manager.add_favorite_server.return_value = True
    controller = MagicMock()
    controller.find_server_by_ip_port.return_value = {
        "ip": "1.2.3.4",
        "port": 2302,
        "name": "Srv",
    }
    controller.launch_game.return_value = MagicMock(success=True, message="ok")
    services = {
        "server_manager_service": manager,
        "launcher_controller": controller,
        "server_source": MagicMock(),
    }
    ctx = _ctx(services)
    ctx.has_service.side_effect = lambda name: name in services
    monkeypatch.setattr(cli_main, "create_cli_context", lambda: ctx)
    monkeypatch.setattr(servers_mod, "run_async", lambda factory: factory())

    assert main(["launch", "1.2.3.4:2302", "--add-favorite"]) == 0
    manager.add_favorite_server.assert_called_once()


def test_launch_yes_skips_prompt(monkeypatch: pytest.MonkeyPatch, capsys: Any) -> None:
    manager = MagicMock()
    manager.is_favorite.return_value = False
    manager.add_favorite_server.return_value = True
    controller = MagicMock()
    controller.find_server_by_ip_port.return_value = {
        "ip": "1.2.3.4",
        "port": 2302,
        "name": "Srv",
    }
    controller.launch_game.return_value = MagicMock(success=True, message="ok")
    services = {
        "server_manager_service": manager,
        "launcher_controller": controller,
        "server_source": MagicMock(),
    }
    ctx = _ctx(services)
    ctx.has_service.side_effect = lambda name: name in services
    monkeypatch.setattr(cli_main, "create_cli_context", lambda: ctx)
    monkeypatch.setattr(servers_mod, "run_async", lambda factory: factory())

    assert main(["launch", "1.2.3.4:2302", "-y"]) == 0
    manager.add_favorite_server.assert_called_once()


def test_servers_connect_yes_skips_prompt(
    monkeypatch: pytest.MonkeyPatch, capsys: Any
) -> None:
    manager = MagicMock()
    manager.is_favorite.return_value = False
    manager.add_favorite_server.return_value = True
    source = MagicMock()
    controller = MagicMock()
    controller.find_server_by_id.return_value = {
        "ip": "1.2.3.4",
        "port": 2302,
        "name": "Srv",
    }
    controller.launch_game.return_value = MagicMock(success=True, message="ok")
    services = {
        "server_manager_service": manager,
        "server_source": source,
        "launcher_controller": controller,
    }
    ctx = _ctx(services)
    ctx.has_service.side_effect = lambda name: name in services
    monkeypatch.setattr(cli_main, "create_cli_context", lambda: ctx)
    monkeypatch.setattr(servers_mod, "run_async", lambda factory: factory())

    assert main(["servers", "connect", "srv1", "-y"]) == 0
    manager.add_favorite_server.assert_called_once()


def test_print_csv_without_header(capsys: Any) -> None:
    from core.cli import render

    render.print_csv([{"a": 1, "b": "x"}], ["a", "b"], header=False)
    assert capsys.readouterr().out == "1,x\n"


def test_favorites_remove_missing_id_is_error(
    monkeypatch: pytest.MonkeyPatch, capsys: Any
) -> None:
    manager = MagicMock()
    manager.get_favorite_server_by_canonical_id.return_value = None
    monkeypatch.setattr(
        cli_main,
        "create_cli_context",
        lambda: _ctx({"server_manager_service": manager}),
    )

    assert main(["favorites", "remove", "1.2.3.4:2302"]) == 1
    manager.remove_favorite_server_by_id.assert_not_called()
    assert "not found" in capsys.readouterr().err


def test_favorites_remove_existing_id(
    monkeypatch: pytest.MonkeyPatch, capsys: Any
) -> None:
    manager = MagicMock()
    manager.get_favorite_server_by_canonical_id.return_value = {"ip": "1.2.3.4"}
    monkeypatch.setattr(
        cli_main,
        "create_cli_context",
        lambda: _ctx({"server_manager_service": manager}),
    )

    assert main(["favorites", "remove", "1.2.3.4:2302"]) == 0
    manager.remove_favorite_server_by_id.assert_called_once_with("1.2.3.4:2302")
    assert "removed" in capsys.readouterr().out


def test_favorites_remove_store_failure_is_error(
    monkeypatch: pytest.MonkeyPatch, capsys: Any
) -> None:
    manager = MagicMock()
    manager.get_favorite_server_by_canonical_id.return_value = {"ip": "1.2.3.4"}
    manager.remove_favorite_server_by_id.return_value = False
    monkeypatch.setattr(
        cli_main,
        "create_cli_context",
        lambda: _ctx({"server_manager_service": manager}),
    )

    assert main(["favorites", "remove", "1.2.3.4:2302"]) == 1
    assert "failed to remove" in capsys.readouterr().err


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


def test_paint_no_color_when_not_tty(capsys: Any) -> None:
    from core.cli import render

    assert render.paint("text", render.YELLOW) == "text"


def test_paint_wraps_when_tty(monkeypatch: pytest.MonkeyPatch) -> None:
    from io import StringIO

    from core.cli import render

    monkeypatch.delenv("NO_COLOR", raising=False)
    tty = StringIO()
    tty.isatty = lambda: True  # type: ignore[method-assign]
    assert render.paint("text", render.YELLOW, file=tty) == (
        f"{render.YELLOW}text{render.RESET}"
    )


def test_paint_stream_without_isatty() -> None:
    """A file-like without isatty() gets plain text instead of a crash."""
    from core.cli import render

    assert render.paint("text", render.YELLOW, file=object()) == "text"  # type: ignore[arg-type]


def test_paint_disabled_by_no_color_env(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from io import StringIO

    from core.cli import render

    monkeypatch.setenv("NO_COLOR", "1")
    tty = StringIO()
    tty.isatty = lambda: True  # type: ignore[method-assign]
    assert render.paint("text", render.YELLOW, file=tty) == "text"


def test_print_table_json_projects_columns(capsys: Any) -> None:
    from core.cli import render

    render.set_json(True)
    try:
        render.print_table(
            [{"name": "srv", "ip": "1.1.1.1", "secret": "x"}],
            ["name", "ip"],
        )
        data = json.loads(capsys.readouterr().out)
        assert data == [{"name": "srv", "ip": "1.1.1.1"}]
    finally:
        render.set_json(False)


def test_print_table_ansi_aware_widths(capsys: Any) -> None:
    from core.cli import render

    render.print_table(
        [
            {"key": f"NAME{render.YELLOW}*{render.RESET}", "value": "x"},
            {"key": "LONGER_KEY", "value": "y"},
        ],
        ["key", "value"],
    )
    out = capsys.readouterr().out
    lines = out.strip().splitlines()
    assert lines[1].startswith("-")
    assert "LONGER_KEY" in lines[3]


def test_servers_list_table_default_columns(
    monkeypatch: pytest.MonkeyPatch, capsys: Any
) -> None:
    source = MagicMock()
    source.get_servers_paginated.return_value = iter(
        [
            [
                {
                    "name": "srv",
                    "ip": "1.2.3.4",
                    "port": 2302,
                    "players": 5,
                    "maxPlayers": 20,
                    "id": "steam_1.2.3.4_2302",
                }
            ]
        ]
    )
    monkeypatch.setattr(
        cli_main,
        "create_cli_context",
        lambda: _ctx({"server_source": source}),
    )

    assert main(["servers", "list"]) == 0
    out = capsys.readouterr().out
    header = out.splitlines()[1]
    assert "address" in header
    assert "maxPlayers" not in header
    assert "1.2.3.4:2302" in out
    assert "5/20" in out


def test_servers_list_json_keeps_all_columns_by_default(
    monkeypatch: pytest.MonkeyPatch, capsys: Any
) -> None:
    source = MagicMock()
    source.get_servers_paginated.return_value = iter(
        [[{"name": "srv", "ip": "1.2.3.4", "port": 2302, "players": 5}]]
    )
    monkeypatch.setattr(
        cli_main,
        "create_cli_context",
        lambda: _ctx({"server_source": source}),
    )

    assert main(["servers", "list", "--format", "json"]) == 0
    out = capsys.readouterr().out
    data = json.loads(out[out.index("[") :])
    assert set(data[0]) == {
        "rank",
        "name",
        "address",
        "ip",
        "port",
        "players",
        "maxPlayers",
        "id",
    }
    assert data[0]["players"] == 5


def test_servers_connect_by_rank(monkeypatch: pytest.MonkeyPatch, capsys: Any) -> None:
    manager = MagicMock()
    manager.is_favorite.return_value = False
    manager.add_favorite_server.return_value = True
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
    services = {
        "server_manager_service": manager,
        "server_source": source,
        "launcher_controller": controller,
    }
    ctx = _ctx(services)
    ctx.has_service.side_effect = lambda name: name in services
    monkeypatch.setattr(cli_main, "create_cli_context", lambda: ctx)
    monkeypatch.setattr(servers_mod, "run_async", lambda factory: factory())

    assert main(["servers", "connect", "2", "-y"]) == 0
    sent = controller.launch_game.call_args[0][0]
    assert sent["name"] == "second"


def test_servers_stats_unknown_is_not_vanilla(
    monkeypatch: pytest.MonkeyPatch, capsys: Any
) -> None:
    """is_modded=None/absent counts as unknown, not vanilla."""
    source = MagicMock()
    source.get_servers_paginated.return_value = iter(
        [
            [
                {"name": "a", "players": 1, "is_modded": True},
                {"name": "b", "players": 2, "is_modded": False},
                {"name": "c", "players": 3, "is_modded": None},
                {"name": "d", "players": 4},
            ]
        ]
    )
    monkeypatch.setattr(
        cli_main,
        "create_cli_context",
        lambda: _ctx({"server_source": source}),
    )

    assert main(["servers", "stats"]) == 0
    out = capsys.readouterr().out
    assert "Modded: 1" in out
    assert "Vanilla: 1" in out
    assert "Unknown: 2" in out


def test_parse_columns_empty_and_duplicates() -> None:
    with pytest.raises(ValueError, match="no columns"):
        servers_mod._parse_columns(",")
    assert servers_mod._parse_columns("name,name,ip") == ["name", "ip"]


def test_to_dict_copies_source_dict() -> None:
    """Annotating a returned row must not mutate the source-owned dict."""
    source_row = {"name": "srv"}
    row = servers_mod._to_dict(source_row)
    row["rank"] = 1
    assert "rank" not in source_row


def test_servers_connect_json_keeps_stdout_parseable(
    monkeypatch: pytest.MonkeyPatch, capsys: Any
) -> None:
    """Under --json, progress goes to stderr and stdout is pure JSON."""
    from core.cli import render

    manager = MagicMock()
    manager.is_favorite.return_value = False
    a2s = MagicMock()
    a2s.get_full_server_data.return_value = ([], None, None)
    source = MagicMock()
    source.get_servers_paginated.return_value = iter(
        [[{"name": "srv", "ip": "1.1.1.1", "port": 2302, "players": 5}]]
    )
    controller = MagicMock()

    def _launch(server_data: Any, **kwargs: Any) -> Any:
        kwargs["progress_callback"]("launching", 50)
        kwargs["status_callback"]("starting")
        return MagicMock(success=True, message="ok")

    controller.launch_game.side_effect = _launch
    services = {
        "server_manager_service": manager,
        "server_source": source,
        "launcher_controller": controller,
        "a2s_query_service": a2s,
    }
    ctx = _ctx(services)
    ctx.has_service.side_effect = lambda name: name in services
    monkeypatch.setattr(cli_main, "create_cli_context", lambda: ctx)
    monkeypatch.setattr(servers_mod, "run_async", lambda factory: factory())

    try:
        assert main(["--json", "servers", "connect", "1", "-y"]) == 0
        captured = capsys.readouterr()
        data = json.loads(captured.out)
        assert data == {"success": True, "message": "ok"}
        assert "launching" in captured.err
        assert "starting" in captured.err
    finally:
        render.set_json(False)


def test_parse_filters_typed_keys() -> None:
    parsed = servers_mod._parse_filters(
        ["mod_filter=123456", "min_players=10", "is_modded=true", "map=2302"]
    )
    assert parsed == {
        "mod_filter": "123456",
        "min_players": 10,
        "is_modded": True,
        "map": "2302",
    }


def test_parse_filters_unknown_key_rejected() -> None:
    with pytest.raises(ValueError, match="unknown filter key"):
        servers_mod._parse_filters(["mp=Chernarus"])


def test_shortcut_filters_online_only_keeps_threshold() -> None:
    import argparse

    args = argparse.Namespace(
        map=None,
        country=None,
        min_players=10,
        max_players=None,
        search=" militia ",
        favorites_only=False,
        modded=False,
        vanilla=False,
        online_only=True,
        empty=False,
    )
    shortcuts = servers_mod._build_shortcut_filters(args)
    assert shortcuts["min_players"] == 10
    assert shortcuts["search_text"] == "militia"


def test_sort_criteria_missing_order_defaults_desc_each() -> None:
    criteria = servers_mod._parse_sort_criteria(["players", "name"], ["asc"])
    assert criteria == [("players", False), ("name", True)]


def test_servers_list_limit_must_be_positive() -> None:
    with pytest.raises(argparse.ArgumentTypeError):
        servers_mod._positive_int("0")


def test_servers_list_empty_shows_only_zero_player_servers(
    monkeypatch: pytest.MonkeyPatch, capsys: Any
) -> None:
    source = MagicMock()
    source.get_servers_paginated.return_value = iter(
        [
            [
                {"name": "empty-one", "ip": "1.1.1.1", "port": 2302, "players": 0},
                {"name": "busy-one", "ip": "2.2.2.2", "port": 2302, "players": 9},
            ]
        ]
    )
    monkeypatch.setattr(
        cli_main, "create_cli_context", lambda: _ctx({"server_source": source})
    )

    assert main(["servers", "list", "--empty"]) == 0
    out = capsys.readouterr().out
    assert "empty-one" in out
    assert "busy-one" not in out


def test_servers_list_global_json_is_parseable(
    monkeypatch: pytest.MonkeyPatch, capsys: Any
) -> None:
    source = MagicMock()
    source.get_servers_paginated.return_value = iter(
        [
            [
                {
                    "name": "srv",
                    "ip": "1.1.1.1",
                    "port": 2302,
                    "players": 5,
                    "maxPlayers": 40,
                    "id": "abc",
                }
            ]
        ]
    )
    monkeypatch.setattr(
        cli_main, "create_cli_context", lambda: _ctx({"server_source": source})
    )

    assert main(["--json", "servers", "list"]) == 0
    data = json.loads(capsys.readouterr().out)
    assert data[0]["players"] == 5
    assert data[0]["id"] == "abc"


def test_servers_connect_enriches_missing_mods(
    monkeypatch: pytest.MonkeyPatch, capsys: Any
) -> None:
    source = MagicMock()
    controller = MagicMock()
    controller.find_server_by_id.return_value = {
        "name": "srv",
        "ip": "1.2.3.4",
        "port": 2302,
    }
    controller.launch_game.return_value = MagicMock(success=True, message="ok")
    a2s = MagicMock()
    a2s.get_full_server_data.return_value = (
        [MagicMock(workshop_id=777)],
        None,
        "A2S",
    )
    services = {
        "server_source": source,
        "launcher_controller": controller,
        "a2s_query_service": a2s,
    }
    ctx = _ctx(services)
    ctx.has_service.side_effect = lambda name: name in services
    monkeypatch.setattr(cli_main, "create_cli_context", lambda: ctx)
    monkeypatch.setattr(servers_mod, "run_async", lambda factory: factory())

    assert main(["servers", "connect", "srv1", "-y"]) == 0
    sent = controller.launch_game.call_args[0][0]
    assert sent["details"]["modIds"] == ["777"]


def test_steam_path_ignores_detection_failure() -> None:
    prefs = MagicMock()
    prefs.get.return_value = ""
    service = MagicMock()
    service.find_steam_path.side_effect = OSError("no steam")
    ctx = _ctx({"preferences_controller": prefs, "steam_integration_service": service})

    assert steam_mod._steam_path(ctx) is None


def test_steam_path_unexpected_error_propagates() -> None:
    prefs = MagicMock()
    prefs.get.return_value = ""
    service = MagicMock()
    service.find_steam_path.side_effect = LookupError("bug")
    ctx = _ctx({"preferences_controller": prefs, "steam_integration_service": service})

    with pytest.raises(LookupError):
        steam_mod._steam_path(ctx)
