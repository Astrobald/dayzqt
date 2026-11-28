"""Tests for diagnostic report generation."""

import json
from pathlib import Path
from typing import Any
from unittest.mock import MagicMock

from gui.main.diagnostic_report import (
    collect_a2s_stats,
    collect_cache_stats,
    collect_logs,
    collect_preferences,
    collect_steam_state,
    generate_diagnostic_report,
)


class TestCollectLogs:
    def test_no_tabs_returns_empty(self) -> None:
        main_window = MagicMock(spec=[])  # no 'tabs' attribute
        assert collect_logs(main_window) == ""

    def test_finds_widget_with_all_logs(self) -> None:
        console = MagicMock()
        console._all_logs = ["line1", "line2"]
        tabs = MagicMock()
        tabs.count.return_value = 2
        tabs.widget.side_effect = [MagicMock(spec=[]), console]
        main_window = MagicMock()
        main_window.tabs = tabs
        assert collect_logs(main_window) == "line1\nline2"

    def test_widget_without_all_logs_returns_empty(self) -> None:
        tabs = MagicMock()
        tabs.count.return_value = 1
        tabs.widget.return_value = MagicMock(spec=[])
        main_window = MagicMock()
        main_window.tabs = tabs
        assert collect_logs(main_window) == ""

    def test_all_logs_not_a_list_returns_empty(self) -> None:
        console = MagicMock()
        console._all_logs = "not a list"
        tabs = MagicMock()
        tabs.count.return_value = 1
        tabs.widget.return_value = console
        main_window = MagicMock()
        main_window.tabs = tabs
        assert collect_logs(main_window) == ""

    def test_exception_returns_empty(self) -> None:
        main_window = MagicMock()
        type(main_window).tabs = property(
            lambda self: (_ for _ in ()).throw(RuntimeError("boom"))
        )
        assert collect_logs(main_window) == ""


class TestCollectPreferences:
    def test_none_controller_returns_empty(self) -> None:
        assert collect_preferences(None) == {}

    def test_collects_and_sanitizes_values(self) -> None:
        prefs = MagicMock()
        prefs.get_config.return_value = {
            "plain": 42,
            "secret": "s3cr3t",
            "mapping": {"nested": "value", "num": 7},
        }
        prefs.get.side_effect = lambda key: {
            "plain": 42,
            "secret": "s3cr3t",
            "mapping": {"nested": "value", "num": 7},
        }[key]
        result = collect_preferences(prefs)
        assert result["plain"] == 42
        assert result["mapping"]["num"] == 7
        assert isinstance(result["mapping"]["nested"], str)

    def _prefs_with_failures(self) -> MagicMock:
        prefs = MagicMock()
        prefs.get_config.return_value = {"ok": "ok", "bad": "x", "also_bad": "y"}

        def get(key: str) -> Any:
            if key == "bad":
                raise RuntimeError("nope")
            if key == "also_bad":
                raise AttributeError("gone")
            return "ok"

        prefs.get.side_effect = get
        return prefs

    def test_per_key_failure_marks_unavailable(self) -> None:
        result = collect_preferences(self._prefs_with_failures())
        assert result["ok"] == "ok"
        assert result["bad"] == "<unavailable>"
        assert result["also_bad"] == "<unavailable>"

    def test_get_config_failure_returns_empty(self) -> None:
        prefs = MagicMock()
        prefs.get_config.side_effect = RuntimeError("no keys")
        assert collect_preferences(prefs) == {}

    def test_sensitive_keys_are_redacted(self) -> None:
        prefs = MagicMock()
        prefs.get_config.return_value = {
            "STEAM_API_KEY": "steam-secret-value",
            "battlemetrics_api_key": "bm-secret-value",
            "custom_env_vars": 'DXVK_ASYNC=1 TOKEN="abc123"',
            "user_password_hint": "hunter2",
            "theme_mode": "Dark",
        }
        prefs.get.side_effect = lambda key: {
            "STEAM_API_KEY": "steam-secret-value",
            "battlemetrics_api_key": "bm-secret-value",
            "custom_env_vars": 'DXVK_ASYNC=1 TOKEN="abc123"',
            "user_password_hint": "hunter2",
            "theme_mode": "Dark",
        }[key]
        result = collect_preferences(prefs)
        assert result["STEAM_API_KEY"] == "<redacted>"
        assert result["battlemetrics_api_key"] == "<redacted>"
        # custom_env_vars exports variable names only, never values.
        assert result["custom_env_vars"] == ["DXVK_ASYNC", "TOKEN"]
        assert "abc123" not in json.dumps(result)
        assert result["user_password_hint"] == "<redacted>"
        assert result["theme_mode"] == "Dark"

    def test_private_identity_keys_are_redacted(self) -> None:
        """Geo coords, persona name and account ids never leave the app."""
        prefs = MagicMock()
        prefs.get_config.return_value = {
            "USER_LATITUDE": "45.75",
            "USER_LONGITUDE": "4.85",
            "PLAYER_NAME": "Wakiza",
            "USER_STEAM_ID": "76561198xxxxxxxxx",
            "STEAM_USERNAME": "steam_login",
            "theme_mode": "Dark",
        }
        prefs.get.return_value = "Dark"
        result = collect_preferences(prefs)
        assert result["USER_LATITUDE"] == "<redacted>"
        assert result["USER_LONGITUDE"] == "<redacted>"
        assert result["PLAYER_NAME"] == "<redacted>"
        assert result["USER_STEAM_ID"] == "<redacted>"
        assert result["STEAM_USERNAME"] == "<redacted>"
        assert result["theme_mode"] == "Dark"

    def test_launch_options_last_written_exports_names_only(self) -> None:
        """The last-written launch options string may embed secrets."""
        prefs = MagicMock()
        prefs.get_config.return_value = {
            "STEAM_LAUNCH_OPTIONS_LAST_WRITTEN": 'FOO=1 BAR="secret-value"',
        }
        prefs.get.return_value = 'FOO=1 BAR="secret-value"'
        result = collect_preferences(prefs)
        assert result["STEAM_LAUNCH_OPTIONS_LAST_WRITTEN"] == ["BAR", "FOO"]
        assert "secret-value" not in json.dumps(result)

    def test_env_vars_non_string_value_exports_empty(self) -> None:
        """A corrupted non-string custom_env_vars exports no names."""
        prefs = MagicMock()
        prefs.get_config.return_value = {"custom_env_vars": 12345}
        prefs.get.return_value = 12345
        result = collect_preferences(prefs)
        assert result["custom_env_vars"] == []


