"""
Tests for TagsStore, FallbackStore, and HybridFavoritesManager.
Verifies the dual-storage logic and canonical ID handling for favorites.
"""

import json
from collections.abc import Generator
from pathlib import Path
from typing import Any, cast
from unittest.mock import MagicMock, mock_open, patch

import pytest

from core.services.servers.tags_store import (
    FallbackStore,
    HybridFavoritesManager,
    TagsStore,
)


@pytest.fixture
def mock_path() -> Generator[MagicMock, None, None]:
    with patch("pathlib.Path.mkdir"), patch("pathlib.Path.exists", return_value=True):
        yield MagicMock()


@pytest.fixture
def tags_store(mock_path: MagicMock) -> TagsStore:
    # Mock file operations to avoid creating real files
    with patch("builtins.open", mock_open(read_data="{}")):
        return TagsStore("tags.json")


@pytest.fixture
def fallback_store(mock_path: MagicMock) -> FallbackStore:
    # Mock file operations
    with patch("builtins.open", mock_open(read_data="[]")):
        return FallbackStore("fallback.json")


@pytest.fixture
def hybrid_manager(
    tags_store: TagsStore, fallback_store: FallbackStore
) -> HybridFavoritesManager:
    return HybridFavoritesManager(tags_store, fallback_store)


class TestTagsStore:
    def test_add_tag(self, tags_store: TagsStore) -> None:
        """Test adding a tag to a server."""
        with patch.object(tags_store, "_save_tags") as mock_save:
            tags_store.add_tag("server1", "favorite")

            assert tags_store.has_tag("server1", "favorite")
            mock_save.assert_called_once()

    def test_remove_tag(self, tags_store: TagsStore) -> None:
        """Test removing a tag."""
        # Setup initial state
        tags_store._tags_cache = {"server1": {"favorite"}}

        with patch.object(tags_store, "_save_tags") as mock_save:
            tags_store.remove_tag("server1", "favorite")

            assert not tags_store.has_tag("server1", "favorite")
            mock_save.assert_called_once()

    def test_get_servers_with_tag(self, tags_store: TagsStore) -> None:
        """Test retrieving servers by tag."""
        tags_store._tags_cache = {
            "s1": {"favorite"},
            "s2": {"other"},
            "s3": {"favorite", "other"},
        }

        servers = tags_store.get_servers_with_tag("favorite")
        assert len(servers) == 2
        assert "s1" in servers
        assert "s3" in servers


class TestFallbackStore:
    def test_add_favorite_new(self, fallback_store: FallbackStore) -> None:
        """Test adding a new favorite to fallback store."""
        server = {"id": "s1", "name": "Server 1", "ip": "1.1.1.1", "port": 2302}

        with (
            patch.object(
                fallback_store, "_save_fallback_servers", return_value=True
            ) as mock_save,
            patch.object(fallback_store, "_load_fallback_servers", return_value=[]),
        ):
            result = fallback_store.add_favorite(server)

            assert result is True
            saved_list = mock_save.call_args[0][0]
            assert len(saved_list) == 1
            assert saved_list[0]["id"] == "s1"

    def test_add_favorite_update(self, fallback_store: FallbackStore) -> None:
        """Test updating an existing favorite in fallback store."""
        existing = {"id": "s1", "name": "Old Name", "ip": "1.1.1.1", "port": 2302}
        updated = {"id": "s1", "name": "New Name", "ip": "1.1.1.1", "port": 2302}

        with (
            patch.object(
                fallback_store, "_save_fallback_servers", return_value=True
            ) as mock_save,
            patch.object(
                fallback_store, "_load_fallback_servers", return_value=[existing]
            ),
        ):
            result = fallback_store.add_favorite(updated)

            assert result is True
            saved_list = mock_save.call_args[0][0]
            assert len(saved_list) == 1
            assert saved_list[0]["name"] == "New Name"

    def test_add_favorite_invalid_data(self, fallback_store: FallbackStore) -> None:
        """Test that adding invalid data returns False."""
        invalid_server = {"name": "No ID or IP"}

        result = fallback_store.add_favorite(invalid_server)

        assert result is False

    def test_remove_favorite(self, fallback_store: FallbackStore) -> None:
        """Test removing a favorite."""
        existing = {"id": "s1", "ip": "1.1.1.1", "port": 2302}

        with (
            patch.object(
                fallback_store, "_save_fallback_servers", return_value=True
            ) as mock_save,
            patch.object(
                fallback_store, "_load_fallback_servers", return_value=[existing]
            ),
        ):
            result = fallback_store.remove_favorite("s1")

            assert result is True
            saved_list = mock_save.call_args[0][0]
            assert len(saved_list) == 0

    def test_add_favorite_skip_save_unchanged(
        self,
        fallback_store: FallbackStore,
    ) -> None:
        """Test that adding identical favorite skips unnecessary save."""
        existing = {
            "id": "s1",
            "name": "Server 1",
            "ip": "1.1.1.1",
            "port": 2302,
            "map": "chernarusplus",
        }
        same_data = {
            "id": "s1",
            "name": "Server 1",
            "ip": "1.1.1.1",
            "port": 2302,
            "map": "chernarusplus",
        }

        with (
            patch.object(
                fallback_store, "_save_fallback_servers", return_value=True
            ) as mock_save,
            patch.object(
                fallback_store, "_load_fallback_servers", return_value=[existing]
            ),
        ):
            result = fallback_store.add_favorite(same_data)

            # Should skip save since data is identical
            mock_save.assert_not_called()
            assert result is True

    def test_add_favorite_skip_save_when_only_dynamic_fields_changed(
        self,
        fallback_store: FallbackStore,
    ) -> None:
        """Test that changing only dynamic fields (api_rank) skips save."""
        existing = {
            "id": "s1",
            "name": "Server 1",
            "ip": "1.1.1.1",
            "port": 2302,
            "api_rank": 100,
        }
        updated = {
            "id": "s1",
            "name": "Server 1",
            "ip": "1.1.1.1",
            "port": 2302,
            "api_rank": 50,  # Changed dynamic field - ignored in comparison
        }

        with (
            patch.object(
                fallback_store, "_save_fallback_servers", return_value=True
            ) as mock_save,
            patch.object(
                fallback_store, "_load_fallback_servers", return_value=[existing]
            ),
        ):
            result = fallback_store.add_favorite(updated)

            # Should skip save since static fields are identical
            # api_rank is a dynamic field not included in comparison
            mock_save.assert_not_called()
            assert result is True

    def test_add_favorite_save_when_static_fields_change(
        self,
        fallback_store: FallbackStore,
    ) -> None:
        """Test that changing static fields triggers a save."""
        existing = {
            "id": "s1",
            "name": "Old Name",  # Static field that will change
            "ip": "1.1.1.1",
            "port": 2302,
        }
        updated = {
            "id": "s1",
            "name": "New Name",  # Changed static field
            "ip": "1.1.1.1",
            "port": 2302,
        }

        with (
            patch.object(
                fallback_store, "_save_fallback_servers", return_value=True
            ) as mock_save,
            patch.object(
                fallback_store, "_load_fallback_servers", return_value=[existing]
            ),
        ):
            result = fallback_store.add_favorite(updated)

            # Should save since name (static field) changed
            mock_save.assert_called_once()
            saved_list = mock_save.call_args[0][0]
            assert len(saved_list) == 1
            assert saved_list[0]["name"] == "New Name"
            assert result is True


