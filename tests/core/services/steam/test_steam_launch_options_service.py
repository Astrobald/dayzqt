"""Tests for SteamLaunchOptionsService (localconfig.vdf Launch Options)."""

from pathlib import Path
from typing import Any

import vdf

from core.services.steam.steam_launch_options_service import (
    COMMAND_PLACEHOLDER,
    SteamLaunchOptionsService,
)

APP_ID = "221100"
ACCOUNT_ID = 12345678
STEAM_ID64 = 76561197960265728 + ACCOUNT_ID


def _make_steam_dir(tmp_path: Path, launch_options: str = "") -> Path:
    """Create a minimal Steam directory with loginusers.vdf and localconfig.vdf."""
    steam_path = tmp_path / "Steam"
    config_dir = steam_path / "config"
    config_dir.mkdir(parents=True)
    loginusers = {
        "users": {
            str(STEAM_ID64): {
                "AccountName": "tester",
                "MostRecent": "1",
            }
        }
    }
    (config_dir / "loginusers.vdf").write_text(
        vdf.dumps(loginusers, pretty=True), encoding="utf-8"
    )

    user_config_dir = steam_path / "userdata" / str(ACCOUNT_ID) / "config"
    user_config_dir.mkdir(parents=True)
    apps: dict[str, dict[str, str]] = {APP_ID: {"playtime": "42"}}
    if launch_options:
        apps[APP_ID]["LaunchOptions"] = launch_options
    localconfig = {
        "UserLocalConfigStore": {"Software": {"Valve": {"Steam": {"apps": apps}}}}
    }
    (user_config_dir / "localconfig.vdf").write_text(
        vdf.dumps(localconfig, pretty=True), encoding="utf-8"
    )
    return steam_path


def test_build_launch_options_empty() -> None:
    """No env vars and no wrapper produce an empty string."""
    assert SteamLaunchOptionsService.build_launch_options({}) == ""


def test_build_launch_options_env_vars_only() -> None:
    """Env vars are joined and %command% is appended."""
    result = SteamLaunchOptionsService.build_launch_options(
        {"SDL_AUDIODRIVER": "alsa", "AUDIODEV": "hw:0,0"}
    )
    assert result == "SDL_AUDIODRIVER=alsa AUDIODEV=hw:0,0 %command%"


def test_build_launch_options_quotes_values() -> None:
    """Values with spaces or shell metacharacters are shell-quoted."""
    result = SteamLaunchOptionsService.build_launch_options({"MANGOHUD": "my config"})
    assert result == "MANGOHUD='my config' %command%"


def test_build_launch_options_wrapper_with_placeholder() -> None:
    """A wrapper already containing %command% is kept as-is."""
    result = SteamLaunchOptionsService.build_launch_options(
        {"VAR": "1"}, "gamescope -f -- %command%"
    )
    assert result == "VAR=1 gamescope -f -- %command%"


def test_build_launch_options_wrapper_without_placeholder() -> None:
    """%command% is appended to a wrapper that omits it."""
    result = SteamLaunchOptionsService.build_launch_options({}, "mangohud")
    assert result == f"mangohud {COMMAND_PLACEHOLDER}"


def test_parse_launch_options_empty() -> None:
    """An empty string yields no env vars and no wrapper."""
    assert SteamLaunchOptionsService.parse_launch_options("") == ({}, "")


def test_parse_launch_options_env_only_with_command() -> None:
    """Leading assignments are parsed; a bare %command% is not a wrapper."""
    env, wrapper = SteamLaunchOptionsService.parse_launch_options(
        "MANGOHUD=1 DXVK_HUD=fps %command%"
    )
    assert env == {"MANGOHUD": "1", "DXVK_HUD": "fps"}
    assert wrapper == ""


def test_parse_launch_options_wrapper_only() -> None:
    """A wrapper with no leading assignment is returned as the wrapper."""
    env, wrapper = SteamLaunchOptionsService.parse_launch_options(
        "gamescope -f -- %command%"
    )
    assert env == {}
    assert wrapper == "gamescope -f -- %command%"


def test_parse_launch_options_mixed() -> None:
    """Env assignments stop at the first non-assignment token (the wrapper)."""
    env, wrapper = SteamLaunchOptionsService.parse_launch_options(
        "SDL_AUDIODRIVER=alsa DXVK_HUD=fps gamescope -f -- %command%"
    )
    assert env == {"SDL_AUDIODRIVER": "alsa", "DXVK_HUD": "fps"}
    assert wrapper == "gamescope -f -- %command%"