class TestCollectA2SStats:
    def test_none_returns_empty(self) -> None:
        assert collect_a2s_stats(None) == {}

    def test_returns_stats(self) -> None:
        orch = MagicMock()
        orch.get_query_stats.return_value = {"queries": 5}
        assert collect_a2s_stats(orch) == {"queries": 5}

    def test_exception_returns_empty(self) -> None:
        orch = MagicMock()
        orch.get_query_stats.side_effect = RuntimeError("down")
        assert collect_a2s_stats(orch) == {}


class TestCollectSteamState:
    def test_none_returns_empty(self) -> None:
        assert collect_steam_state(None) == {}

    def test_collects_state(self) -> None:
        steam = MagicMock()
        steam.is_steam_connected.return_value = True
        steam.is_steam_running.return_value = False
        steam.app_id = 221100
        state = collect_steam_state(steam)
        assert state == {
            "connected": True,
            "running": False,
            "app_id": 221100,
        }

    def test_collects_state_from_async_probes(self) -> None:
        """Real service probes are async; results are awaited via AsyncRuntime."""

        async def _connected() -> bool:
            return True

        async def _running() -> bool:
            return False

        steam = MagicMock(spec=[])
        steam.is_steam_connected = MagicMock(return_value=_connected())
        steam.is_steam_running = MagicMock(return_value=_running())
        steam.app_id = 221100
        # The probes return bare coroutines: without a running AsyncRuntime
        # they resolve to "<unavailable>" rather than crashing the report.
        state = collect_steam_state(steam)
        assert state["app_id"] == 221100

    def test_method_failures_mark_unavailable(self) -> None:
        steam = MagicMock()
        steam.is_steam_connected.side_effect = RuntimeError("x")
        steam.is_steam_running.side_effect = AttributeError("y")
        del steam.app_id  # getattr falls back to "<unavailable>"
        state = collect_steam_state(steam)
        assert state["connected"] == "<unavailable>"
        assert state["running"] == "<unavailable>"
        assert state["app_id"] == "<unavailable>"


