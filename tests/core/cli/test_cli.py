"""Tests for the GUI-free CLI (``core/cli``)."""

from __future__ import annotations

from collections.abc import Callable, Iterator
from typing import Any, cast
from unittest.mock import MagicMock

import pytest

import core.cli.main as cli_main
from core.cli.main import (
    _canonical_command,
    build_parser,
    command_names,
    looks_like_cli_invocation,
    main,
)


def _make_ctx(services: dict[str, Any]) -> MagicMock:
    ctx = MagicMock()
    ctx.get_service_names.return_value = list(services)
    ctx.get.side_effect = lambda name: services[name]
    return ctx


def test_build_parser_has_expected_commands() -> None:
    parser = build_parser()
    args = parser.parse_args(["services"])
    assert args.command == "services"


def test_help_exits_zero() -> None:
    with pytest.raises(SystemExit) as exc:
        main(["--help"])
    assert exc.value.code == 0


def test_services_lists_registered(
    monkeypatch: pytest.MonkeyPatch, capsys: Any
) -> None:
    ctx = _make_ctx({})
    monkeypatch.setattr(cli_main, "create_cli_context", lambda: ctx)
    assert main(["services"]) == 0
    assert "(no" not in capsys.readouterr().out


def test_services_json_output(monkeypatch: pytest.MonkeyPatch, capsys: Any) -> None:
    import json

    from core.cli import render

    ctx = _make_ctx({})
    ctx.get_service_names.return_value = ["b", "a"]
    monkeypatch.setattr(cli_main, "create_cli_context", lambda: ctx)
    try:
        assert main(["--json", "services"]) == 0
        assert json.loads(capsys.readouterr().out) == ["a", "b"]
    finally:
        render.set_json(False)


def test_config_set_then_get(monkeypatch: pytest.MonkeyPatch, capsys: Any) -> None:
    prefs = MagicMock()
    prefs.get.return_value = "value"
    prefs.get_config.return_value = {"KEY": "value"}
    ctx = _make_ctx({"preferences_controller": prefs})
    monkeypatch.setattr(cli_main, "create_cli_context", lambda: ctx)

    assert main(["config", "set", "KEY", "value"]) == 0
    prefs.set.assert_called_once_with("KEY", "value")
    prefs.save_config.assert_called_once()

    assert main(["config", "get", "KEY"]) == 0
    prefs.get.assert_called_once_with("KEY")


def test_config_get_absent_key_exits_1(
    monkeypatch: pytest.MonkeyPatch, capsys: Any
) -> None:
    prefs = MagicMock()
    prefs.get_config.return_value = {}
    ctx = _make_ctx({"preferences_controller": prefs})
    monkeypatch.setattr(cli_main, "create_cli_context", lambda: ctx)

    assert main(["config", "get", "NOPE"]) == 1
    assert "NOPE" in capsys.readouterr().err


def test_config_get_lowercase_key(monkeypatch: pytest.MonkeyPatch, capsys: Any) -> None:
    prefs = MagicMock()
    prefs.get.return_value = "value"
    prefs.get_config.return_value = {"KEY": "value"}
    ctx = _make_ctx({"preferences_controller": prefs})
    monkeypatch.setattr(cli_main, "create_cli_context", lambda: ctx)

    assert main(["config", "get", "key"]) == 0


def test_config_set_coerces_int(monkeypatch: pytest.MonkeyPatch, capsys: Any) -> None:
    prefs = MagicMock()
    ctx = _make_ctx({"preferences_controller": prefs})
    monkeypatch.setattr(cli_main, "create_cli_context", lambda: ctx)

    assert main(["config", "set", "volume", "80"]) == 0
    prefs.set.assert_called_once_with("volume", 80)


def test_favorites_add(monkeypatch: pytest.MonkeyPatch, capsys: Any) -> None:
    manager = MagicMock()
    manager.add_favorite_server.return_value = True
    ctx = _make_ctx({"server_manager_service": manager})
    monkeypatch.setattr(cli_main, "create_cli_context", lambda: ctx)

    assert main(["favorites", "add", "1.2.3.4", "2302", "--name", "srv"]) == 0
    manager.add_favorite_server.assert_called_once_with(
        {"ip": "1.2.3.4", "port": 2302, "name": "srv"}
    )


