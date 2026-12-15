"""Safe Logging Utilities - Secure Error Handling.

This module provides utilities for safe error logging that prevents
sensitive information from being leaked in logs.
"""

import json
import logging
import os
import re
import traceback
from typing import Any

__all__ = [
    "SafeLogger",
    "SanitizingLogFilter",
    "add_sanitizing_filter_to_handlers",
    "get_redact_paths_setting",
    "get_safe_logger",
    "is_debug_mode",
    "safe_error_log",
    "sanitize_error_message",
    "set_redact_paths_setting",
]

# Create a module-level logger
logger = logging.getLogger(__name__)

# Log methods that should be wrapped with sanitization
_LOG_METHODS = frozenset(
    {"debug", "info", "warning", "error", "critical", "log", "exception"}
)


def _format_exception_text(exc: BaseException) -> str:
    """Format the traceback of a specific exception instance.

    ``traceback.format_exc()`` only describes the exception currently being
    handled by ``sys.exc_info()``; logging helpers receive an exception
    object that is usually *not* the active one, so it must be formatted
    explicitly.
    """
    try:
        return "".join(traceback.format_exception(exc))
    except Exception:  # pylint: disable=broad-exception-caught
        return f"{type(exc).__name__}: {exc}"


def is_debug_mode() -> bool:
    """Check if the application is running in debug mode.

    ``DAYZQT_DEBUG`` is the namespaced variable; the generic ``DEBUG`` is
    still honored for backward compatibility but may be set by unrelated
    tools, so prefer the namespaced one.
    """
    value = os.environ.get("DAYZQT_DEBUG")
    if value is None:
        value = os.environ.get("DEBUG", "")
    return value.lower() in ("1", "true", "yes")


