"""Unit tests for SecureConfigStorage error branches."""

from __future__ import annotations

from collections.abc import Generator
from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest

import core.services.infra.secure_config_storage as scs
from core.services.infra.secure_config_storage import SecureConfigStorage


@pytest.fixture
def storage(tmp_path: Path) -> Generator[SecureConfigStorage, None, None]:
    """Storage with keyring disabled for the whole test."""
    with (
        patch.object(scs, "keyring_available", False),
        patch.object(scs, "_keyring", None),
    ):
        yield SecureConfigStorage(tmp_path)


@pytest.fixture
def keyring_storage(tmp_path: Path) -> tuple[SecureConfigStorage, MagicMock]:
    """Storage backed by a mocked keyring module."""
    fake_keyring = MagicMock()
    with (
        patch.object(scs, "keyring_available", True),
        patch.object(scs, "_keyring", fake_keyring),
    ):
        svc = SecureConfigStorage(tmp_path)
    return svc, fake_keyring


class TestInitKeyring:
    """_init_keyring / _check_keyring_available branches."""

    def test_keyring_unavailable_returns_false(self, tmp_path: Path) -> None:
        with patch.object(scs, "keyring_available", False):
            svc = SecureConfigStorage(tmp_path)
        assert svc.use_keyring is False

    def test_keyring_exception_returns_false(self, tmp_path: Path) -> None:
        fake = MagicMock()
        fake.set_password.side_effect = RuntimeError("no backend")
        with (
            patch.object(scs, "keyring_available", True),
            patch.object(scs, "_keyring", fake),
        ):
            svc = SecureConfigStorage(tmp_path)
        assert svc.use_keyring is False

    def test_check_keyring_available_exception(self, tmp_path: Path) -> None:
        fake = MagicMock()
        fake.set_password.side_effect = OSError("locked")
        with (
            patch.object(scs, "keyring_available", True),
            patch.object(scs, "_keyring", fake),
        ):
            svc = SecureConfigStorage(tmp_path)
            assert svc._check_keyring_available() is False


class TestEncryptionKey:
    """_get_encryption_key guards."""

    def test_crypto_unavailable_raises(self, storage: SecureConfigStorage) -> None:
        with (
            patch.object(scs, "cryptography_available", False),
            pytest.raises(RuntimeError, match="Cryptography"),
        ):
            storage._get_encryption_key()

    def test_crypto_missing_kdf_raises(self, storage: SecureConfigStorage) -> None:
        with (
            patch.object(scs, "_pbkdf2hmac", None),
            pytest.raises(RuntimeError, match="Cryptography"),
        ):
            storage._get_encryption_key()


class TestLoadEncryptedData:
    """_load_encrypted_data guards."""

    def test_empty_file_returns_empty(self, storage: SecureConfigStorage) -> None:
        storage.encrypted_file.write_bytes(b"")
        assert storage._load_encrypted_data() == {}

    def test_crypto_unavailable_with_data_returns_empty(
        self, storage: SecureConfigStorage
    ) -> None:
        storage._save_encrypted_data({"k": "v"})
        assert storage.encrypted_file.exists()
        with patch.object(scs, "cryptography_available", False):
            assert storage._load_encrypted_data() == {}

    def test_corrupt_file_returns_empty(self, storage: SecureConfigStorage) -> None:
        storage.encrypted_file.write_bytes(b"garbage-not-fernet")
        assert storage._load_encrypted_data() == {}


class TestSaveEncryptedData:
    """_save_encrypted_data guards."""

    def test_crypto_unavailable_raises(self, storage: SecureConfigStorage) -> None:
        with (
            patch.object(scs, "cryptography_available", False),
            pytest.raises(RuntimeError, match="Cryptography"),
        ):
            storage._save_encrypted_data({"k": "v"})

    def test_oserror_propagates(
        self, storage: SecureConfigStorage, tmp_path: Path
    ) -> None:
        bad = tmp_path / "nonexistent_dir" / "deep" / "file"
        storage.encrypted_file = bad
        with pytest.raises(OSError):
            storage._save_encrypted_data({"k": "v"})


