# Changelog

All notable changes to DayZQt are documented here.

## [Unreleased]

### Fixed

### Added

### Changed

### Removed

## [0.1.0b2] - 2026-12-04

A maintenance release focused on robustness: it fixes a series of edge cases
found during a full code audit. No new features, but the launcher is more
reliable in everyday use.

### Fixed

- BattleMetrics API keys that contain a dot (`.`) are now accepted in
  Settings. The settings page and the API client now share the same
  validation, so a valid key is no longer rejected.
- Steam now launches correctly on macOS when it is installed outside
  `/Applications` (the launcher used to fail with an "absolute path"
  error).
- A server that sends a malformed text rule (for example an empty
  `language` or `timeLeft`) no longer loses its whole mod list and is no
  longer mistaken for a vanilla server.
- Servers no longer stay blocked forever after repeated query failures;
  they are retried after a cooldown instead of being ignored.
- Adding a favorite no longer fails when an existing favorite has no
  name.
- A slow metadata request no longer breaks a concurrent request for the
  same mod (the shared request is protected).
- Symlink safety checks now reject paths that merely share a name prefix
  (e.g. `/home/user2` vs `/home/user`) instead of accepting them.
- Geolocation statistics are now updated safely across threads.

### Changed

- API key validation is unified between Settings and the BattleMetrics
  client (single source of truth for the allowed characters).
- Internal cache keys and dead code were cleaned up for consistency.
- Development tooling: pre-commit hooks (black, ruff), a version-sync
  guard across packaging files, and requirements files generated via
  `make requirements`.

### Removed

- Orphaned audit markers and references in comments and docstrings (the
  refactoring history is not kept).

## [0.1.0b1] - 2026-12-04

First public beta of the DayZQt launcher.

### Added

- Server browser with real-time filtering and sorting
- Workshop mod management with sequential downloads and progress
- Five UI themes plus user-defined JSON themes
- Full internationalization (en, fr, es, pt, de, ru, ja, zh, ar)
- Encrypted credential storage via system keyring
- GeoIP-based server distance display
- Native packages for Arch Linux, Debian/Ubuntu and Fedora
- Flatpak manifest and MSI installer

### Changed

- Unified SQLite cache for server data

### Fixed

- Initial release