class TestFallbackStoreServersEqual:
    """Tests for the _servers_equal helper method."""

    def test_servers_equal_identical(self) -> None:
        """Test that identical servers are detected as equal."""
        server1 = {
            "id": "s1",
            "name": "Server 1",
            "ip": "1.1.1.1",
            "port": 2302,
            "map": "chernarusplus",
        }
        server2 = {
            "id": "s1",
            "name": "Server 1",
            "ip": "1.1.1.1",
            "port": 2302,
            "map": "chernarusplus",
        }

        result = FallbackStore._servers_equal(server1, server2)
        assert result is True

    def test_servers_equal_ignores_dynamic_fields(
        self,
    ) -> None:
        """Test that dynamic fields don't affect equality check."""
        server1 = {
            "id": "s1",
            "name": "Server 1",
            "ip": "1.1.1.1",
            "port": 2302,
            "api_rank": 100,
            "display_rank": 1,
        }
        server2 = {
            "id": "s1",
            "name": "Server 1",
            "ip": "1.1.1.1",
            "port": 2302,
            "api_rank": 50,  # Different
            "display_rank": 5,  # Different
        }

        result = FallbackStore._servers_equal(server1, server2)
        assert result is True

    def test_servers_equal_different_data(self) -> None:
        """Test that different server data is detected."""
        server1 = {
            "id": "s1",
            "name": "Server 1",
            "ip": "1.1.1.1",
            "port": 2302,
        }
        server2 = {
            "id": "s2",
            "name": "Server 2",  # Different name
            "ip": "1.1.1.1",
            "port": 2302,
        }

        result = FallbackStore._servers_equal(server1, server2)
        assert result is False

    def test_servers_equal_missing_fields_in_static_data(self) -> None:
        """Test that missing static fields are detected as different data."""
        # map is in static_fields, so missing it in one server matters
        server1 = {
            "id": "s1",
            "name": "Server 1",
            "ip": "1.1.1.1",
            "port": 2302,
        }
        server2 = {
            "id": "s1",
            "name": "Server 1",
            "ip": "1.1.1.1",
            "port": 2302,
            "map": "chernarusplus",  # Static field missing in server1
        }

        result = FallbackStore._servers_equal(server1, server2)
        # Should be False because map is a static field that differs
        assert result is False

    def test_servers_equal_missing_non_static_field(self) -> None:
        """Test that missing non-static fields don't affect equality."""
        # api_rank is NOT in static_fields, so missing it shouldn't matter
        server1 = {
            "id": "s1",
            "name": "Server 1",
            "ip": "1.1.1.1",
            "port": 2302,
        }
        server2 = {
            "id": "s1",
            "name": "Server 1",
            "ip": "1.1.1.1",
            "port": 2302,
            "api_rank": 50,  # Not in static_fields
        }

        result = FallbackStore._servers_equal(server1, server2)
        # Should be True because api_rank is not a static field
        assert result is True


class TestHybridFavoritesManager:
    def test_canonical_id_generation(
        self, hybrid_manager: HybridFavoritesManager
    ) -> None:
        """Test that canonical ID is correctly generated from IP and Port."""
        server = {"ip": "127.0.0.1", "port": 2302, "id": "random_api_id"}
        canonical = hybrid_manager._get_canonical_id(server)
        assert canonical == "127.0.0.1:2302"

    def test_add_favorite_dual_write(
        self, hybrid_manager: HybridFavoritesManager
    ) -> None:
        """
        CRITICAL TEST: Verify that adding a favorite writes to BOTH
        FallbackStore (first) and TagsStore (after fallback succeeds).
        Transaction boundary: fallback must succeed before tag is added.
        """
        server = {"ip": "127.0.0.1", "port": 2302, "name": "My Server"}
        canonical_id = "127.0.0.1:2302"

        with (
            patch.object(hybrid_manager.tags_store, "add_tag") as mock_tag_add,
            patch.object(
                hybrid_manager.fallback_store, "add_favorite", return_value=True
            ) as mock_fallback_add,
        ):
            hybrid_manager.add_favorite(server)

            # 1. Verify FallbackStore update happens FIRST
            mock_fallback_add.assert_called_once()
            saved_server = mock_fallback_add.call_args[0][0]
            assert saved_server["id"] == canonical_id
            assert saved_server["name"] == "My Server"

            # 2. Verify TagsStore update happens AFTER fallback succeeds
            mock_tag_add.assert_called_once_with(canonical_id, "favorite")

    def test_add_favorite_transaction_rollback(
        self, hybrid_manager: HybridFavoritesManager
    ) -> None:
        """
        CRITICAL TEST: Verify that if fallback fails, tag is NOT added.
        """
        server = {"ip": "127.0.0.1", "port": 2302, "name": "My Server"}

        with (
            patch.object(hybrid_manager.tags_store, "add_tag") as mock_tag_add,
            patch.object(
                hybrid_manager.fallback_store, "add_favorite", return_value=False
            ),
        ):
            result = hybrid_manager.add_favorite(server)

            assert result is False
            mock_tag_add.assert_not_called()

    def test_add_favorite_emits_error_signal_on_failure(
        self, hybrid_manager: HybridFavoritesManager
    ) -> None:
        """Test that favorite_add_failed signal is emitted when fallback fails."""
        server = {"ip": "127.0.0.1", "port": 2302, "name": "My Server"}

        with (
            patch.object(
                hybrid_manager.fallback_store, "add_favorite", return_value=False
            ),
            patch.object(hybrid_manager.signals, "favorite_add_failed") as mock_signal,
        ):
            hybrid_manager.add_favorite(server)
            mock_signal.emit.assert_called_once()

    def test_remove_favorite_returns_true_when_not_found(
        self, hybrid_manager: HybridFavoritesManager
    ) -> None:
        """Test that remove_favorite returns True when server doesn't exist (no error)."""
        canonical_id = "127.0.0.1:2302"

        with (
            patch.object(
                hybrid_manager.tags_store, "_remove_tag_no_backup", return_value=False
            ),
            patch.object(
                hybrid_manager.fallback_store,
                "_remove_favorite_no_backup",
                return_value=False,
            ),
        ):
            result = hybrid_manager.remove_favorite(canonical_id)
            assert result is True

    def test_remove_favorite_dual_delete(
        self, hybrid_manager: HybridFavoritesManager
    ) -> None:
        """
        CRITICAL TEST: Verify that removing a favorite deletes from BOTH stores.
        """
        canonical_id = "127.0.0.1:2302"

        with (
            patch.object(
                hybrid_manager.tags_store, "_remove_tag_no_backup", return_value=True
            ) as mock_tag_remove,
            patch.object(
                hybrid_manager.fallback_store,
                "_remove_favorite_no_backup",
                return_value=True,
            ) as mock_fallback_remove,
        ):
            result = hybrid_manager.remove_favorite(canonical_id)

            mock_tag_remove.assert_called_once_with(canonical_id, "favorite")
            mock_fallback_remove.assert_called_once_with(canonical_id)
            assert result is True

    def test_is_favorite_uses_canonical_id(
        self, hybrid_manager: HybridFavoritesManager
    ) -> None:
        """Test checking favorite status."""
        canonical_id = "127.0.0.1:2302"

        with patch.object(
            hybrid_manager.tags_store, "has_tag", return_value=True
        ) as mock_has_tag:
            result = hybrid_manager.is_favorite(canonical_id)

            assert result is True
            mock_has_tag.assert_called_once_with(canonical_id, "favorite")

    def test_find_duplicate_by_name(
        self, hybrid_manager: HybridFavoritesManager
    ) -> None:
        """Test detection of duplicate favorites by server name."""
        # Add a favorite with old IP
        old_server = {
            "ip": "85.239.155.201",
            "port": 2312,
            "name": "No Man's Z Chernarus | Wiped 08 April [KAIZEN]",
        }

        # Mock get_favorites to return the old server
        with patch.object(hybrid_manager, "get_favorites", return_value=[old_server]):
            # Check if duplicate is detected when adding same server with new IP
            new_server = {
                "ip": "5.196.168.238",
                "port": 2312,
                "name": "No Man's Z Chernarus | Wiped 08 April [KAIZEN]",
            }

            duplicate_id = hybrid_manager._find_duplicate_by_name(new_server)
            assert duplicate_id == "85.239.155.201:2312"

    def test_add_favorite_removes_duplicate(
        self, hybrid_manager: HybridFavoritesManager
    ) -> None:
        """Test that adding a favorite with same name removes old duplicate."""
        old_server = {
            "ip": "85.239.155.201",
            "port": 2312,
            "name": "No Man's Z Chernarus | Wiped 08 April [KAIZEN]",
        }

        with (
            patch.object(hybrid_manager.tags_store, "add_tag"),
            patch.object(hybrid_manager.fallback_store, "add_favorite"),
            patch.object(hybrid_manager.tags_store, "remove_tag") as mock_remove_tag,
            patch.object(
                hybrid_manager.fallback_store, "_remove_favorite_no_backup"
            ) as mock_remove_fallback,
        ):
            hybrid_manager.add_favorite(old_server)

        new_server = {
            "ip": "5.196.168.238",
            "port": 2312,
            "name": "No Man's Z Chernarus | Wiped 08 April [KAIZEN]",
        }

        with (
            patch.object(hybrid_manager.tags_store, "add_tag"),
            patch.object(hybrid_manager.fallback_store, "add_favorite"),
            patch.object(
                hybrid_manager.tags_store, "_remove_tag_no_backup"
            ) as mock_remove_tag,
            patch.object(
                hybrid_manager.fallback_store, "_remove_favorite_no_backup"
            ) as mock_remove_fallback,
            patch.object(hybrid_manager, "get_favorites", return_value=[old_server]),
        ):
            hybrid_manager.add_favorite(new_server)

            mock_remove_tag.assert_called_once_with("85.239.155.201:2312", "favorite")
            mock_remove_fallback.assert_called_once_with("85.239.155.201:2312")

    def test_add_favorite_with_old_id(
        self, hybrid_manager: HybridFavoritesManager
    ) -> None:
        """Test that _old_id is removed from server data when saved."""
        old_id = "85.239.155.201:2312"
        new_server = {
            "ip": "5.196.168.238",
            "port": 2312,
            "name": "No Man's Z Chernarus",
            "_old_id": old_id,
        }

        saved_server = {}

        def capture_saved(data: dict[str, Any]) -> bool:
            saved_server.update(data)
            return True

        with (
            patch.object(hybrid_manager.tags_store, "add_tag"),
            patch.object(
                hybrid_manager.fallback_store, "add_favorite", side_effect=capture_saved
            ),
        ):
            hybrid_manager.add_favorite(new_server)

            assert "_old_id" not in saved_server
            assert saved_server.get("id") == "5.196.168.238:2312"


