from typing import Any

from core.services.mods.mod_business_logic_service.main import ModBusinessLogicService


class TestModConflictDetection:
    """Tests for the optimized _detect_mod_conflicts method."""

    def test_detect_mod_conflicts_basic(self) -> None:
        """Test basic conflict detection with conflicting tags."""
        mod_ids = {"mod1", "mod2", "mod3", "mod4", "mod5"}
        mod_metadata: dict[str, dict[str, Any]] = {
            "mod1": {"tags": ["overhaul"]},
            "mod2": {"tags": ["vanilla"]},
            "mod3": {"tags": ["hardcore"]},
            "mod4": {"tags": ["easy"]},
            "mod5": {"tags": ["survival"]},
        }

        conflicts = ModBusinessLogicService._detect_mod_conflicts(mod_ids, mod_metadata)

        # Expected conflicts:
        # mod1 (overhaul) conflicts with mod2 (vanilla)
        # mod3 (hardcore) conflicts with mod4 (easy)
        # mod5 (survival) has no conflicting pair in the list.

        assert "mod1" in conflicts
        assert "mod2" in conflicts["mod1"]
        assert "mod2" in conflicts
        assert "mod1" in conflicts["mod2"]

        assert "mod3" in conflicts
        assert "mod4" in conflicts["mod3"]
        assert "mod4" in conflicts
        assert "mod3" in conflicts["mod4"]

        assert "mod5" not in conflicts

        # Check counts and formatting
        assert len(conflicts) == 4  # mod1, mod2, mod3, mod4
        assert len(conflicts["mod1"]) == 1
        assert len(conflicts["mod2"]) == 1
        assert len(conflicts["mod3"]) == 1
        assert len(conflicts["mod4"]) == 1
        assert conflicts["mod1"] == ["mod2"]
        assert conflicts["mod2"] == ["mod1"]
        assert conflicts["mod3"] == ["mod4"]
        assert conflicts["mod4"] == ["mod3"]

    def test_detect_mod_conflicts_no_conflicts(self) -> None:
        """Test scenario with no conflicting tags."""
        mod_ids = {"mod1", "mod2", "mod3"}
        mod_metadata: dict[str, dict[str, Any]] = {
            "mod1": {"tags": ["pve"]},
            "mod2": {"tags": ["survival", "pve"]},
            "mod3": {"tags": ["vanilla"]},  # vanilla alone is not a conflict
        }

        conflicts = ModBusinessLogicService._detect_mod_conflicts(mod_ids, mod_metadata)

        assert not conflicts  # Expect an empty dictionary

    def test_detect_mod_conflicts_empty_input(self) -> None:
        """Test with empty mod IDs or metadata."""
        mod_ids_empty: set[str] = set()
        mod_metadata_empty: dict[str, dict[str, Any]] = {}

        conflicts_empty_ids = ModBusinessLogicService._detect_mod_conflicts(
            mod_ids_empty, mod_metadata_empty
        )
        assert not conflicts_empty_ids

        mod_ids_non_empty = {"mod1"}
        conflicts_empty_metadata = ModBusinessLogicService._detect_mod_conflicts(
            mod_ids_non_empty, mod_metadata_empty
        )
        assert not conflicts_empty_metadata

    def test_detect_mod_conflicts_missing_metadata(self) -> None:
        """Test when metadata for some mods is missing."""
        mod_ids = {"mod1", "mod2", "mod3"}
        mod_metadata: dict[str, dict[str, Any]] = {
            "mod1": {"tags": ["overhaul"]},
            # mod2 metadata is missing
            "mod3": {"tags": ["vanilla"]},
        }

        conflicts = ModBusinessLogicService._detect_mod_conflicts(mod_ids, mod_metadata)

        # mod1 (overhaul) should conflict with mod3 (vanilla)
        assert "mod1" in conflicts
        assert "mod3" in conflicts["mod1"]
        assert "mod3" in conflicts
        assert "mod1" in conflicts["mod3"]

        assert (
            "mod2" not in conflicts
        )  # Missing metadata mod should not cause errors or conflicts itself

    def test_detect_mod_conflicts_multiple_conflicting_pairs(self) -> None:
        """Test a mod involved in multiple conflict pairs."""
        mod_ids = {"modA", "modB", "modC", "modD"}
        mod_metadata: dict[str, dict[str, Any]] = {
            "modA": {"tags": ["overhaul", "pve"]},
            "modB": {"tags": ["vanilla", "pvp"]},
            "modC": {"tags": ["hardcore"]},
            "modD": {"tags": ["easy", "pvp"]},
        }

        conflicts = ModBusinessLogicService._detect_mod_conflicts(mod_ids, mod_metadata)

        # Expected conflicts based on tag pairs and optimized logic:
        # Pair ("overhaul", "vanilla"): modA conflicts with modB
        # Pair ("pve", "pvp"): modA conflicts with modB, modA conflicts with modD
        # Pair ("hardcore", "easy"): modC conflicts with modD

        # Consolidated conflicts:
        # modA: ["modB", "modD"] (from overhaul/vanilla, pve/pvp)
        # modB: ["modA"] (from overhaul/vanilla, pve/pvp) - modB and modD both have pvp, no conflict
        # modC: ["modD"] (from hardcore/easy)
        # modD: ["modA", "modC"] (from pvp/pve, easy/hardcore) - modD and modB both have pvp, no conflict

        assert sorted(conflicts.get("modA", [])) == sorted(["modB", "modD"])
        assert sorted(conflicts.get("modB", [])) == sorted(["modA"])
        assert sorted(conflicts.get("modC", [])) == sorted(["modD"])
        assert sorted(conflicts.get("modD", [])) == sorted(["modA", "modC"])
        assert len(conflicts) == 4

    def test_detect_mod_conflicts_tag_format(self) -> None:
        """Test that tags are correctly lowercased and handled as strings."""
        mod_ids = {"mod1", "mod2"}
        mod_metadata: dict[str, dict[str, Any]] = {
            "mod1": {"tags": ["OverHaul", "PVE"]},
            "mod2": {"tags": ["VANILLA", "PvP"]},
        }

        conflicts = ModBusinessLogicService._detect_mod_conflicts(mod_ids, mod_metadata)

        assert "mod1" in conflicts
        assert "mod2" in conflicts["mod1"]
        assert "mod2" in conflicts
        assert "mod1" in conflicts["mod2"]
        assert len(conflicts) == 2
        assert sorted(conflicts["mod1"]) == ["mod2"]
        assert sorted(conflicts["mod2"]) == ["mod1"]

    def test_detect_mod_conflicts_non_list_tags(self) -> None:
        """Test handling of non-list tag formats."""
        mod_ids = {"mod1", "mod2"}
        mod_metadata: dict[str, dict[str, Any]] = {
            "mod1": {"tags": "overhaul"},  # Not a list
            "mod2": {"tags": ["vanilla"]},
        }

        conflicts = ModBusinessLogicService._detect_mod_conflicts(mod_ids, mod_metadata)

        # Should not crash, and mod1 tags should be empty set
        assert "mod1" not in conflicts
        assert "mod2" not in conflicts
        assert not conflicts

    def test_detect_mod_conflicts_non_string_tags(self) -> None:
        """Test handling of non-string tags."""
        mod_ids = {"mod1", "mod2"}
        mod_metadata: dict[str, dict[str, Any]] = {
            "mod1": {"tags": ["overhaul", 123]},  # Integer tag
            "mod2": {"tags": ["vanilla", True]},  # Boolean tag
        }

        conflicts = ModBusinessLogicService._detect_mod_conflicts(mod_ids, mod_metadata)

        # Should convert tags to strings and lowercase them. Integers/booleans might be stringified.
        # The current code does `str(tag).lower()`, so 123 -> "123", True -> "true".
        # "overhaul" vs "vanilla" -> conflict. "123" vs "true" -> no conflict pair.
        assert "mod1" in conflicts
        assert "mod2" in conflicts["mod1"]
        assert "mod2" in conflicts
        assert "mod1" in conflicts["mod2"]
        assert len(conflicts) == 2
        assert sorted(conflicts["mod1"]) == ["mod2"]
        assert sorted(conflicts["mod2"]) == ["mod1"]