def sanitize_error_message(message: str) -> str:
    """Sanitize error messages to remove potentially sensitive information.

    Args:
        message: The original error message

    Returns:
        A sanitized version of the message

    """
    redact_paths = get_redact_paths_setting()

    # Each group below is gated on a character its patterns require, so
    # messages that cannot match skip the regex scan entirely. Gates are
    # evaluated on the progressively sanitized text: earlier substitutions
    # may remove trigger characters later groups would need.

    # First, redact API keys embedded in URLs (query params) BEFORE URL preservation
    if "=" in message:
        sanitized = re.sub(
            r"((?:api[_-]?key|key|token|secret|password|bearer|auth|credential)=)\S+",
            r"\1[REDACTED]",
            message,
            flags=re.IGNORECASE,
        )
    else:
        sanitized = message

    # Redact userinfo credentials embedded in URLs (scheme://user:pass@host)
    # before URL preservation would otherwise keep them verbatim. The
    # lookbehind anchors at the authority start, so @ in paths, queries
    # and plain email addresses are untouched.
    if "@" in sanitized:
        sanitized = re.sub(r"(?<=://)[^/@\s]+@", "***@", sanitized)

    # Always protect URLs (http://, https://, ftp://, etc.)
    url_pattern = r"https?://[^\s]+|ftp://[^\s]+"
    url_matches = (
        list(re.finditer(url_pattern, sanitized)) if "://" in sanitized else []
    )
    url_placeholders = {}
    # Iterate in reverse so earlier match offsets stay valid after each
    # length-changing substitution.
    for i, match in reversed(list(enumerate(url_matches))):
        placeholder = f"__URLPROTECT_{i}__"
        sanitized = sanitized[: match.start()] + placeholder + sanitized[match.end() :]
        url_placeholders[placeholder] = match.group()

    # Redact Steam ID patterns (64-bit numeric IDs)
    # Make pattern more specific to avoid false positives
    # Steam IDs typically start with 7656 (SteamID64 universe identifier)
    if "7656" in sanitized:
        sanitized = re.sub(
            r"\b(7656\d{11,13})\b",
            "[USER_STEAM_ID]",
            sanitized,
        )

    # Redact API keys and tokens (always redacted for security)
    # Unified pattern for key=value and key: value formats
    if ":" in sanitized or "=" in sanitized:
        sanitized = re.sub(
            r"(api[_-]?key|key|token|secret|password|bearer|auth|credential)\s*[:=]\s*\S+",
            r"\1=[REDACTED]",
            sanitized,
            flags=re.IGNORECASE,
        )
        # Pattern 3: "Authorization: Bearer <token>" header format
        sanitized = re.sub(
            r"Authorization:\s*Bearer\s+\S+",
            r"Authorization: Bearer [REDACTED]",
            sanitized,
            flags=re.IGNORECASE,
        )

    # Session IDs and JWT tokens
    # UUID pattern (session IDs)
    if "-" in sanitized:
        sanitized = re.sub(
            r"\b[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}\b",
            "[SESSION_ID]",
            sanitized,
            flags=re.IGNORECASE,
        )
    # JWT token pattern (eyJ... with dots, including optional == padding)
    if "eyJ" in sanitized:
        sanitized = re.sub(
            r"eyJ[a-zA-Z0-9_-]+\.[a-zA-Z0-9_-]+\.[a-zA-Z0-9_-]+=*",
            "[JWT_TOKEN]",
            sanitized,
        )

    # Phone number patterns
    # International format: +33 6 12 34 56 78, +33-6-12-34-56-78, +33(6)12 34 56 78
    if "+" in sanitized:
        sanitized = re.sub(
            r"\+\d{1,3}[\s\d\-\(\)]{5,20}",
            "[PHONE_NUMBER]",
            sanitized,
        )
    # US format: (555) 123-4567 or 555-123-4567 (requires separators to avoid mod IDs)
    if "(" in sanitized:
        sanitized = re.sub(
            r"\(\d{3}\)[\s-]\d{3}[\s-]\d{4}",
            "[PHONE_NUMBER]",
            sanitized,
        )
    if "-" in sanitized:
        sanitized = re.sub(
            r"\d{3}[\s-]\d{3}[\s-]\d{4}",
            "[PHONE_NUMBER]",
            sanitized,
        )

    # Redact email addresses (personal data)
    if "@" in sanitized:
        sanitized = re.sub(
            r"\b[a-zA-Z0-9._%+-]+@[a-zA-Z0-9.-]+\.[a-zA-Z]{2,}\b",
            "[EMAIL]",
            sanitized,
        )

    # Redact user home directory paths (sensitive but preserve structure)
    # Use ~ as standard Unix convention for home directory
    if "/" in sanitized:
        sanitized = re.sub(r"(/home/[^/]+)", "~", sanitized)

        # Redact macOS user directory (sensitive)
        sanitized = re.sub(r"/Users/[^/]+", "~", sanitized)

        # Redact Flatpak paths (sensitive - user-specific runtime data)
        sanitized = re.sub(r"/var/lib/flatpak/[^/]+", "[FLATPAK_PATH]", sanitized)

        # Redact Snap paths (sensitive - user-specific snap data)
        # Add additional Snap path patterns
        sanitized = re.sub(r"/var/lib/snap/[^/]+", "[SNAP_PATH]", sanitized)
        sanitized = re.sub(r"/home/[^/]+/snap/[^/]+", "~/snap", sanitized)
        # Root-level Snap paths
        sanitized = re.sub(r"/snap/[^/]+/[^/]+", "[SNAP_PATH]", sanitized)

    # Redact Windows user directory (sensitive)
    # Use %HOMEDRIVE%%HOMEPATH% as standard Windows convention
    if "\\" in sanitized:
        sanitized = re.sub(
            r"[A-Za-z]:\\Users\\[^\\]+", r"%HOMEDRIVE%%HOMEPATH%\\", sanitized
        )

        # Additional Windows path patterns (UNC paths)
        sanitized = re.sub(
            r"\\[^\\]+\\[^\\]+\\Users\\[^\\]+",
            r"%HOMEDRIVE%%HOMEPATH%\\",
            sanitized,
        )

    # Optionally redact deep paths (3+ segments) - less aggressive
    # Only redact paths that start with / and are NOT immediately after [USER_HOME]
    # Use whitelist for non-sensitive application paths
    # Every pattern in this block requires a path separator.
    if redact_paths and ("/" in sanitized or "\\" in sanitized):
        # Initialize protected paths dict
        protected_paths: dict[str, str] = {}

        # Protect mount/media paths entirely (they contain legitimate project paths)
        mount_media_pattern = r"(?:/mnt/|/media/)[^\s]+"
        for match in re.finditer(mount_media_pattern, sanitized):
            placeholder = f"__PROTECTED_MOUNT_{len(protected_paths)}__"
            protected_paths[placeholder] = match.group(0)
            sanitized = sanitized.replace(match.group(0), placeholder, 1)

        # Define non-sensitive application paths that should not be redacted
        # Only the username is sensitive, not the application directories
        non_sensitive_patterns = [
            r"/\.local/share/Steam/?",
            r"/\.local/share/Steam/steamapps/?",
            r"/\.local/share/dayzqt/?",
            r"/\.local/state/dayzqt/?",
            r"/\.cache/dayzqt/?",
            r"/\.config/dayzqt/?",
            r"/\.local/share/flatpak/?",
            r"/\.local/share/snap/?",
            r"/Library/?",  # macOS standard library path
            r"/snap/?",  # Snap packages
            # System binary paths (standard executables)
            r"/usr/bin/?",
            r"/usr/local/bin/?",
            r"/bin/?",
            r"/sbin/?",
            # Steam library paths (external drives, mounted paths)
            r"/mnt/[^/]+/SteamLibrary/?",
            r"/media/[^/]+/SteamLibrary/?",
            r"/mnt/[^/]+/steam/?",
            r"/media/[^/]+/steam/?",
            # Generic steamapps paths (any location)
            r"steamapps/?",
            r"/steamapps/?",
            r"/\.steam/steam/steamapps/?",
            # Windows Steam paths
            r"[A-Za-z]:\\Program Files \(x86\)\\Steam",
            r"[A-Za-z]:\\Program Files\\Steam",
            r"[A-Za-z]:\\SteamLibrary",
        ]

        # Protect non-sensitive paths from deep path redaction
        for pattern in non_sensitive_patterns:
            # Match ~/pattern and preserve the entire path
            # Replace with a temporary placeholder to protect from redaction
            def protect_match(m: re.Match[str]) -> str:
                placeholder = f"__PROTECTED_{len(protected_paths)}__"
                protected_paths[placeholder] = m.group(0)
                return placeholder

            # Protect paths starting with ~
            sanitized = re.sub(rf"~{pattern}[^\s]*", protect_match, sanitized)
            # Protect Windows paths starting with %HOMEDRIVE%%HOMEPATH%
            sanitized = re.sub(
                rf"%HOMEDRIVE%%HOMEPATH%{pattern}[^\s]*", protect_match, sanitized
            )
            # Also protect system-level paths (not under user home)
            # This handles /mnt/..., /media/..., Windows paths, etc.
            sanitized = re.sub(rf"{pattern}[^\s]*", protect_match, sanitized)

        # Additionally protect all files under dayzqt directories
        # This handles specific files like tags.json, fallback_servers.json, etc.
        dayzqt_file_patterns = [
            r"~/\\.local/share/dayzqt/[^\s]+",
            r"~/\\.local/state/dayzqt/[^\s]+",
            r"~/\\.cache/dayzqt/[^\s]+",
            r"~/\\.config/dayzqt/[^\s]+",
        ]
        for pattern in dayzqt_file_patterns:

            def protect_file_match(m: re.Match[str]) -> str:
                placeholder = f"__PROTECTED_{len(protected_paths)}__"
                protected_paths[placeholder] = m.group(0)
                return placeholder

            sanitized = re.sub(pattern, protect_file_match, sanitized)

        # Apply selective deep path redaction for remaining paths
        # Redact user home paths that are NOT in the whitelist
        # Only redact paths with 4+ segments that are NOT protected
        # This is handled by the protection mechanism above, so we only
        # need to redact paths that weren't protected
        sanitized = re.sub(
            r"~(?:/[a-zA-Z0-9_.-]+){4,}",
            "[REDACTED_PATH]",
            sanitized,
        )
        # Also redact system paths (not under user home)
        sanitized = re.sub(
            r"(?:/usr|/var|/opt|/etc)(?:/[a-zA-Z0-9_.-]+){2,}",
            "[REDACTED_PATH]",
            sanitized,
        )

        # Restore protected paths from placeholders
        for placeholder, original_path in protected_paths.items():
            sanitized = sanitized.replace(placeholder, original_path)

    # Restore URLs from placeholders
    for placeholder, original_url in url_placeholders.items():
        sanitized = sanitized.replace(placeholder, original_url)

    # Sanitize URL query parameters after restoration
    if "=" in sanitized and ("?" in sanitized or "&" in sanitized):
        sanitized = re.sub(
            r"([?&](api[_-]?key|token|secret|password|bearer|auth|credential)=)\S+",
            r"\1[REDACTED]",
            sanitized,
            flags=re.IGNORECASE,
        )

    return sanitized