class TestTagsStoreFileOperations:
    """Tests for TagsStore file initialization (init, ensure_file_exists)."""

    def test_ensure_file_restores_from_backup(self, tmp_path: Path) -> None:
        """When main file is missing but backup exists, restore from backup."""
        tags_file = tmp_path / "tags.json"
        backup_file = tags_file.with_suffix(".json.bak")
        backup_file.write_text('{"server1": ["tag1"]}')

        TagsStore(str(tags_file))
        assert tags_file.exists()
        assert json.loads(tags_file.read_text()) == {"server1": ["tag1"]}

    def test_ensure_file_creates_new_no_backup(self, tmp_path: Path) -> None:
        """When main file and backup are both missing, create new empty file."""
        tags_file = tmp_path / "tags.json"

        with patch.object(TagsStore, "_save_tags") as mock_save:
            TagsStore(str(tags_file))
            mock_save.assert_called_once()

    def test_ensure_file_backup_restore_oserror(self, tmp_path: Path) -> None:
        """When backup restore fails with OSError, fall back to saving empty."""
        tags_file = tmp_path / "tags.json"
        backup_file = tags_file.with_suffix(".json.bak")
        backup_file.write_text('{"server1": ["tag1"]}')

        with (
            patch("shutil.copy2", side_effect=OSError("permission denied")),
            patch.object(TagsStore, "_save_tags") as mock_save,
        ):
            TagsStore(str(tags_file))
            mock_save.assert_called_once()


class TestTagsStoreLoadTags:
    """Tests for _load_tags covering cache, file I/O, and error paths."""

    def test_load_tags_cache_hit_before_lock(self, tags_store: TagsStore) -> None:
        """Cache already populated returns it without acquiring lock."""
        cached = {"server1": {"tag1"}}
        tags_store._tags_cache = cached
        result = tags_store._load_tags()
        assert result is cached

    def test_load_tags_cache_hit_after_lock(self, tags_store: TagsStore) -> None:
        """Cache populated between initial check and lock also returns it."""
        tags_store._tags_cache = {"server1": {"tag1"}}
        result = tags_store._load_tags()
        assert result == {"server1": {"tag1"}}

    def test_load_tags_file_not_exists(self, tags_store: TagsStore) -> None:
        """File doesn't exist on disk - returns empty dict."""
        tags_store._tags_cache = None
        with patch("pathlib.Path.exists", return_value=False):
            result = tags_store._load_tags()
            assert result == {}

    def test_load_tags_success(self, tmp_path: Path) -> None:
        """Successfully loads tags from a valid JSON file."""
        tags_file = tmp_path / "tags.json"
        tags_file.write_text('{"server1": ["tag1", "tag2"], "s2": ["fav"]}')

        store = TagsStore(str(tags_file))
        result = store._load_tags()
        assert result == {"server1": {"tag1", "tag2"}, "s2": {"fav"}}

    def test_load_tags_invalid_format(self, tmp_path: Path) -> None:
        """Non-dict JSON data triggers warning and returns empty dict."""
        tags_file = tmp_path / "tags.json"
        tags_file.write_text('["not", "a", "dict"]')

        store = TagsStore(str(tags_file))
        result = store._load_tags()
        assert result == {}

    def test_load_tags_json_decode_error(self, tmp_path: Path) -> None:
        """Invalid JSON triggers warning and returns empty dict."""
        tags_file = tmp_path / "tags.json"
        tags_file.write_text("{invalid json}")

        store = TagsStore(str(tags_file))
        result = store._load_tags()
        assert result == {}

    def test_load_tags_os_error(self, tmp_path: Path) -> None:
        """OSError during file open returns empty dict."""
        tags_file = tmp_path / "tags.json"
        tags_file.write_text('{"s1": ["tag1"]}')

        store = TagsStore(str(tags_file))

        with patch.object(Path, "open", side_effect=OSError("disk error")):
            result = store._load_tags()
            assert result == {}


class TestTagsStoreSaveTags:
    """Tests for _save_tags covering backup creation and error handling."""

    def test_save_tags_success(self, tmp_path: Path) -> None:
        """Successfully saves tags with backup."""
        tags_file = tmp_path / "tags.json"
        tags_file.write_text('{"old": ["tag1"]}')

        store = TagsStore(str(tags_file))
        tags = {"server1": {"tag1", "tag2"}}

        result = store._save_tags(tags)
        assert result is True
        assert tags_file.exists()
        backup_file = tags_file.with_suffix(".json.bak")
        assert backup_file.exists()
        saved = json.loads(tags_file.read_text())
        assert set(saved["tags"]["server1"]) == {"tag1", "tag2"}

    def test_save_tags_no_backup_when_file_missing(self, tmp_path: Path) -> None:
        """No backup is created when the main file doesn't exist."""
        tags_file = tmp_path / "tags.json"

        store = TagsStore(str(tags_file))
        tags = {"server1": {"tag1"}}

        # File was created by __init__, so backup exists
        backup_file = tags_file.with_suffix(".json.bak")

        # Delete the tags file to simulate missing file
        tags_file.unlink()
        backup_file.unlink(missing_ok=True)

        result = store._save_tags(tags)
        assert result is True
        assert tags_file.exists()
        assert not backup_file.exists()

    def test_save_tags_skip_backup_when_create_backup_false(
        self, tmp_path: Path
    ) -> None:
        """When create_backup=False, no backup is made."""
        tags_file = tmp_path / "tags.json"
        tags_file.write_text('{"old": ["tag1"]}')

        store = TagsStore(str(tags_file))
        backup_file = tags_file.with_suffix(".json.bak")

        result = store._save_tags({"s1": {"tag"}}, create_backup=False)
        assert result is True
        assert not backup_file.exists()

    def test_save_tags_backup_fails_still_saves(self, tmp_path: Path) -> None:
        """Backup failure (OSError) is logged but save still succeeds."""
        tags_file = tmp_path / "tags.json"
        tags_file.write_text('{"old": ["tag1"]}')

        store = TagsStore(str(tags_file))

        with patch("shutil.copy2", side_effect=OSError("backup fail")):
            result = store._save_tags({"s1": {"tag1"}})

        assert result is True
        assert tags_file.exists()

    def test_save_tags_atomic_write_fails(self, tmp_path: Path) -> None:
        """Atomic write failure returns False and does not invalidate cache."""
        tags_file = tmp_path / "tags.json"

        store = TagsStore(str(tags_file))
        initial_cache = {"s1": {"tag1"}}
        store._tags_cache = initial_cache

        with patch(
            "core.services.servers.tags_store.atomic_write",
            side_effect=OSError("disk full"),
        ):
            result = store._save_tags({"s1": {"tag1"}})

        assert result is False
        assert store._tags_cache is not None

    def test_save_tags_returns_false_on_type_error(self, tmp_path: Path) -> None:
        """TypeError from atomic_write returns False."""
        tags_file = tmp_path / "tags.json"

        store = TagsStore(str(tags_file))

        with patch(
            "core.services.servers.tags_store.atomic_write",
            side_effect=TypeError("bad type"),
        ):
            result = store._save_tags({"s1": {"tag1"}})

        assert result is False


