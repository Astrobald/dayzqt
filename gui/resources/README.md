# Application Resources — Logo, Icons & Styles

This folder contains the visual assets of DayZQt: the application logo/icon,
the multi-size icons used by the Linux desktop, and the stylesheet files.

You do **not** need to program to change the logo or the icons — just follow
the steps below.

---

## Folder layout

```
gui/resources/
├── images/
│   └── dayzqt_512.png      ← THE source image (logo + icon). Edit this one.
├── icons/
│   └── hicolor/<size>x<size>/apps/dayzqt.png   ← generated desktop icons
├── styles/
│   ├── common.qss          ← main stylesheet (do not hand-edit colors)
│   └── title_bar.qss       ← custom title bar stylesheet
└── themes/
    └── *.json              ← color themes (see "Adding a theme" below)
```

## Where the icon appears

`images/dayzqt_512.png` is the single source of truth. It is used for:

- the **window icon** (taskbar / dock / Alt-Tab),
- the **custom title bar** logo,
- the **About dialog**,
- the **Linux desktop entry** and app menu (via the `hicolor` icons).

## Changing the logo / icon

### 1. Prepare your image

- Format: **PNG**, square, **512×512 pixels** recommended.
- Keep an **alpha channel** (transparency) — the icon sits on any theme
  background.
- Any image editor works: GIMP, Krita, Inkscape, or even an online exporter.

### 2. Replace the source image

```bash
cp gui/resources/images/dayzqt_512.png ~/dayzqt_512.png.bak   # backup
# then overwrite:
cp /path/to/your/new-logo.png gui/resources/images/dayzqt_512.png
```

### 3. Regenerate the desktop icons

The `icons/hicolor/` folder contains one PNG per size (16, 24, 32, 48, 64,
128, 256, 512 px) used by the Linux desktop. Regenerate them from your new
source image:

```bash
make icons-update
```

This requires **ImageMagick** (`sudo pacman -S imagemagick` on Arch).

> If you skip this step, the window icon still updates (it reads
> `dayzqt_512.png` directly) but the taskbar/menu icon stays the old one
> until the package is rebuilt.

### 4. Rebuild and reinstall

```bash
make pkg-local    # builds the Arch package (.pkg.tar.zst)
sudo pacman -U dayzqt-*.pkg.tar.zst
```

If you run the app from the source tree (`make run` / `python main.py`),
steps 3–4 are optional for the window icon — it is read live from
`images/dayzqt_512.png`.

### 5. Refresh the icon cache (optional, for immediate effect)

```bash
sudo gtk-update-icon-cache /usr/share/icons/hicolor
update-desktop-database ~/.local/share/applications 2>/dev/null || true
```

## Adding a theme (no programming required)

Themes are plain **JSON files** — you only need a text editor. A theme
defines a set of colors; everything else (layouts, widgets, behavior) is
shared with the built-in themes.

### Where to put the file

- **For yourself only**: `~/.config/dayzqt/themes/mytheme.json`
  (on Linux; honors `XDG_CONFIG_HOME` if set). Create the `themes` folder
  if needed.
- **Bundled with the app**: `gui/resources/themes/mytheme.json` — shipped
  to all users (requires a package rebuild).

A file in your user folder whose `name` matches a bundled theme **replaces**
it, so you can also override `brume.json` for yourself.

You may also **redefine the built-in `Light` and `Dark` themes**: drop a
file named e.g. `dark.json` containing `"name": "Dark"` in your user folder
and the *Dark* entry of the Theme menu uses your colors instead. `Native`
cannot be redefined (it follows the operating system). If your file is
invalid, the built-in theme is used as a fallback.

> The Theme menu is built at startup: **restart the app** after adding a
> file for it to appear.

### File format

```json
{
  "name": "Ocean",
  "description": "Deep blue theme",
  "is_dark": true,
  "accent_color": "#00bcd4",
  "overrides": {
    "BASE": "#0a1a2f",
    "TEXT": "#e0f7fa",
    "SURFACE0": "#123a5c"
  }
}
```

