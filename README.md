# DayZQt

An open-source launcher for DayZ with server browser, mod management, and Qt-based GUI.

![DayZQt screenshot](docs/resources/images/dayzqt_main.png)

## Features

- DayZ server browser with ping, player count, map, rules and server details (A2S queries)
- Server filters: map, password, VAC, mods, country, favorites-only, free-text search
- Multiple server sources (Steam API, BattleMetrics, DZSA) with offline cache and auto-refresh
- Direct connect by `IP:Port` (with optional A2S query port)
- Favorite servers with priority sorting and mod-requirement tracking
- Mod management via Steam Workshop: install, update, delete, repair, unused-mod cleanup
- Game launch flow with prerequisite checks, mod preparation and launch progress panel
- Steam integration: game launch, process monitoring, Launch Options import
- Geolocation: distance to server, country detection, country estimates
- Customizable themes (JSON theme files, Native/Light/Dark built-ins)
- Translations: English, French, Spanish, Portuguese, German, Russian, Japanese, Chinese, Arabic
- Diagnostic report export for troubleshooting
- Cross-platform: Linux, Windows, macOS

## Requirements

- Python 3.12+
- PyQt6 (GUI frontend only — optional, see Installation)
- Steam client (for mod management and server query)

## Installation

For the graphical interface, install the package with the `qt` extra:

```bash
git clone https://github.com/Astrobald/dayzqt.git
cd dayzqt
pip install -e ".[qt]"
python main.py
```

For a headless/CLI-only install, the core dependencies suffice
(`pip install -r requirements.txt` or `pip install dayzqt`); `dayzqt` then
falls back to the command-line interface automatically.

See [`scripts/install_windows/install_windows.py`](scripts/install_windows/install_windows.py) and [`WINDOWS.md`](WINDOWS.md) for Windows-specific instructions.

## Command line

DayZQt also ships a GUI-free CLI covering server browsing, favorites, mod
management, Steam integration, game launch and preferences — usable without
PyQt6 (`dayzqt --frontend cli`, or `python main_cli.py` from the sources):

```bash
dayzqt servers list --filter map=Chernarus --filter min_players=20
dayzqt mods subscribe 1564026768
dayzqt launch 1.2.3.4:2302
```

See [`core/cli/README.md`](core/cli/README.md) for the full command reference.

### Arch Linux (PKGBUILD)

On Arch-based systems, build and install the package directly from the sources with `makepkg`:

```bash
git clone https://github.com/Astrobald/dayzqt.git
cd dayzqt/packaging/arch
makepkg -s
sudo pacman -U dayzqt-*.pkg.tar.zst
```

## Development

Requires Python 3.12+ and a virtual environment:

```bash
python3 -m venv .venv
source .venv/bin/activate  # Windows: .venv\Scripts\activate
pip install -e .[dev]
python main.py
```

### Project layout

- `core/` — services, controllers, interfaces, configuration and i18n catalogs
- `core/cli/` — GUI-free command-line interface
- `gui/` — PyQt6 widgets, theming and resources
- `tests/` — pytest suite
- `scripts/` — maintenance, packaging and audit helpers
- `docs/` — supplemental documentation (CI/tooling notes)

Common tasks are driven by the `Makefile`: `make dev-install` sets up an editable install with dev dependencies, `make run` launches the application, `make quality` runs the full check suite (black, mypy --strict, flake8, pyright, ruff, pylint), and `make test` / `make coverage` run the pytest suite (parallel, HTML coverage report). Maintenance targets cover i18n catalogs (`make i18n`, `make i18n-status`), generated docs (`make update-maps`, `make update-version`) and packaging (`make pkg-local`, `make pkgbuild`, `make rpm`, `make deb`) — run `make help` for the complete list.

See [`AGENTS.md`](AGENTS.md) for contributor guidelines and [`packaging/README.md`](packaging/README.md) for packaging details.
See also the [`docs/`](docs/) directory for supplemental documentation.

## Credits

This project builds upon the work of:

- Bohemia Interactive — [DayZ](https://www.bohemia.net/dayz) game and APIs
- [DayZQuery](https://github.com/Yepoleb/dayzquery) — Legacy DayZ server query library
- [DayZ SALauncher](https://dayzsalauncher.com/) — Server browser and mod management reference for Windows (API)
- [DB-IP](https://db-ip.com/db/lite.php) — Free IP geolocation database (dbip-country-lite)
- [DZTUI](https://github.com/aclist/dztui) — DayZ server browser with GUI for Linux (A2S implementation reference)
- [python-a2s](https://github.com/Yepoleb/python-a2s) — Python A2S protocol implementation
- [Steam Web API](https://steamcommunity.com/dev/apikey) — Steam server data and mod metadata

## License

GPL-3.0-or-later. Third-party libraries are licensed respectively in `gui/vendor/licenses/`.

---

*Parts of this project were developed with AI coding assistance. The code is fully tested and type-checked.*
