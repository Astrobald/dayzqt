"""Tests for the MapFilterService map filtering logic.

Covers normalization, filtering, statistics and popularity helpers.
"""

from typing import Any

from core.services.map_filter_service import (
    MapFilterService,
    get_map_filter_service,
)


def _make_server(map_name: str, name: str = "Server") -> dict[str, Any]:
    """Build a minimal server dict for map filtering tests."""
    return {"name": name, "map": map_name}


class TestNormalizeMapName:
    """Tests for map name normalization."""

    def setup_method(self) -> None:
        """Fresh service per test."""
        self.service = MapFilterService()

    def test_empty_and_whitespace(self) -> None:
        """Empty map names should normalize to empty string."""
        assert self.service.normalize_map_name("") == ""
        assert self.service.normalize_map_name("  ") == "  "

    def test_direct_case_insensitive_mapping(self) -> None:
        """Direct mappings should be resolved case-insensitively."""
        assert self.service.normalize_map_name("chernarus") == "ChernarusPlus"
        assert self.service.normalize_map_name("EnOcH") == "Enoch"
        assert self.service.normalize_map_name("pripyat") == "Pripyat"

    def test_chernarus_variants(self) -> None:
        """Chernarus based patterns."""
        assert self.service.normalize_map_name("chernarusplus") == "ChernarusPlus"
        assert self.service.normalize_map_name("chernarus 2035") == "Chernarus2035"
        assert self.service.normalize_map_name("chernarus gloom") == (
            "ChernarusPlusGloom"
        )

    def test_nasdara_resolves_to_badlands(self) -> None:
        """The Badlands DLC reports its map as nasdara on server APIs."""
        assert self.service.normalize_map_name("nasdara") == "Badlands"
        assert self.service.normalize_map_name("Nasdara") == "Badlands"
        assert self.service.normalize_map_name("badlands") == "Badlands"

    def test_separator_insensitive_mapping(self) -> None:
        """Spacing/underscore variants resolve to the same canonical name."""
        assert self.service.normalize_map_name("Chernarus Plus") == "ChernarusPlus"
        assert self.service.normalize_map_name("Chernarus_Plus") == "ChernarusPlus"
        assert self.service.normalize_map_name("chernarus 2035") == "Chernarus2035"
        assert self.service.normalize_map_name("chernarus gloom") == (
            "ChernarusPlusGloom"
        )
        assert self.service.normalize_map_name("Takistan Plus") == "TakistanPlus"

    def test_custom_maps_keep_their_identity(self) -> None:
        """Unknown maps containing official keywords are not collapsed."""
        assert self.service.normalize_map_name("TakistanHardcore") == (
            "Takistanhardcore"
        )
        assert self.service.normalize_map_name("ChernarusWarzone") == (
            "Chernaruswarzone"
        )
        assert self.service.normalize_map_name("takistan_remake") == ("Takistan Remake")

    def test_takistan_variant(self) -> None:
        """Takistan should resolve to TakistanPlus."""
        assert self.service.normalize_map_name("takistan") == "TakistanPlus"

    def test_chernobyl_variants(self) -> None:
        """Both spellings of Chernobyl resolve to ChernobylZone."""
        assert self.service.normalize_map_name("chernobyl") == "ChernobylZone"
        assert self.service.normalize_map_name("chornobyl") == "ChernobylZone"

    def test_deerisle_variant(self) -> None:
        """DeerIsle pattern."""
        assert self.service.normalize_map_name("deerisle") == "DeerIsle"

    def test_fallback_title_case(self) -> None:
        """Unmatched names use title case with underscores replaced."""
        assert self.service.normalize_map_name("some_custom_map") == "Some Custom Map"


class TestShouldIncludeMap:
    """Tests for map inclusion/exclusion."""

    def setup_method(self) -> None:
        self.service = MapFilterService()

    def test_empty_is_excluded(self) -> None:
        """Empty map names are excluded."""
        assert self.service.should_include_map("") is False

    def test_excluded_map_names(self) -> None:
        """Development/test maps are excluded case-insensitively."""
        for excluded in ("development", "alpha", "dev", "TEST", "Null"):
            assert self.service.should_include_map(excluded) is False

    def test_real_map_is_included(self) -> None:
        """Normal maps are included."""
        assert self.service.should_include_map("Chernarus") is True