| Field | Required | Meaning |
|---|---|---|
| `name` | yes | Theme name shown in the *Theme* menu. `Native` is forbidden; `Light`/`Dark` are allowed **only in your user folder** (they redefine the built-in themes). |
| `is_dark` | yes | `true` for a dark theme, `false` for a light one. Drives the native widget palette (Fusion). |
| `accent_color` | no | `#rrggbb` accent used for selections, focus rings **and the primary button** (same role as the OS accent in *Native* mode). |
| `description` | no | Free text, not displayed yet — useful to document the file. |
| `overrides` | no | Any palette color, `#rrggbb` (or `null` for colors that support it). Only the keys you list are changed; everything else inherits from the standard dark/light palette. Two keys are exceptions: `SERVER_LIST_FAVORITE_BG` takes an `[r, g, b, a]` list and `SERVER_LIST_FAVORITE_FG` an `[r, g, b]` list of integers 0–255 (not hex strings). |

### How `accent_color` and `overrides` interact

- **With `accent_color`**: the accent drives highlights *and* the primary
  button color — convenient, but the button always matches the accent.
- **Without `accent_color`**: you control everything through `overrides`.
  Set `"PRIMARY"` for the main button color and `"HIGHLIGHT"` for the
  selection/focus color independently (both are `#rrggbb`).

### Most useful override keys

Surfaces: `BASE` (main background), `MANTLE`, `CRUST`, `SURFACE0/1/2`,
`OVERLAY0/1/2`, `SETTINGS_SURFACE`, `LIST_BACKGROUND`,
`LIST_ALTERNATE_BACKGROUND`, `LIST_GRID_COLOR`.

Text: `TEXT`, `SUBTEXT0`, `SUBTEXT1`, `PLACEHOLDER_FG`.

Buttons & accents: `PRIMARY`, `HIGHLIGHT`, `SECONDARY`, `DISABLED_FILL`.

Semantic: `RED`, `GREEN`, `BLUE`, `YELLOW`, `ORANGE`, `CYAN`, `MAGENTA`,
`TEXT_COLOR_RED/GREEN/BLUE/YELLOW/ORANGE/CYAN/PURPLE`.

Console: `CONSOLE_BG`, `CONSOLE_FG`, `CONSOLE_BORDER`, `CONSOLE_TRACE`,
`CONSOLE_DEBUG`, `CONSOLE_INFO`, `CONSOLE_WARNING`, `CONSOLE_ERROR`,
`CONSOLE_CRITICAL`.

The full list of valid keys is the field list of `ThemePalette` in
`gui/theme/colors.py`. Unknown keys or malformed colors (`#rgb` shorthand
and named colors are **not** accepted — use exactly `#rrggbb`) are ignored
with a warning in the log; they never crash the app.

### Example: a minimal light theme

```json
{
  "name": "Paper",
  "is_dark": false,
  "overrides": {
    "BASE": "#fdfdfd",
    "TEXT": "#1a1a1a",
    "PRIMARY": "#2e7d32",
    "HIGHLIGHT": "#2e7d32"
  }
}
```

### Checklist for a new theme

- [ ] File is valid JSON (check with any JSON validator or `python -m json.tool file.json`)
- [ ] `name` is unique and not `Native`/`Light`/`Dark`
- [ ] `is_dark` is `true` or `false`
- [ ] All colors are `#rrggbb` (6 hex digits)
- [ ] App restarted → theme appears in the *Theme* menu
- [ ] Both dark-readable text and visible buttons (check the server list and Settings)

## Editing the stylesheets (advanced)

`styles/common.qss` and `styles/title_bar.qss` are Qt stylesheets. They
contain `{placeholder}` tokens that the theme engine fills with the colors of
the selected theme (dark/light/native) — **do not replace the placeholders
with fixed colors** unless you want to break theme switching. Layout,
spacing, and border changes are safe; color changes should go through the
theme definitions instead.

## Checklist for a new icon

- [ ] New image is PNG, square, ~512×512, with transparency
- [ ] `images/dayzqt_512.png` replaced
- [ ] `make icons-update` run (needs ImageMagick)
- [ ] `make pkg-local` + reinstall, or `make run` to test from sources
- [ ] Icon visible in window, taskbar, and app menu