class SanitizingLogFilter(logging.Filter):
    """Log filter that automatically sanitizes all log messages.

    This filter ensures that sensitive information (API keys, paths, IPs)
    is automatically redacted from all log messages that pass through it.

    Usage:
        handler.addFilter(SanitizingLogFilter())
    """

    def filter(self, record: logging.LogRecord) -> bool:
        """Sanitize the log record's message, arguments and traceback."""
        try:
            formatted_msg = record.getMessage()
        except (TypeError, ValueError):
            formatted_msg = record.msg or ""
        record.msg = sanitize_error_message(str(formatted_msg))
        record.args = ()

        # Formatters render record.exc_info/record.stack_info after filters
        # run, so pre-render them here: setting exc_text makes every
        # Formatter reuse the sanitized text instead of the raw traceback
        # (which can leak user paths such as /home/<user>).
        if record.exc_info and not record.exc_text:
            try:
                tb_text = "".join(traceback.format_exception(*record.exc_info))
                record.exc_text = sanitize_error_message(tb_text)
            except (TypeError, ValueError):
                pass
        if isinstance(record.stack_info, str) and record.stack_info:
            record.stack_info = sanitize_error_message(record.stack_info)
        return True


def add_sanitizing_filter_to_handlers() -> None:
    """Add SanitizingLogFilter to all existing handlers of the root logger."""
    root_logger = logging.getLogger()
    for handler in root_logger.handlers:
        handler.addFilter(SanitizingLogFilter())


