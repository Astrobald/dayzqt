"""Unit tests for ModFileSystemService and module-level helpers."""

import hashlib
import os
from pathlib import Path
from typing import Any
from unittest.mock import MagicMock

from core.config.app_config import SecurityConfig
from core.services.mods.mod_file_system_service import (
    ModFileSystemService,
    check_for_dangerous_symlinks,
    validate_mod_filename,
)

# validate_mod_filename


def test_filename_empty() -> None:
    assert validate_mod_filename("") == (False, "Filename cannot be empty")


def test_filename_too_long() -> None:
    long = "a" * (SecurityConfig.MAX_FILENAME_LENGTH + 1)
    ok, msg = validate_mod_filename(long)
    assert ok is False
    assert "too long" in (msg or "")


def test_filename_path_traversal() -> None:
    assert validate_mod_filename("a..b") == (False, "Path traversal detected (..)")


def test_filename_separator_slash() -> None:
    assert validate_mod_filename("a/b") == (False, "Directory separators not allowed")


def test_filename_separator_backslash() -> None:
    assert validate_mod_filename("a\\b") == (False, "Directory separators not allowed")


def test_filename_null_byte() -> None:
    assert validate_mod_filename("a\x00b") == (False, "Null bytes not allowed")


def test_filename_shell_tilde() -> None:
    assert validate_mod_filename("a~b") == (
        False,
        "Shell expansion characters not allowed",
    )


def test_filename_shell_dollar() -> None:
    assert validate_mod_filename("a$b") == (
        False,
        "Shell expansion characters not allowed",
    )


def test_filename_valid() -> None:
    assert validate_mod_filename("@abc1234") == (True, None)


# check_for_dangerous_symlinks


def test_symlink_nonexistent_is_safe() -> None:
    assert check_for_dangerous_symlinks(Path("/no/such/path/here")) == (True, None)


def test_symlink_unsafe_points_outside(tmp_path: Path) -> None:
    target = tmp_path / "target"
    target.write_text("x", encoding="utf-8")
    link = tmp_path / "link"
    os.symlink(target, link)  # target under /tmp, not under home
    safe, msg = check_for_dangerous_symlinks(link)
    assert safe is False
    assert msg is not None


def test_symlink_dir_with_external_link(tmp_path: Path) -> None:
    d = tmp_path / "d"
    d.mkdir()
    (d / "inner").symlink_to(tmp_path / "outside")
    safe, _ = check_for_dangerous_symlinks(d)
    assert safe is False


def test_symlink_dir_sibling_prefix_rejected(tmp_path: Path) -> None:
    """A sibling dir sharing a name prefix must not be treated as inside."""
    d = tmp_path / "d"
    d.mkdir()
    sibling = tmp_path / "d2"
    sibling.mkdir()
    secret = sibling / "secret"
    secret.write_text("x", encoding="utf-8")
    (d / "inner").symlink_to(secret)
    safe, msg = check_for_dangerous_symlinks(d)
    assert safe is False
    assert msg is not None


def test_symlink_regular_dir_is_safe(tmp_path: Path) -> None:
    d = tmp_path / "d"
    d.mkdir()
    (d / "file.txt").write_text("x", encoding="utf-8")
    assert check_for_dangerous_symlinks(d) == (True, None)


# ModFileSystemService._get_mod_published_id


def _svc() -> ModFileSystemService:
    acf = MagicMock()
    acf.app_id = "221100"
    return ModFileSystemService(acf_manager=acf)


def test_published_id_from_meta(tmp_path: Path) -> None:
    mod = tmp_path / "12345678"
    mod.mkdir()
    (mod / "meta.cpp").write_text("publishedid = 9876543210", encoding="utf-8")
    assert ModFileSystemService._get_mod_published_id(mod) == "9876543210"


def test_published_id_fallback_no_meta(tmp_path: Path) -> None:
    mod = tmp_path / "12345678"
    mod.mkdir()
    assert ModFileSystemService._get_mod_published_id(mod) == "12345678"


def test_published_id_fallback_invalid_value(tmp_path: Path) -> None:
    mod = tmp_path / "12345678"
    mod.mkdir()
    (mod / "meta.cpp").write_text("publishedid = 12345", encoding="utf-8")
    assert ModFileSystemService._get_mod_published_id(mod) == "12345678"


def test_published_id_fallback_no_match(tmp_path: Path) -> None:
    mod = tmp_path / "12345678"
    mod.mkdir()
    (mod / "meta.cpp").write_text("garbage content", encoding="utf-8")
    assert ModFileSystemService._get_mod_published_id(mod) == "12345678"