class TestTagsStoreRemoveTagNoBackup:
    """Tests for _remove_tag_no_backup covering all branches."""

    def test_remove_tag_no_backup_success(self, tags_store: TagsStore) -> None:
        """Successfully removes a tag and saves."""
        tags_store._tags_cache = {"server1": {"favorite", "other"}}

        with patch.object(tags_store, "_save_tags", return_value=True) as mock_save:
            result = tags_store._remove_tag_no_backup("server1", "favorite")

        assert result is True
        assert tags_store._tags_cache["server1"] == {"other"}
        mock_save.assert_called_once()

    def test_remove_tag_no_backup_removes_empty_set(
        self, tags_store: TagsStore
    ) -> None:
        """Server entry is deleted when its tag set becomes empty."""
        tags_store._tags_cache = {"server1": {"favorite"}}

        with patch.object(tags_store, "_save_tags", return_value=True):
            result = tags_store._remove_tag_no_backup("server1", "favorite")

        assert result is True
        assert "server1" not in tags_store._tags_cache

    def test_remove_tag_no_backup_save_fails(self, tags_store: TagsStore) -> None:
        """Returns False when _save_tags fails."""
        tags_store._tags_cache = {"server1": {"favorite", "other"}}

        with patch.object(tags_store, "_save_tags", return_value=False):
            result = tags_store._remove_tag_no_backup("server1", "favorite")

        assert result is False
        assert tags_store._tags_cache["server1"] == {"other"}

    def test_remove_tag_no_backup_tag_not_found(self, tags_store: TagsStore) -> None:
        """Returns False when tag doesn't exist for the server."""
        tags_store._tags_cache = {"server1": {"other"}}

        result = tags_store._remove_tag_no_backup("server1", "favorite")

        assert result is False

    def test_remove_tag_no_backup_server_not_found(self, tags_store: TagsStore) -> None:
        """Returns False when server doesn't exist in cache."""
        tags_store._tags_cache = {}

        result = tags_store._remove_tag_no_backup("server1", "favorite")

        assert result is False


class TestTagsStoreGetAllTags:
    """Tests for get_all_tags."""

    def test_get_all_tags(self, tags_store: TagsStore) -> None:
        """Returns the full tags dict from cache."""
        cached = {"s1": {"fav"}, "s2": {"other"}}
        tags_store._tags_cache = cached

        result = tags_store.get_all_tags()
        assert result == cached

    def test_load_tags_double_check_cache_after_lock(
        self, tags_store: TagsStore
    ) -> None:
        """Cache set between initial check and lock return is handled (line 103)."""
        tags_store._tags_cache = None
        cached = {"raced": {"tag"}}

        class FakeLock:
            def __enter__(self) -> "FakeLock":
                tags_store._tags_cache = cached
                return self

            def __exit__(self, *args: Any) -> None:
                pass

        tags_store._cache_lock = cast(Any, FakeLock())
        result = tags_store._load_tags()
        assert result is cached


class TestFallbackStoreFileOperations:
    """Tests for FallbackStore file initialization."""

    def test_ensure_file_restores_from_backup(self, tmp_path: Path) -> None:
        """When main file is missing but backup exists, restore from backup."""
        fallback_file = tmp_path / "fallback.json"
        backup_file = fallback_file.with_suffix(".json.bak")
        backup_file.write_text('[{"id": "s1", "name": "Test"}]')

        FallbackStore(str(fallback_file))
        assert fallback_file.exists()
        assert json.loads(fallback_file.read_text()) == [{"id": "s1", "name": "Test"}]

    def test_ensure_file_creates_new_no_backup(self, tmp_path: Path) -> None:
        """When main file and backup are both missing, create new empty file."""
        fallback_file = tmp_path / "fallback.json"

        FallbackStore(str(fallback_file))
        assert fallback_file.exists()
        assert json.loads(fallback_file.read_text())["servers"] == []

    def test_ensure_file_backup_restore_oserror(self, tmp_path: Path) -> None:
        """When backup restore fails with OSError, fall back to saving empty."""
        fallback_file = tmp_path / "fallback.json"
        backup_file = fallback_file.with_suffix(".json.bak")
        backup_file.write_text('[{"id": "s1"}]')

        with patch("shutil.copy2", side_effect=OSError("permission denied")):
            FallbackStore(str(fallback_file))

        assert fallback_file.exists()
        assert json.loads(fallback_file.read_text())["servers"] == []


class TestFallbackStoreLoadServers:
    """Tests for _load_fallback_servers."""

    def test_load_fallback_servers_file_not_exists(
        self, fallback_store: FallbackStore
    ) -> None:
        """File doesn't exist - returns empty list."""
        with patch("pathlib.Path.exists", return_value=False):
            result = fallback_store._load_fallback_servers()
            assert result == []

    def test_load_fallback_servers_success(self, tmp_path: Path) -> None:
        """Successfully loads and returns fallback servers."""
        fallback_file = tmp_path / "fallback.json"
        fallback_file.write_text(
            '[{"id": "s1", "name": "Server 1"}, {"id": "s2", "name": "Server 2"}]'
        )

        store = FallbackStore(str(fallback_file))
        result = store._load_fallback_servers()
        assert len(result) == 2
        assert result[0]["name"] == "Server 1"
        assert result[1]["name"] == "Server 2"

    def test_load_fallback_servers_removes_old_id(self, tmp_path: Path) -> None:
        """_old_id is stripped from loaded servers and saved back cleanly."""
        fallback_file = tmp_path / "fallback.json"
        fallback_file.write_text('[{"id": "s1", "name": "S1", "_old_id": "old_s1"}]')

        store = FallbackStore(str(fallback_file))
        result = store._load_fallback_servers()
        assert len(result) == 1
        assert "_old_id" not in result[0]
        # File should have been saved without _old_id
        saved = json.loads(fallback_file.read_text())
        assert "_old_id" not in saved["servers"][0]

    def test_load_fallback_servers_invalid_data(self, tmp_path: Path) -> None:
        """Invalid server data (no id/ip/port) returns empty list."""
        fallback_file = tmp_path / "fallback.json"
        fallback_file.write_text('[{"name": "No ID or IP"}]')

        store = FallbackStore(str(fallback_file))
        result = store._load_fallback_servers()
        assert result == []

    def test_load_fallback_servers_json_error(self, tmp_path: Path) -> None:
        """Invalid JSON returns empty list."""
        fallback_file = tmp_path / "fallback.json"
        fallback_file.write_text("{invalid json}")

        store = FallbackStore(str(fallback_file))
        result = store._load_fallback_servers()
        assert result == []

    def test_load_fallback_servers_os_error(self, tmp_path: Path) -> None:
        """OSError during open returns empty list."""
        fallback_file = tmp_path / "fallback.json"
        fallback_file.write_text('[{"id": "s1"}]')

        store = FallbackStore(str(fallback_file))

        with patch.object(Path, "open", side_effect=OSError("io error")):
            result = store._load_fallback_servers()
            assert result == []


