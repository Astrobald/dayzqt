"""Process memory introspection helpers."""

import psutil


def get_process_rss_bytes() -> int | None:
    """Return the current process resident set size in bytes.

    Returns ``None`` when memory information cannot be read.
    """
    try:
        return psutil.Process().memory_info().rss
    except Exception:  # pylint: disable=broad-exception-caught
        # Diagnostic helper: memory stats must never break callers.
        return None
