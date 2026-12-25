# scripts

Utility scripts shipped with DayZQt. Each subdirectory groups scripts by domain;
top-level files are standalone utilities invoked by the Makefile or CI.

## Top-level

- `quality_gates_baseline.txt` — baseline used by the quality gates.

## Subdirectories

- `ci-local/` — reproduce CI package builds locally (AppImage, RPM, DEB, Arch).
  See [`ci-local/README.md`](ci-local/README.md).
- `install_windows/` — Windows installation helper.
- `check_version/` — verifies version consistency across packaging files.
- `platform_checks/` — platform-specific smoke tests (Windows, macOS).
- `full_log/` — helpers to capture a full run log (and aliases).
- `i18n/` — internationalization tooling: compile `.mo`, status report,
  prune obsolete entries, import/export catalogs. See `make i18n`.
- `list_maps/` — fetch the list of maps from all supported APIs.
- `update_version/` — bump the project version across all files.
- `audit/` — launch visible CLI agent audit sessions via `cli_audit.sh` and the `CLI_SKILL` environment variable. See [`audit/README.md`](audit/README.md).
