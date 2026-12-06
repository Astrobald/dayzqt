"""Tests for the GUI-free CLI (``core/cli``)."""

from __future__ import annotations

from typing import Any
from unittest.mock import MagicMock

import pytest

import core.cli.main as cli_main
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
    ctx = _make_ctx({"server_source": source})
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


def test_command_names_cover_all_modules() -> None:
    assert set(command_names()) == {
        "config",
        "favorites",
        "cache",
        "services",
        "servers",
        "steam",
        "mods",
        "launch",
    }


def test_looks_like_cli_invocation() -> None:
    assert looks_like_cli_invocation(["servers", "list"])
    assert looks_like_cli_invocation(["--json", "mods", "update"])
    assert looks_like_cli_invocation(["favorites", "add", "1.2.3.4", "2302"])
    assert not looks_like_cli_invocation([])
    assert not looks_like_cli_invocation(["--verbose"])
    assert not looks_like_cli_invocation(["notacommand"])


def test_main_stops_async_runtime(monkeypatch: pytest.MonkeyPatch, capsys: Any) -> None:
    runtime = MagicMock()
    runtime.is_running.return_value = True
    monkeypatch.setattr(cli_main, "async_runtime", runtime)
    monkeypatch.setattr(cli_main, "create_cli_context", lambda: _make_ctx({}))

    assert main(["services"]) == 0
    runtime.stop.assert_called_once()
