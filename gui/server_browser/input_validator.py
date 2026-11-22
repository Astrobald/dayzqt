"""Input validation utilities for server components.

Provides safe conversion functions with proper validation
to replace unsafe direct conversions throughout the codebase.
"""

from typing import Any

from core.utils.safe_logging import get_safe_logger

logger = get_safe_logger(__name__)


class InputValidator:
    """Validates and sanitizes external inputs."""

    @staticmethod
    def safe_int_conversion(
        value: int | str | Any | None,
        default: int = 0,
        field_name: str = "value",
    ) -> int:
        """Safely convert value to integer with validation."""
        if value is None:
            return default

        # bool is a subclass of int in Python — must be excluded explicitly
        if isinstance(value, bool):
            logger.warning(f"Invalid integer value for {field_name}: {value}")
            return default

        if isinstance(value, int):
            return value

        if isinstance(value, str):
            try:
                return int(value)
            except ValueError:
                logger.warning(f"Invalid integer value for {field_name}: {value}")
                return default

        logger.warning(f"Unsupported type for {field_name}: {type(value)}")
        return default

    @staticmethod
    def normalize_display_rank(
        value: int | float | str | Any | None,
    ) -> int | None:
        """Normalise ``display_rank`` to ``Optional[int]`` *in-place*.

        ``display_rank`` est typé ``Optional[int]`` mais provient de
        ``server.get("api_rank", server.get("rank"))`` qui peut renvoyer
        n'importe quel type (float, str, list…).  Cette fonction garantit le
        contrat de type et évite les affichages corrompus
        (par exemple, une f-string avec une valeur non-entière).

        Règles de normalisation
        ----------------------
        | Entrée                         | Sortie      |
        |-------------------------------|-------------|
        | ``None``                       | ``None``    |
        | ``int``                        | même valeur |
        | ``float`` (valeur entière)     | ``int(v)``  |
        | ``float`` (valeur fractionnée) | ``None``    |
        | ``str`` entière convertible    | ``int(s)``  |
        | ``str`` non convertible        | ``None``    |
        | tout autre type                | ``None``    |

        Args:
            value: Valeur brute provenant du serveur.

        Returns:
            ``Optional[int]`` conforme au contrat, ou ``None`` si invalide.

        """
        if value is None:
            return None
        if isinstance(value, bool):
            # bool is a subclass of int in Python — must be excluded explicitly
            return None
        if isinstance(value, int):
            return value
        if isinstance(value, float):
            return int(value) if value == int(value) else None
        if isinstance(value, str):
            try:
                return int(value)
            except ValueError:
                logger.warning(
                    f"display_rank: valeur str non convertible en int: {value!r}"
                )
                return None
        logger.warning(
            f"display_rank: type inattendu {type(value).__name__}, valeur={value!r}"
        )
        return None

    @staticmethod
    def validate_server_url(url: str) -> bool:
        """Validate and sanitize server URLs."""
        if not url or not isinstance(url, str):
            return False

        # Basic URL validation
        allowed_patterns = [
            "https://www.battlemetrics.com/servers/dayz/",
            "steam://",
        ]

        return any(pattern in url for pattern in allowed_patterns)

    @staticmethod
    def sanitize_html(text: str) -> str:
        """Sanitize text for HTML display."""
        if not text or not isinstance(text, str):
            return ""

        # Basic HTML escaping
        html_escape_map = {
            "&": "&amp;",
            "<": "&lt;",
            ">": "&gt;",
            '"': "&quot;",
            "'": "&#x27;",
        }

        for char, escaped in html_escape_map.items():
            text = text.replace(char, escaped)

        return text