def test_services_initialized_filters(
    monkeypatch: pytest.MonkeyPatch, capsys: Any
) -> None:
    ctx = _make_ctx({})
    ctx.get_service_names.return_value = ["a", "b"]
    ctx.get_initialized.side_effect = lambda name: None if name == "b" else object()
    monkeypatch.setattr(cli_main, "create_cli_context", lambda: ctx)

    assert main(["services", "--initialized"]) == 0
    out = capsys.readouterr().out
    assert "a" in out and "b" not in out


def test_cache_clear(monkeypatch: pytest.MonkeyPatch, capsys: Any) -> None:
    manager = MagicMock()
    mods_cache = MagicMock()
    ctx = _make_ctx(
        {"cache_manager_service": manager, "mods_cache_service": mods_cache}
    )
    monkeypatch.setattr(cli_main, "create_cli_context", lambda: ctx)

    assert main(["cache", "clear"]) == 0
    manager.clear_timestamp_cache.assert_called_once()
    mods_cache.invalidate_cache.assert_called_once_with(None)


def test_cache_clear_unknown_domain_rejected(
    monkeypatch: pytest.MonkeyPatch, capsys: Any
) -> None:
    ctx = _make_ctx(
        {"cache_manager_service": MagicMock(), "mods_cache_service": MagicMock()}
    )
    monkeypatch.setattr(cli_main, "create_cli_context", lambda: ctx)

    assert main(["cache", "clear", "--domain", "mod"]) == 1


def test_cache_clear_timestamp_failure_is_error(
    monkeypatch: pytest.MonkeyPatch, capsys: Any
) -> None:
    manager = MagicMock()
    manager.clear_timestamp_cache.return_value = False
    ctx = _make_ctx(
        {"cache_manager_service": manager, "mods_cache_service": MagicMock()}
    )
    monkeypatch.setattr(cli_main, "create_cli_context", lambda: ctx)

    assert main(["cache", "clear", "--domain", "mods"]) == 1


def test_config_set_save_failure_exits_1(
    monkeypatch: pytest.MonkeyPatch, capsys: Any
) -> None:
    prefs = MagicMock()
    prefs.save_config.return_value = False
    ctx = _make_ctx({"preferences_controller": prefs})
    monkeypatch.setattr(cli_main, "create_cli_context", lambda: ctx)

    assert main(["config", "set", "KEY", "value"]) == 1
    assert "failed to save" in capsys.readouterr().err


def test_cache_clear_invalidation_failure_is_error(
    monkeypatch: pytest.MonkeyPatch, capsys: Any
) -> None:
    mods_cache = MagicMock()
    mods_cache.invalidate_cache.return_value = False
    ctx = _make_ctx(
        {"cache_manager_service": MagicMock(), "mods_cache_service": mods_cache}
    )
    monkeypatch.setattr(cli_main, "create_cli_context", lambda: ctx)

    assert main(["cache", "clear", "--domain", "mods"]) == 1


def test_config_is_user_modified_path_and_unknown() -> None:
    from pathlib import Path

    from core.cli.commands.config import _is_user_modified

    defaults = {"STEAM_PATH": Path("/tmp/steam")}
    # Same path reloaded from JSON (str) is not a user modification.
    assert _is_user_modified("STEAM_PATH", "/tmp/steam", defaults) is False
    assert _is_user_modified("STEAM_PATH", "/other", defaults) is True
    # Unknown keys always count as user-modified, even when null.
    assert _is_user_modified("UNKNOWN_KEY", None, defaults) is True


def test_config_unset(monkeypatch: pytest.MonkeyPatch, capsys: Any) -> None:
    prefs = MagicMock()
    prefs.unset.return_value = True
    ctx = _make_ctx({"preferences_controller": prefs})
    monkeypatch.setattr(cli_main, "create_cli_context", lambda: ctx)

    assert main(["config", "unset", "KEY"]) == 0
    prefs.unset.assert_called_once_with("KEY")
    prefs.save_config.assert_called_once()


