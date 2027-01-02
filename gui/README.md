# gui — Presentation layer (Qt)

PyQt6 UI and presentation logic. `gui` depends on `core` only
(`gui` → `core`); `core` must never import `gui` or Qt. This direction is
enforced by tests (`test_architecture_taxonomy.py`,
`test_no_qt_dependency.py`, `test_core_is_theme_free.py`).

## Wiring / entry points

- `gui/composition_root.py` — `create_application_context()`: builds the core
  context, then registers GUI-specific services (theme, bridge, shutdown) on
  top. Single source of truth for GUI wiring.
- `gui/colored_logging.py` — logging setup.

## Structure by responsibility

- `common/` — reusable widgets/dialogs/workers: `base_dialog`,
  `base_settings_page`, `log_buffer`, `launch_coordinator` /
  `launch_progress_panel`, `mod_info_manager`, `gui_bridge_service`,
  `workers`/`background_tasks`, input validators, toasts, etc.
- `main/` — application shell, dialogs and settings: `main_window`,
  `settings_window`, dialogs (`about`, `first_run`, `diagnostic_report`,
  `cleanup_unused_mods`), `main_window_components`/`operations`/`settings`,
  `system_menu`, window geometry/resize.
- `server_browser/` — server browser: controller/services/data manager, table
  model/widgets (in `view/`), filters, panels (in `view/panels/`),
  components, selected-server handling, display formatter,
  `theme_color_manager`.
- `theme/` — `theme_registry`, `palette_engine`/`palette_factory`,
  `stylesheet_builder`, `system_theme_detector`, `kde_palette_provider`,
  `colors`. Themes are JSON data (`resources/themes/` or the user theme dir).
- `theming/` — `theme_manager`, `system_theme_monitor`, `font_utils`.
- `resources/` — icons, images, stylesheets and themes (see
  [`resources/README.md`](resources/README.md)).
- `vendor/` — vendored third-party libraries and licenses (see
  [`vendor/README.md`](vendor/README.md)).

## Rules

- `gui` may import `core` and PyQt6; `core` must not import `gui`/Qt.
- Keep user-facing strings via `_()`/`ngettext()` at runtime only, with intact
  placeholders; see [`core/i18n/README.md`](../core/i18n/README.md).
- Themes are data-driven JSON; do not hardcode palettes in stylesheets.
- Tests mirror this layer under `tests/gui`; the taxonomy guard lives in
  `tests/test_architecture_taxonomy.py`.
- Cross-refs: [`resources/README.md`](resources/README.md),
  [`vendor/README.md`](vendor/README.md), [`../core/README.md`](../core/README.md),
  and the root [`README.md`](README.md).