"""Pure launch-parameter validation for DayZQt game launches.

These validators are stateless functions extracted from the launch
service so they can be tested in isolation; ``DayZQt`` keeps thin
static delegations for its existing callers.
"""

import ipaddress
import logging
import re
from typing import Any


def validate_launch_params(ip: str, port: str, player_name: str) -> None:
    """Validate launch parameters with support for IPv4, IPv6, and domains.

    Args:
        ip: Server IP address or domain name
        port: Server port
        player_name: Player name

    Raises:
        ValueError: If any parameter is invalid

    """
    if not ip:
        raise ValueError("IP address or domain cannot be empty")

    # Improved validation for IPv4, IPv6, and domains
    ipv4_pattern = r"^(\d{1,3}\.){3}\d{1,3}$"
    # Domain name pattern (RFC 1035/1123)
    domain_pattern = r"^([a-zA-Z0-9]([a-zA-Z0-9\-]{0,61}[a-zA-Z0-9])?\.)+[a-zA-Z]{2,}$"

    is_valid_ip = False

    # Check IPv4
    if re.match(ipv4_pattern, ip):
        for octet in ip.split("."):
            if not 0 <= int(octet) <= 255:
                raise ValueError(f"Invalid IPv4 octet: {octet}")
        is_valid_ip = True
    # Check IPv6 (a colon can only belong to an IPv6 literal)
    elif ":" in ip:
        try:
            ipaddress.ip_address(ip)
            is_valid_ip = True
        except ValueError:
            pass
    # Check domain name or localhost
    elif re.match(domain_pattern, ip) or ip == "localhost":
        is_valid_ip = True

    if not is_valid_ip:
        raise ValueError(f"Invalid server address format: {ip}")

    # Validate port
    try:
        port_int = int(port)
        if not 1 <= port_int <= 65535:
            raise ValueError(f"Port must be between 1 and 65535: {port}")
    except ValueError:
        raise ValueError(f"Invalid port number: {port}") from None

    # Validate player name
    if not player_name:
        raise ValueError("Player name cannot be empty")


def validate_ui_options(ui_options: dict[str, Any] | None) -> dict[str, bool]:
    """Validate and normalize UI options.

    Args:
        ui_options: UI options dictionary

    Returns:
        Normalized UI options with defaults applied

    """
    if not ui_options:
        return {}

    normalized = {}
    valid_keys = ["nolauncher", "nosplash", "skipintro"]

    for key, value in ui_options.items():
        if key not in valid_keys:
            logging.warning("Unknown UI option: %s, ignoring", key)
            continue
        if not isinstance(value, bool):
            logging.warning(
                "Invalid type for UI option %s: %s, ignoring",
                key,
                type(value).__name__,
            )
            continue
        normalized[key] = value

    return normalized


def validate_performance_options(
    performance_options: dict[str, Any] | None,
) -> dict[str, Any]:
    """Validate and normalize performance options.

    Args:
        performance_options: Performance options dictionary

    Returns:
        Normalized performance options with defaults applied

    """
    if not performance_options:
        return {}

    normalized = {}
    valid_keys = [
        "cpu_count",
        "exthreads",
        "malloc_system",
        "winxp",
        "nologs",
    ]

    for key, value in performance_options.items():
        if key not in valid_keys:
            logging.warning("Unknown performance option: %s, ignoring", key)
            continue

        if key in ["cpu_count", "exthreads"]:
            if not isinstance(value, int) or value < 0:
                logging.warning(
                    "Performance option %s must be non-negative integer, got %s, ignoring",
                    key,
                    value,
                )
                continue
        elif key in ["malloc_system", "winxp", "nologs"] and not isinstance(
            value, bool
        ):
            logging.warning(
                "Performance option %s must be boolean, got %s, ignoring",
                key,
                type(value),
            )
            continue

        normalized[key] = value

    return normalized
