"""CLI application context factory.

Builds the business-only application context (no GUI services, synchronous
signal delivery).

"""

from __future__ import annotations

from core.application_context import ApplicationContext
from core.composition_root import create_application_context


def create_cli_context() -> ApplicationContext:
    """Create an ApplicationContext with business services only."""
    return create_application_context(signal_marshal=None)