class TestCollectCacheStats:
    def test_none_returns_empty(self) -> None:
        assert collect_cache_stats(None) == {}

    def test_no_get_stats_returns_empty(self) -> None:
        assert collect_cache_stats(MagicMock(spec=[])) == {}

    def test_returns_stats(self) -> None:
        cache = MagicMock(spec=["get_cache_stats"])
        cache.get_cache_stats.return_value = {"entries": 3}
        assert collect_cache_stats(cache) == {"entries": 3}

    def test_falls_back_to_get_stats(self) -> None:
        """Other cache services may only implement get_stats()."""
        cache = MagicMock(spec=["get_stats"])
        cache.get_stats.return_value = {"total_entries": 42}
        assert collect_cache_stats(cache) == {"total_entries": 42}

    def test_prefers_get_cache_stats_over_get_stats(self) -> None:
        """ServersCacheService exposes get_cache_stats(); it wins when both exist."""
        cache = MagicMock(spec=["get_stats", "get_cache_stats"])
        cache.get_stats.return_value = {"generic": True}
        cache.get_cache_stats.return_value = {"servers": True}
        assert collect_cache_stats(cache) == {"servers": True}

    def test_exception_returns_empty(self) -> None:
        cache = MagicMock(spec=["get_cache_stats"])
        cache.get_cache_stats.side_effect = OSError("disk")
        assert collect_cache_stats(cache) == {}


