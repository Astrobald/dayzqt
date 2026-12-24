"""Shared rules for detecting mods that conflict on predefined tag pairs."""

from typing import Any

CONFLICTING_TAG_PAIRS: tuple[tuple[str, str], ...] = (
    ("overhaul", "vanilla"),
    ("hardcore", "easy"),
    ("pve", "pvp"),
    ("realism", "arcade"),
)


def collect_mod_tags(
    mod_ids: set[str], mod_metadata: dict[str, dict[str, Any]]
) -> dict[str, set[str]]:
    """Collect the normalized tag set for each requested mod ID."""
    mod_tags: dict[str, set[str]] = {}
    for mod_id in mod_ids:
        detail = mod_metadata.get(mod_id)
        if not isinstance(detail, dict):
            mod_tags[mod_id] = set()
            continue
        tags = detail.get("tags", [])
        if not isinstance(tags, list):
            mod_tags[mod_id] = set()
            continue
        normalized_tags = []
        for tag in tags:
            if isinstance(tag, dict):
                tag = tag.get("tag", "")
            normalized_tags.append(str(tag).lower())
        mod_tags[mod_id] = set(normalized_tags)
    return mod_tags


def build_tag_to_mods(mod_tags: dict[str, set[str]]) -> dict[str, set[str]]:
    """Build a reverse index mapping each tag to the mod IDs carrying it."""
    tag_to_mods: dict[str, set[str]] = {}
    for mod_id, tags in mod_tags.items():
        for tag in tags:
            tag_to_mods.setdefault(tag, set()).add(mod_id)
    return tag_to_mods


def record_conflict(
    mod_id: str, conflicting_mod_id: str, conflicts: dict[str, list[str]]
) -> None:
    """Record ``conflicting_mod_id`` as conflicting with ``mod_id``."""
    if mod_id == conflicting_mod_id:
        return
    conflicting_mods = conflicts.setdefault(mod_id, [])
    if conflicting_mod_id not in conflicting_mods:
        conflicting_mods.append(conflicting_mod_id)


def detect_mod_conflicts(
    mod_ids: set[str], mod_metadata: dict[str, dict[str, Any]]
) -> dict[str, list[str]]:
    """Detect mods conflicting on the predefined tag pairs."""
    conflicts: dict[str, list[str]] = {}
    mod_tags = collect_mod_tags(mod_ids, mod_metadata)
    tag_to_mods = build_tag_to_mods(mod_tags)
    for tag1, tag2 in CONFLICTING_TAG_PAIRS:
        mods_with_tag1 = tag_to_mods.get(tag1, set())
        mods_with_tag2 = tag_to_mods.get(tag2, set())
        for mod_id in mods_with_tag1:
            for conflicting_mod_id in mods_with_tag2:
                record_conflict(mod_id, conflicting_mod_id, conflicts)
        for mod_id in mods_with_tag2:
            for conflicting_mod_id in mods_with_tag1:
                record_conflict(mod_id, conflicting_mod_id, conflicts)
    return conflicts