def test_config_unset_missing_key(monkeypatch: pytest.MonkeyPatch, capsys: Any) -> None:
    prefs = MagicMock()
    prefs.unset.return_value = False
    ctx = _make_ctx({"preferences_controller": prefs})
    monkeypatch.setattr(cli_main, "create_cli_context", lambda: ctx)

    assert main(["config", "unset", "KEY"]) == 1
    prefs.save_config.assert_not_called()
    assert "not set" in capsys.readouterr().err


def test_config_set_warns_on_unknown_key(
    monkeypatch: pytest.MonkeyPatch, capsys: Any
) -> None:
    prefs = MagicMock()
    ctx = _make_ctx({"preferences_controller": prefs})
    monkeypatch.setattr(cli_main, "create_cli_context", lambda: ctx)

    assert main(["config", "set", "NOT_A_REAL_KEY", "value"]) == 0
    assert "unknown preference" in capsys.readouterr().err


def test_config_list_filter(monkeypatch: pytest.MonkeyPatch, capsys: Any) -> None:
    prefs = MagicMock()
    prefs.get_config.return_value = {
        "STEAM_PATH": "/home/user/.steam",
        "STEAM_API_KEY": "abc123",
        "SERVER_PAGE_SIZE": 50,
        "SERVER_MAX_PAGES": 10,
        "USER_LATITUDE": "48.8566",
    }
    ctx = _make_ctx({"preferences_controller": prefs})
    monkeypatch.setattr(cli_main, "create_cli_context", lambda: ctx)

    assert main(["config", "list", "--filter", "steam"]) == 0
    out = capsys.readouterr().out
    import json

    data = json.loads(out)
    assert set(data.keys()) == {"STEAM_PATH", "STEAM_API_KEY"}


def test_config_list_user_only(monkeypatch: pytest.MonkeyPatch, capsys: Any) -> None:
    prefs = MagicMock()
    prefs.get_config.return_value = {
        "STEAM_PATH": "/home/user/.steam",
        "SERVER_PAGE_SIZE": 50,
    }
    ctx = _make_ctx({"preferences_controller": prefs})
    monkeypatch.setattr(cli_main, "create_cli_context", lambda: ctx)
    monkeypatch.setattr(
        "core.cli.commands.config.DefaultConfig.get_all_defaults",
        lambda: {"STEAM_PATH": "/default/steam", "SERVER_PAGE_SIZE": 25},
    )

    assert main(["config", "list", "--user-only"]) == 0
    out = capsys.readouterr().out
    import json

    data = json.loads(out)
    assert set(data.keys()) == {"STEAM_PATH", "SERVER_PAGE_SIZE"}


def test_config_list_user_only_no_diff(
    monkeypatch: pytest.MonkeyPatch, capsys: Any
) -> None:
    prefs = MagicMock()
    prefs.get_config.return_value = {
        "STEAM_PATH": "/default/steam",
        "SERVER_PAGE_SIZE": 25,
    }
    ctx = _make_ctx({"preferences_controller": prefs})
    monkeypatch.setattr(cli_main, "create_cli_context", lambda: ctx)
    monkeypatch.setattr(
        "core.cli.commands.config.DefaultConfig.get_all_defaults",
        lambda: {"STEAM_PATH": "/default/steam", "SERVER_PAGE_SIZE": 25},
    )

    assert main(["config", "list", "--user-only"]) == 0
    out = capsys.readouterr().out
    import json

    data = json.loads(out)
    assert data == {}


def test_config_list_table_format(monkeypatch: pytest.MonkeyPatch, capsys: Any) -> None:
    prefs = MagicMock()
    prefs.get_config.return_value = {
        "STEAM_PATH": "/home/user/.steam",
        "SERVER_PAGE_SIZE": 50,
    }
    ctx = _make_ctx({"preferences_controller": prefs})
    monkeypatch.setattr(cli_main, "create_cli_context", lambda: ctx)

    assert main(["config", "list", "--format", "table"]) == 0
    out = capsys.readouterr().out
    assert "STEAM_PATH" in out
    assert "SERVER_PAGE_SIZE" in out


