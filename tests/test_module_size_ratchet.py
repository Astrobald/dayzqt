"""Ratchet guard on production module sizes.

Any production module must stay at or below ``MAX_LINES``. Modules that
already exceeded the threshold when this guard was introduced are listed
in ``BASELINE`` with their current size, which acts as a ceiling: they may
shrink, never grow. Once a listed module drops to ``MAX_LINES`` or less its
entry must be removed.
"""

from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
PRODUCTION_ROOTS = ("core", "gui", "scripts")
MAX_LINES = 800

BASELINE = {
    "core/cli/commands/servers.py": 927,
    "core/services/infra/game_launch_service.py": 883,
    "core/services/infra/launch/launch_executor.py": 959,
    "core/services/mods/download/download_monitor_service.py": 807,
    "core/services/mods/hybrid_mod_metadata_provider.py": 891,
    "core/services/mods/required_ids_service.py": 944,
    "core/services/servers/a2s_query_orchestrator.py": 921,
    "core/services/servers/battlemetrics_server_source.py": 956,
    "core/services/servers/server_filter_service.py": 813,
    "core/services/servers/steam_api_server_source.py": 826,
    "gui/common/launch_progress_panel.py": 887,
    "gui/main/main_window.py": 1154,
    "gui/main/main_window_components/status_bar.py": 819,
    "gui/server_browser/server_mods_list_widget/main.py": 889,
    "gui/server_browser/services/favorites_manager.py": 926,
    "gui/theming/theme_manager.py": 820,
}


def _production_modules() -> dict[str, int]:
    """Return production Python modules mapped to their line count."""
    modules: dict[str, int] = {}
    for root_name in PRODUCTION_ROOTS:
        root = ROOT / root_name
        if not root.is_dir():
            continue
        for path in sorted(root.rglob("*.py")):
            if "__pycache__" in path.parts:
                continue
            rel = path.relative_to(ROOT).as_posix()
            modules[rel] = len(path.read_text(encoding="utf-8").splitlines())
    main_path = ROOT / "main.py"
    if main_path.is_file():
        modules["main.py"] = len(main_path.read_text(encoding="utf-8").splitlines())
    return modules


def test_new_modules_stay_under_line_limit() -> None:
    """Production modules outside the baseline must stay at or below 800 lines."""
    modules = _production_modules()
    offenders = [
        f"{rel}: {lines} lines"
        for rel, lines in sorted(modules.items())
        if lines > MAX_LINES and rel not in BASELINE
    ]
    assert not offenders, "split or list in BASELINE:\n" + "\n".join(offenders)


def test_baseline_modules_do_not_grow() -> None:
    """Listed modules may shrink but must not exceed their recorded ceiling."""
    modules = _production_modules()
    offenders = [
        f"{rel}: {modules.get(rel, 0)} > {ceiling}"
        for rel, ceiling in sorted(BASELINE.items())
        if modules.get(rel, 0) > ceiling
    ]
    assert not offenders, "reduce below baseline:\n" + "\n".join(offenders)


def test_baseline_entries_are_still_needed() -> None:
    """Baseline entries must exist and still exceed the threshold."""
    modules = _production_modules()
    stale = [
        rel
        for rel in sorted(BASELINE)
        if rel not in modules or modules[rel] <= MAX_LINES
    ]
    assert not stale, "remove stale BASELINE entries:\n" + "\n".join(stale)
