"""Secure Configuration Storage Module.

This module provides secure storage for sensitive configuration data like API keys
using system keyring when available, with fallback to encrypted file storage.

Classes:
    SecureConfigStorage: Handles secure storage and retrieval of sensitive config values.

Note:
    Uses keyring for OS-level secure storage when available, falls back to
    file-based encryption with user-derived keys.

"""

import base64
import contextlib
import json
import os
from pathlib import Path
from typing import Any

from core.utils.exceptions import EXPECTED_ERRORS
from core.utils.safe_logging import get_safe_logger

logger = get_safe_logger(__name__)

# Current encryption key version for rotation support
ENCRYPTION_KEY_VERSION = 1

# Optional imports with proper error handling
cryptography_available = False
keyring_available = False
_fernet: type | None = None
_hashes: Any | None = None
_pbkdf2hmac: type | None = None
_keyring: Any | None = None

_InvalidToken: type[Exception] | None = None

try:
    from cryptography.fernet import Fernet as _fernet
    from cryptography.fernet import InvalidToken as _InvalidToken
    from cryptography.hazmat.primitives import hashes as _hashes
    from cryptography.hazmat.primitives.kdf.pbkdf2 import PBKDF2HMAC as _pbkdf2hmac

    cryptography_available = True
except ImportError:
    cryptography_available = False

try:
    import keyring as _keyring

    keyring_available = True
except ImportError:
    pass

# Exceptions that _load_encrypted_data should catch gracefully.
# Includes InvalidToken (raised by Fernet.decrypt on corrupted/wrong-key data)
# when cryptography is available; otherwise the tuple is used as-is.
_load_encrypted_data_exceptions: tuple[type[BaseException], ...] = (
    AttributeError,
    RuntimeError,
    OSError,
    ValueError,
    TypeError,
)
if _InvalidToken is not None:
    _load_encrypted_data_exceptions = (
        *_load_encrypted_data_exceptions,
        _InvalidToken,
    )


