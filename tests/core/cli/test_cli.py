"""Tests for the GUI-free CLI (``core/cli``)."""

from __future__ import annotations

from collections.abc import Callable, Iterator
from typing import Any
from unittest.mock import MagicMock

import pytest

import core.cli.main as cli_main
from core.cli.coerce import coerce_value
from core.cli.main import build_parser, command_names, looks_like_cli_invocation, main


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


def test_config_set_then_get(monkeypatch: pytest.MonkeyPatch, capsys: Any) -> None:
    prefs = MagicMock()
    prefs.get.return_value = "value"
    ctx = _make_ctx({"preferences_controller": prefs})
    monkeypatch.setattr(cli_main, "create_cli_context", lambda: ctx)

    assert main(["config", "set", "KEY", "value"]) == 0
    prefs.set.assert_called_once_with("KEY", "value")
    prefs.save_config.assert_called_once()

    assert main(["config", "get", "KEY"]) == 0
    prefs.get.assert_called_once_with("KEY")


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
    expected_filters = {k: coerce_value(v) for k, v in raw_filters.items()}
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
    runtime.is_running.return_value = True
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


def test_completion_invalid_shell(capsys: Any) -> None:
    with pytest.raises(SystemExit) as exc_info:
        main(["completion", "powershell"])
    assert exc_info.value.code == 2
