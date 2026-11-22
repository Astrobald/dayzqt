"""Tests for GameEnvironmentBuilder custom variable validation (C4 regression)."""

from core.utils.game_environment_builder import GameEnvironmentBuilder


def test_add_custom_vars_accepts_safe_variables() -> None:
    """Safe custom variables are added and survive build()."""
    builder = GameEnvironmentBuilder()
    builder.add_custom_vars("DXVK_ASYNC=1 MANGOHUD=1")
    env = builder.build()
    assert env["DXVK_ASYNC"] == "1"
    assert env["MANGOHUD"] == "1"


def test_add_custom_vars_rejects_dangerous_characters() -> None:
    """C4 regression: values containing dangerous characters are rejected."""
    dangerous_values = [
        "EVIL=a;rm",
        "EVIL=a&b",
        "EVIL=a|b",
        "EVIL=`id`",
        "EVIL=$(id)",
        "EVIL=${HOME}",
        "EVIL=../etc",
    ]
    for pair in dangerous_values:
        builder = GameEnvironmentBuilder()
        builder.add_custom_vars(pair)
        assert "EVIL" not in builder.build(), f"{pair} must be rejected"


def test_add_custom_vars_mixed_safe_and_dangerous() -> None:
    """Only the dangerous variable is skipped, safe ones are kept."""
    builder = GameEnvironmentBuilder()
    builder.add_custom_vars("SAFE=1 EVIL=$(id) OTHER=ok")
    env = builder.build()
    assert env["SAFE"] == "1"
    assert env["OTHER"] == "ok"
    assert "EVIL" not in env


def test_add_custom_vars_strips_quotes() -> None:
    """Surrounding quotes are stripped from values."""
    builder = GameEnvironmentBuilder()
    builder.add_custom_vars('VAR="value"')
    assert builder.build()["VAR"] == "value"


def test_add_custom_vars_preserves_quoted_spaces() -> None:
    """M3 regression: shlex keeps spaces inside a quoted value."""
    builder = GameEnvironmentBuilder()
    builder.add_custom_vars('A=1 MANGOHUD_CONFIG="fps, frametime" B=2')
    env = builder.build()
    assert env["A"] == "1"
    assert env["MANGOHUD_CONFIG"] == "fps, frametime"
    assert env["B"] == "2"


def test_add_custom_vars_ignores_unclosed_quotes() -> None:
    """A malformed (unbalanced-quote) string is ignored without raising."""
    builder = GameEnvironmentBuilder()
    builder.add_custom_vars('VAR="unterminated')
    assert builder.build() == {}


def test_from_preferences_applies_preset() -> None:
    """from_preferences applies the audio preset."""
    prefs = {
        "audio_preset": "pipewire",
        "pipewire_low_latency": True,
        "pipewire_quantum": 512,
    }
    env = GameEnvironmentBuilder.from_preferences(prefs).build()
    assert env == {"SDL_AUDIODRIVER": "pipewire"}


def test_alsa_preset_sets_sdl_driver() -> None:
    """Preset 'alsa' sets SDL_AUDIODRIVER."""
    env = GameEnvironmentBuilder().apply_preset("alsa").build()
    assert env == {"SDL_AUDIODRIVER": "alsa"}


def test_pulseaudio_preset_sets_sdl_driver() -> None:
    """Preset 'pulseaudio' sets SDL_AUDIODRIVER."""
    env = GameEnvironmentBuilder().apply_preset("pulseaudio").build()
    assert env == {"SDL_AUDIODRIVER": "pulseaudio"}


def test_pipewire_preset_sets_sdl_driver() -> None:
    """Preset 'pipewire' sets SDL_AUDIODRIVER."""
    env = GameEnvironmentBuilder().apply_preset("pipewire").build()
    assert env == {"SDL_AUDIODRIVER": "pipewire"}


def test_unknown_preset_emits_nothing() -> None:
    """An unknown preset (e.g. 'jack') does not emit any variable."""
    env = GameEnvironmentBuilder().apply_preset("jack").build()
    assert env == {}


def test_set_pulse_latency_positive() -> None:
    """set_pulse_latency with positive value sets PULSE_LATENCY_MSEC."""
    builder = GameEnvironmentBuilder()
    result = builder.set_pulse_latency(100)
    assert result is builder
    assert builder.build() == {"PULSE_LATENCY_MSEC": "100"}


def test_set_pulse_latency_zero_does_nothing() -> None:
    """set_pulse_latency with zero does not set the variable."""
    builder = GameEnvironmentBuilder()
    builder.set_pulse_latency(0)
    assert builder.build() == {}


def test_disable_steam_overlay() -> None:
    """disable_steam_overlay sets LD_PRELOAD to empty string."""
    builder = GameEnvironmentBuilder()
    builder.disable_steam_overlay()
    assert builder.build() == {"LD_PRELOAD": ""}


def test_add_custom_vars_empty_string_returns_self() -> None:
    """add_custom_vars with empty string returns self without changes."""
    builder = GameEnvironmentBuilder()
    result = builder.add_custom_vars("")
    assert result is builder
    assert builder.build() == {}


