"""Server dict flag helpers.

Small predicates that normalize the heterogeneous ``password`` field found
in server payloads (bool from A2S ``visibility``, raw API values from other
sources) into a single boolean decision.
"""

from typing import Any


def is_server_passworded(server: dict[str, Any]) -> bool:
    """Return True when the server dict flags a password-protected server.

    Args:
        server: Server data dictionary.

    Returns:
        True if the ``password`` field indicates the server requires a
        password. String values are compared case-insensitively so API
        payloads like ``"false"`` are not treated as truthy.

    """
    raw = server.get("password")
    if isinstance(raw, str):
        return raw.strip().lower() in ("true", "1", "yes")
    return bool(raw)