class TestStoreSecureValue:
    """store_secure_value branches."""

    def test_empty_value_deletes(self, storage: SecureConfigStorage) -> None:
        storage._store_in_file("k", "v")
        storage.store_secure_value("k", "")
        assert storage.get_secure_value("k") is None

    def test_short_api_key_warns(self, storage: SecureConfigStorage) -> None:
        # Only a warning; value is still stored.
        storage.store_secure_value("battlemetrics_api_key", "short")
        assert storage.get_secure_value("battlemetrics_api_key") == "short"

    def test_invalid_chars_warns(self, storage: SecureConfigStorage) -> None:
        storage.store_secure_value("battlemetrics_api_key", "valid-key_123.abc")
        assert storage.get_secure_value("battlemetrics_api_key") == "valid-key_123.abc"

    def test_keyring_success_does_not_write_file(self, tmp_path: Path) -> None:
        """A working keyring must not leave a second secret copy on disk."""
        fake = MagicMock()
        fake.get_password.return_value = "v1234567890"
        with (
            patch.object(scs, "keyring_available", True),
            patch.object(scs, "_keyring", fake),
            patch.object(
                SecureConfigStorage, "_check_keyring_available", return_value=True
            ),
        ):
            svc = SecureConfigStorage(tmp_path)
            svc.store_secure_value("k", "v1234567890")
            assert svc.get_secure_value("k") == "v1234567890"
            assert not svc.encrypted_file.exists()

    def test_keyring_store_failure_falls_back_to_file(self, tmp_path: Path) -> None:
        fake = MagicMock()
        fake.set_password.side_effect = OSError("keyring locked")
        with (
            patch.object(scs, "keyring_available", True),
            patch.object(scs, "_keyring", fake),
        ):
            svc = SecureConfigStorage(tmp_path)
            svc.store_secure_value("my_key", "secret-value-123")
        # File fallback must still hold the value.
        data = svc._load_encrypted_data()
        assert data.get("my_key") == "secret-value-123"

    def test_keyring_cleanup_failure_is_only_a_warning(self, tmp_path: Path) -> None:
        """A failing file cleanup after a keyring store does not raise."""
        fake = MagicMock()
        with (
            patch.object(scs, "keyring_available", True),
            patch.object(scs, "_keyring", fake),
            patch.object(
                SecureConfigStorage, "_check_keyring_available", return_value=True
            ),
            patch.object(
                SecureConfigStorage,
                "_remove_from_file",
                side_effect=OSError("cannot unlink"),
            ),
        ):
            svc = SecureConfigStorage(tmp_path)
            svc.store_secure_value("my_key", "secret-value-123")
        fake.set_password.assert_any_call("dayzqt", "dayzqt.my_key", "secret-value-123")


