"""Data models and constants for DayZ game launching operations."""

from dataclasses import dataclass, field
from typing import Any


@dataclass
class GameLaunchResult:
    """Result of launch attempt.

    Attributes:
        success: Whether the launch attempt was successful.
        message: Descriptive message about the launch attempt.
        launch_params: Launch parameters built for the game.
        downloaded_mods: List of mod IDs that were downloaded.

    """

    success: bool
    message: str = ""
    launch_params: dict[str, Any] | None = None
    downloaded_mods: list[str] = field(default_factory=list)
    downloaded_size: int = 0

    def __post_init__(self) -> None:
        """Initialize optional fields with their default empty values."""
        if self.launch_params is None:
            self.launch_params = {}

    def __bool__(self) -> bool:
        """Return True when the launch attempt was successful."""
        return self.success


@dataclass
class ModValidationStatus:
    """Result of mod validation.

    Attributes:
        all_present: Whether all mods are present and valid.
        missing_mods: List of missing mod IDs.

    """

    all_present: bool
    missing_mods: list[str] = field(default_factory=list)