def test_config_list_table_truncates_long_values(
    monkeypatch: pytest.MonkeyPatch, capsys: Any
) -> None:
    prefs = MagicMock()
    prefs.get_config.return_value = {
        "CUSTOM_ENV_VARS": "X" * 200,
        "SERVER_PAGE_SIZE": 50,
    }
    ctx = _make_ctx({"preferences_controller": prefs})
    monkeypatch.setattr(cli_main, "create_cli_context", lambda: ctx)

    assert main(["config", "list", "--format", "table"]) == 0
    out = capsys.readouterr().out
    assert "X" * 200 not in out
    assert "..." in out
    assert "SERVER_PAGE_SIZE" in out


def test_config_list_lines_format(monkeypatch: pytest.MonkeyPatch, capsys: Any) -> None:
    prefs = MagicMock()
    prefs.get_config.return_value = {
        "SERVER_PAGE_SIZE": 50,
        "USE_DARK_THEME": True,
        "STEAM_USERNAME": None,
        "GAME_PATH": "/games/dayz",
        "SERVER_BROWSER_SPLITTER_SIZES": [250, 664, 350],
    }
    ctx = _make_ctx({"preferences_controller": prefs})
    monkeypatch.setattr(cli_main, "create_cli_context", lambda: ctx)
    monkeypatch.setattr(
        "core.cli.commands.config.DefaultConfig.get_all_defaults",
        lambda: {
            "SERVER_PAGE_SIZE": 25,
            "USE_DARK_THEME": False,
            "STEAM_USERNAME": None,
            "GAME_PATH": "/games/dayz",
            "SERVER_BROWSER_SPLITTER_SIZES": [250, 664, 350],
        },
    )

    assert main(["config", "list", "--format", "lines"]) == 0
    out = capsys.readouterr().out
    lines = out.strip().splitlines()
    assert lines == sorted(lines)
    assert "GAME_PATH=/games/dayz" in lines
    assert "SERVER_PAGE_SIZE*=50" in lines
    assert "USE_DARK_THEME*=true" in lines
    assert "STEAM_USERNAME=null" in lines
    assert "SERVER_BROWSER_SPLITTER_SIZES=[250, 664, 350]" in lines


def test_servers_list_filter_coerces_values(
    monkeypatch: pytest.MonkeyPatch, capsys: Any
) -> None:
    source = MagicMock()
    source.get_servers_paginated.return_value = iter([])
    filter_service = MagicMock()
    filter_service.filter_servers.return_value = []
    ctx = _make_ctx({"server_source": source, "server_filter_service": filter_service})
    monkeypatch.setattr(cli_main, "create_cli_context", lambda: ctx)

    assert (
        main(
            [
                "servers",
                "list",
                "--filter",
                "min_players=10",
                "--filter",
                "favorites_only=true",
            ]
        )
        == 0
    )
    source.get_servers_paginated.assert_called_once_with(
        filters={"min_players": 10, "favorites_only": True},
        force_refresh=False,
    )
    filter_service.filter_servers.assert_called_once_with(
        [], {"min_players": 10, "favorites_only": True}
    )