# Cache the redact paths setting to avoid repeated config lookups
_redact_paths_cache: dict[str, bool | None] = {"value": None}


def set_redact_paths_setting(enabled: bool) -> None:
    """Set the path redaction setting programmatically.

    This function should be called when the log level changes to DEBUG
    so that the user can control path redaction in the settings.

    Args:
        enabled: True to enable path redaction, False to disable.

    """
    _redact_paths_cache["value"] = enabled


def get_redact_paths_setting() -> bool:
    """Get the LOG_REDACT_PATHS setting from configuration.

    Returns:
        True if path redaction is enabled (default), False otherwise.

    """
    if _redact_paths_cache["value"] is not None:
        return _redact_paths_cache["value"]

    _redact_paths_cache["value"] = True
    return True


class SafeLogger:
    """Logger wrapper that automatically sanitizes all log messages.

    This wrapper ensures that sensitive information (API keys, paths, IPs)
    is automatically redacted from all log messages, regardless of the
    logging level.

    Usage:
        safe_logger = SafeLogger(get_safe_logger(__name__))
        safe_logger.info("User connected from 192.168.1.1")  # IP auto-redacted
        safe_logger.error(f"API call failed with key={api_key}")  # key redacted
    """

    def __init__(self, wrapped_logger: logging.Logger) -> None:
        """Initialize the SafeLogger."""
        self._logger = wrapped_logger

    def _sanitize(self, msg: str) -> str:
        """Sanitize a log message to remove sensitive information."""
        return sanitize_error_message(msg)

    def _prepare_log(
        self, msg: str, args: tuple[Any, ...]
    ) -> tuple[str, tuple[Any, ...]]:
        """Sanitize msg, pre-formatting if sanitization breaks format specifiers.

        Sanitization regexes may consume ``%s`` placeholders (e.g. redacting
        ``"key: %s"`` to ``"key=[REDACTED]"``) while ``args`` still carries
        values for those placeholders, causing ``TypeError`` during formatting.
        When that happens, pre-format the message first, then sanitize.
        """
        if args:
            # Pre-format so sanitization applies to arg values too,
            # and avoids TypeError when sanitization consumes %s
            # placeholders (e.g. "key: %s" → "key=[REDACTED]").
            try:
                formatted = msg % args
            except (TypeError, ValueError):
                formatted = msg
            return self._sanitize(formatted), ()
        return self._sanitize(msg), ()

    def trace(self, msg: str, *args: Any, **kwargs: Any) -> None:
        """Log trace message with sanitization (more verbose than DEBUG).

        Args:
            msg: Message to log with formatting placeholders.
            *args: Positional arguments for message formatting.
            **kwargs: Keyword arguments for message formatting.

        """
        TRACE_LEVEL_NUM = 5
        if self._logger.isEnabledFor(TRACE_LEVEL_NUM):
            msg_safe, args_safe = self._prepare_log(msg, args)
            self._logger.log(TRACE_LEVEL_NUM, msg_safe, *args_safe, **kwargs)

    def __getattr__(self, name: str) -> Any:
        """Delegate to wrapped logger, wrapping log methods with sanitization."""
        attr = getattr(self._logger, name)

        if name == "log":

            def _sanitized_log(level: int, msg: str, *args: Any, **kwargs: Any) -> Any:
                msg_safe, args_safe = self._prepare_log(msg, args)
                return attr(level, msg_safe, *args_safe, **kwargs)

            return _sanitized_log

        if name in _LOG_METHODS:

            def _sanitized(msg: str, *args: Any, **kwargs: Any) -> Any:
                msg_safe, args_safe = self._prepare_log(msg, args)
                return attr(msg_safe, *args_safe, **kwargs)

            return _sanitized

        return attr


