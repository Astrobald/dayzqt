# Platform checks

Manual, per-platform smoke scripts that verify DayZQt runtime behavior on
Windows and macOS. They are standalone scripts (not part of the default pytest
suite, whose `testpaths` is `tests`), meant to be run on the target OS before
or after a change.

## Files

- `test_windows_compatibility.py` — Windows checks.
- `test_macos_compatibility.py` — macOS checks, including a macOS-specific case.

Both expose `test_*` functions and an async `main()` runner invoked via
`if __name__ == "__main__"`, so they can also be collected by pytest if pointed
at explicitly, but the intended usage is a direct run.

## Running

From the repository root, with the project dependencies installed (so `core`
and `gui` are importable), e.g. `pip install -e ".[qt]"` plus any platform
extra:

```bash
# Windows
python scripts/platform_checks/test_windows_compatibility.py

# macOS
python scripts/platform_checks/test_macos_compatibility.py
```

Each script requires its own platform: it logs `sys.platform`/`os.name` and
fails the platform check if it does not match (`win` / `darwin`).

## What they check

Both scripts run a fixed list of checks and print a PASS/FAIL summary with an
exit code (`0` when all pass, `1` otherwise):

- **Platform Detection** — logs the platform and calls
  `core.utils.process_name.set_process_name()`; returns `False` on a platform
  mismatch.
- **Dependencies** — imports `PyQt6.QtWidgets`, `requests`, `aiohttp`, `psutil`.
- **Steam Integration** — async; uses the platform-specific
  `SteamExecutableFinder` (`steam_executable_finder.py` on Windows,
  `steam_executable_finder_macos.py` on macOS) to locate the Steam executable
  and check whether Steam is running. Steam not being installed/running is a
  warning, not a failure.
- **GUI Imports** — imports `gui.common.log_buffer.LogBuffer` and instantiates
  it without creating a `QApplication`.
- **File Paths** — checks `os.path.join` and platform-specific expansion
  (`%ProgramFiles%` on Windows, `~` on macOS).
- **macOS-Specific** (macOS only) — checks that the `Foundation`/`AppKit`
  frameworks are available via `importlib.util.find_spec` and sets
  `__CF_PROCESS_IDENTIFIER`.

These are best-effort smoke checks, not an exhaustive test suite; they do not
launch the full GUI or exercise the full mod/Steam workflow. See [`WINDOWS.md`](../../WINDOWS.md)
and [`MACOS.md`](../../MACOS.md) for the surrounding platform documentation.