def test_servers_list_all_filters_passed_to_service(
    monkeypatch: pytest.MonkeyPatch, capsys: Any
) -> None:
    source = MagicMock()
    source.get_servers_paginated.return_value = iter([])
    filter_service = MagicMock()
    filter_service.filter_servers.return_value = []
    ctx = _make_ctx({"server_source": source, "server_filter_service": filter_service})
    monkeypatch.setattr(cli_main, "create_cli_context", lambda: ctx)

    raw_filters = {
        "search_text": "Ground",
        "map": "Chernarus",
        "country": "DE",
        "server_type": "Official",
        "perspective": "1PP",
        "min_players": "10",
        "max_players": "50",
        "mod_filter": "123456",
        "favorites_only": "true",
        "hide_modded": "true",
    }
    # String-typed keys (incl. ``mod_filter``) stay strings; only the
    # numeric/boolean keys are coerced.
    expected_filters = {
        "search_text": "Ground",
        "map": "Chernarus",
        "country": "DE",
        "server_type": "Official",
        "perspective": "1PP",
        "min_players": 10,
        "max_players": 50,
        "mod_filter": "123456",
        "favorites_only": True,
        "hide_modded": True,
    }
    cli_args = ["servers", "list"]
    for key, value in raw_filters.items():
        cli_args.extend(["--filter", f"{key}={value}"])

    assert main(cli_args) == 0
    filter_service.filter_servers.assert_called_once_with([], expected_filters)


def test_servers_list_no_filters_does_not_call_service(
    monkeypatch: pytest.MonkeyPatch, capsys: Any
) -> None:
    source = MagicMock()
    source.get_servers_paginated.return_value = iter([])
    filter_service = MagicMock()
    filter_service.filter_servers.return_value = []
    ctx = _make_ctx({"server_source": source, "server_filter_service": filter_service})
    monkeypatch.setattr(cli_main, "create_cli_context", lambda: ctx)

    assert main(["servers", "list"]) == 0
    filter_service.filter_servers.assert_not_called()


def test_servers_list_page_advances_generator(
    monkeypatch: pytest.MonkeyPatch, capsys: Any
) -> None:
    page1 = [{"name": "srv1", "ip": "1.1.1.1", "port": 2302, "id": "1"}]
    page2 = [{"name": "srv2", "ip": "2.2.2.2", "port": 2302, "id": "2"}]

    def paginated(
        filters: dict[str, Any] | None = None,
        force_refresh: bool = False,
        progress_callback: Callable[[int], None] | None = None,
    ) -> Iterator[list[dict[str, Any]]]:
        yield page1
        yield page2

    source = MagicMock()
    source.get_servers_paginated.side_effect = paginated
    filter_service = MagicMock()
    filter_service.filter_servers.side_effect = lambda s, f: s
    ctx = _make_ctx({"server_source": source, "server_filter_service": filter_service})
    monkeypatch.setattr(cli_main, "create_cli_context", lambda: ctx)

    assert main(["servers", "list", "--page", "2", "--limit", "1"]) == 0
    out = capsys.readouterr().out
    assert "srv2" in out
    assert "srv1" not in out


def test_servers_list_filter_applies_before_pagination(
    monkeypatch: pytest.MonkeyPatch, capsys: Any
) -> None:
    # Trois pages brutes ; le filtre ne garde que srv1 (page1) et srv3 (page3)
    page1 = [{"name": "srv1", "ip": "1.1.1.1", "port": 2302, "id": "1"}]
    page2 = [{"name": "srv2", "ip": "2.2.2.2", "port": 2302, "id": "2"}]
    page3 = [{"name": "srv3", "ip": "3.3.3.3", "port": 2302, "id": "3"}]

    def paginated(
        filters: dict[str, Any] | None = None,
        force_refresh: bool = False,
        progress_callback: Callable[[int], None] | None = None,
    ) -> Iterator[list[dict[str, Any]]]:
        yield page1
        yield page2
        yield page3

    source = MagicMock()
    source.get_servers_paginated.side_effect = paginated
    filter_service = MagicMock()

    def fake_filter(
        servers: list[dict[str, Any]], filters: dict[str, Any]
    ) -> list[dict[str, Any]]:
        # Simule search_text=Ground : garde seulement srv1 et srv3
        return [s for s in servers if s["name"] in ("srv1", "srv3")]

    filter_service.filter_servers.side_effect = fake_filter
    ctx = _make_ctx({"server_source": source, "server_filter_service": filter_service})
    monkeypatch.setattr(cli_main, "create_cli_context", lambda: ctx)

    # --page 2 avec limit 1 : après filtrage, [srv1, srv3], page 2 = [srv3]
    assert (
        main(
            [
                "servers",
                "list",
                "--page",
                "2",
                "--limit",
                "1",
                "--filter",
                "search_text=Ground",
            ]
        )
        == 0
    )
    out = capsys.readouterr().out
    assert "srv3" in out
    assert "srv1" not in out
    assert "srv2" not in out
    # Le filtre a été appelé sur l'ensemble des 3 serveurs, pas sur une seule page
    filter_service.filter_servers.assert_called_once()
    all_servers_arg = filter_service.filter_servers.call_args[0][0]
    assert len(all_servers_arg) == 3