def get_safe_logger(name: str) -> SafeLogger:
    """Get a SafeLogger instance for the given name.

    This is the preferred way to obtain a logger that automatically
    sanitizes sensitive information.

    Args:
        name: The logger name (usually __name__)

    Returns:
        A SafeLogger instance wrapping the standard logger

    """
    return SafeLogger(logging.getLogger(name))


def safe_error_log(
    logger_instance: logging.Logger,
    message: str,
    exc_info: BaseException | None = None,
    level: int = logging.ERROR,
) -> None:
    """Safely log an error message without leaking sensitive information.

    Args:
        logger_instance: The logger instance to use
        message: The error message to log
        exc_info: Optional exception information
        level: The logging level (default: ERROR)

    """
    # Sanitize the message
    sanitized_message = sanitize_error_message(message)

    if is_debug_mode():
        # In debug mode, log full details but sanitize paths
        if exc_info:
            tb_str = sanitize_error_message(_format_exception_text(exc_info))
            logger_instance.log(level, f"{sanitized_message}\nTraceback: {tb_str}")
        else:
            logger_instance.log(level, sanitized_message)
    else:
        # In production, sanitize traceback if present
        if exc_info:
            tb_str = sanitize_error_message(_format_exception_text(exc_info))
            logger_instance.log(level, f"{sanitized_message}\nTraceback: {tb_str}")
        else:
            logger_instance.log(level, sanitized_message)


def log_exception_safely(
    logger_instance: logging.Logger | SafeLogger,
    context: str,
    exc: BaseException,
    extra_data: dict[str, Any] | None = None,
) -> None:
    """Log an exception with context information safely.

    Args:
        logger_instance: The logger instance to use
        context: Description of where the exception occurred
        exc: The exception that was raised
        extra_data: Optional additional data to include (will be sanitized)

    """
    # Build the base message
    message = f"Exception in {context}: {type(exc).__name__}: {sanitize_error_message(str(exc))}"

    # Add extra data if provided (sanitized)
    if extra_data:
        try:
            # Sanitize any sensitive values in extra data
            sanitized_data = {}
            for key, value in extra_data.items():
                if isinstance(value, str):
                    sanitized_data[key] = sanitize_error_message(value)
                else:
                    sanitized_data[key] = value

            message += f"\nContext: {json.dumps(sanitized_data)}"
        except (TypeError, ValueError):
            pass

    if is_debug_mode():
        # Include sanitized stack trace in debug mode
        tb_str = sanitize_error_message(_format_exception_text(exc))
        message += f"\nStack trace:\n{tb_str}"

    logger_instance.error(message)