class SecureConfigStorage:
    """Secure storage for sensitive configuration values.

    Uses system keyring when available, falls back to encrypted file storage.
    """

    def __init__(self, config_dir: Path | None = None) -> None:
        """Initialize secure storage.

        Args:
            config_dir: Directory for encrypted fallback storage

        """
        self.config_dir = config_dir or Path.home() / ".local" / "share" / "dayzqt"
        self.config_dir.mkdir(parents=True, exist_ok=True)
        self.encrypted_file = self.config_dir / ".secure_config.encrypted"

        # Try to use keyring, fall back to file encryption
        self.use_keyring = self._init_keyring()

    def _init_keyring(self) -> bool:
        """Initialize system keyring if available."""
        if not keyring_available or _keyring is None:
            return False

        try:
            _keyring.set_password("dayzqt-test", "test", "test")
            _keyring.delete_password("dayzqt-test", "test")
            return True
        # Keyring backends raise diverse backend-specific exceptions.
        except Exception:  # pylint: disable=broad-exception-caught
            return False

    def _check_keyring_available(self) -> bool:
        """Check if keyring is available and re-evaluate use_keyring flag.

        This allows the system to use keyring if it becomes available
        after the initial check (e.g., after a system update).

        Returns:
            bool: True if keyring is available, False otherwise.

        """
        if not keyring_available or _keyring is None:
            return False

        try:
            _keyring.set_password("dayzqt-test", "test", "test")
            _keyring.delete_password("dayzqt-test", "test")
            return True
        except Exception as e:  # pylint: disable=broad-exception-caught
            logger.debug("Keyring availability check failed: %s", e)
            return False

    def _get_encryption_key(self) -> bytes:
        """Derive encryption key from user-specific data.

        Returns:
            Encryption key for Fernet cipher

        """
        if not cryptography_available or _pbkdf2hmac is None or _hashes is None:
            raise RuntimeError("Cryptography library not available for secure storage")

        # Use user home directory + UID + version for key derivation
        user_data = (
            f"{Path.home()}:{os.getuid() if hasattr(os, 'getuid') else 'default'}:"
            f"v{ENCRYPTION_KEY_VERSION}"
        )
        kdf = _pbkdf2hmac(
            algorithm=_hashes.SHA256(),
            length=32,
            salt=b"dayzqt_salt_v1",  # Fixed salt for consistency
            iterations=100000,
        )
        key = base64.urlsafe_b64encode(kdf.derive(user_data.encode()))
        return key

    def _load_encrypted_data(self) -> dict[str, str]:
        """Load encrypted data from file."""
        if not self.encrypted_file.exists():
            return {}

        try:
            with open(self.encrypted_file, "rb") as f:
                encrypted_data = f.read()

            if not encrypted_data:
                return {}

            if not cryptography_available or _fernet is None:
                raise RuntimeError("Cryptography not available")
            key = self._get_encryption_key()
            fernet = _fernet(key)
            decrypted_data = fernet.decrypt(encrypted_data)
            data: dict[str, str] = json.loads(decrypted_data.decode())
            return data
        except _load_encrypted_data_exceptions as e:
            logger.warning(f"Failed to load encrypted config: {e}")
            return {}

    def _save_encrypted_data(self, data: dict[str, str]) -> None:
        """Save encrypted data to file."""
        try:
            if not cryptography_available or _fernet is None:
                raise RuntimeError("Cryptography not available")
            key = self._get_encryption_key()
            fernet = _fernet(key)

            encrypted_data = fernet.encrypt(json.dumps(data).encode())

            # Write atomically: temp file + rename, so a crash mid-write
            # cannot leave a truncated encrypted file behind.
            temp_file = self.encrypted_file.with_name(self.encrypted_file.name + ".tmp")
            with open(temp_file, "wb") as f:
                f.write(encrypted_data)

            # Restrict file permissions (0600)
            os.chmod(temp_file, 0o600)
            temp_file.replace(self.encrypted_file)

        except EXPECTED_ERRORS as e:
            logger.error(f"Failed to save encrypted config: {e}")
            raise

    def _get_keyring_key(self, key: str) -> str:
        """Get keyring service/key names."""
        return f"dayzqt.{key}"

    def store_secure_value(self, key: str, value: str) -> None:
        """Store a sensitive value securely.

        Args:
            key: Configuration key (e.g., 'battlemetrics_api_key')
            value: Sensitive value to store

        """
        if not value:
            # Empty values don't need secure storage
            self.delete_secure_value(key)
            return

        # Validate API key format (basic validation)
        if "api_key" in key.lower():
            if len(value) < 10:
                logger.warning(
                    f"API key '{key}' appears to be too short, may be invalid"
                )
            # Allow common API key characters: alphanumeric, -, _, ., +, =
            if not all(c.isalnum() or c in "-_.+=" for c in value):
                logger.warning(f"API key '{key}' contains invalid characters")

        # Re-check keyring availability (allows recovery if keyring became available)
        keyring_stored = False
        if self._check_keyring_available() and _keyring is not None:
            try:
                # Type assertion: _keyring is guaranteed to be non-None after check
                keyring_backend = _keyring
                keyring_backend.set_password(
                    "dayzqt", self._get_keyring_key(key), value
                )
                self.use_keyring = True
                keyring_stored = True
            # Keyring backends raise diverse backend-specific exceptions.
            except Exception as e:  # pylint: disable=broad-exception-caught
                logger.warning(f"Failed to store in keyring: {e}")
                self.use_keyring = False

        # The encrypted file is only a fallback for when the OS keyring is
        # unavailable: keeping a second copy of every secret on disk when
        # the keyring already holds it widens the attack surface for no
        # benefit. Existing file entries are still read and migrated to the
        # keyring by get_secure_value().
        if not keyring_stored:
            self._store_in_file(key, value)
        else:
            # The keyring is authoritative: drop any stale file copy so the
            # secret is not duplicated on disk.
            try:
                self._remove_from_file(key)
            except (
                AttributeError,
                RuntimeError,
                OSError,
                ValueError,
                TypeError,
            ) as e:
                logger.warning(
                    f"Failed to remove '{key}' from encrypted file fallback: {e}"
                )

    def _store_in_file(self, key: str, value: str) -> None:
        """Persist a sensitive value in the encrypted file fallback."""
        data = self._load_encrypted_data()
        data[key] = value
        self._save_encrypted_data(data)

    def _remove_from_file(self, key: str) -> None:
        """Remove a key from the encrypted file fallback if present."""
        data = self._load_encrypted_data()
        if key not in data:
            return
        data.pop(key)
        if data:
            self._save_encrypted_data(data)
        elif self.encrypted_file.exists():
            self.encrypted_file.unlink()

    def get_secure_value(self, key: str) -> str | None:
        """Retrieve a sensitive value securely.

        Args:
            key: Configuration key to retrieve

        Returns:
            Stored value or None if not found

        """
        # Reads go straight to the backend when the keyring module is usable:
        # the write probe used for storing can fail transiently at startup
        # and must not hide an existing secret. The probe is only consulted
        # when the module-level flag is off, preserving dynamic detection of
        # a backend that appears after the first run. A failed read falls
        # back to the encrypted file below.
        if _keyring is not None and (
            keyring_available or self._check_keyring_available()
        ):
            try:
                value: str | None = _keyring.get_password(
                    "dayzqt", self._get_keyring_key(key)
                )
                if value:
                    self.use_keyring = True
                    return value
            # Keyring backends raise diverse backend-specific exceptions.
            except Exception as e:  # pylint: disable=broad-exception-caught
                logger.warning(f"Failed to retrieve from keyring: {e}")
                self.use_keyring = False

        # Fallback to file storage
        data = self._load_encrypted_data()
        value = data.get(key)
        if value and self._check_keyring_available():
            # Key found in file but not in keyring — keyring may have been
            # cleared (system update, password change). Re-store in keyring.
            try:
                if _keyring is not None:
                    _keyring.set_password("dayzqt", self._get_keyring_key(key), value)
                    logger.info(
                        "Recovered '%s' from encrypted file and re-stored in keyring",
                        key,
                    )
                    self._remove_from_file(key)
            # Keyring backends raise diverse backend-specific exceptions.
            except Exception:  # pylint: disable=broad-exception-caught
                pass
        return value

    def delete_secure_value(self, key: str) -> None:
        """Delete a securely stored value from keyring and file storage."""
        if self._check_keyring_available() and _keyring is not None:
            # Keyring backends raise diverse backend-specific exceptions.
            with contextlib.suppress(
                Exception
            ):  # pylint: disable=broad-exception-caught
                _keyring.delete_password("dayzqt", self._get_keyring_key(key))

        self._remove_from_file(key)
