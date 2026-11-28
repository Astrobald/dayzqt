"""Display server session detection shared across services.

Centralizes the Wayland/X11 session probes so the Steam client backend
selection and other components agree on what "Wayland session" means.
"""

import os

__all__ = ["is_wayland_session"]


def is_wayland_session() -> bool:
    """Return True when the current session is a Wayland session.

    Detection order:
    1. ``XDG_SESSION_TYPE=wayland``
    2. ``WAYLAND_DISPLAY`` set (covers nested/compositor edge cases where
       XDG_SESSION_TYPE is unset or wrong)
    """
    if os.environ.get("XDG_SESSION_TYPE", "").lower() == "wayland":
        return True
    return bool(os.environ.get("WAYLAND_DISPLAY"))
