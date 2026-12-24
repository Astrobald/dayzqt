"""A2S Protocol Parser Service.

Provides pure parsing logic for A2S (Source Engine Query) protocol responses.
No dependencies on network, cache, or rate limiting - testable in isolation.
"""

import io
import struct

from core.types.a2s_data_classes import (
    DayzMod,
    DayzRules,
    ServerInfo,
)
from core.utils.mod_id_rules import MOD_ID_PATTERN as SHARED_MOD_ID_PATTERN
from core.utils.safe_logging import get_safe_logger

logger = get_safe_logger(__name__)

# A2S response type constants
A2S_INFO_RESPONSE = 0x49
A2S_INFO_RESPONSE_LEGACY = 0x6D  # GoldSrc format
A2S_RULES_RESPONSE = 0x45

# Constants for DayZ rules decoding (copied from async_a2s_query_service.py)
ESCAPE_SEQUENCES = [
    (b"\x01\x02", b"\x00"),
    (b"\x01\x03", b"\xff"),
    (b"\x01\x01", b"\x01"),
]

# Canonical Workshop mod ID rule, shared with the API client and the GUI
# validator so every layer accepts exactly the same IDs.
MOD_ID_PATTERN = SHARED_MOD_ID_PATTERN


class A2SProtocolError(Exception):
    """Exception raised for A2S protocol-specific errors."""


