# Windows installer

`install_windows.py` bootstraps DayZQt on Windows: it checks the Python
version, installs the runtime dependencies with pip, and runs a post-install
smoke test. It installs dependencies into the current interpreter and does not
install the project itself.

## Usage

From the repository root, with Python 3.12+ on PATH:

```bash
python scripts/install_windows/install_windows.py
```

Exit code is `0` on success and `1` on failure. See `[WINDOWS.md](../../WINDOWS.md)` for the full
Windows setup.

## What it does

1. **Check Python version** — requires 3.12+.
2. **Install dependencies** — upgrades pip, then installs each requirement with
   its own pip call (aborting on the first failure):
   `requests>=2.32.0`, `urllib3>=2.2.3`, `PyQt6>=6.5.0`, `pyqt6-sip>=13.6.0`,
   `qasync>=0.27.0`, `vdf>=3.4`, `psutil>=5.9.0`, `aiohttp>=3.8.0`,
   `aiofiles>=23.0.0`, `cryptography>=48.0.0`, `keyring>=25.0.0`,
   `maxminddb>=2.6.0`.
3. **Shortcuts** — `create_desktop_shortcut()` and `create_start_menu_entry()`
   are currently stubs: they log a warning that the `winshell` package is
   required and print manual instructions. They do not create shortcuts, and
   the script does not install `winshell`.
4. **Test installation** — verifies the modules are importable (`aiohttp`,
   `aiofiles`, `psutil`, `PyQt6`, `requests`, `vdf`, `cryptography`,
   `keyring`, `maxminddb`) and calls `set_process_name("dayz-test")`.

## Notes / caveats

- Dependencies go into the active interpreter; no virtualenv is created or
  activated. Use a venv if you want isolation.
- It does not install the project or its entry point. After it, install the
  project (e.g. `pip install -e .`) and run `python -m main`.
- Shortcut creation is not implemented; install `winshell` and extend the two
  stub functions if you need desktop/Start Menu entries.
- Prefer `[WINDOWS.md](../../WINDOWS.md)` for the full Windows setup.