"""Tests for DayZ perspective (1PP/3PP) resolution."""

import pytest

from core.services.servers.server_perspective import (
    is_no3rd_inverted,
    resolve_perspective,
)


class TestIsNo3rdInverted:
    """Tests for the DayZ 1.30 version gate."""

    @pytest.mark.parametrize(
        "version",
        ["1.30.164289", "1.30", "1.30.0", "2.0.1", "v1.30.5"],
    )
    def test_inverted_versions(self, version: str) -> None:
        assert is_no3rd_inverted(version) is True

    @pytest.mark.parametrize(
        "version",
        ["1.29.168204", "1.26.160951", "0.62.129059", ""],
    )
    def test_legacy_versions(self, version: str) -> None:
        assert is_no3rd_inverted(version) is False

    def test_garbage_version(self) -> None:
        assert is_no3rd_inverted("not-a-version") is False


class TestResolvePerspective:
    """Tests for resolve_perspective."""

    def test_empty_gametype_defaults_to_3pp(self) -> None:
        assert resolve_perspective("") == "3PP"
        assert resolve_perspective("  ") == "3PP"

    def test_legacy_no3rd_means_1pp(self) -> None:
        gametype = "battleye,no3rd,external,mod,13:32"
        assert resolve_perspective(gametype, "1.29.168204") == "1PP"

    def test_legacy_without_no3rd_means_3pp(self) -> None:
        gametype = "battleye,external,mod,13:32"
        assert resolve_perspective(gametype, "1.29.168204") == "3PP"

    def test_unknown_version_uses_legacy_semantics(self) -> None:
        assert resolve_perspective("no3rd") == "1PP"

    def test_inverted_no3rd_means_3pp(self) -> None:
        """DayZ 1.30 emits no3rd when third person is ENABLED."""
        gametype = "battleye,no3rd,external,privHive,lqs0,mod,13:32"
        assert resolve_perspective(gametype, "1.30.164289") == "3PP"

    def test_inverted_without_no3rd_means_1pp(self) -> None:
        """DayZ 1.30 first-person-only servers drop the no3rd tag."""
        gametype = "battleye,external,privHive,lqs0,mod,13:32"
        assert resolve_perspective(gametype, "1.30.164289") == "1PP"

    def test_inverted_explicit_3rd_tag(self) -> None:
        assert resolve_perspective("3rd", "1.30.164289") == "3PP"

    def test_tags_are_matched_case_insensitively(self) -> None:
        assert resolve_perspective("NO3RD", "1.29.1") == "1PP"
        assert resolve_perspective(" No3rd ", "1.30.1") == "3PP"