def test_servers_list_default_page_is_first(
    monkeypatch: pytest.MonkeyPatch, capsys: Any
) -> None:
    page1 = [{"name": "srv1", "ip": "1.1.1.1", "port": 2302, "id": "1"}]
    page2 = [{"name": "srv2", "ip": "2.2.2.2", "port": 2302, "id": "2"}]

    def paginated(
        filters: dict[str, Any] | None = None,
        force_refresh: bool = False,
        progress_callback: Callable[[int], None] | None = None,
    ) -> Iterator[list[dict[str, Any]]]:
        yield page1
        yield page2

    source = MagicMock()
    source.get_servers_paginated.side_effect = paginated
    filter_service = MagicMock()
    filter_service.filter_servers.side_effect = lambda s, f: s
    ctx = _make_ctx({"server_source": source, "server_filter_service": filter_service})
    monkeypatch.setattr(cli_main, "create_cli_context", lambda: ctx)

    assert main(["servers", "list", "--limit", "1"]) == 0
    out = capsys.readouterr().out
    assert "srv1" in out
    assert "srv2" not in out


def test_servers_list_negative_page_clamped_to_first(
    monkeypatch: pytest.MonkeyPatch, capsys: Any
) -> None:
    page1 = [{"name": "srv1", "ip": "1.1.1.1", "port": 2302, "id": "1"}]
    page2 = [{"name": "srv2", "ip": "2.2.2.2", "port": 2302, "id": "2"}]

    def paginated(
        filters: dict[str, Any] | None = None,
        force_refresh: bool = False,
        progress_callback: Callable[[int], None] | None = None,
    ) -> Iterator[list[dict[str, Any]]]:
        yield page1
        yield page2

    source = MagicMock()
    source.get_servers_paginated.side_effect = paginated
    filter_service = MagicMock()
    filter_service.filter_servers.side_effect = lambda s, f: s
    ctx = _make_ctx({"server_source": source, "server_filter_service": filter_service})
    monkeypatch.setattr(cli_main, "create_cli_context", lambda: ctx)

    assert main(["servers", "list", "--page", "-5", "--limit", "1"]) == 0
    out = capsys.readouterr().out
    assert "srv1" in out
    assert "srv2" not in out


def test_command_names_cover_all_modules() -> None:
    assert set(command_names()) == {
        "config",
        "favorites",
        "cache",
        "completion",
        "doctor",
        "services",
        "servers",
        "steam",
        "mods",
        "launch",
    }


def test_looks_like_cli_invocation() -> None:
    assert looks_like_cli_invocation(["servers", "list"])
    assert looks_like_cli_invocation(["connect", "1.2.3.4:2302"])
    assert looks_like_cli_invocation(["--json", "mods", "update"])
    assert looks_like_cli_invocation(["favorites", "add", "1.2.3.4", "2302"])
    assert not looks_like_cli_invocation([])
    assert not looks_like_cli_invocation(["--verbose"])
    assert not looks_like_cli_invocation(["notacommand"])
    # Values of valued flags are skipped, not taken as the command.
    assert looks_like_cli_invocation(["--log-file", "x.log", "servers", "list"])
    assert not looks_like_cli_invocation(["--log-file", "servers"])
    assert not looks_like_cli_invocation(["--frontend=qt"])


def test_looks_like_cli_invocation_short_aliases() -> None:
    for short in ("s", "m", "l", "c", "f", "ca", "sv", "st", "d"):
        assert looks_like_cli_invocation([short])


