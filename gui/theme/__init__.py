"""Theme palette: the immutable colours a resolved theme resolves to.

``build_palette`` produces a frozen :class:`ThemePalette`; ``install_palette``
swaps it in as the installed theme and ``current_palette`` returns it. Named
themes beyond the built-in Dark/Light/Native are data-driven: JSON files in
``gui/resources/themes/`` or ``<user config>/themes/`` are resolved by
:mod:`gui.theme.theme_registry`. Nothing here is imported by ``core/``:
theming belongs to the presentation layer.
"""
