# Internationalization (i18n)

DayZQt UI translations use **gettext** (`.po`/`.mo` catalogs). English is the
source language: every user-visible string is written once in English and used
as the message id (`msgid`). Translations map each `msgid` to a `msgstr` in
the target language.

## Architecture

- `core/i18n/__init__.py` — the i18n module. Exposes:
  - `_(message)` — translate a singular string.
  - `ngettext(singular, plural, n)` — translate with plural forms.
  - `setup_i18n(language)` — load the catalog (called **once** at startup).
  - `resolve_language()` / `system_language()` / `current_language()`.
  - `LANGUAGE_CHOICES` — supported languages for the settings UI.
- `core/i18n/dayzqt.pot` — the translation template (all extracted strings).
- `core/i18n/locales/<lang>/LC_MESSAGES/dayzqt.po` — per-language sources.
- `core/i18n/locales/<lang>/LC_MESSAGES/dayzqt.mo` — compiled catalogs
  (what the application actually loads).

Supported languages: `en` (source, no catalog), `fr`, `es`, `pt`, `de`, `ru`,
`ja`, `zh`, `ar`.

## Language resolution

At startup (`gui/__init__.py` → `main_qt`), before any widget is created:

1. The `LANGUAGE` preference (Settings → General → *Application UI* →
   *Language*). Empty means "System default".
2. The system locale (`LANGUAGE`/`LC_ALL`/`LC_MESSAGES`/`LANG` env vars, then
   `locale.getlocale()`). Locale tags are normalized: `fr_FR.UTF-8` → `fr`,
   `zh_CN` → `zh`, `pt_BR` → `pt`.
3. English fallback.

The catalog is loaded **once** — changing the language requires an
application restart (the settings tooltip says so). `QLocale.setDefault()` is
aligned with the resolved language, so Qt flips to a right-to-left layout
automatically for Arabic.

If a `.mo` file is missing for a language, gettext silently falls back to the
English `msgid` — the UI stays usable.

## Writing translatable strings

Wrap user-visible strings at the point of use, inside functions/methods:

```python
from core.i18n import _, ngettext

button.setText(_("Refresh List"))
label.setText(_("Players: {}").format(count))
label.setText(ngettext("%d mod", "%d mods", n) % n)
```

Rules:

- **Runtime only** — never call `_()` at module level, class level, or in
  default arguments (modules are imported before the catalog loads).
- **One msgid per sentence** — restructure f-strings/concatenations so the
  whole sentence is a single translatable unit with `{}` placeholders.
- Keep `{}` placeholders and HTML markup (`<b>`, `<br>`, `<i>`) intact inside
  the msgid; translators must preserve them.
- Do **not** translate: log messages, exception text, config keys, object
  names, style sheets, file paths, URLs, technical values (platform codes,
  log levels, launch flags), icon glyphs, comments, docstrings.
- **Keep these terms untranslated** (proper nouns and gaming vocabulary
  whose English form is established usage, including in the Steam client):
  - **Workshop** — fr/es/pt/de keep "Workshop"; ja keeps the katakana form;
    zh/ru/ar use the official Steam terms (创意工坊 / Мастерская /
    ورشة العمل). Never a literal translation (atelier, Oficina, …).
  - **mod(s)**, **cache**, **overlay**, **DLC** — invariant in every locale.
  - Proper nouns: Steam, DayZ, BattlEye, Proton, Wine, MangoHud.
    "DayZ Launcher" stays as a name; generic "launcher" is translated
    normally. By contrast, "server" and "download" are translated
    normally (serveur, téléchargement, …).
- **Never reuse `_` as a variable name** in a scope that also calls `_()` —
  it shadows the gettext function (`_, value, _ = error_tuple` is a bug).

## Updating translations

### 1. Extract strings

After adding or changing UI strings:

```bash
make i18n
```