def test_parse_launch_options_quoted_value() -> None:
    """Shell-quoted values are unquoted back to their raw content."""
    env, wrapper = SteamLaunchOptionsService.parse_launch_options(
        "MANGOHUD='my config' %command%"
    )
    assert env == {"MANGOHUD": "my config"}
    assert wrapper == ""


def test_parse_launch_options_malformed() -> None:
    """An unbalanced-quote string is ignored (empty result)."""
    assert SteamLaunchOptionsService.parse_launch_options("VAR='oops") == ({}, "")


def test_parse_launch_options_round_trip_with_build() -> None:
    """parse(build(...)) recovers the original env vars and wrapper."""
    env_in = {"MANGOHUD": "1", "DXVK_HUD": "fps"}
    built = SteamLaunchOptionsService.build_launch_options(
        env_in, "gamescope -f -- %command%"
    )
    env_out, wrapper_out = SteamLaunchOptionsService.parse_launch_options(built)
    assert env_out == env_in
    assert wrapper_out == "gamescope -f -- %command%"


def test_find_localconfig_most_recent_account(tmp_path: Path) -> None:
    """localconfig.vdf of the MostRecent account is located."""
    steam_path = _make_steam_dir(tmp_path)
    service = SteamLaunchOptionsService(APP_ID)
    result = service.find_localconfig(steam_path)
    assert result is not None
    assert result == (
        steam_path / "userdata" / str(ACCOUNT_ID) / "config" / "localconfig.vdf"
    )


def test_find_localconfig_fallback_without_loginusers(tmp_path: Path) -> None:
    """Without loginusers.vdf, the most recently modified localconfig is used."""
    steam_path = _make_steam_dir(tmp_path)
    (steam_path / "config" / "loginusers.vdf").unlink()
    service = SteamLaunchOptionsService(APP_ID)
    result = service.find_localconfig(steam_path)
    assert result is not None
    assert result.name == "localconfig.vdf"


def test_find_localconfig_missing_userdata(tmp_path: Path) -> None:
    """Missing userdata directory yields None."""
    service = SteamLaunchOptionsService(APP_ID)
    assert service.find_localconfig(tmp_path / "nowhere") is None


def test_read_launch_options_existing(tmp_path: Path) -> None:
    """Existing LaunchOptions value is returned."""
    steam_path = _make_steam_dir(tmp_path, "MANGOHUD=1 %command%")
    service = SteamLaunchOptionsService(APP_ID)
    assert service.read_launch_options(steam_path) == "MANGOHUD=1 %command%"


def test_read_launch_options_unset(tmp_path: Path) -> None:
    """Unset LaunchOptions returns an empty string (not None)."""
    steam_path = _make_steam_dir(tmp_path)
    service = SteamLaunchOptionsService(APP_ID)
    assert service.read_launch_options(steam_path) == ""


def test_read_launch_options_missing_file(tmp_path: Path) -> None:
    """Missing localconfig.vdf returns None."""
    service = SteamLaunchOptionsService(APP_ID)
    assert service.read_launch_options(tmp_path) is None


def test_write_launch_options_roundtrip(tmp_path: Path) -> None:
    """Written LaunchOptions can be read back and other keys are preserved."""
    steam_path = _make_steam_dir(tmp_path)
    service = SteamLaunchOptionsService(APP_ID)
    options = "SDL_AUDIODRIVER=alsa %command%"

    assert service.write_launch_options(steam_path, options) is True
    assert service.read_launch_options(steam_path) == options

    # Existing sibling keys must survive the rewrite
    localconfig = service.find_localconfig(steam_path)
    assert localconfig is not None
    data = vdf.loads(localconfig.read_text(encoding="utf-8"))
    app = data["UserLocalConfigStore"]["Software"]["Valve"]["Steam"]["apps"][APP_ID]
    assert app["playtime"] == "42"


def test_write_launch_options_creates_backup(tmp_path: Path) -> None:
    """A .dayzqt.bak backup is created next to localconfig.vdf."""
    steam_path = _make_steam_dir(tmp_path)
    service = SteamLaunchOptionsService(APP_ID)
    service.write_launch_options(steam_path, "VAR=1 %command%")
    localconfig = service.find_localconfig(steam_path)
    assert localconfig is not None
    assert localconfig.with_name("localconfig.vdf.dayzqt.bak").is_file()


