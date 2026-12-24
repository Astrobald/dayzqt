# tests

Test suite for DayZQt, run with pytest. `tests/core` and `tests/gui` mirror the
production packages (`core/` and `gui/`), and the allowed top-level business /
cross-layer categories are `config`, `external`, `security`, `flows`,
`integration`, `performance`, and `scripts`. Legacy parallel taxonomies
(`tests/services`, `tests/utils`, `tests/core/{servers,cache,mods,network,security}`,
`tests/gui/settings`) are forbidden — see
`tests/test_architecture_taxonomy.py`.

## Running

```bash
make test          # full suite: pytest -v --tb=short -n auto
make coverage      # full suite with coverage reports (htmlcov/)
make coverage-ci   # CI mode, fails the build below 90% coverage
```

Or directly, using the project virtualenv:

```bash
.venv/bin/python -m pytest -v --tb=short -n auto
.venv/bin/python -m pytest tests/gui/server_browser   # a single directory
.venv/bin/python -m pytest tests/test_main.py         # a single file
```

`-n auto` enables pytest-xdist for parallel execution; drop it for serial runs
when debugging a specific test.

## Taxonomy

| Directory | Mirrors / purpose |
|-----------|------------------|
| `core/` | Tests for `core/` packages (must not import `gui.*` or Qt). |
| `gui/` | Tests for `gui/` packages and Qt lifecycle. |
| `config/` | Configuration handling. |
| `external/` | External integrations (Steam API, etc.). |
| `security/` | Security-related behaviour. |
| `flows/` | End-to-end business flows. |
| `integration/` | Integration tests across components. |
| `performance/` | Performance-sensitive paths. |
| `scripts/` | Tests for the scripts shipped under `scripts/`. |

Shared helpers: `conftest.py` (autouse fixtures, e.g. config cache reset and
i18n restore), `mock_factories.py` (mock factories), `qt_lifecycle.py`
(pytest plugin registered via `pytest_plugins`).

## Guards

- `tests/test_architecture_taxonomy.py` — enforces the taxonomy and the
  gui/core dependency direction.
- `tests/test_no_literal_icon_glyphs.py` — icon glyphs must be Unicode escapes,
  not literal characters.
- `tests/test_no_qt_dependency.py` — ensures core/ does not depend on Qt.
- `tests/test_core_is_theme_free.py` — core stays theme-free.