class TestMapStatistics:
    """Tests for map statistics helpers."""

    def setup_method(self) -> None:
        self.service = MapFilterService()

    def test_get_map_statistics(self) -> None:
        """Normalized map names are counted."""
        servers = [
            _make_server("Chernarus"),
            _make_server("chernarus"),
            _make_server("Enoch"),
        ]
        stats = self.service.get_map_statistics(servers)
        assert stats == {"ChernarusPlus": 2, "Enoch": 1}

    def test_get_map_statistics_skips_empty_and_excluded(self) -> None:
        """Servers without a map or with excluded maps are skipped."""
        servers: list[dict[str, Any]] = [
            {"name": "NoMap"},
            _make_server("development"),  # excluded map
            _make_server("Chernarus"),
        ]
        stats = self.service.get_map_statistics(servers)
        assert stats == {"ChernarusPlus": 1}

    def test_get_map_display_name(self) -> None:
        """Known normalized maps map to a display name."""
        assert self.service.get_map_display_name("ChernarusPlus") == "ChernaRusPlus"
        assert self.service.get_map_display_name("Enoch") == "Enoch"
        # Unknown maps fall back to the raw value
        assert self.service.get_map_display_name("UnknownMap") == "UnknownMap"

    def test_get_map_display_name_prettifies_raw_names(self) -> None:
        """Raw lowercase/underscored display names are cleaned up."""
        assert self.service.get_map_display_name("Wingszonemap") == "Wingszonemap"
        assert self.service.get_map_display_name("Armst_Czoremake") == "Armst Czoremake"
        assert (
            self.service.get_map_display_name("Dayz24_Battleroyale_Map")
            == "DayZ24 BattleRoyale Map"
        )
        # Curated casing is preserved
        assert self.service.get_map_display_name("Aoczone") == "AOCZone"
        # Fallback path is prettified too
        assert self.service.get_map_display_name("Some_Map") == "Some Map"

    def test_is_official_map(self) -> None:
        """Official maps are detected after normalization."""
        assert self.service.is_official_map("Chernarus") is True
        assert self.service.is_official_map("chernarus") is True
        assert self.service.is_official_map("SomeCustomMap") is False


class TestFilterOptions:
    """Tests for filter options accessor."""

    def setup_method(self) -> None:
        self.service = MapFilterService()

    def test_get_filter_options(self) -> None:
        """Filter options include All Maps and known maps."""
        options = self.service.get_filter_options()
        assert ("All Maps", "") in options
        assert ("ChernaRusPlus", "ChernarusPlus") in options
        assert len(options) > 10
        # Raw generated display names are prettified
        assert ("Armst Czoremake", "Armst_Czoremake") in options


class TestDynamicFilterOptions:
    """Tests for get_dynamic_filter_options."""

    def setup_method(self) -> None:
        self.service = MapFilterService()

    def test_empty_servers_returns_empty(self) -> None:
        """No servers means no dynamic options."""
        assert self.service.get_dynamic_filter_options([]) == []

    def test_official_maps_first_then_by_count(self) -> None:
        """Official maps precede community maps, sorted by server count."""
        servers = (
            [_make_server("namalsk")]
            + [_make_server("enoch")] * 5
            + [_make_server("my_custom_map")] * 3
        )
        options = self.service.get_dynamic_filter_options(servers)
        values = [value for _display, value in options]
        assert values == ["Enoch", "Namalsk", "My Custom Map"]

    def test_known_map_uses_curated_display_name(self) -> None:
        """Maps present in the static options reuse their display name."""
        options = self.service.get_dynamic_filter_options([_make_server("chernarus")])
        assert ("ChernaRusPlus", "ChernarusPlus") in options

    def test_duplicates_and_excluded_maps_are_skipped(self) -> None:
        """Each normalized map appears once; excluded maps are omitted."""
        servers = [
            _make_server("Namalsk"),
            _make_server("namalsk"),
            _make_server("NAMALSK"),
            _make_server("test"),
            _make_server(""),
        ]
        options = self.service.get_dynamic_filter_options(servers)
        values = [value for _display, value in options]
        assert values == ["Namalsk"]


class TestGlobalAccessor:
    """Tests for the module-level singleton accessor."""

    def test_get_map_filter_service_returns_instance(self) -> None:
        """Accessor returns a MapFilterService."""
        from core.services import map_filter_service as module

        module.map_filter_service = None
        instance = get_map_filter_service()
        assert isinstance(instance, MapFilterService)
        # Second call returns the same cached instance
        assert get_map_filter_service() is instance
        module.map_filter_service = None