def test_write_launch_options_empty_removes_entry(tmp_path: Path) -> None:
    """Writing an empty string removes the LaunchOptions entry."""
    steam_path = _make_steam_dir(tmp_path, "OLD=1 %command%")
    service = SteamLaunchOptionsService(APP_ID)

    assert service.write_launch_options(steam_path, "") is True
    assert service.read_launch_options(steam_path) == ""
    localconfig = service.find_localconfig(steam_path)
    assert localconfig is not None
    assert "LaunchOptions" not in localconfig.read_text(encoding="utf-8")


def test_write_launch_options_case_insensitive_sections(tmp_path: Path) -> None:
    """VDF sections with lowercase keys (as on some installs) are handled."""
    steam_path = _make_steam_dir(tmp_path)
    localconfig_path = (
        steam_path / "userdata" / str(ACCOUNT_ID) / "config" / "localconfig.vdf"
    )
    lowercase = {
        "UserLocalConfigStore": {
            "software": {
                "valve": {
                    "steam": {"apps": {APP_ID: {"launchoptions": "OLD %command%"}}}
                }
            }
        }
    }
    localconfig_path.write_text(vdf.dumps(lowercase, pretty=True), encoding="utf-8")

    service = SteamLaunchOptionsService(APP_ID)
    assert service.read_launch_options(steam_path) == "OLD %command%"
    assert service.write_launch_options(steam_path, "NEW=1 %command%") is True
    assert service.read_launch_options(steam_path) == "NEW=1 %command%"


def test_write_launch_options_missing_file(tmp_path: Path) -> None:
    """Writing fails gracefully when no localconfig.vdf exists."""
    service = SteamLaunchOptionsService(APP_ID)
    assert service.write_launch_options(tmp_path, "VAR=1 %command%") is False


# --- Remaining branch coverage ---


def test_build_launch_options_wrapper_with_placeholder_no_env() -> None:
    """Wrapper alone (with %command%) -> returned as-is."""
    result = SteamLaunchOptionsService.build_launch_options(
        {}, "gamescope -f -- %command%"
    )
    assert result == "gamescope -f -- %command%"


def test_build_launch_options_env_and_wrapper_with_placeholder() -> None:
    result = SteamLaunchOptionsService.build_launch_options(
        {"A": "1"}, "wrapper %command%"
    )
    assert result == "A=1 wrapper %command%"


def test_parse_launch_options_bare_command_first() -> None:
    """First token non-assignment -> whole string is the wrapper."""
    env, wrapper = SteamLaunchOptionsService.parse_launch_options(
        "gamescope -f -- %command%"
    )
    assert env == {}
    assert wrapper == "gamescope -f -- %command%"


def test_find_localconfig_account_missing_falls_back(tmp_path: Path) -> None:
    """MostRecent account dir absent -> glob fallback finds the file."""
    steam_path = _make_steam_dir(tmp_path)
    # Point MostRecent at a non-existent account id
    loginusers_path = steam_path / "config" / "loginusers.vdf"
    with open(loginusers_path, encoding="utf-8") as fh:
        loginusers = vdf.load(fh)
    loginusers["users"] = {
        "76561198000000099": {"AccountName": "ghost", "MostRecent": "1"}
    }
    loginusers_path.write_text(vdf.dumps(loginusers, pretty=True))
    service = SteamLaunchOptionsService(APP_ID)
    result = service.find_localconfig(steam_path)
    assert result is not None
    assert result.name == "localconfig.vdf"


def test_find_localconfig_no_candidates_returns_none(tmp_path: Path) -> None:
    steam_path = tmp_path / "Steam"
    (steam_path / "userdata").mkdir(parents=True)
    service = SteamLaunchOptionsService(APP_ID)
    assert service.find_localconfig(steam_path) is None


def test_read_launch_options_corrupt_vdf(tmp_path: Path) -> None:
    """Unparseable localconfig -> None."""
    steam_path = _make_steam_dir(tmp_path)
    lc = steam_path / "userdata" / str(ACCOUNT_ID) / "config" / "localconfig.vdf"
    lc.unlink()
    lc.mkdir()  # directory where a file is expected -> open() raises OSError
    service = SteamLaunchOptionsService(APP_ID)
    assert service.read_launch_options(steam_path) is None