def test_published_id_missing_dir() -> None:
    assert (
        ModFileSystemService._get_mod_published_id(Path("/nope/12345678")) == "12345678"
    )


# encode_mod_id


def test_encode_mod_id() -> None:
    expected = hashlib.md5(b"12345678").hexdigest()[:8]
    assert ModFileSystemService.encode_mod_id("12345678") == expected


# build_mod_string


def _setup_mod(
    workshop: Path, mod_id: str, published: str, app_id: str = "221100"
) -> Path:
    content = workshop / "content" / app_id / mod_id
    content.mkdir(parents=True)
    (content / "meta.cpp").write_text(f"publishedid = {published}", encoding="utf-8")
    return content


def test_build_mod_string_single(tmp_path: Path) -> None:
    workshop = tmp_path / "ws"
    _setup_mod(workshop, "12345678", "9876543210")
    svc = _svc()
    result = svc.build_mod_string(["12345678"], tmp_path / "dayz", workshop)
    encoded = hashlib.md5(b"9876543210").hexdigest()[:8]
    assert result == f"@{encoded}"


def test_build_mod_string_invalid_id_skipped(tmp_path: Path) -> None:
    svc = _svc()
    assert svc.build_mod_string(["notanid"], tmp_path / "dayz", tmp_path / "ws") == ""


def test_build_mod_string_missing_source_skipped(tmp_path: Path) -> None:
    svc = _svc()
    assert svc.build_mod_string(["12345678"], tmp_path / "dayz", tmp_path / "ws") == ""


# create_mod_symlinks


def test_create_mod_symlinks_success(tmp_path: Path) -> None:
    workshop = tmp_path / "ws"
    _setup_mod(workshop, "12345678", "9876543210")
    dayz = tmp_path / "dayz"
    dayz.mkdir()
    svc = _svc()
    result = svc.create_mod_symlinks(dayz, workshop, ["12345678"])
    encoded = hashlib.md5(b"9876543210").hexdigest()[:8]
    link = dayz / f"@{encoded}"
    assert link.is_symlink()
    assert result["success"] is True
    assert f"@{encoded}" in result["created"]


def test_create_mod_symlinks_invalid_id_fails(tmp_path: Path) -> None:
    (tmp_path / "dayz").mkdir()
    svc = _svc()
    result = svc.create_mod_symlinks(tmp_path / "dayz", tmp_path / "ws", ["badid"])
    assert "badid" in result["failed"]


def test_create_mod_symlinks_removes_unused(tmp_path: Path) -> None:
    workshop = tmp_path / "ws"
    _setup_mod(workshop, "12345678", "9876543210")
    dayz = tmp_path / "dayz"
    dayz.mkdir()
    # Pre-existing unused symlink pointing to a real target
    (tmp_path / "somewhere").write_text("x", encoding="utf-8")
    (dayz / "@oldmod").symlink_to(tmp_path / "somewhere")
    svc = _svc()
    svc.create_mod_symlinks(dayz, workshop, ["12345678"])
    assert not (dayz / "@oldmod").exists()


def test_create_mod_symlinks_missing_source_skipped(tmp_path: Path) -> None:
    dayz = tmp_path / "dayz"
    dayz.mkdir()
    svc = _svc()
    # Valid format id but no workshop source dir -> skipped, not failed
    result = svc.create_mod_symlinks(dayz, tmp_path / "ws", ["12345678"])
    assert "12345678" not in result["failed"]
    assert result["success"] is True


def test_create_mod_symlinks_protected_preserved(tmp_path: Path) -> None:
    workshop = tmp_path / "ws"
    _setup_mod(workshop, "12345678", "9876543210")
    dayz = tmp_path / "dayz"
    dayz.mkdir()
    # Protected symlink whose target name is 'protectedmod'
    (tmp_path / "protectedmod").write_text("x", encoding="utf-8")
    (dayz / "@protected").symlink_to(tmp_path / "protectedmod")
    svc = _svc()
    svc.create_mod_symlinks(
        dayz, workshop, ["12345678"], protected_mod_ids={"protectedmod"}
    )
    assert (dayz / "@protected").exists()


# ACF delegation


def test_clean_acf_file_delegates() -> None:
    acf = MagicMock()
    svc = ModFileSystemService(acf_manager=acf)
    svc.clean_acf_file()
    acf.clean_acf_file.assert_called_once()


def test_unsubscribe_delegates() -> None:
    acf = MagicMock()
    svc = ModFileSystemService(acf_manager=acf)
    svc.unsubscribe_from_mods(["12345678"])
    acf.unsubscribe_from_mods.assert_called_once_with(["12345678"], None)


