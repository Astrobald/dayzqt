"""GUI Common Components.

Only the package-level re-exports that are consumed through
``from gui.common import X`` are exposed here; every other module is
imported directly via its submodule path.

The modules in this package are Qt components shared without business
domain logic; do not add business logic here.
"""

from ..theming.theme_manager import IThemeManager
from .log_handler import QtLogHandler

__all__ = ["IThemeManager", "QtLogHandler"]
