# CI Fixes — GitHub Actions Failures

This document records the changes made to restore the GitHub Actions
pipeline (`quality` and `test` jobs). Five commits on `main`:

| Commit | Scope |
|---|---|
| `6aa6a9e` | `fix(ci): pin quality tools to validated versions` |
| `229c2fa` | `fix(compat): restore Python 3.11/3.12 test suite` |
| `d7822c5` | `fix(gui): parent orphan timers to their owners` |
| `1e0289c` | `fix(ci): track flake8 config and mirror pyright settings` |
| `80e965f` | `fix(ci): pin PyQt6 in quality job to validated version` |

## 1. Unpinned quality tools (`6aa6a9e`)

`.github/workflows/ci.yml` installed the latest releases of every quality
tool. Tool drift between local runs and CI caused failures unrelated to the
code under review:

- `ruff 0.17.x` flagged a pre-existing `SIM102` in
  `gui/main/window_resize_handler.py` (local ruff `0.16.4` does not).
- `mypy 2.4.x` reported ~244 new strict errors (local `2.3.1` is clean).

Fix: after `pip install -e ".[dev]"`, the workflow now pins the versions
validated locally:

```yaml
pip install "black==26.5.1" "flake8==7.3.0" "mypy==2.3.1" \
  "ruff==0.16.4" "pyright==1.1.414" "PyQt6==6.11.0"
```

`PyQt6` is pinned for the same reason: version 6.12 changed its bundled
type stubs (`pyqtSignal` signature, `QObject.setParent`, `QThreadPool`
annotations), and `mypy --strict` reports 244 errors against them while
the codebase is clean under the locally validated 6.11.0 stubs —
reproduced with mypy 2.3.1 under Python 3.12. The `test` jobs keep the
latest PyQt6 since the runtime suite passes on 6.12.x.

## 2. Python 3.11/3.12 compatibility (`229c2fa`)

The `test` matrix runs on 3.11, 3.12 and 3.14. On 3.11/3.12 the suite
produced ~4 370 collection errors; on 3.14 everything passed because newer
Python versions changed several runtime behaviors.

### `NameError: OwnershipStatus` (collection blocker)

`core/interfaces/steam_interfaces.py` used `OwnershipStatus` — imported only
under `TYPE_CHECKING` — in a runtime-evaluated annotation. Python <= 3.13
evaluates class annotations eagerly, so the import raised `NameError` on
every module importing the file. Python 3.14 evaluates annotations lazily
(PEP 649), which masked the bug.

Fix: added `from __future__ import annotations` to the module.

### Version-fragile tests

- `tests/core/services/mods/acf/test_acf_manager_units.py` patched
  `time.time` globally with finite `side_effect` lists.
  `logging.LogRecord.__init__` also calls `time.time()` on Python <= 3.13
  (not on 3.14), exhausting the mocked values (`StopIteration`).
  `core/services/mods/acf/acf_manager.py` now measures elapsed time with
  `time.monotonic()` — the correct clock for durations anyway — and the
  tests patch `time.monotonic` instead.
- `tests/config/test_platform_specific_defaults.py` patched
  `os.path.exists`, but `Path.exists()` only delegates to it on Python
  3.14+. The tests now patch `pathlib.Path.exists`, which works on every
  supported version.
- `tests/core/services/mods/acf/test_file_lock_service.py` used
  `isinstance(lock, threading.Lock)`; `threading.Lock` is a factory
  function before 3.14 and only became a type in 3.14. The assertion now
  uses `type(threading.Lock())`.
- `tests/core/network/test_async_udp_client.py` asserted
  `isinstance(transport, asyncio.DatagramTransport)`; selector datagram
  transports only register as `DatagramTransport` on Python 3.12+. The
  echo protocol now uses `typing.cast`, which is version-agnostic.

## 3. Orphan `QTimer`s (`d7822c5`)

Two timers were created without a parent object:

- `gui/common/async_dialog.py` — `AsyncOperationDialog._timer`
- `gui/server_browser/server_sorting_pagination_manager.py` —
  `_refresh_timer`

If the owner widget/manager was destroyed while the timer stayed active,
the orphan kept firing into a dead object during later event processing —
a known vector for Qt segfaults under `pytest-xdist`. Both timers are now
parented to their owner (`QTimer(self)` / `QTimer(self._signals)`), tying
their lifetime to it.

## 4. Missing shared tool configuration (`1e0289c`)

### `.flake8` was gitignored

`.flake8` sat in `.gitignore` under "project-specific config" and was never
committed. Locally it applied `extend-ignore = E501` and
`max-line-length = 88`; the CI checkout did not contain it, so flake8 ran
with defaults (79-character limit, no ignores) and reported hundreds of
`E501` errors that never appear locally — e.g.
`102 > 79 characters`.

Fix: removed `.flake8` from `.gitignore` and committed the file.

### `pyrightconfig.json` mirrored into `pyproject.toml`

`pyrightconfig.json` is intentionally local-only (it points at `.venv`)
and was never sent to CI. It carries essential settings: `typeCheckingMode:
basic`, several `report*` levels, and an `ignore` list of seven files.
Without it, CI pyright would run with defaults and flag those files.

Fix: the same rules are now declared under `[tool.pyright]` in
`pyproject.toml` (tracked). Pyright prefers `pyrightconfig.json` when both
exist, so local behavior is unchanged (verified: 0 errors locally) while
CI falls back to the pyproject settings and auto-detects the
setup-python environment.

## Verification

All quality steps were run locally with the exact pinned versions:

- `black --check core/ gui/ tests/` — clean (623 files)
- `flake8 core/ gui/ tests/ main.py` — clean
- `ruff check .` — clean
- `mypy --strict core/ gui/ tests/` — 0 errors (623 files)
- `pyright` — 0 errors, 2 warnings

Test suites run on dedicated virtualenvs:

- Python 3.12.16 — `8231 passed, 1 skipped`
- Python 3.14.10 — `8231 passed, 1 skipped`
- Python 3.11.18 — `8229–8231 passed`, with one intermittent Qt worker
  crash under `pytest-xdist` (see Known Issues)

## Known issues

- **Intermittent Qt segfault under xdist**: rare worker crashes during
  `processEvents()`/`show()` at varying tests (observed on 3.11 and once
  on 3.14). Pre-existing latent issue, previously masked because the
  suite never passed collection on Python <= 3.13. The orphan-timer fix
  above removes one confirmed vector; if crashes persist in CI, the next
  step is auditing `QTimer.singleShot` calls without a receiver context
  and `deleteLater` usage in GUI tests.