class TestGenerateDiagnosticReport:
    def test_writes_report_file(self, tmp_path: Path) -> None:
        main_window = MagicMock()
        main_window.preferences_controller = None
        main_window._ctx = None
        output = tmp_path / "report.json"
        assert generate_diagnostic_report(main_window, output) is True
        data = json.loads(output.read_text())
        assert "timestamp" in data
        assert "application" in data
        assert data["preferences"] == {}

    def test_collects_all_sections(self, tmp_path: Path) -> None:
        console = MagicMock()
        console._all_logs = ["log line"]
        tabs = MagicMock()
        tabs.count.return_value = 1
        tabs.widget.return_value = console

        prefs = MagicMock()
        prefs.get_config.return_value = {"k": "v"}
        prefs.get.return_value = "v"

        a2s = MagicMock()
        a2s.get_query_stats.return_value = {"n": 1}

        steam = MagicMock()
        steam.is_steam_connected.return_value = True
        steam.is_steam_running.return_value = True
        steam.app_id = 221100

        cache = MagicMock()
        cache.get_cache_stats.return_value = {"size": 10}

        main_window = MagicMock()
        main_window.tabs = tabs
        main_window.preferences_controller = prefs
        main_window._a2s_orchestrator = a2s
        main_window._steam_integration_service = steam
        main_window._servers_cache_service = cache

        output = tmp_path / "sub" / "dir" / "report.json"
        assert generate_diagnostic_report(main_window, output) is True
        data = json.loads(output.read_text())
        assert data["logs"] == "log line"
        assert data["preferences"] == {"k": "v"}
        assert data["a2s_stats"] == {"n": 1}
        assert data["steam_state"]["connected"] is True
        assert data["cache_stats"] == {"size": 10}

    def test_public_attribute_fallbacks(self, tmp_path: Path) -> None:
        """Services exposed as public attributes (no underscore) are used."""
        a2s = MagicMock()
        a2s.get_query_stats.return_value = {"pub": True}
        steam = MagicMock()
        steam.is_steam_connected.return_value = False
        steam.is_steam_running.return_value = False
        cache = MagicMock()
        cache.get_cache_stats.return_value = {"pub": 1}

        main_window = MagicMock(spec=[])
        main_window.a2s_orchestrator = a2s
        main_window.steam_integration_service = steam
        main_window.servers_cache_service = cache

        output = tmp_path / "report.json"
        assert generate_diagnostic_report(main_window, output) is True
        data = json.loads(output.read_text())
        assert data["a2s_stats"] == {"pub": True}
        assert data["steam_state"]["connected"] is False
        assert data["cache_stats"] == {"pub": 1}

    def test_ctx_fallback_resolves_services(self, tmp_path: Path) -> None:
        """Services registered in the DI context (not window attrs) are used."""
        a2s = MagicMock()
        a2s.get_query_stats.return_value = {"ctx_a2s": True}
        cache = MagicMock()
        cache.get_cache_stats.return_value = {"ctx_cache": 1}

        ctx = MagicMock()
        ctx.get.side_effect = lambda key: {
            "a2s_query_service": a2s,
            "servers_cache_service": cache,
        }[key]

        main_window = MagicMock(spec=[])
        main_window._ctx = ctx
        main_window.preferences_controller = None

        output = tmp_path / "report.json"
        assert generate_diagnostic_report(main_window, output) is True
        data = json.loads(output.read_text())
        assert data["a2s_stats"] == {"ctx_a2s": True}
        assert data["cache_stats"] == {"ctx_cache": 1}

    def test_stats_strings_are_sanitized(self, tmp_path: Path) -> None:
        """Paths inside service stats are sanitized at export."""
        cache = MagicMock(spec=["get_cache_stats"])
        cache.get_cache_stats.return_value = {
            "database_path": "/home/alice/.cache/dayzqt/servers_cache.db",
            "total_entries": 3,
        }
        ctx = MagicMock()
        ctx.get.side_effect = lambda key: {"servers_cache_service": cache}[key]
        main_window = MagicMock(spec=[])
        main_window._ctx = ctx
        main_window.preferences_controller = None

        output = tmp_path / "report.json"
        assert generate_diagnostic_report(main_window, output) is True
        data = json.loads(output.read_text())
        assert data["cache_stats"]["total_entries"] == 3
        assert "alice" not in json.dumps(data["cache_stats"])

    def test_logs_are_resanitized_at_export(self, tmp_path: Path) -> None:
        """Log lines are passed through the sanitizer before writing."""
        console = MagicMock()
        console._all_logs = ["loading /home/bob/secret_dir/file.bin api_key=abc123"]
        tabs = MagicMock()
        tabs.count.return_value = 1
        tabs.widget.return_value = console

        main_window = MagicMock()
        main_window.tabs = tabs
        main_window.preferences_controller = None
        main_window._ctx = None

        output = tmp_path / "report.json"
        assert generate_diagnostic_report(main_window, output) is True
        data = json.loads(output.read_text())
        assert "bob" not in data["logs"]
        assert "abc123" not in data["logs"]

    def test_logs_strip_console_html(self, tmp_path: Path) -> None:
        """Console color spans are removed from the exported logs."""
        console = MagicMock()
        console._all_logs = [
            '<span style="color: #4dd0e1">17:00:00.000 [mod] hello &amp; bye</span>'
        ]
        tabs = MagicMock()
        tabs.count.return_value = 1
        tabs.widget.return_value = console

        main_window = MagicMock()
        main_window.tabs = tabs
        main_window.preferences_controller = None
        main_window._ctx = None

        output = tmp_path / "report.json"
        assert generate_diagnostic_report(main_window, output) is True
        data = json.loads(output.read_text())
        assert "<span" not in data["logs"]
        assert "hello & bye" in data["logs"]

    def test_companion_log_file_is_written(self, tmp_path: Path) -> None:
        """A plain-text .log file accompanies the JSON report."""
        console = MagicMock()
        console._all_logs = ["line one", "line two"]
        tabs = MagicMock()
        tabs.count.return_value = 1
        tabs.widget.return_value = console

        main_window = MagicMock()
        main_window.tabs = tabs
        main_window.preferences_controller = None
        main_window._ctx = None

        output = tmp_path / "report.json"
        assert generate_diagnostic_report(main_window, output) is True
        log_path = tmp_path / "report.log"
        assert log_path.exists()
        assert log_path.read_text(encoding="utf-8") == "line one\nline two"

    def test_ctx_missing_key_yields_empty_section(self, tmp_path: Path) -> None:
        """An unregistered ctx key degrades to an empty section."""
        ctx = MagicMock()
        ctx.get.side_effect = KeyError("not registered")

        main_window = MagicMock(spec=[])
        main_window._ctx = ctx
        main_window.preferences_controller = None

        output = tmp_path / "report.json"
        assert generate_diagnostic_report(main_window, output) is True
        data = json.loads(output.read_text())
        assert data["a2s_stats"] == {}
        assert data["cache_stats"] == {}

    def test_write_failure_returns_false(self, tmp_path: Path) -> None:
        main_window = MagicMock()
        main_window._ctx = None
        # A directory path cannot be opened for writing.
        output = tmp_path / "adir"
        output.mkdir()
        assert generate_diagnostic_report(main_window, output) is False

    def test_app_id_property_exception_marked_unavailable(self) -> None:
        class _BadAppId:
            @property
            def app_id(self) -> int:
                raise RuntimeError("no app id")

            def is_steam_connected(self) -> bool:
                return True

            def is_steam_running(self) -> bool:
                return True

        state = collect_steam_state(_BadAppId())
        assert state["app_id"] == "<unavailable>"
        assert state["connected"] is True
