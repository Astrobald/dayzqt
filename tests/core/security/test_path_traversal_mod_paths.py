"""Security tests for path-traversal guards in mod path resolution.

Regression coverage for the guard documented in docs/29_CRITICAL_REMARKS.md §2.3:
``mod_id`` values arriving from the external Steam/A2S APIs are used to build
filesystem paths, so they must be constrained to digits only and verified to stay
within the library root.
"""

from pathlib import Path

import pytest

from core.services.mods.download.download_helpers import ModExistenceChecker
from core.services.mods.workshop_api_client import WorkshopAPIClient

# Payloads sourced from untrusted upstream (Steam/A2S). None of these are
# valid 8-12 digit Workshop IDs and none must ever escape the library base.
TRAVERSAL_PAYLOADS: list[str] = [
    "../etc/passwd",
    "../../etc",
    "..",
    "123/../../x",
    "12\\..\\..\\windows",
    "",
    "abc",
    "-1",
    "123;rm -rf /",
    "12 34",
    "123\x00",
    "0x41",
    "1e5",
]


class TestModIdPathTraversal:
    """mod_id feeds filesystem path construction; it must be digits-only."""

    @pytest.mark.parametrize("mod_id", TRAVERSAL_PAYLOADS)
    def test_resolve_mod_path_rejects_malicious_mod_id(
        self, mod_id: str, tmp_path: Path
    ) -> None:
        checker = ModExistenceChecker(app_id=221100)
        assert checker._resolve_mod_path(mod_id, [tmp_path]) is None

    @pytest.mark.parametrize("mod_id", TRAVERSAL_PAYLOADS)
    def test_validate_mod_id_format_rejects_malicious_mod_id(self, mod_id: str) -> None:
        valid, _ = WorkshopAPIClient.validate_mod_id_format(mod_id)
        assert valid is False

    def test_valid_digit_mod_id_resolves_inside_library(self, tmp_path: Path) -> None:
        lib = tmp_path
        mod_root = lib / "steamapps" / "workshop" / "content" / "221100" / "123"
        mod_root.mkdir(parents=True, exist_ok=True)
        (mod_root / "mod.cpp").write_text("ok", encoding="utf-8")

        checker = ModExistenceChecker(app_id=221100)
        resolved = checker._resolve_mod_path("123", [lib])
        assert resolved is not None
        assert resolved.exists()
        base = (lib / "steamapps" / "workshop" / "content" / "221100").resolve()
        assert resolved.resolve().is_relative_to(base)

    def test_rejected_payloads_create_nothing_outside_library(
        self, tmp_path: Path
    ) -> None:
        base = tmp_path / "lib"
        base.mkdir()
        existing = {p for p in tmp_path.rglob("*")}

        checker = ModExistenceChecker(app_id=221100)
        for mod_id in TRAVERSAL_PAYLOADS:
            assert checker._resolve_mod_path(mod_id, [base]) is None

        created = {p for p in tmp_path.rglob("*")} - existing
        assert not created
