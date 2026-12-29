"""Unit tests for build_server_tooltip."""

from __future__ import annotations

from gui.server_browser.view.server_tooltip import build_server_tooltip


def test_full_a2s_server_tooltip() -> None:
    server = {
        "name": "Test Server",
        "ip": "1.2.3.4",
        "port": 2302,
        "portQuery": 2303,
        "status": "online",
        "map": "chernarusplus",
        "perspective": "3PP",
        "players": 12,
        "maxPlayers": 50,
        "ping": 45,
        "country": "France",
        "password": True,
        "vac": True,
        "version": "1.30",
        "environment": "l",
        "mods": ["@cf", "@weapons"],
        "keywords": "battleye,no3rd,lqs5,etm3.0,entm4.0,16:30",
    }
    tooltip = build_server_tooltip(server)

    assert "<b>Test Server</b>" in tooltip
    assert "\U0001f512" in tooltip
    assert "Status" in tooltip and "Online" in tooltip
    assert "Chernarusplus (3PP)" in tooltip
    assert "12/50" in tooltip
    assert "45 ms" in tooltip
    assert "1.2.3.4:2302" in tooltip
    assert "1.2.3.4:2303" in tooltip
    assert "France" in tooltip
    assert "Password" in tooltip and "Yes" in tooltip
    assert "VAC" in tooltip and "Secure" in tooltip
    assert "1.30" in tooltip
    assert "Linux" in tooltip
    assert "2 mods" in tooltip
    assert "Queue" in tooltip and "5 waiting" in tooltip
    assert "BattlEye" in tooltip and "Protected" in tooltip
    assert "Game time" in tooltip and "16:30" in tooltip
    assert "3.0x day" in tooltip and "4.0x night" in tooltip


def test_minimal_server_tooltip() -> None:
    tooltip = build_server_tooltip({"name": "Bare"})
    assert "<b>Bare</b>" in tooltip
    assert "Status" not in tooltip
    assert "Map" not in tooltip


def test_empty_server_tooltip() -> None:
    tooltip = build_server_tooltip({})
    assert "Unknown Server" in tooltip


def test_offline_ping_shows_offline() -> None:
    tooltip = build_server_tooltip({"name": "X", "ping": 9999})
    assert "Offline" in tooltip
    assert "9999" not in tooltip


def test_password_false_shows_no() -> None:
    tooltip = build_server_tooltip({"name": "X", "password": False})
    assert "Password" in tooltip and "No" in tooltip
    assert "\U0001f512" not in tooltip


def test_vac_false_shows_insecure() -> None:
    tooltip = build_server_tooltip({"name": "X", "vac": False})
    assert "Insecure" in tooltip


def test_vanilla_mods() -> None:
    tooltip = build_server_tooltip({"name": "X", "mods": []})
    assert "Vanilla" in tooltip


def test_unknown_mods_omitted() -> None:
    tooltip = build_server_tooltip({"name": "X"})
    assert "Mods" not in tooltip


def test_protocol_tags_absent() -> None:
    tooltip = build_server_tooltip({"name": "X", "keywords": "custom-tag"})
    assert "Queue" not in tooltip
    assert "BattlEye" not in tooltip
    assert "Game time" not in tooltip
    assert "Time accel" not in tooltip


def test_zero_queue_hidden() -> None:
    tooltip = build_server_tooltip({"name": "X", "keywords": "lqs0"})
    assert "Queue" not in tooltip


def test_queue_shown_when_positive() -> None:
    tooltip = build_server_tooltip({"name": "X", "keywords": "lqs17"})
    assert "17 waiting" in tooltip


def test_perspective_from_no3rd_tag() -> None:
    tooltip = build_server_tooltip(
        {"name": "X", "map": "chernarus", "keywords": "no3rd", "version": "1.24"}
    )
    assert "(1PP)" in tooltip


def test_perspective_inverted_no3rd_130() -> None:
    tooltip = build_server_tooltip(
        {"name": "X", "map": "chernarus", "keywords": "no3rd", "version": "1.30"}
    )
    assert "(3PP)" in tooltip


def test_html_escaping() -> None:
    tooltip = build_server_tooltip({"name": "<script>alert(1)</script>"})
    assert "<script>" not in tooltip
    assert "&lt;script&gt;" in tooltip


def test_offline_status() -> None:
    tooltip = build_server_tooltip({"name": "X", "status": "offline"})
    assert "Offline" in tooltip


def test_same_query_port_not_duplicated() -> None:
    tooltip = build_server_tooltip(
        {"name": "X", "ip": "1.2.3.4", "port": 2302, "portQuery": 2302}
    )
    assert tooltip.count("1.2.3.4:2302") == 1


def test_missing_query_port_uses_game_port_only() -> None:
    tooltip = build_server_tooltip({"name": "X", "ip": "1.2.3.4", "port": 2302})
    assert "1.2.3.4:2302" in tooltip
    assert "Query" not in tooltip


def test_unknown_status_shows_unknown() -> None:
    tooltip = build_server_tooltip({"name": "S", "status": "weird"})
    assert "Unknown" in tooltip


def test_keywords_with_empty_tags_ignored() -> None:
    """Empty keyword segments are skipped (line 146)."""
    tooltip = build_server_tooltip({"name": "S", "keywords": " ,, ,battleye"})
    assert "BattlEye" in tooltip


def test_no_third_person_tags_returns_none_perspective() -> None:
    """Keywords without no3rd/3rd tags yield no perspective (line 189)."""
    tooltip = build_server_tooltip(
        {"name": "S", "map": "namalsk", "keywords": "battleye,lqs5"}
    )
    assert "Namalsk" in tooltip
    assert "3PP" not in tooltip and "1PP" not in tooltip