This runs `pybabel extract` → `core/i18n/dayzqt.pot`, then `pybabel update`
(or `init` for new languages) on every `.po`, and finally `msgfmt` to
recompile all `.mo` files. Existing translations are preserved; new strings
appear with an empty `msgstr`.

Requires `pybabel` (Babel) and `msgfmt` (gettext) on the system.

### 2. Translate manually

Edit `core/i18n/locales/<lang>/LC_MESSAGES/dayzqt.po`. Each entry looks like:

```po
#: gui/server_browser/server_filters_widget.py:120
#, python-brace-format
msgid "Search servers..."
msgstr "Rechercher des serveurs..."
```

Guidelines:

- Only fill `msgstr` (and `msgstr[n]` for plurals). Never touch `msgid`,
  `msgid_plural`, `#:` comments, or flags.
- Preserve placeholders exactly: `{}` (keep order), `%d`, `%s`, `{:.0f}`.
- Preserve HTML tags and emoji verbatim.
- Keep brand/technical names untranslated: DayZQt, DayZ, Steam, Steam
  Workshop, A2S, BattleMetrics, DZSA, Proton, DXVK, VKD3D, gamescope, Wine,
  BattlEye, VAC, launch flags (`-nolauncher`, …), log levels, `IP:Port`.
- Plural entries (`msgid_plural` present) need one `msgstr[n]` per plural
  form declared in the catalog header:

  | Lang | nplurals | Forms |
  |------|----------|-------|
  | fr   | 2 | singular / plural |
  | es, pt, de | 2 | singular / plural |
  | ru   | 3 | one / few / many |
  | ar   | 6 | zero / one / two / few / many / other |
  | ja, zh | 1 | single form |

- The `#, fuzzy` flag marks uncertain matches — gettext **ignores** fuzzy
  entries at runtime. Verify the translation and remove the flag when it is
  correct (`msgattrib --fuzzy file.po` lists them).

Any PO editor works (Poedit, Gtranslator, a text editor). Weblate/Crowdin can
host the same `.po` files if collaborative translation is ever needed.

### 3. Check what is left to translate

```bash
make i18n-status
```

This prints a per-language table (total / translated / untranslated / fuzzy)
by parsing the `.po` files correctly — multiline `msgstr` values and plural
`msgstr[n]` forms are handled, so only genuinely empty entries are counted.
(Do **not** use `grep 'msgstr ""'`: Babel writes long translations as
`msgstr ""` followed by continuation lines, which grep miscounts.)

To get a clean worklist of the remaining `msgid`s — e.g. the strings added
by the latest `make i18n` run — dump them to files:

```bash
.venv/bin/python scripts/i18n/i18n_status.py --dump /tmp/i18n_new
# -> /tmp/i18n_new/<lang>_untranslated.txt, one msgid per line
#    (plural entries carry a " ||| PLURAL: <msgid_plural>" suffix)
```

`msgattrib` remains available for raw PO-level inspection:

```bash
msgattrib --untranslated core/i18n/locales/fr/LC_MESSAGES/dayzqt.po
msgattrib --fuzzy        core/i18n/locales/fr/LC_MESSAGES/dayzqt.po
```

### Translating with an AI agent (JSON exchange)

For agent-assisted translation, the agent only produces a JSON file — all
`.po`/`.mo` updates go through the Makefile:

```bash
make i18n                 # extract + update catalogs (new strings appear empty)
make i18n-translate       # export worklists to i18n-work/<lang>.json
# -> the agent fills in "msgstr" in each i18n-work/<lang>.json
make i18n-apply           # write translations back into the .po, compile .mo
make i18n-status          # verify coverage
```

Each `i18n-work/<lang>.json` contains only the entries that need work
(untranslated or fuzzy), with `msgid`, `msgid_plural`, `refs` (source
`file:line`), `previous` (old fuzzy translation, when any) and an empty
`msgstr` to fill. Plural entries use a list with one string per plural form
(`nplurals` is given at the top of the file). Entries left empty stay
untranslated; `make i18n-apply` exits non-zero if a `msgid` in the JSON no
longer exists in the catalog (stale worklist — re-run `make i18n-translate`).

