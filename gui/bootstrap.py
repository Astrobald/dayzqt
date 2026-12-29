"""Frontend bootstrap registry.

Resolution is lazy so importing ``gui`` never pulls in GTK/JS toolkits.
"""

from __future__ import annotations

from typing import Any

# Frontend registry: maps a frontend name to its entry point (``module:attr``).
_FRONTENDS: dict[str, str] = {
    "qt": "gui.qt_app:main_qt",
}


def list_frontends() -> list[str]:
    """Return the sorted list of registered frontend names."""
    return sorted(_FRONTENDS)


def resolve(name: str) -> Any:
    """Resolve a frontend entry point by name.

    Args:
        name: Frontend identifier (see :func:`list_frontends`).

    Returns:
        The frontend entry point callable.

    Raises:
        KeyError: If the name is not registered.

    """
    import importlib

    if name not in _FRONTENDS:
        raise KeyError(
            f"Unknown frontend '{name}'. Available: {', '.join(list_frontends())}"
        )
    module_path, attr = _FRONTENDS[name].split(":")
    module = importlib.import_module(module_path)
    return getattr(module, attr)