class A2SParserService:
    """Parser service for A2S (Source Engine Query) protocol responses.

    This service encapsulates all parsing logic for A2S query responses,
    including Source, GoldSrc, Rules, and DayZ-specific binary decoding.

    All methods are either static or instance-based with minimal state
    (only logger). No network or cache dependencies.
    """

    def __init__(self) -> None:
        """Initialize the parser service with a logger."""
        self.logger = get_safe_logger(self.__class__.__name__)

    # Info Response Parsing
    def parse_info_response(self, data: bytes, ping: int) -> ServerInfo | None:
        """Parse the A2S_INFO response (supports both Source and GoldSrc formats).

        Args:
            data: Raw response bytes (excluding any packet header).
            ping: Measured ping in milliseconds.

        Returns:
            ServerInfo object if parsing succeeds, None otherwise.

        """
        try:
            if len(data) < 1:
                return None

            response_type = data[0]

            if response_type == A2S_INFO_RESPONSE:
                # Standard Source engine format
                return self._parse_source_info(data[1:], ping)
            elif response_type == A2S_INFO_RESPONSE_LEGACY:
                # Legacy GoldSrc format
                return self._parse_goldsrc_info(data[1:], ping)
            else:
                self.logger.warning(
                    f"Unknown A2S_INFO response type: 0x{response_type:02x}"
                )
                return None

        except (ValueError, struct.error, UnicodeDecodeError, IndexError) as e:
            self.logger.error(f"Error parsing info response: {e}")
            return None

    def _parse_source_info(self, data: bytes, ping: int) -> ServerInfo | None:
        """Parse the standard Source engine A2S_INFO response."""
        try:
            buffer = io.BytesIO(data)

            # Read protocol
            protocol = self._read_byte(buffer)

            # Read name
            name = self._read_string(buffer)

            # Read map
            map_name = self._read_string(buffer)

            # Read folder
            folder = self._read_string(buffer)

            # Read game
            game = self._read_string(buffer)

            # Read app_id
            app_id = self._read_short(buffer)

            # Read players
            players = self._read_byte(buffer)

            # Read max_players
            max_players = self._read_byte(buffer)

            # Read bots
            bots = self._read_byte(buffer)

            # Read server_type
            server_type_byte = self._read_byte(buffer)
            server_type = chr(server_type_byte)

            # Read environment
            env_byte = self._read_byte(buffer)
            environment = chr(env_byte)

            # Read visibility
            visibility_byte = self._read_byte(buffer)
            visibility = bool(visibility_byte)  # True = private/passworded

            # Read VAC
            vac = self._read_byte(buffer) == 1

            # Read version
            version = self._read_string(buffer)

            # Read EDF flag
            edf = self._read_byte(buffer)

            # Parse EDF fields if present
            keywords = None
            game_id = None
            steam_id = None
            port = None

            if edf & 0x80:  # Port
                port = self._read_short(buffer)

            if edf & 0x10:  # SteamID
                steam_id = self._read_long_long(buffer)

            if edf & 0x40:  # TV Info
                _ = self._read_short(buffer)  # TV Port
                _ = self._read_string(buffer)  # TV Name

            if edf & 0x20:  # Keywords
                keywords = self._read_string(buffer)

            if edf & 0x01:  # GameID
                game_id = self._read_long_long(buffer)

            return ServerInfo(
                protocol=protocol,
                name=name,
                map_name=map_name,
                folder=folder,
                game=game,
                app_id=app_id,
                players=players,
                max_players=max_players,
                bots=bots,
                server_type=server_type,
                environment=environment,
                visibility=visibility,
                vac=vac,
                version=version,
                ping=ping,
                keywords=keywords or "",
                game_id=game_id or 0,
                steam_id=steam_id or 0,
                port=port or 0,
            )
        except (
            ValueError,
            struct.error,
            UnicodeDecodeError,
            IndexError,
            A2SProtocolError,
        ) as e:
            self.logger.error(f"Error parsing Source info response: {e}")
            return None

    def _parse_goldsrc_info(self, data: bytes, ping: int) -> ServerInfo | None:
        """Parse the legacy GoldSrc A2S_INFO response."""
        try:
            buffer = io.BytesIO(data)

            # GoldSrc format has different field order
            _ = self._read_string(buffer)  # IP:Port (unused)
            name = self._read_string(buffer)
            map_name = self._read_string(buffer)
            folder = self._read_string(buffer)
            game = self._read_string(buffer)
            players = self._read_byte(buffer)
            max_players = self._read_byte(buffer)
            protocol = self._read_byte(buffer)
            server_type_byte = self._read_byte(buffer)
            server_type = chr(server_type_byte) if server_type_byte else "?"
            env_byte = self._read_byte(buffer)
            environment = chr(env_byte) if env_byte else "?"
            visibility_byte = self._read_byte(buffer)
            visibility = bool(visibility_byte)
            mod_byte = self._read_byte(buffer)
            is_mod = bool(mod_byte)

            # Optional mod fields
            if is_mod:
                _ = self._read_string(buffer)  # mod_website
                _ = self._read_string(buffer)  # mod_download
                _ = self._read_byte(buffer)  # null byte
                _ = self._read_long(buffer)  # mod_version
                _ = self._read_long(buffer)  # mod_size
                _ = self._read_byte(buffer)  # multiplayer_only
                _ = self._read_byte(buffer)  # uses_custom_dll

            vac = self._read_byte(buffer) == 1
            bots = self._read_byte(buffer)

            return ServerInfo(
                protocol=protocol,
                name=name,
                map_name=map_name,
                folder=folder,
                game=game,
                app_id=0,  # Not available in GoldSrc
                players=players,
                max_players=max_players,
                bots=bots,
                server_type=server_type,
                environment=environment,
                visibility=visibility,
                vac=vac,
                version="",  # Not available in GoldSrc
                ping=ping,
                keywords="",
                game_id=0,
                steam_id=0,
                port=0,
            )
        except (
            ValueError,
            struct.error,
            UnicodeDecodeError,
            IndexError,
            A2SProtocolError,
        ) as e:
            self.logger.error(f"Error parsing GoldSrc info response: {e}")
            return None

    # Rules Response Parsing
    def parse_rules_response(self, data: bytes) -> dict[str, str] | None:
        """Parse the A2S_RULES response.

        Args:
            data: Raw response bytes.

        Returns:
            Dictionary of rule name → value, or None on error.

        """
        try:
            if len(data) < 1 or data[0] != A2S_RULES_RESPONSE:
                return None

            buffer = io.BytesIO(data[1:])  # Skip header

            # Read rule count
            rule_count = self._read_short(buffer)

            rules = {}
            for _ in range(rule_count):
                # Read rule name
                name = self._read_string(buffer)

                # Read rule value
                value = self._read_string(buffer)

                rules[name] = value

            return rules

        except (
            ValueError,
            struct.error,
            UnicodeDecodeError,
            IndexError,
            A2SProtocolError,
        ) as e:
            self.logger.error(f"Error parsing rules response: {e}")
            return None

    def parse_rules_response_binary(self, data: bytes) -> dict[bytes, bytes] | None:
        """Parse the A2S_RULES response and returns binary keys/values.

        This version preserves the binary keys (2-byte) needed for DayZ mod decoding.

        Args:
            data: Raw response bytes.

        Returns:
            Dictionary with binary keys and values, or None on error.

        """
        try:
            if len(data) < 1 or data[0] != A2S_RULES_RESPONSE:
                return None

            buffer = io.BytesIO(data[1:])  # Skip header

            # Read rule count
            rule_count = self._read_short(buffer)

            rules = {}
            for _ in range(rule_count):
                # Read rule name as binary (null-terminated)
                key = self._read_cstring(buffer)

                # Read rule value as binary (null-terminated)
                value = self._read_cstring(buffer)

                rules[key] = value

            return rules

        except (
            ValueError,
            struct.error,
            UnicodeDecodeError,
            IndexError,
            A2SProtocolError,
        ) as e:
            self.logger.error(f"Error parsing rules response (binary): {e}")
            return None

    # DayZ Rules Binary Decoding
    @staticmethod
    def _read_uint8_safe(reader: io.BytesIO) -> int | None:
        """Read uint8 safely, return None on error."""
        try:
            raw = struct.unpack("<B", reader.read(1))[0]
            assert isinstance(raw, int)
            return raw
        except (struct.error, IndexError):
            return None

    @staticmethod
    def _read_uint16_safe(reader: io.BytesIO) -> int | None:
        """Read uint16 safely, return None on error."""
        try:
            raw = struct.unpack("<H", reader.read(2))[0]
            assert isinstance(raw, int)
            return raw
        except (struct.error, IndexError):
            return None

    @staticmethod
    def _read_uint32_safe(reader: io.BytesIO) -> int | None:
        """Read uint32 safely, return None on error."""
        try:
            raw = struct.unpack("<I", reader.read(4))[0]
            assert isinstance(raw, int)
            return raw
        except (struct.error, IndexError):
            return None

    @staticmethod
    def _read_string_safe(reader: io.BytesIO, length: int) -> str | None:
        """Read string of given length safely, return None on error."""
        try:
            data = reader.read(length)
            if len(data) != length:
                return None
            return data.decode("utf-8", errors="replace")
        except (struct.error, IndexError, UnicodeDecodeError):
            return None

    @staticmethod
    def _safe_int(value: bytes, default: int = 0) -> int:
        """Decode a byte string as an int, falling back to ``default``.

        A present-but-malformed text rule (e.g. an empty ``language``) must
        not abort the whole DayZ rules decoding and discard the mods.
        """
        try:
            return int(value)
        except (ValueError, TypeError):
            return default

    @staticmethod
    def _read_mods_from_stream(
        reader: io.BytesIO, ip: str, query_port: int
    ) -> tuple[list[DayzMod], int | None]:
        """Read the mods section from the binary stream."""
        mods: list[DayzMod] = []
        mods_count = A2SParserService._read_uint8_safe(reader)
        logger.debug(f"Mods count byte read for {ip}:{query_port}: {mods_count}")
        if mods_count is None:
            logger.debug(f"Failed to read mods count byte for {ip}:{query_port}")
            return mods, mods_count
        for i in range(mods_count):
            mod_hash = A2SParserService._read_uint32_safe(reader)
            if mod_hash is None:
                break

            workshop_id_len = A2SParserService._read_uint8_safe(reader)
            if workshop_id_len is None:
                break

            workshop_id_bytes = reader.read(workshop_id_len & 0x0F)
            if len(workshop_id_bytes) != (workshop_id_len & 0x0F):
                break
            workshop_id = int.from_bytes(workshop_id_bytes, "little")

            name_len = A2SParserService._read_uint8_safe(reader)
            if name_len is None:
                break

            name = A2SParserService._read_string_safe(reader, name_len)
            if name is None:
                break

            logger.debug(f"Parsed mod {i}: {name} (ID: {workshop_id})")
            mods.append(
                DayzMod(
                    hash=mod_hash,
                    workshop_id_len=workshop_id_len,
                    workshop_id=workshop_id,
                    name=name,
                )
            )
        return mods, mods_count

    @staticmethod
    def _read_signatures_from_stream(
        reader: io.BytesIO, ip: str, query_port: int
    ) -> tuple[list[str], int | None]:
        """Read the signatures section from the binary stream."""
        signatures: list[str] = []
        signatures_count = A2SParserService._read_uint8_safe(reader)
        if signatures_count is None:
            return signatures, signatures_count
        for i in range(signatures_count):
            try:
                sig_name_len = A2SParserService._read_uint8_safe(reader)
                if sig_name_len is None:
                    logger.debug(
                        f"Failed to read signature {i} name_len for {ip}:{query_port}"
                    )
                    break

                sig_name = A2SParserService._read_string_safe(reader, sig_name_len)
                if sig_name is None:
                    logger.debug(
                        f"Failed to read signature {i} name for {ip}:{query_port}"
                    )
                    break

                signatures.append(sig_name)
            except (struct.error, IndexError) as e:
                logger.debug(
                    f"Signature {i} parsing failed at offset {reader.tell()}: {e}"
                )
                break
        return signatures, signatures_count

    @staticmethod
    def decode_dayz_rules(
        rules_resp: dict[bytes, bytes],
        ip: str = "unknown",
        query_port: int = 0,
    ) -> DayzRules | None:
        """Decode DayZ rules from A2S_RULES binary response.

        Follows dayzquery protocol specification exactly.

        Args:
            rules_resp: Dictionary with binary keys and values from A2S_RULES.
            ip: Server IP (for logging).
            query_port: Query port (for logging).

        Returns:
            DayzRules object with complete server metadata, or None on error.

        """
        try:
            # Sort by key (2-byte binary keys) and extract values
            bin_items = sorted(
                (int.from_bytes(k, "little"), v)
                for k, v in rules_resp.items()
                if len(k) == 2
            )

            if not bin_items:
                logger.debug("No binary rule items found")
                return None

            # Concatenate binary content
            bin_content = b"".join(v for _, v in bin_items)

            # Apply escape sequences
            for seq, char in ESCAPE_SEQUENCES:
                bin_content = bin_content.replace(seq, char)

            reader = io.BytesIO(bin_content)

            # Section 1: Read protocol header
            protocol_version = A2SParserService._read_uint8_safe(reader)
            overflow_flags = A2SParserService._read_uint8_safe(reader)
            dlc_flags_raw = A2SParserService._read_uint16_safe(reader)
            if (
                protocol_version is None
                or overflow_flags is None
                or dlc_flags_raw is None
            ):
                logger.debug(f"Failed to read protocol header for {ip}:{query_port}")
                return None

            dlc_flags = dlc_flags_raw
            dlcs: list[int] = []
            try:
                for _ in range(dlc_flags.bit_count()):
                    dlc_hash = A2SParserService._read_uint32_safe(reader)
                    if dlc_hash is None:
                        break
                    dlcs.append(dlc_hash)
            except struct.error:
                pass

            # Section 3: Read mods
            mods, mods_count = A2SParserService._read_mods_from_stream(
                reader, ip, query_port
            )

            # Section 4: Read signatures
            signatures, signatures_count = (
                A2SParserService._read_signatures_from_stream(reader, ip, query_port)
            )

            # Section 5: Read description (optional)
            description = ""
            try:
                desc_len = A2SParserService._read_uint8_safe(reader)
                if desc_len is not None and desc_len > 0:
                    desc = A2SParserService._read_string_safe(reader, desc_len)
                    if desc is not None:
                        description = desc
            except (struct.error, IndexError):
                pass  # Description is optional, ignore errors

            # Section 6: Read text fields from non-binary rules
            allowed_build = bool(
                A2SParserService._safe_int(rules_resp.get(b"allowedBuild", b"0"))
            )
            dedicated = bool(
                A2SParserService._safe_int(rules_resp.get(b"dedicated", b"0"))
            )
            island = rules_resp.get(b"island", b"").decode("utf-8", errors="replace")
            language = A2SParserService._safe_int(rules_resp.get(b"language", b"0"))
            platform = rules_resp.get(b"platform", b"").decode(
                "utf-8", errors="replace"
            )
            required_build = rules_resp.get(b"requiredBuild", b"").decode(
                "utf-8", errors="replace"
            )
            required_version = rules_resp.get(b"requiredVersion", b"").decode(
                "utf-8", errors="replace"
            )
            time_left = A2SParserService._safe_int(rules_resp.get(b"timeLeft", b"0"))

            logger.debug(
                f"Decoded {len(mods)} DayZ mods, {len(signatures)} signatures, "
                f"{len(dlcs)} DLCs (protocol v{protocol_version})"
            )

            return DayzRules(
                protocol_version=protocol_version,
                overflow_flags=overflow_flags,
                dlc_flags=dlc_flags,
                dlcs=dlcs,
                mods_count=mods_count if mods_count is not None else 0,
                mods=mods,
                signatures_count=(
                    signatures_count if signatures_count is not None else 0
                ),
                signatures=signatures,
                allowed_build=allowed_build,
                dedicated=dedicated,
                island=island,
                language=language,
                platform=platform,
                required_build=required_build,
                required_version=required_version,
                time_left=time_left,
                description=description,
            )

        except (ValueError, struct.error, IndexError, OSError) as exc:
            logger.debug(
                f"Failed to decode DayZ rules binary content from "
                f"{ip}:{query_port}: {exc}"
            )
            return None

    # Binary Reading Helpers (static utility methods)
    @staticmethod
    def _read_byte(buffer: io.BytesIO) -> int:
        """Read a byte from the buffer with underflow checking."""
        data = buffer.read(1)
        if len(data) < 1:
            raise A2SProtocolError("Buffer underflow: expected 1 byte, got 0")
        return int(struct.unpack("<B", data)[0])

    @staticmethod
    def _read_short(buffer: io.BytesIO) -> int:
        """Read a short (16 bits, little-endian) with underflow checking."""
        data = buffer.read(2)
        if len(data) < 2:
            raise A2SProtocolError(
                f"Buffer underflow: expected 2 bytes, got {len(data)}"
            )
        return int(struct.unpack("<H", data)[0])

    @staticmethod
    def _read_long(buffer: io.BytesIO) -> int:
        """Read a long (32 bits, little-endian signed) with underflow checking."""
        data = buffer.read(4)
        if len(data) < 4:
            raise A2SProtocolError(
                f"Buffer underflow: expected 4 bytes, got {len(data)}"
            )
        return int(struct.unpack("<i", data)[0])

    @staticmethod
    def _read_long_long(buffer: io.BytesIO) -> int:
        """Read a long long (64 bits, little-endian unsigned) with underflow checking."""
        data = buffer.read(8)
        if len(data) < 8:
            raise A2SProtocolError(
                f"Buffer underflow: expected 8 bytes, got {len(data)}"
            )
        return int(struct.unpack("<Q", data)[0])

    @staticmethod
    def _read_string(buffer: io.BytesIO) -> str:
        """Read a null-terminated string from the buffer with timeout protection."""
        chars = []
        max_read = 1024  # Prevent infinite loops with very long strings

        while max_read > 0:
            char = buffer.read(1)
            if not char or char == b"\x00":
                break
            chars.append(char)
            max_read -= 1

        if not max_read:
            raise A2SProtocolError("String read exceeded maximum length of 1024 bytes")

        return b"".join(chars).decode("utf-8", errors="ignore")

    @staticmethod
    def _read_cstring(reader: io.BytesIO) -> bytes:
        """Read a null-terminated bytes string from a BytesIO stream."""
        chunks = []
        max_read = 1024  # Prevent unbounded reads on malformed packets
        while max_read > 0:
            chunk = reader.read(1)
            if chunk in (b"", b"\x00"):
                break
            chunks.append(chunk)
            max_read -= 1
        else:
            raise A2SProtocolError("CString read exceeded maximum length of 1024 bytes")
        return b"".join(chunks)

    # Mod ID Validation (shared utility)
    @staticmethod
    def validate_and_clean_mods(mods: list[str]) -> list[str] | None:
        """Validate and cleans mod IDs using regex pattern.

        Args:
            mods: List of raw mod ID strings.

        Returns:
            Cleaned list of valid mod IDs, or None if none valid.

        """
        if not mods:
            return None

        validated = [m.strip() for m in mods if MOD_ID_PATTERN.match(m.strip())]
        unique = list(dict.fromkeys(validated))  # Remove duplicates, preserve order

        return unique or None