def test_short_alias_resolves_to_canonical() -> None:
    assert _canonical_command("s") == "servers"
    assert _canonical_command("m") == "mods"
    assert _canonical_command("l") == "launch"
    assert _canonical_command("c") == "config"
    assert _canonical_command("f") == "favorites"
    assert _canonical_command("ca") == "cache"
    assert _canonical_command("sv") == "services"
    assert _canonical_command("st") == "steam"
    assert _canonical_command("d") == "doctor"
    assert _canonical_command("connect") == "launch"
    assert _canonical_command("servers") == "servers"


def test_short_alias_dispatches(monkeypatch: pytest.MonkeyPatch) -> None:
    from core.cli.commands import servers as servers_mod

    calls: list[str] = []

    def fake_run(ctx: Any, args: Any) -> int:
        calls.append(args.command)
        return 0

    monkeypatch.setattr(servers_mod, "run", fake_run)
    monkeypatch.setattr(cli_main, "create_cli_context", lambda: _make_ctx({}))

    assert main(["s", "list"]) == 0
    assert calls == ["servers"]


def test_doctor_dispatches(monkeypatch: pytest.MonkeyPatch) -> None:
    from core.cli.commands import doctor as doctor_mod

    calls: list[str] = []

    def fake_run(ctx: Any, args: Any) -> int:
        calls.append(args.command)
        return 0

    monkeypatch.setattr(doctor_mod, "run", fake_run)
    monkeypatch.setattr(cli_main, "create_cli_context", lambda: _make_ctx({}))

    assert main(["doctor"]) == 0
    assert calls == ["doctor"]
    assert main(["d"]) == 0
    assert calls == ["doctor", "doctor"]


