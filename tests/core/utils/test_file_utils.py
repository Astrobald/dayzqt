"""Tests for core.utils.file_utils."""

from __future__ import annotations

import json
import logging
from pathlib import Path
from typing import Any
from unittest import mock

import pytest

from core.utils.file_utils import atomic_write


class TestAtomicWrite:
    """Tests for the atomic_write function."""

    def test_atomic_write_creates_file_with_data(self, tmp_path: Path) -> None:
        """Test that atomic_write creates a file with the correct data."""
        target = tmp_path / "output.json"
        data = {"name": "test", "value": 42}

        atomic_write(target, data)

        assert target.exists()
        assert target.parent.exists()
        content = json.loads(target.read_text(encoding="utf-8"))
        assert content == data

    def test_atomic_write_creates_parent_directories(self, tmp_path: Path) -> None:
        """Test that atomic_write creates parent directories if they don't exist."""
        target = tmp_path / "subdir" / "nested" / "output.json"
        data = {"key": "value"}

        atomic_write(target, data)

        assert target.exists()

    def test_atomic_write_overwrites_existing_file(self, tmp_path: Path) -> None:
        """Test that atomic_write overwrites an existing file."""
        target = tmp_path / "output.json"
        target.write_text("old content", encoding="utf-8")
        data = {"new": "data"}

        atomic_write(target, data)

        content = json.loads(target.read_text(encoding="utf-8"))
        assert content == data

    def test_atomic_write_no_temp_file_left_on_success(self, tmp_path: Path) -> None:
        """Test that no temporary files remain after successful write."""
        target = tmp_path / "output.json"
        data = {"key": "value"}

        atomic_write(target, data)

        temp_files = list(tmp_path.glob("*.tmp"))
        assert len(temp_files) == 0

    def test_atomic_write_with_default_serializer(self, tmp_path: Path) -> None:
        """Test that non-serializable objects use the default serializer."""
        target = tmp_path / "output.json"
        data = {"path": Path("/some/path")}

        atomic_write(target, data)

        content = json.loads(target.read_text(encoding="utf-8"))
        assert content == {"path": str(Path("/some/path"))}

    def test_atomic_write_with_custom_serializer(self, tmp_path: Path) -> None:
        """Test that a custom serializer is used."""
        target = tmp_path / "output.json"

        def custom_serializer(obj: Any) -> str:
            return f"custom:{type(obj).__name__}"

        data = {"obj": object()}

        atomic_write(target, data, default_serializer=custom_serializer)

        content = json.loads(target.read_text(encoding="utf-8"))
        assert content == {"obj": "custom:object"}

    def test_atomic_write_os_error_cleans_up_and_logs(
        self, tmp_path: Path, caplog: pytest.LogCaptureFixture
    ) -> None:
        """Test that OSError during write cleans temp file and logs error."""
        target = tmp_path / "output.json"
        data = {"key": "value"}

        with (
            mock.patch.object(Path, "rename", side_effect=OSError("disk full")),
            mock.patch("core.utils.file_utils.shutil.move") as mock_move,
        ):
            mock_move.side_effect = OSError("disk full")

            with caplog.at_level(logging.ERROR), pytest.raises(OSError):
                atomic_write(target, data)

        assert any(
            "Failed to atomically write" in record.message for record in caplog.records
        )

    def test_atomic_write_os_error_unlink_failure_logs(
        self, tmp_path: Path, caplog: pytest.LogCaptureFixture
    ) -> None:
        """Test that OSError during temp file cleanup logs a secondary error."""
        target = tmp_path / "output.json"
        data = {"key": "value"}

        with mock.patch("core.utils.file_utils.shutil.move") as mock_move:
            mock_move.side_effect = OSError("disk full")
            with (
                mock.patch.object(
                    Path, "unlink", side_effect=OSError("permission denied")
                ),
                caplog.at_level(logging.ERROR),
                pytest.raises(OSError),
            ):
                atomic_write(target, data)

        assert any(
            "Failed to remove temporary file" in record.message
            for record in caplog.records
        )

    def test_atomic_write_runtime_error_raises_and_cleans_up(
        self, tmp_path: Path, caplog: pytest.LogCaptureFixture
    ) -> None:
        """Test that RuntimeError raises and cleans up temp file."""
        target = tmp_path / "output.json"
        data = {"key": "value"}

        with (
            mock.patch(
                "core.utils.file_utils.json.dump",
                side_effect=RuntimeError("serialization failed"),
            ),
            caplog.at_level(logging.CRITICAL),
            pytest.raises(RuntimeError, match="serialization failed"),
        ):
            atomic_write(target, data)

        assert any(
            "unexpected error occurred during atomic write" in record.message
            for record in caplog.records
        )

    def test_atomic_write_type_error_raises_and_cleans_up(self, tmp_path: Path) -> None:
        """Test that TypeError raises and cleans up temp file."""
        target = tmp_path / "output.json"

        with (
            mock.patch(
                "core.utils.file_utils.json.dump",
                side_effect=TypeError("not serializable"),
            ),
            pytest.raises(TypeError, match="not serializable"),
        ):
            atomic_write(target, data={"key": "value"})

    def test_atomic_write_error_unlink_failure_logs(
        self, tmp_path: Path, caplog: pytest.LogCaptureFixture
    ) -> None:
        """Test that unlink failure during RuntimeError cleanup logs error."""
        target = tmp_path / "output.json"
        data = {"key": "value"}

        with (
            mock.patch(
                "core.utils.file_utils.json.dump",
                side_effect=RuntimeError("serialization failed"),
            ),
            mock.patch.object(Path, "unlink", side_effect=OSError("permission denied")),
            caplog.at_level(logging.ERROR),
            pytest.raises(RuntimeError),
        ):
            atomic_write(target, data)

        assert any(
            "Failed to remove temporary file" in record.message
            for record in caplog.records
        )
