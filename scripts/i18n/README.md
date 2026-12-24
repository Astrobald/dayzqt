# i18n scripts

Tools for maintaining the gettext catalogs under `core/i18n/locales/<lang>/LC_MESSAGES/dayzqt.{po,mo}`,
with the source template at `core/i18n/dayzqt.pot`. English is the source language;
the shipped catalogs are `fr`, `es`, `pt`, `de`, `ru`, `ja`, `zh` and `ar`.

## Files

- `compile_mo.py` — compile `.po` catalogs into GNU `.mo` files. Without an
  argument every catalog is compiled; with a pattern only matching paths are.
  Unlike `msgfmt`, entries with an empty translation are kept, so the `.mo`
  covers every `msgid` declared in the `.po`.
- `prune_obsolete.py` — remove obsolete (`#~`) blocks from the `.po` catalogs.
  Without an argument every catalog is processed; with a pattern only matching
  paths are.
- `i18n_status.py` — report untranslated entries and dump them as worklists.
  Parses `.po` properly (multiline strings, plural forms, obsolete entries)
  instead of relying on `grep 'msgstr ""'`.
- `i18n_exchange.py` — exchange worklists between catalogs and JSON files.
  `export` writes one `<lang>.json` per catalog with entries still needing work
  (untranslated or fuzzy) and their source references; `import` writes the
  filled `msgstr` values back and clears the `fuzzy` flag on complete
  translations.

## Usage

Make targets wrap the scripts:

```bash
make i18n            # update .po from source, prune obsolete, compile .mo
make i18n-status     # coverage report for all languages
make i18n-translate  # export untranslated/fuzzy entries to i18n-work/
make i18n-apply      # import filled translations from i18n-work/, prune, compile
```

Direct invocation, using the project virtualenv:

```bash
.venv/bin/python scripts/i18n/compile_mo.py
.venv/bin/python scripts/i18n/prune_obsolete.py
.venv/bin/python scripts/i18n/i18n_status.py
.venv/bin/python scripts/i18n/i18n_status.py --lang fr
.venv/bin/python scripts/i18n/i18n_status.py --dump i18n-work
.venv/bin/python scripts/i18n/i18n_status.py --strict        # exit 1 if untranslated
.venv/bin/python scripts/i18n/i18n_exchange.py export --lang fr --out i18n-work
.venv/bin/python scripts/i18n/i18n_exchange.py import --lang fr --dir i18n-work
```

`i18n_status.py --strict` is useful in CI to fail when translations are missing.

## Typical workflow

1. Change a user-facing string in the code.
2. `make i18n` to refresh the catalogs and recompile `.mo`.
3. `make i18n-translate` (or `i18n_status.py --dump`) to get the worklist.
4. Fill the `msgstr` values (translator or AI agent) and clear `fuzzy`.
5. `make i18n-apply` to write the translations back, prune obsolete entries and
   recompile.
6. `make i18n-status` to verify coverage.

## Conventions

- Source strings use named placeholders (`{count}`); translations must keep
  them intact.
- Plurals use `ngettext(singular, plural, n)`; the catalog stores each plural
  form under a tuple key (`msgid`, plural index).
- Do not translate logs, exceptions, config keys, technical values or
  docstrings, and keep HTML markup and placeholders intact in msgids.
- Call `_()`/`ngettext()` at runtime only — never at module/class level or in
  default arguments, since the catalog loads at startup before widgets exist.
- Beware of shadowing: `_` is the gettext function; do not reuse it as a
  throwaway variable in functions that also call `_()`.
