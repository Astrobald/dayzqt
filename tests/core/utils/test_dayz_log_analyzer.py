"""Unit tests for the DayZ log crash-signature analyzer."""

import re
from pathlib import Path
from unittest.mock import AsyncMock, MagicMock

import pytest

from core.utils.dayz_log_analyzer import (
    DayzLogAnalysisResult,
    DayzLogAnalyzer,
    DayzLogSignature,
    analyze_dayz_logs,
    translate_signature,
)


def test_translate_signature_translates_known_name() -> None:
    sig = DayzLogSignature(
        name="access_violation",
        pattern=re.compile("x"),
        explanation="raw",
        fix_suggestion="raw",
        severity="high",
    )
    explanation, fix = translate_signature(sig)
    assert "memory address" in explanation
    assert "Verify DayZ game files" in fix


def test_translate_signature_falls_back_for_unknown_name() -> None:
    sig = DayzLogSignature(
        name="unknown",
        pattern=re.compile("x"),
        explanation="raw explanation",
        fix_suggestion="raw fix",
        severity="low",
    )
    assert translate_signature(sig) == ("raw explanation", "raw fix")


def _write_log(tmp_path: Path, name: str, content: str) -> Path:
    p = tmp_path / name
    p.write_text(content, encoding="utf-8")
    return p


def _make_analyzer() -> DayzLogAnalyzer:
    return DayzLogAnalyzer()


def test_access_violation_signature_matched(tmp_path: Path) -> None:
    log = _write_log(
        tmp_path,
        "DayZ_x64_2026-12-16_14-00-00.RPT",
        "Exception code: 0xC0000005 at 0x12345678 - access violation reading 0x00000000",
    )
    result = _make_analyzer().analyze_log_file(log)
    assert result.has_crash_signatures is True
    names = {s.name for s in result.signatures}
    assert "access_violation" in names
    sig = next(s for s in result.signatures if s.name == "access_violation")
    assert sig.severity == "high"
    assert "Verify DayZ game files" in sig.fix_suggestion


def test_out_of_memory_signature_matched(tmp_path: Path) -> None:
    log = _write_log(
        tmp_path,
        "DayZ_x64_2026-12-16_14-00-00.RPT",
        "std::bad_alloc: out of memory while allocating 2048 MB",
    )
    result = _make_analyzer().analyze_log_file(log)
    names = {s.name for s in result.signatures}
    assert "out_of_memory" in names
    sig = next(s for s in result.signatures if s.name == "out_of_memory")
    assert sig.severity == "high"
    assert "Close other applications" in sig.fix_suggestion


def test_d3d_device_lost_signature_matched(tmp_path: Path) -> None:
    log = _write_log(
        tmp_path,
        "DayZ_x64_2026-12-16_14-00-00.RPT",
        "D3D device lost: GPU reset detected",
    )
    result = _make_analyzer().analyze_log_file(log)
    names = {s.name for s in result.signatures}
    assert "d3d_device_lost" in names
    sig = next(s for s in result.signatures if s.name == "d3d_device_lost")
    assert sig.severity == "medium"
    assert "Update your graphics drivers" in sig.fix_suggestion


def test_stack_overflow_signature_matched(tmp_path: Path) -> None:
    log = _write_log(
        tmp_path,
        "DayZ_x64_2026-12-16_14-00-00.RPT",
        "stack overflow exception in script event handler",
    )
    result = _make_analyzer().analyze_log_file(log)
    names = {s.name for s in result.signatures}
    assert "stack_overflow" in names


def test_missing_mod_signature_matched(tmp_path: Path) -> None:
    log = _write_log(
        tmp_path,
        "DayZ_x64_2026-12-16_14-00-00.log",
        "Missing mod @MyMod: required mod not found",
    )
    result = _make_analyzer().analyze_log_file(log)
    names = {s.name for s in result.signatures}
    assert "missing_mod" in names


def test_connection_timeout_signature_matched(tmp_path: Path) -> None:
    log = _write_log(
        tmp_path,
        "DayZ_x64_2026-12-16_14-00-00.log",
        "Connection timed out - server not responding",
    )
    result = _make_analyzer().analyze_log_file(log)
    names = {s.name for s in result.signatures}
    assert "connection_timeout" in names
    sig = next(s for s in result.signatures if s.name == "connection_timeout")
    assert sig.severity == "low"


def test_file_not_found_signature_matched(tmp_path: Path) -> None:
    log = _write_log(
        tmp_path,
        "DayZ_x64_2026-12-16_14-00-00.RPT",
        "Cannot open file dta\\config.bin: file not found",
    )
    result = _make_analyzer().analyze_log_file(log)
    names = {s.name for s in result.signatures}
    assert "file_not_found" in names


def test_assertion_failure_signature_matched(tmp_path: Path) -> None:
    log = _write_log(
        tmp_path,
        "DayZ_x64_2026-12-16_14-00-00.RPT",
        "Assertion failed: m_players > 0 in player.cpp:123",
    )
    result = _make_analyzer().analyze_log_file(log)
    names = {s.name for s in result.signatures}
    assert "assertion_failure" in names


def test_clean_log_no_signatures(tmp_path: Path) -> None:
    log = _write_log(
        tmp_path,
        "DayZ_x64_2026-12-16_14-00-00.RPT",
        "14:00:00 DayZ started\n14:00:01 Loading mods...\n14:00:02 Connected to server",
    )
    result = _make_analyzer().analyze_log_file(log)
    assert result.has_crash_signatures is False
    assert result.signatures == ()
    assert result.most_severe is None