def test_read_launch_options_no_app_section(tmp_path: Path) -> None:
    """Valid VDF without the app section -> empty string."""
    steam_path = _make_steam_dir(tmp_path)
    lc = steam_path / "userdata" / str(ACCOUNT_ID) / "config" / "localconfig.vdf"
    lc.write_text(vdf.dumps({"unrelated": {"x": "1"}}, pretty=True))
    service = SteamLaunchOptionsService(APP_ID)
    assert service.read_launch_options(steam_path) == ""


def test_write_launch_options_corrupt_vdf_returns_false(tmp_path: Path) -> None:
    steam_path = _make_steam_dir(tmp_path)
    lc = steam_path / "userdata" / str(ACCOUNT_ID) / "config" / "localconfig.vdf"
    lc.unlink()
    lc.mkdir()
    service = SteamLaunchOptionsService(APP_ID)
    assert service.write_launch_options(steam_path, "-mod=x") is False


def test_write_launch_options_mkstemp_failure(tmp_path: Path, mocker: Any) -> None:
    """OSError during atomic write -> False, no exception."""
    steam_path = _make_steam_dir(tmp_path, launch_options="old")
    service = SteamLaunchOptionsService(APP_ID)
    mocker.patch(
        "core.services.steam.steam_launch_options_service.tempfile.mkstemp",
        side_effect=OSError("no space"),
    )
    assert service.write_launch_options(steam_path, "-mod=x") is False


def test_write_launch_options_fdopen_failure_cleans_tmp(
    tmp_path: Path, mocker: Any
) -> None:
    """fdopen failure -> temp file unlinked, returns False."""
    steam_path = _make_steam_dir(tmp_path, launch_options="old")
    service = SteamLaunchOptionsService(APP_ID)
    real_mkstemp = __import__("tempfile").mkstemp
    created: list[str] = []

    def spy_mkstemp(*a: Any, **k: Any) -> tuple[int, str]:
        fd, name = real_mkstemp(*a, **k)
        created.append(name)
        return fd, name

    mocker.patch(
        "core.services.steam.steam_launch_options_service.tempfile.mkstemp",
        side_effect=spy_mkstemp,
    )
    mocker.patch(
        "core.services.steam.steam_launch_options_service.os.fdopen",
        side_effect=OSError("bad fd"),
    )
    assert service.write_launch_options(steam_path, "-mod=x") is False
    assert created and not Path(created[0]).exists()


def test_find_most_recent_account_no_loginusers(tmp_path: Path) -> None:
    """Missing loginusers.vdf -> _find_most_recent_account_id returns None."""
    steam_path = tmp_path / "Steam"
    (steam_path / "config").mkdir(parents=True)
    service = SteamLaunchOptionsService(APP_ID)
    assert service._find_most_recent_account_id(steam_path) is None


def test_find_most_recent_account_users_not_dict(tmp_path: Path) -> None:
    steam_path = tmp_path / "Steam"
    cfg = steam_path / "config"
    cfg.mkdir(parents=True)
    (cfg / "loginusers.vdf").write_text(vdf.dumps({"users": "not-a-dict"}))
    service = SteamLaunchOptionsService(APP_ID)
    assert service._find_most_recent_account_id(steam_path) is None


def test_find_most_recent_account_no_most_recent(tmp_path: Path) -> None:
    steam_path = tmp_path / "Steam"
    cfg = steam_path / "config"
    cfg.mkdir(parents=True)
    (cfg / "loginusers.vdf").write_text(
        vdf.dumps({"users": {"123": {"AccountName": "x", "MostRecent": "0"}}})
    )
    service = SteamLaunchOptionsService(APP_ID)
    assert service._find_most_recent_account_id(steam_path) is None


def test_find_most_recent_account_invalid_steamid(tmp_path: Path) -> None:
    steam_path = tmp_path / "Steam"
    cfg = steam_path / "config"
    cfg.mkdir(parents=True)
    (cfg / "loginusers.vdf").write_text(
        vdf.dumps({"users": {"not-a-number": {"MostRecent": "1"}}})
    )
    service = SteamLaunchOptionsService(APP_ID)
    assert service._find_most_recent_account_id(steam_path) is None


