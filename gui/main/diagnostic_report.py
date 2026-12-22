"""Diagnostic report generation for DayZQt.

Generates a diagnostic report containing application version,
logs, preferences, cache stats, and service states.
"""

from __future__ import annotations

import html
import inspect
import json
import platform
import re
import sys
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from core.async_runtime import AsyncRuntime
from core.utils.launch_options import parse_launch_options
from core.utils.safe_logging import get_safe_logger, sanitize_error_message
from gui.main.about_dialog import get_version

logger = get_safe_logger(__name__)

#: Substrings (case-insensitive) that mark a preference key as sensitive.
#: Matching keys are exported as ``<redacted>`` instead of their value.
_SENSITIVE_KEY_PARTS = (
    "api_key",
    "secret",
    "token",
    "password",
    "credential",
    "steam_id",
    "username",
    "player_name",
    "latitude",
    "longitude",
)

#: Exact preference keys that may hold secrets without matching the
#: substrings above (free-form user input that can embed credentials).
_SENSITIVE_PREF_KEYS = frozenset({"custom_env_vars"})

#: Preferences whose value is a LaunchOptions string: only the variable
#: names are exported, never the values.
_ENV_VARS_PREF_KEYS = frozenset(
    {"custom_env_vars", "steam_launch_options_last_written"}
)


def _is_sensitive_pref_key(key: str) -> bool:
    """Return True when a preference key may hold a secret value."""
    normalized = key.lower()
    return normalized in _SENSITIVE_PREF_KEYS or any(
        part in normalized for part in _SENSITIVE_KEY_PARTS
    )


def _collect_env_var_names(value: Any) -> list[str]:
    """Return sorted env var names from a LaunchOptions-style string.

    Values may hold credentials, so only the keys are exported.
    """
    if not isinstance(value, str) or not value.strip():
        return []
    env_vars, _wrapper = parse_launch_options(value)
    return sorted(env_vars)


_HTML_TAG_RE = re.compile(r"<[^>]+>")


def _strip_html_markup(text: str) -> str:
    """Remove console HTML markup (color spans) and decode entities."""
    return html.unescape(_HTML_TAG_RE.sub("", text))