def test_connect_alias_dispatches_to_launch(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from core.cli.commands import launch as launch_mod

    calls: list[str] = []

    def fake_run(ctx: Any, args: Any) -> int:
        calls.append(args.command)
        return 0

    monkeypatch.setattr(launch_mod, "run", fake_run)
    monkeypatch.setattr(cli_main, "create_cli_context", lambda: _make_ctx({}))

    assert main(["connect", "1.2.3.4:2302"]) == 0
    assert calls == ["connect"]


def test_main_stops_async_runtime(monkeypatch: pytest.MonkeyPatch, capsys: Any) -> None:
    runtime = MagicMock()
    # Not running at entry (started by the context), still running at
    # cleanup: this invocation owns it and must stop it.
    runtime.is_running.side_effect = [False, True, True]
    monkeypatch.setattr(cli_main, "async_runtime", runtime)
    monkeypatch.setattr(cli_main, "create_cli_context", lambda: _make_ctx({}))

    assert main(["services"]) == 0
    runtime.stop.assert_called_once()


def test_main_keyboard_interrupt_returns_130(monkeypatch: pytest.MonkeyPatch) -> None:
    def _raise_ki(*a: Any, **k: Any) -> int:
        raise KeyboardInterrupt()

    monkeypatch.setattr(cli_main, "_dispatch", _raise_ki)
    monkeypatch.setattr(cli_main, "create_cli_context", lambda: _make_ctx({}))
    assert main(["services"]) == 130


def test_completion_scripts(capsys: Any) -> None:
    for shell, marker in (
        ("bash", "complete -o default -F _dayzqt_cli_complete dayzqt"),
        ("zsh", "#compdef dayzqt-cli dayzqt"),
        ("fish", "complete -c dayzqt-cli"),
    ):
        assert main(["completion", shell]) == 0
        out = capsys.readouterr().out
        assert marker in out
        assert "--sort-by" in out


def test_completion_scripts_no_globals_after_subcommand(capsys: Any) -> None:
    # Global flags are only valid before the subcommand; scripts must not
    # offer them after one (and bash must have a single ``set)`` case).
    for shell in ("bash", "zsh", "fish"):
        assert main(["completion", shell]) == 0
        out = capsys.readouterr().out
        assert out.count("--json") <= 2, shell
        if shell == "bash":
            assert out.count("\n        set)") == 1


def test_completion_invalid_shell(capsys: Any) -> None:
    with pytest.raises(SystemExit) as exc_info:
        main(["completion", "powershell"])
    assert exc_info.value.code == 2


def test_main_server_fetch_error_is_clean(
    monkeypatch: pytest.MonkeyPatch, capsys: Any
) -> None:
    from core.utils.exceptions import ServerFetchError

    def _raise_fetch_error(*a: Any) -> int:
        raise ServerFetchError("fetch failed")

    monkeypatch.setattr(cli_main, "_dispatch", _raise_fetch_error)
    monkeypatch.setattr(cli_main, "create_cli_context", lambda: _make_ctx({}))

    assert main(["servers", "list"]) == 1
    assert "fetch failed" in capsys.readouterr().err


def test_main_broken_pipe_is_clean(
    monkeypatch: pytest.MonkeyPatch, capsys: Any
) -> None:
    import sys

    def _raise_broken_pipe(*a: Any) -> int:
        raise BrokenPipeError("closed")

    monkeypatch.setattr(cli_main, "_dispatch", _raise_broken_pipe)
    monkeypatch.setattr(cli_main, "create_cli_context", lambda: _make_ctx({}))
    saved_stdout = sys.stdout
    try:
        assert main(["services"]) == 1
    finally:
        sys.stdout = saved_stdout


def test_main_keeps_foreign_runtime_running(
    monkeypatch: pytest.MonkeyPatch, capsys: Any
) -> None:
    runtime = MagicMock()
    runtime.is_running.side_effect = [True, True]
    monkeypatch.setattr(cli_main, "async_runtime", runtime)
    monkeypatch.setattr(cli_main, "_dispatch", lambda *a: 0)
    monkeypatch.setattr(cli_main, "create_cli_context", lambda: _make_ctx({}))

    assert main(["services"]) == 0
    runtime.stop.assert_not_called()


def test_main_context_failure_stops_started_runtime(
    monkeypatch: pytest.MonkeyPatch, capsys: Any
) -> None:
    runtime = MagicMock()
    runtime.is_running.side_effect = [False, True]
    monkeypatch.setattr(cli_main, "async_runtime", runtime)

    def _fail_create() -> Any:
        raise RuntimeError("boom")

    monkeypatch.setattr(cli_main, "create_cli_context", _fail_create)

    with pytest.raises(RuntimeError, match="boom"):
        main(["services"])
    runtime.stop.assert_called_once()


def test_main_sigterm_exits_143_and_restores_handler(
    monkeypatch: pytest.MonkeyPatch, capsys: Any
) -> None:
    import signal as signal_module

    runtime = MagicMock()
    runtime.is_running.return_value = False
    monkeypatch.setattr(cli_main, "async_runtime", runtime)
    monkeypatch.setattr(cli_main, "_aclose_network_clients", lambda ctx: None)
    monkeypatch.setattr(cli_main, "_drain_acf_queue", lambda ctx: None)
    monkeypatch.setattr(cli_main, "create_cli_context", lambda: _make_ctx({}))

    def _dispatch_via_sigterm(*a: Any) -> int:
        handler = cast(Any, signal_module.getsignal(signal_module.SIGTERM))
        handler(signal_module.SIGTERM, None)
        return 0

    monkeypatch.setattr(cli_main, "_dispatch", _dispatch_via_sigterm)
    previous = signal_module.getsignal(signal_module.SIGTERM)

    with pytest.raises(SystemExit) as exc_info:
        main(["services"])
    assert exc_info.value.code == 143
    assert signal_module.getsignal(signal_module.SIGTERM) == previous


def test_drain_acf_queue_waits_for_completion() -> None:
    ctx = _make_ctx({})
    manager = MagicMock()
    manager.queue_service.wait_for_completion.return_value = True
    ctx.get_initialized.side_effect = lambda name: (
        manager if name == "acf_manager" else None
    )

    cli_main._drain_acf_queue(ctx)

    manager.queue_service.wait_for_completion.assert_called_once_with(timeout=30.0)