class TestFallbackStoreSaveServers:
    """Tests for _save_fallback_servers."""

    def test_save_fallback_servers_invalid_data(
        self, fallback_store: FallbackStore
    ) -> None:
        """Invalid server data causes save to be rejected."""
        invalid_servers = [{"name": "No ID or IP"}]
        result = fallback_store._save_fallback_servers(invalid_servers)
        assert result is False

    def test_save_fallback_servers_success(self, tmp_path: Path) -> None:
        """Successfully saves servers with backup."""
        fallback_file = tmp_path / "fallback.json"
        fallback_file.write_text('[{"id": "old"}]')

        store = FallbackStore(str(fallback_file))
        servers = [{"id": "s1", "name": "Server 1"}]

        result = store._save_fallback_servers(servers)
        assert result is True
        assert json.loads(fallback_file.read_text())["servers"] == servers
        backup_file = fallback_file.with_suffix(".json.bak")
        assert backup_file.exists()

    def test_save_fallback_servers_no_backup_when_file_missing(
        self, tmp_path: Path
    ) -> None:
        """No backup created when main file doesn't exist."""
        fallback_file = tmp_path / "fallback.json"

        store = FallbackStore(str(fallback_file))
        backup_file = fallback_file.with_suffix(".json.bak")

        # Delete file and backup to simulate missing main file
        fallback_file.unlink()
        backup_file.unlink(missing_ok=True)

        result = store._save_fallback_servers([{"id": "s1"}])
        assert result is True
        assert fallback_file.exists()
        assert not backup_file.exists()

    def test_save_fallback_servers_backup_fails(self, tmp_path: Path) -> None:
        """Backup failure is logged but save still succeeds."""
        fallback_file = tmp_path / "fallback.json"
        fallback_file.write_text('[{"id": "old"}]')

        store = FallbackStore(str(fallback_file))

        with patch("shutil.copy2", side_effect=OSError("backup error")):
            result = store._save_fallback_servers([{"id": "s1"}])

        assert result is True

    def test_save_fallback_servers_atomic_write_fails(self, tmp_path: Path) -> None:
        """Atomic write failure returns False."""
        fallback_file = tmp_path / "fallback.json"

        store = FallbackStore(str(fallback_file))

        with patch(
            "core.services.servers.favorites_fallback_store.atomic_write",
            side_effect=OSError("disk full"),
        ):
            result = store._save_fallback_servers([{"id": "s1"}])

        assert result is False

    def test_save_fallback_servers_type_error(self, tmp_path: Path) -> None:
        """TypeError from atomic_write returns False."""
        fallback_file = tmp_path / "fallback.json"

        store = FallbackStore(str(fallback_file))

        with patch(
            "core.services.servers.favorites_fallback_store.atomic_write",
            side_effect=TypeError("bad type"),
        ):
            result = store._save_fallback_servers([{"id": "s1"}])

        assert result is False


class TestFallbackStoreRemoveFavoriteNoBackup:
    """Tests for _remove_favorite_no_backup."""

    def test_remove_favorite_no_backup_success(
        self, fallback_store: FallbackStore
    ) -> None:
        """Successfully removes a server and saves."""
        with (
            patch.object(
                fallback_store,
                "_load_fallback_servers",
                return_value=[{"id": "s1", "name": "Test"}],
            ),
            patch.object(
                fallback_store, "_save_fallback_servers", return_value=True
            ) as mock_save,
        ):
            result = fallback_store._remove_favorite_no_backup("s1")

        assert result is True
        mock_save.assert_called_once()

    def test_remove_favorite_not_found(self, fallback_store: FallbackStore) -> None:
        """Returns False when server doesn't exist."""
        with patch.object(
            fallback_store, "_load_fallback_servers", return_value=[{"id": "s2"}]
        ):
            result = fallback_store._remove_favorite_no_backup("s1")
        assert result is False

    def test_remove_favorite_no_backup_save_fails(
        self, fallback_store: FallbackStore
    ) -> None:
        """Returns False when save fails during removal."""
        with (
            patch.object(
                fallback_store,
                "_load_fallback_servers",
                return_value=[{"id": "s1", "name": "Test"}],
            ),
            patch.object(fallback_store, "_save_fallback_servers", return_value=False),
        ):
            result = fallback_store._remove_favorite_no_backup("s1")

        assert result is False

    def test_remove_favorite_no_backup_matches_ip_port(
        self, fallback_store: FallbackStore
    ) -> None:
        """Entries with a non-canonical id are removed via ip:port match.

        Regression test: HybridFavoritesManager.remove_favorite goes through
        this path, so a favorite stored under a legacy id must still be
        deletable by its canonical ip:port identifier.
        """
        legacy_server = {
            "id": "legacy-bm-id",
            "ip": "1.2.3.4",
            "port": 2302,
            "name": "Test",
        }
        with (
            patch.object(
                fallback_store,
                "_load_fallback_servers",
                return_value=[legacy_server],
            ),
            patch.object(
                fallback_store, "_save_fallback_servers", return_value=True
            ) as mock_save,
        ):
            result = fallback_store._remove_favorite_no_backup("1.2.3.4:2302")

        assert result is True
        mock_save.assert_called_once_with([], create_backup=False)

    def test_remove_favorite_no_backup_keeps_other_servers(
        self, fallback_store: FallbackStore
    ) -> None:
        """Only the matching server is removed, others are preserved."""
        servers = [
            {"id": "s1", "ip": "1.1.1.1", "port": 2302},
            {"id": "s2", "ip": "2.2.2.2", "port": 2302},
        ]
        with (
            patch.object(
                fallback_store, "_load_fallback_servers", return_value=servers
            ),
            patch.object(
                fallback_store, "_save_fallback_servers", return_value=True
            ) as mock_save,
        ):
            result = fallback_store._remove_favorite_no_backup("1.1.1.1:2302")

        assert result is True
        saved = mock_save.call_args[0][0]
        assert saved == [servers[1]]