def test_add_custom_vars_empty_quoted_value_normalized() -> None:
    """Literal empty-quoted values ('""' or '') are normalized to empty string."""
    builder = GameEnvironmentBuilder()
    builder.add_custom_vars("VAR='\"\"'")
    env = builder.build()
    assert env["VAR"] == ""


def test_set_var_whitelisted() -> None:
    """set_var with whitelisted key sets the variable."""
    builder = GameEnvironmentBuilder()
    builder.set_var("SDL_AUDIODRIVER", "alsa")
    assert builder.build() == {"SDL_AUDIODRIVER": "alsa"}


def test_set_var_non_whitelisted_logs_warning() -> None:
    """set_var with non-whitelisted key logs warning and skips."""
    builder = GameEnvironmentBuilder()
    builder.set_var("MALICIOUS_VAR", "value")
    assert builder.build() == {}


def test_set_var_strips_trailing_quotes() -> None:
    """set_var strips trailing quotes from value."""
    builder = GameEnvironmentBuilder()
    builder.set_var("SDL_AUDIODRIVER", 'alsa"')
    assert builder.build() == {"SDL_AUDIODRIVER": "alsa"}


def test_remove_var_existing() -> None:
    """remove_var removes an existing variable."""
    builder = GameEnvironmentBuilder()
    builder.set_var("SDL_AUDIODRIVER", "alsa")
    builder.remove_var("SDL_AUDIODRIVER")
    assert builder.build() == {}


def test_remove_var_non_existing() -> None:
    """remove_var on non-existent key just returns self."""
    builder = GameEnvironmentBuilder()
    result = builder.remove_var("NON_EXISTENT")
    assert result is builder


def test_build_skips_non_allowed_variable() -> None:
    """build() skips variables not in allowlist or custom vars."""
    builder = GameEnvironmentBuilder()
    builder.environment["MALICIOUS"] = "value"
    env = builder.build()
    assert "MALICIOUS" not in env


def test_build_for_display() -> None:
    """build_for_display returns space-separated quoted KEY=VALUE pairs."""
    builder = GameEnvironmentBuilder()
    builder.add_custom_vars("DXVK_ASYNC=1 MANGOHUD_CONFIG=fps")
    result = builder.build_for_display()
    assert "DXVK_ASYNC=1" in result
    assert "MANGOHUD_CONFIG=fps" in result


def test_get_supported_presets() -> None:
    """get_supported_presets returns the list of preset identifiers."""
    builder = GameEnvironmentBuilder()
    presets = builder.get_supported_presets()
    assert presets == ["alsa", "pulseaudio", "pipewire"]


def test_validate_environment_safe() -> None:
    """validate_environment returns True for safe environment."""
    assert GameEnvironmentBuilder.validate_environment({"DXVK_ASYNC": "1"}) is True


def test_validate_environment_empty() -> None:
    """validate_environment returns True for empty dict."""
    assert GameEnvironmentBuilder.validate_environment({}) is True


def test_validate_environment_dangerous_value() -> None:
    """validate_environment returns False for dangerous value."""
    assert GameEnvironmentBuilder.validate_environment({"VAR": "a;b"}) is False


def test_validate_environment_dangerous_key() -> None:
    """validate_environment returns False for non-alphanumeric key."""
    assert GameEnvironmentBuilder.validate_environment({"EV;IL": "safe"}) is False


def test_validate_environment_dollar_substitution() -> None:
    """validate_environment detects $() dangerous pattern."""
    assert GameEnvironmentBuilder.validate_environment({"VAR": "$(id)"}) is False


def test_validate_environment_brace_expansion() -> None:
    """validate_environment detects ${} dangerous pattern."""
    assert GameEnvironmentBuilder.validate_environment({"VAR": "${HOME}"}) is False


def test_from_preferences_with_all_audio_settings() -> None:
    """from_preferences applies preset, latency, overlay, and custom settings."""
    prefs = {
        "audio_preset": "alsa",
        "enable_pulse_latency": True,
        "audio_latency_ms": 100,
        "disable_steam_overlay": True,
        "custom_env_vars": "DXVK_ASYNC=1",
    }
    env = GameEnvironmentBuilder.from_preferences(prefs).build()
    assert env["SDL_AUDIODRIVER"] == "alsa"
    assert env["PULSE_LATENCY_MSEC"] == "100"
    assert env["LD_PRELOAD"] == ""
    assert env["DXVK_ASYNC"] == "1"


def test_add_custom_vars_rejects_invalid_keys() -> None:
    """Keys that are not valid env var names are rejected at insertion."""
    builder = GameEnvironmentBuilder()
    builder.add_custom_vars("VALID=1 'BAD KEY'=2 1BAD=3 EV;IL=4")
    env = builder.build()
    assert env["VALID"] == "1"
    assert "BAD KEY" not in env
    assert "1BAD" not in env
    assert "EV;IL" not in env


def test_build_skips_unsafe_standard_value() -> None:
    """build() filters entries failing validate_environment (defense in depth)."""
    builder = GameEnvironmentBuilder()
    builder.environment["AUDIODEV"] = "hw:0,0;rm -rf /"
    builder.environment["SDL_AUDIODRIVER"] = "alsa"
    env = builder.build()
    assert "AUDIODEV" not in env
    assert env["SDL_AUDIODRIVER"] == "alsa"
