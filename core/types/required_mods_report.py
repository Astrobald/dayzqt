"""Required mods report data type."""

from dataclasses import dataclass, field


@dataclass(frozen=True)
class RequiredModsReport:
    """Aggregated required mods with their resolution status.

    Attributes:
        mod_ids: Union of the mod IDs required by all favorite servers.
        unresolved_servers: Names of favorite servers whose mod list could
            not be determined (offline, A2S timeout, unavailable API).
            When non-empty, ``mod_ids`` is a lower bound: mods used by
            those servers are missing, so it must not be used to
            decide which installed mods are safe to delete.
        total_servers: Number of favorite servers aggregated.

    """

    mod_ids: set[str] = field(default_factory=set)
    unresolved_servers: list[str] = field(default_factory=list)
    total_servers: int = 0

    @property
    def is_complete(self) -> bool:
        """Whether every favorite server had its mod list resolved."""
        return not self.unresolved_servers