`i18n-work/` is git-ignored; delete it when done. `I18N_LANG=fr` restricts
`i18n-translate`/`i18n-apply` to a single language.

### 4. Recompile

```bash
for po in core/i18n/locales/*/LC_MESSAGES/dayzqt.po; do
    msgfmt -o "${po%.po}.mo" "$po"
done
```

Or simply re-run `make i18n` (it also re-extracts, which is harmless).

## Verifying a translation at runtime

```python
from core.i18n import setup_i18n, _
setup_i18n("fr")
print(_("Refresh List"))   # -> "Actualiser la liste"
```

Or set `LANGUAGE=fr` (or pick the language in Settings) and restart the app.

## Adding a new language (e.g. Basque, Latin)

Two different jobs are involved — be aware which is which:

- **Registering the language in the application** is a *developer* task:
  the language must be declared in code before the app will offer it.
- **Translating the strings** is a *translator* task: once the catalog
  exists, anyone can fill it in with a PO editor — no programming needed.

### Step 1 — Developer: register the language

In `core/i18n/__init__.py`, add one line to `LANGUAGE_CHOICES`:

```python
LanguageInfo("eu", "Euskara"),   # Basque
LanguageInfo("la", "Latina"),    # Latin
```

- `code` is the ISO 639 language code (lowercase). Regional variants
  normalize automatically: a user with `eu_ES` or `la_VA` gets the `eu`/`la`
  catalog.
- `native_name` is what appears in the Settings combo — write it in the
  language itself, using `\uXXXX` escapes if it contains characters outside
  Latin-1 (the project keeps Python sources ASCII-only; see
  `tests/test_no_literal_icon_glyphs.py`).

In the `Makefile`, add the code to the `i18n` target's language loop:

```make
@for lang in fr es pt de ru ja zh ar eu la; do \
```

Then run `make i18n`. This creates
`core/i18n/locales/<lang>/LC_MESSAGES/dayzqt.po` (empty `msgstr` fields) and
compiles the `.mo`. Babel already knows the plural rules for common languages
— check the generated header's `Plural-Forms` line; for `eu` and `la` it is
`nplurals=2; plural=(n != 1)`.

### Step 2 — Translator: fill in the `.po` file

Open `core/i18n/locales/<lang>/LC_MESSAGES/dayzqt.po` in any PO editor
(Poedit, Gtranslator, or a plain text editor) and translate every `msgstr`.
All the rules in ["Translating manually"](#2-translate-manually) above apply —
placeholders, HTML, brand names, and plural forms.

For a dead or constructed language (e.g. Latin), translate literally and
keep it consistent; there is no "natural" style to match.

### Step 3 — Recompile and test

```bash
for po in core/i18n/locales/*/LC_MESSAGES/dayzqt.po; do
    msgfmt -o "${po%.po}.mo" "$po"
done
```

Then either:

- launch the app, go to **Settings → General → Application UI → Language**,
  pick the new language, restart; or
- test without the UI:

  ```python
  from core.i18n import setup_i18n, _
  setup_i18n("eu")
  print(_("Refresh List"))
  ```

### What a translator needs to deliver

Only the `.po` file(s). The developer merges them, runs `make i18n` (or just
`msgfmt`), and the language is live. The `.mo` files are build artifacts —
they are regenerated, never hand-edited.

## Packaging

The `.po`, `.mo`, and `.pot` files ship inside the Python package via
`[tool.setuptools.package-data]` in `pyproject.toml`
(`"core.i18n" = ["locales/**/*", "dayzqt.pot"]`). The Arch PKGBUILD installs
the wheel, so catalogs land in `site-packages/core/i18n/locales/` and are
found relative to `core/i18n/__init__.py` at runtime.