def test_empty_log_file(tmp_path: Path) -> None:
    log = _write_log(tmp_path, "DayZ_x64_empty.RPT", "")
    result = _make_analyzer().analyze_log_file(log)
    assert result.has_crash_signatures is False
    assert result.files_inspected == 1
    assert result.files_considered == 1


def test_nonexistent_log_file(tmp_path: Path) -> None:
    log = tmp_path / "does_not_exist.RPT"
    result = _make_analyzer().analyze_log_file(log)
    assert result.has_crash_signatures is False
    assert result.files_inspected == 1
    assert result.files_considered == 1


def test_latest_log_file_selected(tmp_path: Path) -> None:
    old_log = _write_log(
        tmp_path, "DayZ_old.RPT", "old content\naccess violation reading 0x0"
    )
    new_log = _write_log(tmp_path, "DayZ_new.RPT", "new content\nclean run")
    # Force new_log to have a newer mtime.
    import os

    os.utime(new_log, (old_log.stat().st_mtime + 100, old_log.stat().st_mtime + 100))

    result = _make_analyzer().analyze_log_file(new_log)
    assert result.latest_log_path == new_log
    assert result.has_crash_signatures is False  # new_log is clean


def test_to_dict_serialisable(tmp_path: Path) -> None:
    log = _write_log(
        tmp_path,
        "DayZ_x64_2026-12-16_14-00-00.RPT",
        "out of memory: failed to allocate",
    )
    result = _make_analyzer().analyze_log_file(log)
    data = result.to_dict()
    assert isinstance(data, dict)
    assert data["has_crash_signatures"] is True
    assert data["files_inspected"] == 1
    assert data["files_considered"] == 1
    assert len(data["signatures"]) == 1
    sig = data["signatures"][0]
    assert sig["name"] == "out_of_memory"
    assert "explanation" in sig
    assert "fix_suggestion" in sig
    assert "severity" in sig


def test_most_severe_picks_highest(tmp_path: Path) -> None:
    log = _write_log(
        tmp_path,
        "DayZ_x64_2026-12-16_14-00-00.RPT",
        "access violation reading 0x0 - out of memory: failed to allocate",
    )
    result = _make_analyzer().analyze_log_file(log)
    most_severe = result.most_severe
    assert most_severe is not None
    assert most_severe.severity == "high"


def test_multiple_files_aggregated(tmp_path: Path) -> None:
    _write_log(tmp_path, "DayZ_1.RPT", "access violation reading 0x0")
    _write_log(tmp_path, "DayZ_2.RPT", "out of memory: failed to allocate")
    # Use analyze_logs_for_libraries-style aggregation manually via analyzer
    analyzer = _make_analyzer()
    results = [analyzer.analyze_log_file(p) for p in sorted(tmp_path.glob("*.RPT"))]
    all_names: set[str] = set()
    for r in results:
        for s in r.signatures:
            all_names.add(s.name)
    assert "access_violation" in all_names
    assert "out_of_memory" in all_names


def test_analyze_dayz_logs_helper_no_libraries(tmp_path: Path) -> None:
    result = analyze_dayz_logs([], "221100")
    assert isinstance(result, DayzLogAnalysisResult)
    assert result.files_considered == 0
    assert result.files_inspected == 0
    assert result.has_crash_signatures is False


@pytest.mark.asyncio
async def test_analyzer_for_preferences_uses_services(tmp_path: Path) -> None:
    """analyze_for_preferences resolves paths from injected services."""
    # Build the real Proton logs tree under tmp_path so the analyzer's
    # find_dayz_logs_directories resolves it without monkeypatching.
    logs_dir = (
        tmp_path
        / "steamapps"
        / "compatdata"
        / "221100"
        / "pfx"
        / "drive_c"
        / "users"
        / "steamuser"
        / "AppData"
        / "Local"
        / "DayZ"
    )
    logs_dir.mkdir(parents=True)
    _write_log(logs_dir, "DayZ_x64.RPT", "access violation reading 0x0")

    prefs = MagicMock()
    prefs.get.return_value = "221100"

    steam = MagicMock()
    steam.get_steam_library_paths = AsyncMock(return_value=[tmp_path])

    analyzer = _make_analyzer()
    result = await analyzer.analyze_for_preferences(prefs, steam)

    assert result.has_crash_signatures is True
    names = {s.name for s in result.signatures}
    assert "access_violation" in names


def test_signature_deduplication_by_name(tmp_path: Path) -> None:
    # Same signature appearing many times should only be reported once.
    content = "\n".join(["access violation reading 0x0"] * 50 + ["out of memory"] * 3)
    log = _write_log(tmp_path, "DayZ_x64.RPT", content)
    result = _make_analyzer().analyze_log_file(log)
    names = {s.name for s in result.signatures}
    assert names == {"access_violation", "out_of_memory"}
    assert len(result.signatures) == 2


def test_dayz_log_signature_is_frozen() -> None:
    sig = DayzLogSignature(
        name="test_sig",
        pattern=re.compile(r"test"),
        explanation="test explanation",
        fix_suggestion="test fix",
        severity="low",
    )
    with pytest.raises(AttributeError):
        sig.name = "changed"  # type: ignore[misc]
