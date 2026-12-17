"""Required mods report data type."""

from dataclasses import dataclass, field


@dataclass(frozen=True)
class RequiredModsReport:
    """Aggregated required mods with their resolution status.

    Attributes:
        mod_ids: Union of the numeric mod IDs required by all favorite
            servers. Kept complete (unresolvable items included) so
            callers deciding which installed mods are safe to delete
            never see a required mod as unused.
        unresolved_servers: Names of favorite servers whose mod list could
            not be determined (offline, A2S timeout, unavailable API).
            When non-empty, ``mod_ids`` is a lower bound: mods used by
            those servers are missing, so it must not be used to
            decide which installed mods are safe to delete.
        total_servers: Number of favorite servers aggregated.
        non_installable_mods: Required mod IDs that are not Workshop
            numeric IDs (e.g., local mods, placeholders).
        unresolved_mods: Subset of ``mod_ids`` whose Workshop item could
            not be resolved (item missing or metadata unavailable).
            They stay in ``mod_ids`` — they are required, just not
            installable through the Workshop.

    """

    mod_ids: set[str] = field(default_factory=set)
    unresolved_servers: list[str] = field(default_factory=list)
    total_servers: int = 0
    non_installable_mods: list[str] = field(default_factory=list)
    unresolved_mods: list[str] = field(default_factory=list)

    @property
    def installable_mod_ids(self) -> set[str]:
        """Required mod IDs that resolved to a Workshop item."""
        return self.mod_ids - set(self.unresolved_mods)

    @property
    def is_complete(self) -> bool:
        """Whether every favorite server had its mod list resolved."""
        return not self.unresolved_servers