def test_navigate_to_app_missing_section_no_create() -> None:
    service = SteamLaunchOptionsService(APP_ID)
    assert service._navigate_to_app({}, create=False) is None


def test_navigate_to_app_non_dict_child_no_create() -> None:
    service = SteamLaunchOptionsService(APP_ID)
    data: dict[str, Any] = {"UserLocalConfigStore": "not-a-dict"}
    assert service._navigate_to_app(data, create=False) is None


def test_load_vdf_is_directory_returns_none(tmp_path: Path) -> None:
    assert SteamLaunchOptionsService._load_vdf(tmp_path) is None


def test_load_vdf_oserror_returns_none(tmp_path: Path) -> None:
    missing = tmp_path / "missing.vdf"
    assert SteamLaunchOptionsService._load_vdf(missing) is None


def test_build_launch_options_empty_value() -> None:
    """Empty env value -> KEY=\"\" form."""
    assert SteamLaunchOptionsService.build_launch_options({"A": ""}) == 'A="" %command%'


def test_parse_launch_options_quoted_empty() -> None:
    """KEY=\"\" normalizes to an empty string value."""
    env, _ = SteamLaunchOptionsService.parse_launch_options('A=""')
    assert env == {"A": ""}


def test_find_most_recent_account_non_dict_info(tmp_path: Path) -> None:
    """Non-dict user entry is skipped; MostRecent still found."""
    steam_path = tmp_path / "Steam"
    cfg = steam_path / "config"
    cfg.mkdir(parents=True)
    (cfg / "loginusers.vdf").write_text(
        vdf.dumps(
            {
                "users": {
                    "111": "garbage",
                    str(STEAM_ID64): {"MostRecent": "1"},
                }
            }
        )
    )
    service = SteamLaunchOptionsService(APP_ID)
    assert service._find_most_recent_account_id(steam_path) == ACCOUNT_ID


def test_navigate_to_app_create_builds_path() -> None:
    service = SteamLaunchOptionsService(APP_ID)
    data: dict[str, Any] = {}
    node = service._navigate_to_app(data, create=True)
    assert node == {}
    apps = data["UserLocalConfigStore"]["Software"]["Valve"]["Steam"]["apps"]
    assert apps[APP_ID] == {}


def test_navigate_to_app_create_replaces_non_dict() -> None:
    service = SteamLaunchOptionsService(APP_ID)
    data: dict[str, Any] = {"UserLocalConfigStore": "junk"}
    node = service._navigate_to_app(data, create=True)
    assert node is not None
    assert isinstance(data["UserLocalConfigStore"], dict)


def test_parse_launch_options_quoted_empty_normalized() -> None:
    """A='\\"\\"' -> inner quotes preserved by shlex -> normalized to ''."""
    env, _ = SteamLaunchOptionsService.parse_launch_options("A='\"\"'")
    assert env == {"A": ""}


def test_read_launch_options_unreadable_vdf(tmp_path: Path) -> None:
    """localconfig exists but unreadable -> _load_vdf None -> None."""
    steam_path = _make_steam_dir(tmp_path)
    lc = steam_path / "userdata" / str(ACCOUNT_ID) / "config" / "localconfig.vdf"
    lc.chmod(0o000)
    try:
        service = SteamLaunchOptionsService(APP_ID)
        assert service.read_launch_options(steam_path) is None
    finally:
        lc.chmod(0o644)


def test_write_launch_options_unreadable_vdf(tmp_path: Path) -> None:
    steam_path = _make_steam_dir(tmp_path, launch_options="old")
    lc = steam_path / "userdata" / str(ACCOUNT_ID) / "config" / "localconfig.vdf"
    lc.chmod(0o000)
    try:
        service = SteamLaunchOptionsService(APP_ID)
        assert service.write_launch_options(steam_path, "-mod=x") is False
    finally:
        lc.chmod(0o644)


def test_find_most_recent_unreadable_loginusers(tmp_path: Path) -> None:
    steam_path = _make_steam_dir(tmp_path)
    lu = steam_path / "config" / "loginusers.vdf"
    lu.chmod(0o000)
    try:
        service = SteamLaunchOptionsService(APP_ID)
        assert service._find_most_recent_account_id(steam_path) is None
    finally:
        lu.chmod(0o644)