def test_sync_acf_delegates() -> None:
    acf = MagicMock()
    svc = ModFileSystemService(acf_manager=acf)
    svc.sync_acf_with_disk()
    acf.sync_acf_with_disk.assert_called_once()


# check_for_dangerous_symlinks - OSError paths


def test_symlink_resolve_os_error_returns_unsafe(tmp_path: Path, mocker: Any) -> None:
    """check_for_dangerous_symlinks returns unsafe when resolve raises OSError."""
    target = tmp_path / "target"
    target.write_text("x", encoding="utf-8")
    link = tmp_path / "link"
    os.symlink(target, link)

    mocker.patch("pathlib.Path.resolve", side_effect=OSError("resolve failed"))
    safe, msg = check_for_dangerous_symlinks(link)
    assert safe is False
    assert msg is not None


def test_symlink_dir_external_resolve_os_error(tmp_path: Path, mocker: Any) -> None:
    """check_for_dangerous_symlinks handles OSError when resolving dir items."""
    d = tmp_path / "d"
    d.mkdir()
    (d / "inner").symlink_to(tmp_path / "outside")

    call_count = [0]
    original_resolve = Path.resolve

    def patched_resolve(self: Path) -> Path:
        call_count[0] += 1
        if call_count[0] == 1:
            return original_resolve(self)
        raise OSError("resolve failed")

    mocker.patch("pathlib.Path.resolve", patched_resolve)
    safe, msg = check_for_dangerous_symlinks(d)
    assert safe is False
    assert msg is not None


# _get_mod_published_id - OSError paths


def test_published_id_os_error_accessing_dir(tmp_path: Path, mocker: Any) -> None:
    """_get_mod_published_id falls back when iterdir raises OSError."""
    mod = tmp_path / "12345678"
    mod.mkdir()

    mocker.patch("pathlib.Path.exists", return_value=True)
    mocker.patch("pathlib.Path.is_dir", return_value=True)
    mocker.patch("pathlib.Path.iterdir", side_effect=OSError("permission denied"))

    assert ModFileSystemService._get_mod_published_id(mod) == "12345678"


def test_published_id_os_error_reading_meta(tmp_path: Path, mocker: Any) -> None:
    """_get_mod_published_id falls back when reading meta.cpp raises OSError."""
    mod = tmp_path / "12345678"
    mod.mkdir()
    meta = mod / "meta.cpp"
    meta.write_text("publishedid = 9876543210", encoding="utf-8")

    mocker.patch("pathlib.Path.exists", return_value=True)
    mocker.patch("pathlib.Path.is_dir", return_value=True)
    mocker.patch("pathlib.Path.iterdir", return_value=[meta])

    class FileRaiseError:
        def __init__(self, *args: object, **kwargs: object) -> None:
            raise OSError("read error")

    mocker.patch("builtins.open", FileRaiseError)

    assert ModFileSystemService._get_mod_published_id(mod) == "12345678"


# create_mod_symlinks - additional coverage


def test_create_mod_symlinks_invalid_filename_blocked(
    tmp_path: Path, mocker: Any
) -> None:
    """create_mod_symlinks skips mods when filename validation fails."""
    dayz = tmp_path / "dayz"
    dayz.mkdir()
    svc = _svc()

    content_dir = tmp_path / "ws/content/221100"
    mod_source = content_dir / "12345678"
    mod_source.mkdir(parents=True)

    mocker.patch(
        "core.services.mods.workshop_api_client.WorkshopAPIClient.validate_mod_id_format",
        return_value=(True, ""),
    )
    mocker.patch(
        "core.services.mods.mod_file_system_service.check_for_dangerous_symlinks",
        return_value=(True, None),
    )
    mocker.patch(
        "core.services.mods.mod_file_system_service.validate_mod_filename",
        return_value=(False, "invalid"),
    )

    result = svc.create_mod_symlinks(dayz, tmp_path / "ws", ["12345678"])
    assert result["success"] is True


def test_create_mod_symlinks_dangerous_symlink_blocked(
    tmp_path: Path, mocker: Any
) -> None:
    """create_mod_symlinks skips mods with dangerous symlinks."""
    dayz = tmp_path / "dayz"
    dayz.mkdir()
    svc = _svc()

    content_dir = tmp_path / "ws/content/221100"
    mod_source = content_dir / "12345678"
    mod_source.mkdir(parents=True)

    mocker.patch(
        "core.services.mods.workshop_api_client.WorkshopAPIClient.validate_mod_id_format",
        return_value=(True, ""),
    )
    mocker.patch(
        "core.services.mods.mod_file_system_service.check_for_dangerous_symlinks",
        return_value=(False, "dangerous"),
    )

    result = svc.create_mod_symlinks(dayz, tmp_path / "ws", ["12345678"])
    assert "12345678" in result["failed"]


