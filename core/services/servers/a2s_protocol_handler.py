"""A2S Protocol Handler.

Low-level UDP protocol handler for A2S (Source/GoldSrc) queries.
Handles sending requests and receiving raw responses.
No parsing, caching, rate limiting, or business logic.

Classes:
    A2SProtocolHandler: Low-level A2S UDP protocol handler.
"""

from core.services.network.async_udp_client import (
    A2S_CHALLENGE_RESPONSE,
    A2S_INFO_REQUEST,
    A2S_INFO_RESPONSE,
    A2S_INFO_RESPONSE_LEGACY,
    A2S_RULES_RESPONSE,
    AsyncUDPClient,
)
from core.utils.exceptions import EXPECTED_ERRORS
from core.utils.safe_logging import get_safe_logger

logger = get_safe_logger(__name__)

# A2S request constants
A2S_RULES_REQUEST = b"\x56"  # RULES request marker

# Suffix to append to any A2S query to request a challenge token from the server.
# Standard A2S convention: append 0xFFFFFFFF to force challenge response.
CHALLENGE_REQUEST_SUFFIX = b"\xff\xff\xff\xff"


class A2SProtocolHandler:
    """Low-level A2S protocol handler.

    Manages UDP communication with DayZ servers: sending challenge requests,
    sending info/rules queries, and receiving responses.

    This handler is stateless regarding parsing, caching, and rate limiting.
    All network I/O is performed via an injected AsyncUDPClient.
    """

    def __init__(self, udp_client: AsyncUDPClient):
        """Initialize the protocol handler.

        Args:
            udp_client: Async UDP client instance (shared, thread-safe).

        """
        self.udp_client = udp_client
        self._closed = False
        logger.debug("A2SProtocolHandler initialized")

    async def close(self) -> None:
        """Close the underlying UDP client (idempotent)."""
        if self._closed:
            return
        self._closed = True
        await self.udp_client.close()
        logger.debug("A2SProtocolHandler closed")

    # Low-level UDP operations

    async def send_challenge_request(
        self, address: tuple[str, int], request_type: bytes, timeout: float = 5.0
    ) -> bytes | None:
        r"""Send a challenge request and return the challenge token.

        Sends the request marker + ``\xff\xff\xff\xff`` suffix; the
        A2S stream header is prepended by AsyncUDPClient. This is the
        standard A2S convention to solicit a challenge token from the
        server. The server responds with ``0x41`` (Source) or ``0x41``
        (GoldSrc) followed by the 4-byte little-endian challenge integer.

        Args:
            address: Server (ip, port) tuple.
            request_type: Request marker byte (b'\x54' for Source A2S_INFO,
                          b'\x56' for A2S_RULES).
            timeout: Socket timeout in seconds.

        Returns:
            Challenge token (bytes, 4 bytes) if successful, None otherwise.

        """
        # Build payload: request marker + challenge suffix (the A2S
        # stream header is prepended by AsyncUDPClient).
        # For RULES, the challenge must be solicited with the same
        # request marker (e.g. b'\x56\xff\xff\xff\xff') — some servers bind
        # the challenge token to the query type and reject tokens obtained
        # via an A2S_INFO handshake.
        if request_type == A2S_RULES_REQUEST:
            payload = request_type + CHALLENGE_REQUEST_SUFFIX
        else:
            # e.g. b'\\x54Source Engine Query\\x00\\xff\\xff\\xff\\xff'
            # Note: A2S_INFO_REQUEST already ends with \\x00, so we append the suffix
            payload = A2S_INFO_REQUEST + CHALLENGE_REQUEST_SUFFIX
        # Expected response to a challenge request is always 0x41
        response = await self.udp_client.send_and_recv(
            address, payload, timeout, expected_headers=(A2S_CHALLENGE_RESPONSE,)
        )
        if not response:
            logger.warning(f"No challenge response from {address}")
            return None
        return self._extract_challenge_token(response, request_type)

    async def send_info_with_challenge(
        self,
        address: tuple[str, int],
        request_type: bytes,
        timeout: float = 5.0,
    ) -> bytes | None:
        """Send A2S_INFO with inline challenge handshake (PhaseB pattern).

        Sends A2S_INFO_REQUEST + 0xFFFFFFFF to solicit a challenge, then
        immediately re-sends A2S_INFO_REQUEST + challenge_token. Only the
        final INFO response is returned, so no cross-contamination with
        concurrent per-address futures can occur.

        Args:
            address: Server (ip, port) tuple.
            request_type: Request type byte (b'S' for Source, b'A' for GoldSrc).
            timeout: Socket timeout in seconds, applied to each hop.

        Returns:
            Raw A2S_INFO response bytes (0x49) or None on failure.

        """
        # Step 1: challenge request — A2S_INFO_REQUEST + 0xFFFFFFFF
        challenge_payload = A2S_INFO_REQUEST + CHALLENGE_REQUEST_SUFFIX
        # Expected either challenge or direct info response
        response = await self.udp_client.send_and_recv(
            address,
            challenge_payload,
            timeout,
            expected_headers=(
                A2S_CHALLENGE_RESPONSE,
                A2S_INFO_RESPONSE,
                A2S_INFO_RESPONSE_LEGACY,
            ),
        )
        if not response:
            return None

        # Step 2: check if server sent a challenge back (0x41)
        if not response or response[0] != A2S_CHALLENGE_RESPONSE:
            # Server didn't use a challenge — response may already be the
            # INFO payload.
            if response and response[0] in [
                A2S_INFO_RESPONSE,
                A2S_INFO_RESPONSE_LEGACY,
            ]:
                return response
            logger.debug(
                f"Expected challenge (0x41) or INFO (0x49) in first hop, "
                f"got 0x{response[0]:02x} from {address}; discarding"
            )
            return None

        # Extract the 4-byte challenge token
        challenge = self._extract_challenge_token(response, request_type)
        if challenge is None:
            return None

        # Step 3: resend INFO request with the challenge token
        info_payload = A2S_INFO_REQUEST + challenge
        response = await self.udp_client.send_and_recv(
            address,
            info_payload,
            timeout,
            expected_headers=(A2S_INFO_RESPONSE, A2S_INFO_RESPONSE_LEGACY),
        )
        if response and response[0] in [A2S_INFO_RESPONSE, A2S_INFO_RESPONSE_LEGACY]:
            return response
        logger.debug(
            "Expected A2S_INFO response (0x49) in second hop, got 0x%s from %s; discarding",
            "???" if not response else f"{response[0]:02x}",
            address,
        )
        return None

    async def send_info_request(
        self,
        address: tuple[str, int],
        challenge: bytes,
        request_type: bytes,
        timeout: float = 5.0,
    ) -> bytes | None:
        """Send an INFO query with challenge and returns raw response bytes.

        Args:
            address: Server (ip, port) tuple.
            challenge: Challenge token from server.
            request_type: Request type byte (b'S' for Source, b'A' for GoldSrc).
            timeout: Socket timeout in seconds.

        Returns:
            Raw response bytes or None on failure.

        """
        payload = A2S_INFO_REQUEST + challenge
        response = await self.udp_client.send_and_recv(
            address,
            payload,
            timeout,
            expected_headers=(
                A2S_INFO_RESPONSE,
                A2S_INFO_RESPONSE_LEGACY,
                A2S_CHALLENGE_RESPONSE,
            ),
        )
        return response

    async def send_rules_request(
        self, address: tuple[str, int], challenge: bytes, timeout: float = 5.0
    ) -> bytes | None:
        """Send a RULES query with challenge and returns raw response bytes.

        Per the Valve A2S protocol, a server may reply to a RULES query with
        a new challenge (0x41) when the provided token is stale or bound to
        another query type. In that case the query is resent once with the
        refreshed token.

        Args:
            address: Server (ip, port) tuple.
            challenge: Challenge token from server.
            timeout: Socket timeout in seconds.

        Returns:
            Raw response bytes or None on failure.

        """
        # We specifically expect A2S_RULES_RESPONSE.
        # We don't include A2S_INFO_RESPONSE here to avoid stealing responses
        # from parallel INFO queries to the same server.
        # If the server really responds with INFO to a RULES request,
        # it will be caught by the fallback matching in AsyncUDPProtocol.
        for attempt in range(2):
            payload = A2S_RULES_REQUEST + challenge
            response = await self.udp_client.send_and_recv(
                address,
                payload,
                timeout,
                expected_headers=(A2S_RULES_RESPONSE, A2S_CHALLENGE_RESPONSE),
            )
            if response and response[0] == A2S_RULES_RESPONSE:
                return response
            # Check if this is a vanilla server that responds with A2S_INFO instead of A2S_RULES
            elif response and response[0] == A2S_INFO_RESPONSE:
                # This is a vanilla server - it responded to A2S_RULES with A2S_INFO (0x49)
                # which indicates it doesn't support mod queries, return it to be handled as vanilla
                logger.debug(
                    f"Server {address} is vanilla - responded to A2S_RULES with A2S_INFO (0x49)"
                )
                return response
            elif response and response[0] == A2S_CHALLENGE_RESPONSE:
                # Server issued a fresh challenge token: resend RULES once with it
                if not attempt:
                    new_challenge = self._extract_challenge_token(
                        response, A2S_RULES_REQUEST
                    )
                    if new_challenge is not None and new_challenge != challenge:
                        logger.debug(
                            f"Server {address} re-challenged A2S_RULES, "
                            f"retrying with refreshed token"
                        )
                        challenge = new_challenge
                        continue
                # Token refresh failed or second challenge in a row: give up
                logger.debug(
                    f"Server {address} doesn't support A2S_RULES - responded with challenge response (0x41)"
                )
                return response
            # This is normal behavior for vanilla servers that don't support A2S_RULES
            logger.debug(
                f"Expected A2S_RULES response (0x45) for {address}, "
                f"got 0x{'???' if not response else f'{response[0]:02x}'}; discarding"
            )
            return None
        raise AssertionError(
            "unreachable: all loop iterations return"
        )  # pragma: no cover

    def _extract_challenge_token(
        self, response: bytes, request_type: bytes
    ) -> bytes | None:
        r"""Extract the challenge token from a challenge response.

        The server responds to a challenge request with::

            A2S_CHALLENGE_RESPONSE (0x41, 'A') | challenge_int4_le

        i.e. the first byte of the UDP payload is ``0x41`` followed by the
        4-byte little-endian challenge token.

        Args:
            response: Raw UDP payload (HEADER_SIMPLE already stripped by
                      ``AsyncUDPProtocol``).
            request_type: Original request type byte
                          (b'\x54' for Source, b'A' for GoldSrc). Currently
                          unused but kept for forward compatibility — both
                          formats share the same 5-byte header.

        Returns:
            Challenge token (4 bytes) or None if invalid.

        """
        try:
            # UDP payload structure after HEADER_SIMPLE stripping:
            #   [0]  A2S_CHALLENGE_RESPONSE (0x41 for both Source & GoldSrc)
            #   [1:5] challenge token (4-byte little-endian uint32)
            offset = 1  # Skip A2S_CHALLENGE_RESPONSE byte

            # GoldSrc uses an extra padding byte at [1] before the token
            # (response len +1): 0x41 | 0x00 | challenge[4]
            if request_type == b"A":  # GoldSrc A2S_INFO
                offset = 2  # Skip 0x41 + padding

            # Challenge token is 4 bytes starting at offset
            challenge_raw = response[offset : offset + 4]
            if len(challenge_raw) < 4:
                return None
            return challenge_raw
        except EXPECTED_ERRORS as e:
            logger.debug("Challenge token extraction error: %s", e)
            return None