class TestFallbackStoreHelpers:
    """Tests for FallbackStore static helper methods."""

    def test_get_server_id_from_id(self) -> None:
        """Server with 'id' field returns that id."""
        server = {"id": "api_uuid_123", "name": "Test"}
        assert FallbackStore._get_server_id(server) == "api_uuid_123"

    def test_get_server_id_from_ip_port(self) -> None:
        """No 'id' but ip+port constructs canonical ID."""
        server = {"ip": "192.168.1.1", "port": 2302, "name": "Direct"}
        assert FallbackStore._get_server_id(server) == "192.168.1.1:2302"

    def test_get_server_id_no_fields(self) -> None:
        """No id, ip, or port returns empty string."""
        server = {"name": "Unknown"}
        assert FallbackStore._get_server_id(server) == ""

    def test_merge_server_data_preserves_existing_fields(self) -> None:
        """Existing fields are preserved when new value is None."""
        existing = {"id": "s1", "name": "Old", "map": "chernarus"}
        new_data = {"name": None, "map": "livonia"}

        result = FallbackStore._merge_server_data(existing, new_data)
        assert result["id"] == "s1"
        assert result["name"] == "Old"  # Preserved
        assert result["map"] == "livonia"  # Updated

    def test_merge_server_data_skips_empty_string(self) -> None:
        """Empty string values are skipped in merge."""
        existing = {"id": "s1", "name": "Old"}
        new_data = {"name": ""}

        result = FallbackStore._merge_server_data(existing, new_data)
        assert result["name"] == "Old"

    def test_merge_server_data_removes_old_id(self) -> None:
        """_old_id is removed from merged result."""
        existing = {"id": "s1", "name": "Old", "_old_id": "old1"}
        new_data = {"name": "New"}

        result = FallbackStore._merge_server_data(existing, new_data)
        assert "_old_id" not in result

    def test_merge_server_data_keeps_mod_ids_when_new_is_empty(self) -> None:
        """An empty modIds list must never erase a known mod list (D5)."""
        existing = {"id": "s1", "details": {"modIds": ["100", "200"]}}
        new_data: dict[str, Any] = {"details": {"modIds": []}}

        result = FallbackStore._merge_server_data(existing, new_data)
        assert result["details"]["modIds"] == ["100", "200"]

    def test_merge_server_data_ignores_modded_placeholder(self) -> None:
        """The "modded" placeholder must not replace known mod IDs (D5)."""
        existing = {"id": "s1", "details": {"modIds": ["100", "200"]}}
        new_data: dict[str, Any] = {"details": {"modIds": ["modded"]}}

        result = FallbackStore._merge_server_data(existing, new_data)
        assert result["details"]["modIds"] == ["100", "200"]

    def test_merge_server_data_updates_mod_ids_with_valid_values(self) -> None:
        """Valid new mod IDs still overwrite the stored list (D5)."""
        existing = {"id": "s1", "details": {"modIds": ["100"]}}
        new_data = {"details": {"modIds": ["300", "400"]}}

        result = FallbackStore._merge_server_data(existing, new_data)
        assert result["details"]["modIds"] == ["300", "400"]

    def test_merge_server_data_sets_mod_ids_when_none_stored(self) -> None:
        """modIds are written when the store had no value yet (D5)."""
        existing = {"id": "s1", "details": {}}
        new_data = {"details": {"modIds": ["100"]}}

        result = FallbackStore._merge_server_data(existing, new_data)
        assert result["details"]["modIds"] == ["100"]

    def test_merge_server_data_accepts_empty_mod_ids_when_vanilla_declared(
        self,
    ) -> None:
        """An explicit vanilla state releases the stored mods (P2/L2)."""
        existing = {"id": "s1", "details": {"modIds": ["100", "200"]}}
        new_data = {"details": {"modIds": []}, "mod_status": "VANILLA"}

        result = FallbackStore._merge_server_data(existing, new_data)
        assert result["details"]["modIds"] == []

    def test_merge_server_data_keeps_mod_ids_when_vanilla_not_declared(
        self,
    ) -> None:
        """Without an explicit vanilla state, an empty list stays ignored."""
        existing = {"id": "s1", "details": {"modIds": ["100", "200"]}}
        new_data = {"details": {"modIds": []}, "mod_status": "MODDED"}

        result = FallbackStore._merge_server_data(existing, new_data)
        assert result["details"]["modIds"] == ["100", "200"]

    def test_merge_server_data_accepts_empty_mods_when_vanilla_declared(
        self,
    ) -> None:
        """Same rule applies to the flat "mods" field (P2/L2)."""
        existing = {"id": "s1", "mods": ["100"]}
        new_data = {"mods": [], "mod_status": "vanilla"}

        result = FallbackStore._merge_server_data(existing, new_data)
        assert result["mods"] == []

    def test_merge_server_data_ignores_placeholder_in_mods_field(self) -> None:
        """The "mods" field keeps its list when fed the placeholder (D5)."""
        existing = {"id": "s1", "mods": ["100"]}
        new_data = {"mods": ["modded"]}

        result = FallbackStore._merge_server_data(existing, new_data)
        assert result["mods"] == ["100"]

    def test_matches_any_id_by_id(self, fallback_store: FallbackStore) -> None:
        """Match returns True when 'id' matches target_id."""
        server = {"id": "s1", "name": "Test"}
        assert fallback_store._matches_any_id(server, "s1") is True

    def test_matches_any_id_by_ip_port(self, fallback_store: FallbackStore) -> None:
        """Match returns True when ip:port matches target_id."""
        server = {"ip": "1.1.1.1", "port": 2302, "name": "Test"}
        assert fallback_store._matches_any_id(server, "1.1.1.1:2302") is True

    def test_matches_any_id_no_match(self, fallback_store: FallbackStore) -> None:
        """No match returns False."""
        server = {"id": "s1", "ip": "1.1.1.1", "port": 2302}
        assert fallback_store._matches_any_id(server, "2.2.2.2:2302") is False

    def test_matches_any_id_ip_only_no_port(
        self, fallback_store: FallbackStore
    ) -> None:
        """IP without port cannot match ip:port target."""
        server = {"id": "s1", "ip": "1.1.1.1"}
        assert fallback_store._matches_any_id(server, "1.1.1.1:2302") is False

    def test_matches_any_id_neither_fields(self, fallback_store: FallbackStore) -> None:
        """Server with no id, ip, or port doesn't match."""
        server = {"name": "Test"}
        assert fallback_store._matches_any_id(server, "s1") is False


class TestFallbackStoreMethods:
    """Tests for FallbackStore public method branches."""

    def test_remove_favorite_by_canonical_id(
        self, fallback_store: FallbackStore
    ) -> None:
        """removes via _matches_any_id when server_id matches ip:port."""
        servers = [{"ip": "1.1.1.1", "port": 2302, "name": "Direct IP"}]

        with (
            patch.object(
                fallback_store, "_load_fallback_servers", return_value=servers
            ),
            patch.object(
                fallback_store, "_save_fallback_servers", return_value=True
            ) as mock_save,
        ):
            result = fallback_store.remove_favorite("1.1.1.1:2302")

        assert result is True
        mock_save.assert_called_once()

    def test_remove_favorite_not_found_in_fallback(
        self, fallback_store: FallbackStore
    ) -> None:
        """remove_favorite returns False when no server matches."""
        servers = [{"id": "s1"}]

        with (
            patch.object(
                fallback_store, "_load_fallback_servers", return_value=servers
            ),
            patch.object(fallback_store, "_save_fallback_servers") as mock_save,
        ):
            result = fallback_store.remove_favorite("nonexistent")

        assert result is False
        mock_save.assert_not_called()

    def test_is_favorite_true(self, fallback_store: FallbackStore) -> None:
        """is_favorite returns True when server exists."""
        servers = [{"id": "s1", "name": "Test"}]

        with patch.object(
            fallback_store, "_load_fallback_servers", return_value=servers
        ):
            result = fallback_store.is_favorite("s1")

        assert result is True

    def test_is_favorite_false(self, fallback_store: FallbackStore) -> None:
        """is_favorite returns False when server doesn't exist."""
        servers = [{"id": "s2"}]

        with patch.object(
            fallback_store, "_load_fallback_servers", return_value=servers
        ):
            result = fallback_store.is_favorite("s1")

        assert result is False

    def test_get_favorite_server_ids(self, fallback_store: FallbackStore) -> None:
        """Returns list of all server IDs from fallback."""
        servers = [
            {"id": "s1"},
            {"ip": "1.1.1.1", "port": 2302},
        ]

        with patch.object(
            fallback_store, "_load_fallback_servers", return_value=servers
        ):
            result = fallback_store.get_favorite_server_ids()

        assert result == ["s1", "1.1.1.1:2302"]

    def test_get_favorites(self, fallback_store: FallbackStore) -> None:
        """Returns all favorite servers."""
        servers = [{"id": "s1", "name": "Server 1"}]

        with patch.object(
            fallback_store, "_load_fallback_servers", return_value=servers
        ):
            result = fallback_store.get_favorites()

        assert result == servers

    def test_add_favorite_removes_old_id_field(
        self, fallback_store: FallbackStore
    ) -> None:
        """_old_id is stripped from the server before saving."""
        saved_data: dict[str, Any] = {}

        def capture_save(
            servers: list[dict[str, Any]], create_backup: bool = True
        ) -> bool:
            saved_data.update(servers[0])
            return True

        server = {"ip": "1.1.1.1", "port": 2302, "_old_id": "old_id"}

        with (
            patch.object(fallback_store, "_load_fallback_servers", return_value=[]),
            patch.object(
                fallback_store, "_save_fallback_servers", side_effect=capture_save
            ),
        ):
            fallback_store.add_favorite(server)

        assert "_old_id" not in saved_data


