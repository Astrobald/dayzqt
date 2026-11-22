"""A2S Data Classes Module.

This module provides data classes for A2S query services, shared between
synchronous and asynchronous implementations. These classes represent the
structure of server information returned by the Source Engine A2S protocol.

Classes:
    DayzMod: Represents a DayZ server mod.
    ServerInfo: Basic server information from A2S_INFO query.
    DayzRules: Complete DayZ rules response from A2S_RULES binary decoding.
    A2SQueryResult: Complete A2S query result.

Note:
    All dataclasses use slots for memory efficiency.

"""

from dataclasses import dataclass
from enum import Enum, auto


class ModStatus(Enum):
    """Status of a DayZ server or mod."""

    MODDED = auto()
    VANILLA = auto()
    UNKNOWN = auto()


@dataclass(slots=True)
class DayzMod:
    """Represents a DayZ server mod.

    Attributes:
        hash: Mod hash identifier.
        workshop_id_len: Length of workshop ID.
        workshop_id: Steam Workshop ID.
        name: Mod name.

    """

    hash: int
    workshop_id_len: int
    workshop_id: int
    name: str


@dataclass(slots=True)
class ServerInfo:
    """Basic server information from A2S_INFO query.

    Contains comprehensive server metadata including player counts,
    server type, environment, VAC status, version, and optional mod list.

    Attributes:
        protocol: Protocol version.
        name: Server name.
        map_name: Map name.
        map: Map name (alias for map_name).
        folder: Server folder.
        game: Game name.
        app_id: Application ID.
        players: Current player count.
        max_players: Maximum player count.
        bots: Bot count.
        server_type: Server type character.
        environment: Environment character.
        visibility: Visibility flag (True if private/passworded).
        vac: VAC secured flag.
        version: Server version.
        port: Server port.
        steam_id: Steam ID.
        game_port: Game port.
        spec_port: Spectator port.
        tags: Optional list of server tags.
        region: Region code.
        private_address: Private address.
        ping: Ping in milliseconds.
        keywords: Server keywords.
        game_id: Game ID.
        mods: Optional list of DayZ mods.

    """

    protocol: int
    name: str
    map_name: str
    map: str = ""
    folder: str = ""
    game: str = ""
    app_id: int = 0
    players: int = 0
    max_players: int = 0
    bots: int = 0
    server_type: str = ""
    environment: str = ""
    visibility: int = 0
    vac: int = 0
    version: str = ""
    port: int = 0
    steam_id: int = 0
    game_port: int = 0
    spec_port: int = 0
    tags: list[str] | None = None
    region: int = 0
    private_address: str = ""
    ping: float | None = None
    keywords: str = ""
    game_id: int = 0
    mods: list[DayzMod] | None = None

    def __post_init__(self) -> None:
        """Initialize optional lists and sync the map field with map_name."""
        if self.tags is None:
            self.tags = []
        if self.map_name != self.map and not self.map:
            self.map = self.map_name

    @property
    def modded(self) -> bool:
        """True if the server has mods (from A2S mods list or keywords)."""
        if self.mods is not None:
            return len(self.mods) > 0
        return bool(self.keywords and "mod" in self.keywords.lower().split(","))


@dataclass(slots=True)
class DayzRules:
    """Complete DayZ rules response from A2S_RULES binary decoding.

    Compatible with dayzquery reference implementation. Contains
    comprehensive server metadata including DLCs, mods, signatures,
    and build information.

    Attributes:
        protocol_version: Protocol version.
        overflow_flags: Overflow flags.
        dlc_flags: DLC flags.
        dlcs: List of DLC hashes.
        mods_count: Number of mods.
        mods: List of DayZ mods.
        signatures_count: Number of signatures.
        signatures: List of signature names.
        allowed_build: Allowed build flag.
        dedicated: Dedicated server flag.
        island: Island name.
        language: Language code.
        platform: Platform name.
        required_build: Required build version.
        required_version: Required version.
        time_left: Time remaining.
        description: Server description.

    """

    protocol_version: int = 0
    overflow_flags: int = 0
    dlc_flags: int = 0
    dlcs: list[int] | None = None
    mods_count: int = 0
    mods: list[DayzMod] | None = None
    signatures_count: int = 0
    signatures: list[str] | None = None
    allowed_build: bool = False
    dedicated: bool = False
    island: str = ""
    language: int = 0
    platform: str = ""
    required_build: str = ""
    required_version: str = ""
    time_left: int = 0
    description: str = ""

    def __post_init__(self) -> None:
        """Initialize optional DLC, mod and signature lists to empty."""
        if self.dlcs is None:
            self.dlcs = []
        if self.mods is None:
            self.mods = []
        if self.signatures is None:
            self.signatures = []


@dataclass(slots=True)
class A2SQueryResult:
    """Complete A2S query result.

    Aggregates all A2S query responses into a single result object.

    Attributes:
        server_info: Server information from A2S_INFO query.
        rules: Server rules from A2S_RULES query.
        error: Error message if query failed.
        ping: Ping in milliseconds.

    """

    server_info: ServerInfo | None = None
    rules: dict[str, str] | None = None
    error: str | None = None
    ping: float | None = None