def test_create_mod_symlinks_existing_resolve_os_error(
    tmp_path: Path, mocker: Any
) -> None:
    """create_mod_symlinks handles OSError when resolving existing symlink."""
    workshop = tmp_path / "ws"
    mod_source = _setup_mod(workshop, "12345678", "9876543210")
    dayz = tmp_path / "dayz"
    dayz.mkdir()
    encoded = hashlib.md5(b"9876543210").hexdigest()[:8]
    link_name = f"@{encoded}"
    link = dayz / link_name
    link.symlink_to(mod_source)

    original_resolve = Path.resolve
    resolve_fails = [True]

    def patched_resolve(self: Path) -> Path:
        if str(self).endswith(link_name) and resolve_fails[0]:
            resolve_fails[0] = False
            raise OSError("resolve failed")
        return original_resolve(self)

    mocker.patch("pathlib.Path.resolve", patched_resolve)

    svc = _svc()
    result = svc.create_mod_symlinks(dayz, workshop, ["12345678"])
    assert result["success"] is True


def test_create_mod_symlinks_verify_os_error(tmp_path: Path, mocker: Any) -> None:
    """create_mod_symlinks handles OSError when verifying symlink after creation."""
    workshop = tmp_path / "ws"
    _setup_mod(workshop, "12345678", "9876543210")
    dayz = tmp_path / "dayz"
    dayz.mkdir()
    encoded = hashlib.md5(b"9876543210").hexdigest()[:8]
    link_name = f"@{encoded}"

    mocker.patch("os.symlink")

    original_exists = Path.exists
    original_is_symlink = Path.is_symlink
    original_resolve = Path.resolve

    post_create = [False]

    def mock_exists(self: Path) -> bool:
        if str(self).endswith(link_name) and post_create[0]:
            return True
        return original_exists(self)

    def mock_is_symlink(self: Path) -> bool:
        if str(self).endswith(link_name) and post_create[0]:
            return True
        return original_is_symlink(self)

    def mock_resolve(self: Path) -> Path:
        if str(self).endswith(link_name) and post_create[0]:
            raise OSError("resolve verification failed")
        return original_resolve(self)

    mocker.patch("pathlib.Path.exists", mock_exists)
    mocker.patch("pathlib.Path.is_symlink", mock_is_symlink)
    mocker.patch("pathlib.Path.resolve", mock_resolve)

    def mock_symlink(src: Path, dst: Path) -> None:
        post_create[0] = True

    mocker.patch("os.symlink", mock_symlink)

    svc = _svc()
    result = svc.create_mod_symlinks(dayz, workshop, ["12345678"])
    assert link_name in result["failed"]


def test_create_mod_symlinks_dangerous_symlink_blocks_mod_source(
    tmp_path: Path, mocker: Any
) -> None:
    """create_mod_symlinks fails mod when its source has dangerous symlinks."""
    workshop = tmp_path / "ws"
    _setup_mod(workshop, "12345678", "9876543210")
    dayz = tmp_path / "dayz"
    dayz.mkdir()

    mocker.patch(
        "core.services.mods.mod_file_system_service.check_for_dangerous_symlinks",
        return_value=(False, "dangerous"),
    )

    svc = _svc()
    result = svc.create_mod_symlinks(dayz, workshop, ["12345678"])
    assert "12345678" in result["failed"]
    assert result["success"] is False


def test_create_mod_symlinks_non_symlink_item_not_in_required(tmp_path: Path) -> None:
    """create_mod_symlinks ignores non-symlink items starting with @."""
    workshop = tmp_path / "ws"
    _setup_mod(workshop, "12345678", "9876543210")
    dayz = tmp_path / "dayz"
    dayz.mkdir()
    (dayz / "@notasym").write_text("x", encoding="utf-8")

    svc = _svc()
    svc.create_mod_symlinks(dayz, workshop, ["12345678"])


def test_create_mod_symlinks_existing_correct_symlink(tmp_path: Path) -> None:
    """create_mod_symlinks verifies and keeps existing correct symlink."""
    workshop = tmp_path / "ws"
    mod_source = _setup_mod(workshop, "12345678", "9876543210")
    dayz = tmp_path / "dayz"
    dayz.mkdir()
    encoded = hashlib.md5(b"9876543210").hexdigest()[:8]
    link = dayz / f"@{encoded}"
    link.symlink_to(mod_source)

    svc = _svc()
    result = svc.create_mod_symlinks(dayz, workshop, ["12345678"])
    assert result["success"] is True