class TestHybridFavoritesManagerExtended:
    """Extended tests for HybridFavoritesManager."""

    def test_favorite_remove_failed_property(
        self, hybrid_manager: HybridFavoritesManager
    ) -> None:
        """favorite_remove_failed property returns the signal."""
        signal = hybrid_manager.favorite_remove_failed
        assert signal is not None
        assert "favorite_remove_failed" in str(signal)

    def test_load_favorite_servers(
        self, hybrid_manager: HybridFavoritesManager
    ) -> None:
        """load_favorite_servers delegates to fallback_store."""
        servers = [{"id": "s1", "name": "Test"}]
        with patch.object(
            hybrid_manager.fallback_store, "load_favorite_servers", return_value=servers
        ):
            result = hybrid_manager.load_favorite_servers()
            assert result == servers

    def test_get_canonical_id_none(self) -> None:
        """Returns None when ip or port is missing."""
        server = {"id": "s1", "name": "No IP"}
        result = HybridFavoritesManager._get_canonical_id(server)
        assert result is None

    def test_get_canonical_id_empty_ip(self) -> None:
        """Returns None when ip is empty string."""
        server = {"ip": "", "port": 2302}
        result = HybridFavoritesManager._get_canonical_id(server)
        assert result is None

    def test_add_favorite_no_canonical_id(
        self, hybrid_manager: HybridFavoritesManager
    ) -> None:
        """Returns False and logs error when server has no ip:port."""
        server = {"id": "s1", "name": "No IP or Port"}

        result = hybrid_manager.add_favorite(server)
        assert result is False

    def test_add_favorite_already_exists(
        self, hybrid_manager: HybridFavoritesManager
    ) -> None:
        """Returns True early when server already exists with same data."""
        server = {
            "ip": "1.1.1.1",
            "port": 2302,
            "id": "1.1.1.1:2302",
            "name": "Same Server",
        }
        existing = dict(server)

        with (
            patch.object(
                hybrid_manager.fallback_store,
                "load_favorite_servers",
                return_value=[existing],
            ),
            patch.object(hybrid_manager.fallback_store, "add_favorite") as mock_add,
            patch.object(hybrid_manager.tags_store, "add_tag") as mock_tag,
        ):
            result = hybrid_manager.add_favorite(server)

            assert result is True
            mock_add.assert_not_called()
            mock_tag.assert_not_called()

    def test_add_favorite_emits_added_signal(
        self, hybrid_manager: HybridFavoritesManager
    ) -> None:
        """favorite_added signal is emitted on successful add."""
        server = {"ip": "1.1.1.1", "port": 2302, "name": "New Server"}

        with (
            patch.object(
                hybrid_manager.fallback_store, "load_favorite_servers", return_value=[]
            ),
            patch.object(
                hybrid_manager.fallback_store, "add_favorite", return_value=True
            ),
            patch.object(hybrid_manager.tags_store, "add_tag"),
            patch.object(hybrid_manager.signals, "favorite_added") as mock_signal,
        ):
            result = hybrid_manager.add_favorite(server)
            assert result is True
            mock_signal.emit.assert_called_once()

    def test_add_favorite_fallback_save_fails_emits_error(
        self, hybrid_manager: HybridFavoritesManager
    ) -> None:
        """When fallback save fails, error signal is emitted and tag not added."""
        server = {"ip": "1.1.1.1", "port": 2302, "name": "Server"}

        with (
            patch.object(
                hybrid_manager.fallback_store, "load_favorite_servers", return_value=[]
            ),
            patch.object(
                hybrid_manager.fallback_store, "add_favorite", return_value=False
            ),
            patch.object(hybrid_manager.tags_store, "add_tag") as mock_tag,
            patch.object(hybrid_manager.signals, "favorite_add_failed") as mock_fail,
        ):
            result = hybrid_manager.add_favorite(server)
            assert result is False
            mock_tag.assert_not_called()
            mock_fail.emit.assert_called_once()

    def test_add_favorite_old_id_removal_exception(
        self, hybrid_manager: HybridFavoritesManager
    ) -> None:
        """Exception during _old_id removal is caught and logged."""
        server = {
            "ip": "1.1.1.1",
            "port": 2302,
            "name": "Migrated",
            "_old_id": "old_ip:2302",
        }

        with (
            patch.object(
                hybrid_manager.fallback_store, "load_favorite_servers", return_value=[]
            ),
            patch.object(
                hybrid_manager.fallback_store, "add_favorite", return_value=True
            ),
            patch.object(hybrid_manager.tags_store, "add_tag"),
            patch.object(
                hybrid_manager, "remove_favorite", side_effect=OSError("network error")
            ),
        ):
            result = hybrid_manager.add_favorite(server)
            assert result is True  # Still succeeds despite old_id removal failure

    def test_add_favorite_duplicate_removal_exception(
        self, hybrid_manager: HybridFavoritesManager
    ) -> None:
        """Exception during duplicate removal is caught and logged."""
        server = {"ip": "1.1.1.1", "port": 2302, "name": "Renamed Server"}
        old_server = {"ip": "2.2.2.2", "port": 2302, "name": "Renamed Server"}

        with (
            patch.object(
                hybrid_manager.fallback_store, "load_favorite_servers", return_value=[]
            ),
            patch.object(
                hybrid_manager.fallback_store, "add_favorite", return_value=True
            ),
            patch.object(hybrid_manager.tags_store, "add_tag"),
            patch.object(hybrid_manager, "get_favorites", return_value=[old_server]),
            patch.object(
                hybrid_manager, "remove_favorite", side_effect=RuntimeError("db error")
            ),
        ):
            result = hybrid_manager.add_favorite(server)
            assert result is True  # Still succeeds despite duplicate removal failure

    def test_find_duplicate_by_name_empty_name(
        self, hybrid_manager: HybridFavoritesManager
    ) -> None:
        """Returns None when server has no name."""
        server = {"ip": "1.1.1.1", "port": 2302, "name": ""}

        result = hybrid_manager._find_duplicate_by_name(server)
        assert result is None

    def test_find_duplicate_by_name_no_match(
        self, hybrid_manager: HybridFavoritesManager
    ) -> None:
        """Returns None when no duplicate by name is found."""
        server = {"ip": "1.1.1.1", "port": 2302, "name": "Unique Server"}

        with patch.object(
            hybrid_manager,
            "get_favorites",
            return_value=[{"ip": "2.2.2.2", "port": 2302, "name": "Different"}],
        ):
            result = hybrid_manager._find_duplicate_by_name(server)
            assert result is None

    def test_find_duplicate_by_name_ip_changed(
        self, hybrid_manager: HybridFavoritesManager
    ) -> None:
        """Returns old ID when same name but different IP."""
        server = {"ip": "3.3.3.3", "port": 2302, "name": "My Server"}
        old_fav = {
            "id": "2.2.2.2:2302",
            "ip": "2.2.2.2",
            "port": 2302,
            "name": "My Server",
        }

        with patch.object(hybrid_manager, "get_favorites", return_value=[old_fav]):
            result = hybrid_manager._find_duplicate_by_name(server)
            assert result == "2.2.2.2:2302"

    def test_get_favorite_server_ids(
        self, hybrid_manager: HybridFavoritesManager
    ) -> None:
        """Returns all favorite IDs from tags store."""
        with patch.object(
            hybrid_manager.tags_store,
            "get_servers_with_tag",
            return_value=["s1", "s2", "s3"],
        ):
            result = hybrid_manager.get_favorite_server_ids()
            assert result == ["s1", "s2", "s3"]

    def test_remove_favorite_both_not_found(
        self, hybrid_manager: HybridFavoritesManager
    ) -> None:
        """Returns True when server not in either store."""
        with (
            patch.object(
                hybrid_manager.tags_store, "_remove_tag_no_backup", return_value=False
            ),
            patch.object(
                hybrid_manager.fallback_store,
                "_remove_favorite_no_backup",
                return_value=False,
            ),
            patch.object(hybrid_manager.signals, "favorite_removed") as mock_removed,
        ):
            result = hybrid_manager.remove_favorite("1.1.1.1:2302")
            assert result is True
            mock_removed.emit.assert_not_called()

    def test_remove_favorite_one_store_succeeds(
        self, hybrid_manager: HybridFavoritesManager
    ) -> None:
        """Returns False and does not emit when only one store could be updated."""
        with (
            patch.object(
                hybrid_manager.tags_store, "_remove_tag_no_backup", return_value=True
            ),
            patch.object(
                hybrid_manager.fallback_store,
                "_remove_favorite_no_backup",
                return_value=False,
            ),
            patch.object(hybrid_manager.tags_store, "has_tag", return_value=True),
            patch.object(
                hybrid_manager.fallback_store, "has_favorite", return_value=True
            ),
            patch.object(hybrid_manager.signals, "favorite_removed") as mock_removed,
        ):
            result = hybrid_manager.remove_favorite("1.1.1.1:2302")
            assert result is False
            mock_removed.emit.assert_not_called()

    def test_remove_favorite_both_succeed(
        self, hybrid_manager: HybridFavoritesManager
    ) -> None:
        """Emits favorite_removed when both stores remove the server."""
        with (
            patch.object(
                hybrid_manager.tags_store, "_remove_tag_no_backup", return_value=True
            ),
            patch.object(
                hybrid_manager.fallback_store,
                "_remove_favorite_no_backup",
                return_value=True,
            ),
            patch.object(hybrid_manager.signals, "favorite_removed") as mock_removed,
        ):
            result = hybrid_manager.remove_favorite("1.1.1.1:2302")
            assert result is True
            mock_removed.emit.assert_called_once_with("1.1.1.1:2302")


