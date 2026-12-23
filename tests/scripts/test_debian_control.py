"""Static checks for packaging/debian/control against common lintian rules.

Catches packaging mistakes locally instead of failing the release CI
lintian step (e.g. a synopsis starting with the package name).
"""

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
CONTROL = ROOT / "packaging" / "debian" / "control"

SOURCE_FIELDS = {
    "Source",
    "Section",
    "Priority",
    "Maintainer",
    "Build-Depends",
    "Standards-Version",
    "Homepage",
}
PACKAGE_FIELDS = {"Package", "Architecture", "Depends", "Description"}

_FIELD_RE = re.compile(r"^([A-Za-z0-9-]+):\s*(.*)$")


def _stanzas() -> list[list[str]]:
    text = CONTROL.read_text(encoding="utf-8")
    return [s.splitlines() for s in re.split(r"\n[ \t]*\n", text.strip()) if s.strip()]


def _fields(lines: list[str]) -> dict[str, str]:
    fields: dict[str, str] = {}
    current: str | None = None
    for line in lines:
        if line[:1] in (" ", "\t") and current is not None:
            fields[current] += "\n" + line.strip()
            continue
        match = _FIELD_RE.match(line)
        if match:
            current = match.group(1)
            fields[current] = match.group(2).strip()
    return fields


def _package_stanzas() -> list[tuple[dict[str, str], list[str]]]:
    return [(_fields(s), s) for s in _stanzas()[1:]]


def test_source_stanza_has_required_fields() -> None:
    fields = _fields(_stanzas()[0])
    missing = SOURCE_FIELDS - fields.keys()
    assert not missing, f"missing source fields: {sorted(missing)}"


def test_package_stanzas_have_required_fields() -> None:
    for fields, lines in _package_stanzas():
        missing = PACKAGE_FIELDS - fields.keys()
        assert not missing, f"{lines[0]!r}: missing package fields: {sorted(missing)}"


def test_synopsis_does_not_start_with_package_name() -> None:
    """lintian: description-starts-with-package-name (E:)."""
    for fields, _lines in _package_stanzas():
        package = fields["Package"]
        synopsis = fields["Description"].splitlines()[0]
        assert synopsis, f"{package}: empty synopsis"
        assert not synopsis.lower().startswith(
            package.lower()
        ), f"{package}: synopsis starts with the package name: {synopsis!r}"
        assert (
            len(synopsis) <= 80
        ), f"{package}: synopsis too long ({len(synopsis)} chars)"


def test_extended_description_lines_are_indented() -> None:
    """Extended description lines must start with a space."""
    for _fields, lines in _package_stanzas():
        start = next(
            i for i, line in enumerate(lines) if line.startswith("Description:")
        )
        for line in lines[start + 1 :]:
            if _FIELD_RE.match(line):
                break
            assert line.startswith(
                (" ", "\t")
            ), f"unindented description line in {lines[0]!r}: {line!r}"


def test_no_tab_characters_in_control() -> None:
    """Tabs are not allowed in debian control files."""
    for i, line in enumerate(CONTROL.read_text(encoding="utf-8").splitlines(), 1):
        assert "\t" not in line, f"tab character on line {i}"
