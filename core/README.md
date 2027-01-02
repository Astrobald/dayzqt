# core — Business layer

Framework-independent domain and business logic. `core` must not import the GUI
layer (`gui.*`) or any Qt toolkit (PyQt6/PySide6); it is consumed by the GUI and
the CLI through the composition root. This direction is enforced by tests
(`test_architecture_taxonomy.py`, `test_no_qt_dependency.py`).

## Wiring / entry points

- `core/composition_root.py` — `create_application_context()`: wires the core
  services into an `ApplicationContext` (lazy resolution, critical services
  eager). Single source of truth for non-GUI wiring.
- `core/application_context.py` — `ApplicationContext` service registry.
- `core/async_runtime.py` — shared `AsyncRuntime` sidecar for async work.

## Structure by responsibility

- `config/` — `AppConfig` (user data/cache/state/runtime dirs, preference
  cache), `platform_paths` (XDG path resolution), `config_validator` and
  `default_config`.
- `controllers/` — `launcher_controller`, `mod_management_controller` (with
  facade), `preferences_controller`, `mod_services_context`.
- `constants/` — `map_filter_constants`, `acf_constants`, `env_vars`.
- `data/` — `country_coordinates.json`.
- `cli/` — command-line frontend over the same services, no Qt (see
  [`cli/README.md`](cli/README.md)).
- `i18n/` — gettext catalogs, `_()`/`ngettext()`, setup (see
  [`i18n/README.md`](i18n/README.md)).
- `interfaces/` — protocols/interfaces (server, mod, mod management, Steam,
  download, geolocation, infrastructure) implemented by services.
- `services/` — business services:
  - `servers/` — browsing, sources (Steam/BattleMetrics/DZSA), A2S queries,
    parsing, orchestration and caching (see [`servers/README.md`](services/servers/README.md)).
  - `mods/` — download/install/update/validate/repair, ACF handling, conflict
    and dependency resolution, file system, cache.
  - `steam/` — integration, executable discovery, launch validation/options,
    ownership, path resolution, launch log watcher.
  - `network/` — async HTTP/UDP clients.
  - `geolocation/` — country resolution and MaxMind download/service.
  - `cache/` — SQLite cache (servers/mods) and size management.
  - `infra/` — `config_manager`, `secure_config_storage`,
    `external_link_service`, `game_launch_service`, `launch/`.
  - `map_filter_service.py`, `mod_filter_service.py`,
    `path_auto_detector.py`, `shutdown_service.py`,
    `base_async_service.py` — shared/filter/launch/shutdown/async base.
- `types/` — shared dataclasses/models (server, filters, mod statuses/progress/
  results, A2S data, repair reports).
- `utils/` — helpers such as `process_name`, `vdf_parser`, `launch_options`,
  `dayz_log_analyzer`/`dayz_log_cleaner`, `maxmind_lookup`,
  `display_detection`, `retry`, `cancellation`, `safe_logging`.

## Rules

- Keep domain logic here, not in `gui/`; depend on `interfaces/` and implement
  in `services/` (dependency inversion).
- No `gui.*` or Qt imports in `core`.
- Cross-refs: [`cli/README.md`](cli/README.md), [`i18n/README.md`](i18n/README.md),
  [`services/servers/README.md`](services/servers/README.md), and the root
  [`README.md`](README.md).