class TestPersistedStoreValidation:
    """Defensive validation of persisted tags/favorites files.

    Both stores accept the legacy bare layout and the schema-versioned
    envelope, bound every field read from disk, and degrade to an empty
    store on unknown schemas instead of crashing.
    """

    # -- TagsStore ------------------------------------------------------

    def test_tags_loads_envelope_format(self, tmp_path: Path) -> None:
        """Schema-versioned envelope loads correctly."""
        tags_file = tmp_path / "tags.json"
        tags_file.write_text(
            json.dumps({"schemaVersion": 1, "tags": {"s1": ["fav", "old"]}})
        )

        store = TagsStore(str(tags_file))
        assert store.get_all_tags() == {"s1": {"fav", "old"}}

    def test_tags_unknown_schema_version_starts_empty(self, tmp_path: Path) -> None:
        """An unknown schema version degrades to an empty store."""
        tags_file = tmp_path / "tags.json"
        tags_file.write_text(json.dumps({"schemaVersion": 99, "tags": {"s1": ["fav"]}}))

        store = TagsStore(str(tags_file))
        assert store.get_all_tags() == {}

    def test_tags_legacy_format_self_heals(self, tmp_path: Path) -> None:
        """A legacy bare-dict file loads once then rewrites as envelope."""
        tags_file = tmp_path / "tags.json"
        tags_file.write_text('{"s1": ["fav"]}')

        store = TagsStore(str(tags_file))
        assert store.get_all_tags() == {"s1": {"fav"}}

        saved = json.loads(tags_file.read_text())
        assert saved["schemaVersion"] == 1
        assert saved["tags"] == {"s1": ["fav"]}

    def test_tags_fields_are_bounded(self, tmp_path: Path) -> None:
        """Tags, server ids and tag counts are bounded on load."""
        long_tag = "t" * 500
        many_tags = [f"tag{i}" for i in range(30)]
        long_server_id = "s" * 300
        tags_file = tmp_path / "tags.json"
        tags_file.write_text(
            json.dumps(
                {
                    "schemaVersion": 1,
                    "tags": {
                        "s1": [long_tag, 42, None, "ok"],
                        "s2": many_tags,
                        long_server_id: ["fav"],
                        "s3": [],
                        "s4": "not-a-list",
                    },
                }
            )
        )

        store = TagsStore(str(tags_file))
        tags = store.get_all_tags()

        assert tags["s1"] == {"t" * 100, "ok"}
        assert len(tags["s2"]) == 20
        assert "s" * 128 in tags
        assert "s3" not in tags
        assert "s4" not in tags

    def test_tags_server_cap(self, tmp_path: Path) -> None:
        """The store is capped at 500 servers, most recent entries kept."""
        tags = {f"server{i:04d}": ["fav"] for i in range(600)}
        tags_file = tmp_path / "tags.json"
        tags_file.write_text(json.dumps({"schemaVersion": 1, "tags": tags}))

        store = TagsStore(str(tags_file))
        loaded = store.get_all_tags()

        assert len(loaded) == 500
        assert "server0000" not in loaded
        assert "server0599" in loaded

    def test_tags_add_tag_rejects_out_of_bounds(self, tmp_path: Path) -> None:
        """add_tag ignores empty/oversized tags and oversized server ids."""
        tags_file = tmp_path / "tags.json"
        store = TagsStore(str(tags_file))

        store.add_tag("s1", "")
        store.add_tag("s1", "x" * 101)
        store.add_tag("s" * 129, "fav")
        store.add_tag("s1", "fav")

        assert store.get_tags("s1") == {"fav"}
        assert store.get_all_tags().keys() == {"s1"}

    def test_tags_add_tag_enforces_per_server_cap(self, tmp_path: Path) -> None:
        """A server cannot accumulate more than 20 tags."""
        tags_file = tmp_path / "tags.json"
        store = TagsStore(str(tags_file))

        for i in range(25):
            store.add_tag("s1", f"tag{i}")

        assert len(store.get_tags("s1")) == 20

    # -- FallbackStore --------------------------------------------------

    def test_favorites_loads_envelope_format(self, tmp_path: Path) -> None:
        """Schema-versioned envelope loads correctly."""
        fallback_file = tmp_path / "fallback.json"
        fallback_file.write_text(
            json.dumps(
                {
                    "schemaVersion": 1,
                    "servers": [{"id": "s1", "name": "Server 1"}],
                }
            )
        )

        store = FallbackStore(str(fallback_file))
        servers = store.load_favorite_servers()
        assert len(servers) == 1
        assert servers[0]["id"] == "s1"

    def test_favorites_unknown_schema_version_starts_empty(
        self, tmp_path: Path
    ) -> None:
        """An unknown schema version degrades to an empty store."""
        fallback_file = tmp_path / "fallback.json"
        fallback_file.write_text(
            json.dumps({"schemaVersion": 99, "servers": [{"id": "s1"}]})
        )

        store = FallbackStore(str(fallback_file))
        assert store.load_favorite_servers() == []

    def test_favorites_legacy_format_self_heals(self, tmp_path: Path) -> None:
        """A legacy bare-list file loads once then rewrites as envelope."""
        fallback_file = tmp_path / "fallback.json"
        fallback_file.write_text('[{"id": "s1", "name": "Server 1"}]')

        store = FallbackStore(str(fallback_file))
        assert len(store.load_favorite_servers()) == 1

        saved = json.loads(fallback_file.read_text())
        assert saved["schemaVersion"] == 1
        assert saved["servers"] == [{"id": "s1", "name": "Server 1"}]

    def test_favorites_non_dict_entries_dropped(self, tmp_path: Path) -> None:
        """Non-mapping entries are dropped instead of crashing the load."""
        fallback_file = tmp_path / "fallback.json"
        fallback_file.write_text(
            json.dumps(
                [
                    {"id": "s1", "name": "Server 1"},
                    42,
                    "not-a-server",
                    None,
                    {"name": "No identity"},
                    {"ip": "1.2.3.4", "port": 2302},
                ]
            )
        )

        store = FallbackStore(str(fallback_file))
        servers = store.load_favorite_servers()

        assert len(servers) == 2
        assert servers[0]["id"] == "s1"
        assert servers[1]["ip"] == "1.2.3.4"

    def test_favorites_fields_are_bounded(self, tmp_path: Path) -> None:
        """id/name/ip/port and arbitrary strings are bounded on load."""
        fallback_file = tmp_path / "fallback.json"
        fallback_file.write_text(
            json.dumps(
                {
                    "schemaVersion": 1,
                    "servers": [
                        {
                            "id": "i" * 300,
                            "name": "n" * 500,
                            "ip": "1.2.3.4",
                            "port": "not-a-port",
                            "motd": "m" * 5000,
                        },
                        {"ip": "5.6.7.8", "port": 70000},
                    ],
                }
            )
        )

        store = FallbackStore(str(fallback_file))
        servers = store.load_favorite_servers()

        assert len(servers) == 1
        entry = servers[0]
        assert entry["id"] == "i" * 128
        assert entry["name"] == "n" * 200
        assert "port" not in entry
        assert entry["motd"] == "m" * 1000

    def test_favorites_server_cap(self, tmp_path: Path) -> None:
        """The store is capped at 500 servers, newest entries kept."""
        servers = [{"id": f"s{i:04d}"} for i in range(600)]
        fallback_file = tmp_path / "fallback.json"
        fallback_file.write_text(json.dumps({"schemaVersion": 1, "servers": servers}))

        store = FallbackStore(str(fallback_file))
        loaded = store.load_favorite_servers()

        assert len(loaded) == 500
        assert loaded[0]["id"] == "s0100"
        assert loaded[-1]["id"] == "s0599"
