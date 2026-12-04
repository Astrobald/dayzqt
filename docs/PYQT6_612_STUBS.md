# PyQt6 6.12 Type Stub Regressions

This document records the type-checking issues found with the bundled
type stubs shipped in **PyQt6 6.12.x** (`.pyi` files inside the wheel),
how they affect this project, and the current mitigation strategy.

The runtime is unaffected: the full test suite passes on PyQt6 6.12.1
(Qt 6.12.0) across Python 3.12/3.13/3.14 in CI. Only `mypy --strict`
reports errors — the stubs themselves are buggy.

## Stub defects observed

Reported upstream on the PyQt mailing list (November 2026); the
conclusion there matches our findings — "the code runs fine on 6.12.1;
only the stubs are affected".

1. **`pyqtSignal` requires a non-existent argument**

   ```python
   # 6.12 stub (QtCore.pyi)
   def __init__(self, *types: Any, name: str = ..., revision: int = ...,
                arguments: Sequence[str]) -> None: ...
   #                                       ^ no default -> required kwarg
   ```

   Every `pyqtSignal(...)` class attribute fails with
   `Missing named argument "arguments"` (121 errors in this codebase).
   The 6.11 stub did not even declare `arguments`/`revision`.

2. **`typing.Self` misused in signatures**

   - `QObject.installEventFilter()`, `removeEventFilter()`, `setParent()`
     take `Self` where any `QObject` is meant, and `setParent()` lost
     its `| None`.
   - Static/class methods return `Self` where no instance exists to bind
     it: `QCoreApplication.instance()`, `QThreadPool.globalInstance()`,
     `QThread.currentThread()`, `QPixmap.fromImage()`, etc. mypy cannot
     infer the result and demands explicit annotations.

3. **Positional-only parameters missing `/`**

   Runtime rejects keyword arguments for Qt methods
   (`eventFilter(a0=..., a1=...)` raises `TypeError`), but the stubs
   declare them as named parameters, so overrides with meaningful
   parameter names are flagged as incompatible.

## Error inventory (mypy 2.3.1 --strict, PyQt6 6.12.1, Python 3.12)

Measured on the full codebase (`core/ gui/ tests/ main.py`, 626 files):

| Error code | Count | Cause | Actionable in our code? |
|---|---|---|---|
| `call-arg` | 121 | `pyqtSignal` stub bug | No — upstream fix required |
| `arg-type` | 35 | `Self` stub bugs | No — false positives |
| `unused-ignore` | 21 | `# type: ignore` needed under 6.11, unused under 6.12 | No — version-dependent |
| `var-annotated` | 52 | `Self`-returning statics | **Yes — fixed** |
| `has-type` | 0 | see pitfall below | Avoided |
| misc (`type-var`, `call-overload`, `union-attr`, `comparison-overlap`) | 11 | Mixed stub issues | Review case-by-case |

Total: 242 errors before mitigation, 188 after.

## What was done in this codebase

All `var-annotated` sites were annotated so the code type-checks under
**both** stub versions (verified: mypy `--strict` is clean under PyQt6
6.11.0 and the `var-annotated` count is 0 under 6.12.1):

- `app = QApplication.instance()` →
  `app: QCoreApplication | None = QApplication.instance()`
  (note: the stub return type is `QCoreApplication | None`, *not*
  `QApplication | None` — annotating the narrower type produces
  assignment errors).
- `pool = QThreadPool.globalInstance()` →
  `pool: QThreadPool | None = ...` (locals only).
- `QThread.currentThread()` → `QThread | None`,
  `QDateTime.fromSecsSinceEpoch(...).date()` → `QDate`,
  `QCoreApplication.instance()` → `QCoreApplication | None`,
  boolean comparisons of `Self`-typed calls → `bool`.
- Four `if x := QThreadPool.globalInstance():` walrus assignments were
  rewritten as an annotated assignment followed by
  `if x is not None:` (semantically identical — PyQt objects are always
  truthy).

### Pitfall: `self` attribute annotations poison inference

Writing `self.threadpool: QThreadPool | None = ...` inside `__init__`
makes mypy unable to determine the types of *other* attributes of the
class under the 6.12 stubs (`Cannot determine type of "_resize_handler"`
`[has-type]`, 30 cascading errors). Workaround used: annotate a local
variable and assign it:

```python
threadpool: QThreadPool | None = QThreadPool.globalInstance()
self.threadpool = threadpool
```

## Current policy

- **`quality` CI job**: `PyQt6==6.11.0` pinned — `mypy --strict` must run
  against the validated 6.11 stubs until upstream fixes land.
- **`test` CI job**: `PyQt6==6.11.0` pinned as well — the suite is
  exercised against the same Qt version as the type checkers, so a stub
  or runtime regression on 6.12.x cannot slip in through the test job.
  Revisit this pin together with the quality one when upstream fixes
  land.
- **`pyproject.toml`**: `PyQt6>=6.5.0,<6.12` — the cap applies to every
  install path (pip, requirements.txt, requirements.lock), not just CI,
  so `mypy --strict` cannot regress on a machine that resolved 6.12.x.
  `requirements.txt` carries the same bound.
- **Local env**: `.venv` and `requirements-dev.txt`/`requirements.lock`
  are on 6.11.x, matching CI.

## Remaining work when upstream fixes the stubs

1. Remove the `PyQt6==6.11.0` pins from the `quality` and `test` CI jobs.
2. Widen `PyQt6>=6.5.0,<6.12` back to `PyQt6>=6.5.0` in `pyproject.toml`
   (and `requirements.txt`), then regenerate `requirements-dev.txt`
   and `requirements.lock` (`make lock`).
3. Re-run `mypy --strict`; expected residual errors:
   - `var-annotated`: none (already fixed).
   - `unused-ignore` (21): remove the stale `# type: ignore` comments —
     they are still required under 6.11, so this must happen in the same
     change that drops 6.11 support or accepts version-specific ignores.
   - `arg-type`/`call-overload`/`type-var`/`union-attr`/
     `comparison-overlap` (~46): review individually; most should
     disappear with corrected stubs, a few may be real issues exposed.
4. Consider whether the project still supports PyQt6 6.11 — if not,
   bump the floor in `pyproject.toml` and drop the pin entirely.

## References

- PyQt mailing list, "PyQt6 6.12.1 stubs: typing.Self breaks type
  checking across all modules" (November 2026)
- PyQt mailing list, "PyQt6 v6.12.0 stubs - positional-only parameters
  missing `/`" (October 2026)
- `.github/workflows/ci.yml` — where the `PyQt6==6.11.0` pins live
