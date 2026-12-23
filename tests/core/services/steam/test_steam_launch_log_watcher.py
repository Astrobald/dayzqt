"""Unit tests for SteamLaunchLogWatcher."""

from pathlib import Path

from core.services.steam.steam_launch_log_watcher import SteamLaunchLogWatcher


def _log(tmp_path: Path, content: str = "") -> Path:
    log = tmp_path / "logs" / "console_log.txt"
    log.parent.mkdir(parents=True, exist_ok=True)
    log.write_text(content, encoding="utf-8")
    return log


def test_create_returns_none_without_steam_path(tmp_path: Path) -> None:
    assert SteamLaunchLogWatcher.create(None, "221100") is None


def test_create_returns_none_when_log_missing(tmp_path: Path) -> None:
    assert SteamLaunchLogWatcher.create(tmp_path, "221100") is None


def test_create_primes_offset_at_end(tmp_path: Path) -> None:
    _log(tmp_path, "[2026-01-01 00:00:00] old LaunchApp AppID 221100\n")
    watcher = SteamLaunchLogWatcher.create(tmp_path, "221100")
    assert watcher is not None
    # Pre-existing content is ignored: no activity seen yet.
    assert watcher.poll() is False
    assert watcher.activity_seen is False


def test_poll_detects_launch_app_line(tmp_path: Path) -> None:
    log = _log(tmp_path)
    watcher = SteamLaunchLogWatcher.create(tmp_path, "221100")
    assert watcher is not None
    with log.open("a", encoding="utf-8") as fh:
        fh.write(
            "[2026-12-21 08:44:26] GameAction [AppID 221100, ActionID 1] : "
            "LaunchApp changed task to CreatingProcess\n"
        )
    assert watcher.poll() is True
    assert watcher.activity_seen is True
    # Latched: stays True even with no new content.
    assert watcher.poll() is True


def test_poll_detects_game_process_line(tmp_path: Path) -> None:
    log = _log(tmp_path)
    watcher = SteamLaunchLogWatcher.create(tmp_path, "221100")
    assert watcher is not None
    with log.open("a", encoding="utf-8") as fh:
        fh.write(
            "[2026-12-21 08:44:30] Game process added : AppID 221100 "
            '"DayZ_x64.exe", ProcID 1234, IP 0.0.0.0:0\n'
        )
    assert watcher.poll() is True


def test_poll_ignores_other_app_ids(tmp_path: Path) -> None:
    log = _log(tmp_path)
    watcher = SteamLaunchLogWatcher.create(tmp_path, "221100")
    assert watcher is not None
    with log.open("a", encoding="utf-8") as fh:
        fh.write(
            "[2026-12-21 08:44:26] GameAction [AppID 480, ActionID 1] : "
            "LaunchApp changed task to CreatingProcess\n"
        )
    assert watcher.poll() is False
    assert watcher.activity_seen is False


def test_poll_ignores_lines_without_markers(tmp_path: Path) -> None:
    log = _log(tmp_path)
    watcher = SteamLaunchLogWatcher.create(tmp_path, "221100")
    assert watcher is not None
    with log.open("a", encoding="utf-8") as fh:
        fh.write("[2026-12-21 08:44:26] AppID 221100 unrelated line\n")
    assert watcher.poll() is False


def test_poll_handles_log_rotation(tmp_path: Path) -> None:
    log = _log(tmp_path, "x" * 100)
    watcher = SteamLaunchLogWatcher.create(tmp_path, "221100")
    assert watcher is not None
    # Simulate rotation: file shrinks below the recorded offset.
    log.write_text("[2026-12-21 08:44:26] LaunchApp AppID 221100\n")
    assert watcher.poll() is True


def test_poll_survives_missing_file(tmp_path: Path) -> None:
    _log(tmp_path)
    watcher = SteamLaunchLogWatcher.create(tmp_path, "221100")
    assert watcher is not None
    (tmp_path / "logs" / "console_log.txt").unlink()
    assert watcher.poll() is False