def _sanitize_report_value(value: Any) -> Any:
    """Recursively sanitize strings inside a report value.

    Service stats may embed local paths; strings go through the same
    ``sanitize_error_message`` used for log records.
    """
    if isinstance(value, str):
        return sanitize_error_message(value)
    if isinstance(value, dict):
        return {k: _sanitize_report_value(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [_sanitize_report_value(v) for v in value]
    return value


def collect_logs(main_window: Any) -> str:
    """Collect logs from the main window console widget.

    Args:
        main_window: The main window instance containing the console widget.

    Returns:
        Collected log text, or empty string if unavailable.
    """
    try:
        console_widget = None
        if hasattr(main_window, "tabs"):
            tabs = main_window.tabs
            for i in range(tabs.count()):
                widget = tabs.widget(i)
                if hasattr(widget, "_all_logs"):
                    console_widget = widget
                    break

        if console_widget is not None and hasattr(console_widget, "_all_logs"):
            logs = console_widget._all_logs
            if isinstance(logs, list):
                # Strip console HTML markup, then re-sanitize at export:
                # the report may be shared outside the app.
                return "\n".join(
                    sanitize_error_message(_strip_html_markup(str(log))) for log in logs
                )
    except (OSError, RuntimeError, AttributeError) as e:
        logger.debug(f"Could not collect logs: {e}")
    return ""


def collect_preferences(preferences_controller: Any) -> dict[str, Any]:
    """Collect effective preferences, redacting sensitive paths.

    Args:
        preferences_controller: The preferences controller instance.

    Returns:
        Dictionary of effective preferences with redacted values.
    """
    preferences: dict[str, Any] = {}
    if preferences_controller is None:
        return preferences

    try:
        config = preferences_controller.get_config()
        all_keys = config.keys() if isinstance(config, dict) else []
        for key in all_keys:
            if str(key).lower() in _ENV_VARS_PREF_KEYS:
                try:
                    preferences[key] = _collect_env_var_names(
                        preferences_controller.get(key)
                    )
                except (OSError, RuntimeError, AttributeError):
                    preferences[key] = "<unavailable>"
                continue
            if _is_sensitive_pref_key(str(key)):
                preferences[key] = "<redacted>"
                continue
            try:
                value = preferences_controller.get(key)
                if isinstance(value, str):
                    value = sanitize_error_message(value)
                elif isinstance(value, dict):
                    value = {
                        k: (sanitize_error_message(str(v)) if isinstance(v, str) else v)
                        for k, v in value.items()
                    }
                preferences[key] = value
            except (OSError, RuntimeError, AttributeError):
                preferences[key] = "<unavailable>"
    except (OSError, RuntimeError, AttributeError) as e:
        logger.debug(f"Could not collect preferences: {e}")

    return preferences


def collect_a2s_stats(a2s_orchestrator: Any) -> dict[str, Any]:
    """Collect A2S query orchestrator statistics.

    Args:
        a2s_orchestrator: The A2S orchestrator instance.

    Returns:
        Dictionary of A2S statistics, or empty dict if unavailable.
    """
    stats: dict[str, Any] = {}
    if a2s_orchestrator is None:
        return stats

    try:
        stats = a2s_orchestrator.get_query_stats()
    except (OSError, RuntimeError, AttributeError) as e:
        logger.debug(f"Could not collect A2S stats: {e}")
        return {}

    return stats


def _resolve_service_call(service: Any, *names: str) -> Any:
    """Call the first existing method among ``names`` and await its result.

    Steam service probes are ``async def``; the report generator is
    synchronous, so coroutine results are executed on the shared
    AsyncRuntime and waited on briefly. Returns ``"<unavailable>"`` when no
    candidate method exists or the call fails.
    """
    for name in names:
        method = getattr(service, name, None)
        if not callable(method):
            continue
        try:
            result = method()
        except (OSError, RuntimeError, AttributeError, TypeError, ValueError):
            return "<unavailable>"
        if not inspect.isawaitable(result):
            return result
        try:

            async def _await_result(awaitable: Any = result) -> Any:
                return await awaitable

            return AsyncRuntime().submit_coroutine(_await_result).result(timeout=5)
        except Exception as e:
            logger.warning("Diagnostic await failed: %s", e)
            close = getattr(result, "close", None)
            if callable(close):
                close()
            return "<unavailable>"
    return "<unavailable>"


def _resolve_window_service(main_window: Any, *names: str, ctx_key: str) -> Any:
    """Resolve a service from window attributes, falling back to the DI context.

    Services are looked up as attributes first (legacy/test injection),
    then through ``main_window._ctx`` — the composition root registers
    them under stable names but does not copy them onto the window.
    """
    for name in names:
        service = getattr(main_window, name, None)
        if service is not None:
            return service
    ctx = getattr(main_window, "_ctx", None)
    if ctx is not None:
        try:
            return ctx.get(ctx_key)
        except Exception:  # pylint: disable=broad-exception-caught
            # Diagnostic boundary: a missing/broken service must not
            # abort report generation.
            return None
    return None


def collect_steam_state(steam_integration_service: Any) -> dict[str, Any]:
    """Collect Steam integration service state.

    Args:
        steam_integration_service: The Steam integration service instance.

    Returns:
        Dictionary of Steam service state, or empty dict if unavailable.
    """
    state: dict[str, Any] = {}
    if steam_integration_service is None:
        return state

    connected = _resolve_service_call(
        steam_integration_service, "is_steam_connected", "is_connected"
    )
    state["connected"] = connected if isinstance(connected, str) else bool(connected)
    running = _resolve_service_call(
        steam_integration_service, "is_steam_running", "is_running"
    )
    state["running"] = running if isinstance(running, str) else bool(running)
    try:
        state["app_id"] = getattr(steam_integration_service, "app_id", "<unavailable>")
    except (OSError, RuntimeError, AttributeError):
        state["app_id"] = "<unavailable>"

    return state


def collect_cache_stats(cache_service: Any) -> dict[str, Any]:
    """Collect cache service statistics.

    Args:
        cache_service: The cache service instance.

    Returns:
        Dictionary of cache statistics, or empty dict if unavailable.
    """
    stats: dict[str, Any] = {}
    if cache_service is None:
        return stats

    try:
        # ServersCacheService exposes get_cache_stats(); other cache
        # services may only implement get_stats().
        method = getattr(cache_service, "get_cache_stats", None) or getattr(
            cache_service, "get_stats", None
        )
        if callable(method):
            result = method()
            if isinstance(result, dict):
                stats = result
    except (OSError, RuntimeError, AttributeError) as e:
        logger.debug(f"Could not collect cache stats: {e}")
        return {}

    return stats


def generate_diagnostic_report(
    main_window: Any,
    output_path: Path,
) -> bool:
    """Generate a diagnostic report and write it to a JSON file.

    Args:
        main_window: The main window instance containing services and widgets.
        output_path: Path where the report file should be written.

    Returns:
        True if the report was written successfully, False otherwise.
    """
    try:
        report_data: dict[str, Any] = {
            "timestamp": datetime.now(UTC).isoformat(),
            "application": {
                "version": get_version(),
                "python_version": sys.version,
                "platform": platform.platform(),
                "processor": platform.processor(),
            },
            "logs": "",
            "preferences": {},
            "a2s_stats": {},
            "steam_state": {},
            "cache_stats": {},
        }

        # Collect logs from console widget
        report_data["logs"] = collect_logs(main_window)

        # Collect preferences from preferences controller
        preferences_controller = getattr(main_window, "preferences_controller", None)
        report_data["preferences"] = collect_preferences(preferences_controller)

        # Collect A2S stats — the query service exposes the orchestrator's
        # statistics and is registered in the DI context.
        a2s_orchestrator = _resolve_window_service(
            main_window,
            "_a2s_orchestrator",
            "a2s_orchestrator",
            "a2s_query_service",
            "_a2s_query_service",
            ctx_key="a2s_query_service",
        )
        report_data["a2s_stats"] = _sanitize_report_value(
            collect_a2s_stats(a2s_orchestrator)
        )

        # Collect Steam state
        steam_integration_service = getattr(
            main_window, "_steam_integration_service", None
        ) or getattr(main_window, "steam_integration_service", None)
        report_data["steam_state"] = _sanitize_report_value(
            collect_steam_state(steam_integration_service)
        )

        # Collect cache stats — registered in the DI context, not stored
        # as a window attribute.
        cache_service = _resolve_window_service(
            main_window,
            "_servers_cache_service",
            "servers_cache_service",
            ctx_key="servers_cache_service",
        )
        report_data["cache_stats"] = _sanitize_report_value(
            collect_cache_stats(cache_service)
        )

        # Write report to compressed file
        output_path.parent.mkdir(parents=True, exist_ok=True)
        with open(output_path, "w", encoding="utf-8") as f:
            json.dump(report_data, f, indent=2, default=str)

        # Companion plain-text log file: the JSON "logs" field is a single
        # escaped string that no editor renders readably.
        logs_text = report_data.get("logs")
        if isinstance(logs_text, str) and logs_text:
            log_path = output_path.with_suffix(".log")
            try:
                log_path.write_text(logs_text, encoding="utf-8")
            except OSError as e:
                logger.warning(f"Could not write companion log file: {e}")

        logger.info(f"Diagnostic report written to {output_path}")
        return True

    except (OSError, RuntimeError, ValueError, TypeError) as e:
        logger.error(f"Failed to generate diagnostic report: {e}")
        return False
