"""ACF repair report data type."""

from dataclasses import dataclass, field


@dataclass
class AcfRepairReport:
    """Outcome of an automatic ACF repair.

    Attributes:
        requested_mod_ids: Mod IDs the repair was asked to remove.
        removed_mod_ids: Mod IDs actually removed from the ACF files.
        ok: Whether the repair completed and the ACF validated.
        error: Failure description when ``ok`` is False, None otherwise.

    """

    requested_mod_ids: list[str] = field(default_factory=list)
    removed_mod_ids: list[str] = field(default_factory=list)
    ok: bool = True
    error: str | None = None
