"""DayZQt - CLI entry point (no GUI).

Runs the business layer without any GUI toolkit.

"""

from __future__ import annotations

import sys

from core.cli.main import main

if __name__ == "__main__":
    sys.exit(main())