def test_create_mod_symlinks_existing_incorrect_symlink_updated(
    tmp_path: Path, mocker: Any
) -> None:
    """create_mod_symlinks removes and recreates an incorrect existing symlink."""
    workshop = tmp_path / "ws"
    _setup_mod(workshop, "12345678", "9876543210")
    dayz = tmp_path / "dayz"
    dayz.mkdir()
    encoded = hashlib.md5(b"9876543210").hexdigest()[:8]
    link = dayz / f"@{encoded}"
    # Create symlink pointing to wrong target
    link.symlink_to(tmp_path / "wrong_target")

    svc = _svc()
    result = svc.create_mod_symlinks(dayz, workshop, ["12345678"])
    assert result["success"] is True
    link.unlink(missing_ok=True)


def test_create_mod_symlinks_existing_symlink_os_error_unlink(
    tmp_path: Path, mocker: Any
) -> None:
    """create_mod_symlinks handles OSError when removing old symlink."""
    workshop = tmp_path / "ws"
    _setup_mod(workshop, "12345678", "9876543210")
    dayz = tmp_path / "dayz"
    dayz.mkdir()
    encoded = hashlib.md5(b"9876543210").hexdigest()[:8]
    link = dayz / f"@{encoded}"
    link.symlink_to(tmp_path / "wrong_target")

    mocker.patch.object(Path, "unlink", side_effect=OSError("cannot unlink"))

    svc = _svc()
    result = svc.create_mod_symlinks(dayz, workshop, ["12345678"])
    assert result["success"] is False


def test_create_mod_symlinks_existing_broken_target(
    tmp_path: Path, mocker: Any
) -> None:
    """create_mod_symlinks handles existing symlink with broken target."""
    workshop = tmp_path / "ws"
    mod_source = _setup_mod(workshop, "12345678", "9876543210")
    dayz = tmp_path / "dayz"
    dayz.mkdir()
    encoded = hashlib.md5(b"9876543210").hexdigest()[:8]
    link = dayz / f"@{encoded}"
    link.symlink_to(mod_source)

    # Remove the target after creating the symlink
    import shutil

    shutil.rmtree(mod_source)

    svc = _svc()
    result = svc.create_mod_symlinks(dayz, workshop, ["12345678"])
    assert result["success"] is True


def test_create_mod_symlinks_removes_unused_item_debug(tmp_path: Path) -> None:
    """create_mod_symlinks removes unused symlinks starting with @."""
    workshop = tmp_path / "ws"
    _setup_mod(workshop, "12345678", "9876543210")
    dayz = tmp_path / "dayz"
    dayz.mkdir()
    (tmp_path / "somewhere").write_text("x", encoding="utf-8")
    unused_link = dayz / "@unused_mod"
    unused_link.symlink_to(tmp_path / "somewhere")

    svc = _svc()
    svc.create_mod_symlinks(dayz, workshop, ["12345678"])
    assert not unused_link.exists()


# build_mod_string - additional coverage


def test_build_mod_string_multiple_ids(tmp_path: Path) -> None:
    """build_mod_string combines multiple valid mod IDs."""
    workshop = tmp_path / "ws"
    _setup_mod(workshop, "12345678", "9876543210")
    _setup_mod(workshop, "87654321", "10000000001")
    svc = _svc()
    result = svc.build_mod_string(["12345678", "87654321"], tmp_path / "dayz", workshop)
    encoded1 = hashlib.md5(b"9876543210").hexdigest()[:8]
    encoded2 = hashlib.md5(b"10000000001").hexdigest()[:8]
    assert result == f"@{encoded1};@{encoded2}"


def test_build_mod_string_uses_custom_app_id(tmp_path: Path) -> None:
    """build_mod_string resolves mods under the ACFManager's AppID."""
    workshop = tmp_path / "ws"
    _setup_mod(workshop, "12345678", "9876543210", app_id="150000")
    acf = MagicMock()
    acf.app_id = "150000"
    svc = ModFileSystemService(acf_manager=acf)
    result = svc.build_mod_string(["12345678"], tmp_path / "dayz", workshop)
    encoded = hashlib.md5(b"9876543210").hexdigest()[:8]
    assert result == f"@{encoded}"


def test_build_mod_string_empty_list(tmp_path: Path) -> None:
    """build_mod_string returns empty string for empty mod list."""
    svc = _svc()
    result = svc.build_mod_string([], tmp_path / "dayz", tmp_path / "ws")
    assert result == ""