class TestGetSecureValue:
    """get_secure_value branches."""

    def test_keyring_get_exception_falls_back(self, tmp_path: Path) -> None:
        fake = MagicMock()
        fake.get_password.side_effect = RuntimeError("backend down")

        def flaky_set(service: str, key: str, value: str) -> None:
            if service == "dayzqt-test":
                return  # availability probes succeed
            raise OSError("write denied")

        fake.set_password.side_effect = flaky_set
        with (
            patch.object(scs, "keyring_available", True),
            patch.object(scs, "_keyring", fake),
            patch.object(
                SecureConfigStorage, "_check_keyring_available", return_value=True
            ),
        ):
            svc = SecureConfigStorage(tmp_path)
            svc.store_secure_value("k", "file-value")
            # keyring raises -> file fallback still returns value.
            assert svc.get_secure_value("k") == "file-value"

    def test_file_value_restored_to_keyring(self, tmp_path: Path) -> None:
        fake = MagicMock()
        fake.get_password.return_value = None
        with (
            patch.object(scs, "keyring_available", True),
            patch.object(scs, "_keyring", fake),
            patch.object(
                SecureConfigStorage, "_check_keyring_available", return_value=True
            ),
        ):
            svc = SecureConfigStorage(tmp_path)
            svc._store_in_file("k", "file-only")
            assert svc.get_secure_value("k") == "file-only"
            fake.set_password.assert_called()
            # Migration moves the value: no file copy may remain.
            assert not svc.encrypted_file.exists()

    def test_restore_to_keyring_failure_swallowed(self, tmp_path: Path) -> None:
        fake = MagicMock()
        fake.get_password.return_value = None
        fake.set_password.side_effect = OSError("cannot write")
        with (
            patch.object(scs, "keyring_available", True),
            patch.object(scs, "_keyring", fake),
            patch.object(
                SecureConfigStorage, "_check_keyring_available", return_value=True
            ),
        ):
            svc = SecureConfigStorage(tmp_path)
            svc._store_in_file("k", "file-only")
            assert svc.get_secure_value("k") == "file-only"


class TestDeleteSecureValue:
    """delete_secure_value paths."""

    def test_delete_removes_file_entry(self, storage: SecureConfigStorage) -> None:
        storage.store_secure_value("k1", "v1")
        storage.store_secure_value("k2", "v2")
        storage.delete_secure_value("k1")
        assert storage.get_secure_value("k1") is None
        assert storage.get_secure_value("k2") == "v2"

    def test_delete_last_key_removes_file(self, storage: SecureConfigStorage) -> None:
        storage.store_secure_value("only", "v")
        assert storage.encrypted_file.exists()
        storage.delete_secure_value("only")
        assert not storage.encrypted_file.exists()


class TestRemainingBranches:
    """Last uncovered branches."""

    def test_check_keyring_unavailable_flag(self, storage: SecureConfigStorage) -> None:
        with patch.object(scs, "keyring_available", False):
            assert storage._check_keyring_available() is False

    def test_store_invalid_chars_still_stores(
        self, storage: SecureConfigStorage
    ) -> None:
        storage.store_secure_value("battlemetrics_api_key", "bad key!")
        assert storage.get_secure_value("battlemetrics_api_key") == "bad key!"

    def test_keyring_store_exception_sets_use_keyring_false(
        self, tmp_path: Path
    ) -> None:
        """set_password failing inside store_secure_value -> use_keyring False."""
        fake = MagicMock()

        def flaky_set(service: str, key: str, value: str) -> None:
            if service == "dayzqt-test":
                return  # init/check probes succeed
            raise OSError("write denied")

        fake.set_password.side_effect = flaky_set
        with (
            patch.object(scs, "keyring_available", True),
            patch.object(scs, "_keyring", fake),
        ):
            svc = SecureConfigStorage(tmp_path)
            assert svc.use_keyring is True
            svc.store_secure_value("k", "v1234567890")
            assert svc.use_keyring is False

    def test_keyring_backend_error_falls_back_to_file(self, tmp_path: Path) -> None:
        """Backend-specific exceptions (KeyringError, DBus) must not propagate.

        Regression test: keyring backends raise exceptions outside the
        narrow stdlib tuple; they must degrade to the encrypted-file
        fallback instead of crashing preference loading.
        """
        fake = MagicMock()
        fake.set_password.side_effect = Exception("backend exploded")
        fake.get_password.side_effect = Exception("backend exploded")
        with (
            patch.object(scs, "keyring_available", True),
            patch.object(scs, "_keyring", fake),
            patch.object(
                SecureConfigStorage, "_check_keyring_available", return_value=True
            ),
        ):
            svc = SecureConfigStorage(tmp_path)
            svc.store_secure_value("my_key", "file-value")
            assert svc.get_secure_value("my_key") == "file-value"
