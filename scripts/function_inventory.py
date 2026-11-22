#!/usr/bin/env python3
"""Generate the complete inventory of functions/methods in DayZQt.

Walks the application source tree (excluding tests, scripts and the virtual
environment), then emits one markdown document per top-level package plus a
summary index.
"""

from __future__ import annotations

import argparse
import ast
import sys
from collections import Counter
from collections.abc import Sequence
from dataclasses import dataclass, field
from pathlib import Path

EXCLUDED_DIRS = {
    ".venv",
    ".git",
    "__pycache__",
    "tests",
    "scripts",
    "node_modules",
    ".mypy_cache",
    ".pytest_cache",
    ".ruff_cache",
}
EXCLUDED_SUFFIXES = {".venv", ".pyc"}


@dataclass
class FuncEntry:
    """A single function, method or nested definition."""

    name: str
    lineno: int
    kind: str
    is_async: bool
    decorators: list[str]
    is_private: bool
    is_dunder: bool
    signature: str
    returns: str
    doc: str


@dataclass
class ClassEntry:
    """A class with its bases, decorators and methods."""

    name: str
    lineno: int
    bases: list[str]
    decorators: list[str]
    doc: str
    methods: list[FuncEntry] = field(default_factory=list)
    nested_classes: list[ClassEntry] = field(default_factory=list)


@dataclass
class ModuleEntry:
    """A parsed Python module."""

    path: Path
    doc: str
    classes: list[ClassEntry] = field(default_factory=list)
    functions: list[FuncEntry] = field(default_factory=list)
    imports: int = 0


def find_sources(root: Path) -> list[Path]:
    """Return every application source file sorted by path."""
    files: list[Path] = []
    for path in root.rglob("*.py"):
        if EXCLUDED_DIRS & set(path.parts):
            continue
        if any(s in EXCLUDED_SUFFIXES for s in path.parts):
            continue
        files.append(path)
    return sorted(files)


def _safe_unparse(node: ast.AST | None) -> str:
    """Unparse a node, falling back to a placeholder on failure."""
    if node is None:
        return ""
    try:
        return ast.unparse(node)
    except Exception:  # pragma: no cover - defensive
        return "..."


def format_signature(node: ast.FunctionDef | ast.AsyncFunctionDef) -> str:
    """Build a compact ``name(args) -> ret`` string for a function node."""
    args = node.args
    parts: list[str] = []
    positional = list(args.posonlyargs) + list(args.args)
    defaults = list(args.defaults)
    first_default = len(positional) - len(defaults)
    for index, arg in enumerate(positional):
        text = arg.arg
        if index >= first_default:
            text += f"={_safe_unparse(defaults[index - first_default])}"
        parts.append(text)
    if args.vararg:
        parts.append("*" + args.vararg.arg)
    elif args.kwonlyargs:
        parts.append("*")
    for arg, default in zip(args.kwonlyargs, args.kw_defaults, strict=True):
        text = arg.arg
        if default is not None:
            text += f"={_safe_unparse(default)}"
        parts.append(text)
    if args.kwarg:
        parts.append("**" + args.kwarg.arg)
    sig = f"{node.name}({', '.join(parts)})"
    returns = _safe_unparse(node.returns)
    if returns:
        sig += f" -> {returns}"
    return sig


def first_doc(
    node: ast.AsyncFunctionDef | ast.FunctionDef | ast.ClassDef | ast.Module,
) -> str:
    """Return the first line of a node docstring, or an empty string."""
    doc = ast.get_docstring(node)
    if not doc:
        return ""
    return doc.strip().splitlines()[0].strip()


def classify(node: ast.FunctionDef | ast.AsyncFunctionDef) -> str:
    """Return the definition kind inferred from the decorators."""
    names = {_safe_unparse(d).split("(")[0].strip() for d in node.decorator_list}
    if "staticmethod" in names:
        return "staticmethod"
    if "classmethod" in names:
        return "classmethod"
    if "property" in names or "cached_property" in names:
        return "property"
    if any(n.endswith((".setter", ".getter", ".deleter")) for n in names):
        return "property"
    if any(n.endswith("pyqtSlot") for n in names):
        return "slot"
    return "function"


def collect_functions(node: ast.ClassDef | ast.Module) -> list[FuncEntry]:
    """Collect every function defined directly in a class or module body."""
    entries: list[FuncEntry] = []
    for child in node.body:
        if not isinstance(child, (ast.FunctionDef, ast.AsyncFunctionDef)):
            continue
        entries.append(
            FuncEntry(
                name=child.name,
                lineno=child.lineno,
                kind=classify(child),
                is_async=isinstance(child, ast.AsyncFunctionDef),
                decorators=[_safe_unparse(d) for d in child.decorator_list],
                is_private=child.name.startswith("_")
                and not child.name.startswith("__"),
                is_dunder=child.name.startswith("__") and child.name.endswith("__"),
                signature=format_signature(child),
                returns=_safe_unparse(child.returns),
                doc=first_doc(child),
            )
        )
    return entries


def collect_classes(tree: ast.Module) -> list[ClassEntry]:
    """Return the top-level classes of a module with their methods."""
    classes: list[ClassEntry] = []
    for node in tree.body:
        if not isinstance(node, ast.ClassDef):
            continue
        entry = ClassEntry(
            name=node.name,
            lineno=node.lineno,
            bases=[_safe_unparse(b) for b in node.bases],
            decorators=[_safe_unparse(d) for d in node.decorator_list],
            doc=first_doc(node),
            methods=collect_functions(node),
        )
        for child in node.body:
            if isinstance(child, ast.ClassDef):
                entry.nested_classes.append(
                    ClassEntry(
                        name=child.name,
                        lineno=child.lineno,
                        bases=[_safe_unparse(b) for b in child.bases],
                        decorators=[_safe_unparse(d) for d in child.decorator_list],
                        doc=first_doc(child),
                        methods=collect_functions(child),
                    )
                )
        classes.append(entry)
    return classes


def parse_module(path: Path) -> ModuleEntry:
    """Parse a single module and extract its structure."""
    source = path.read_text(encoding="utf-8", errors="replace")
    try:
        tree = ast.parse(source)
    except SyntaxError as exc:
        print(f"[warn] syntax error in {path}: {exc}", file=sys.stderr)
        return ModuleEntry(path=path, doc="")
    imports = sum(
        1 for node in ast.walk(tree) if isinstance(node, (ast.Import, ast.ImportFrom))
    )
    return ModuleEntry(
        path=path,
        doc=first_doc(tree),
        classes=collect_classes(tree),
        functions=collect_functions(tree),
        imports=imports,
    )


def render_function(fn: FuncEntry, prefix: str = "") -> str:
    """Render a single function line with kind, location and summary."""
    flags = [fn.kind]
    if fn.is_async:
        flags.append("async")
    if fn.is_private:
        flags.append("private")
    tag = ", ".join(flags)
    doc = f" - {fn.doc}" if fn.doc else ""
    decorators = (
        " [" + " ".join(f"@{d}" for d in fn.decorators) + "]" if fn.decorators else ""
    )
    return f"{prefix}- `{fn.signature}` `{tag}` (L{fn.lineno}){decorators}{doc}"


def render_class(klass: ClassEntry, depth: int = 0) -> list[str]:
    """Render a class block with its methods."""
    indent = "  " * depth
    bases = f"({', '.join(klass.bases)})" if klass.bases else ""
    lines = [
        f"{indent}- **class {klass.name}{bases}** - {klass.doc or 'no doc'} "
        f"(L{klass.lineno})"
    ]
    for nested in klass.nested_classes:
        lines.extend(render_class(nested, depth + 1))
    for method in klass.methods:
        lines.append(render_function(method, prefix=indent + "  "))
    return lines


def render_module(module: ModuleEntry, root: Path) -> str:
    """Render one module as a markdown section."""
    rel = module.path.relative_to(root)
    lines = [f"### `{rel}`", ""]
    if module.doc:
        lines += [f"> {module.doc}", ""]
    if not module.functions and not module.classes:
        lines += ["_(no functions)_", ""]
        return "\n".join(lines)
    if module.functions:
        lines += ["**Fonctions de module**", ""]
        for fn in module.functions:
            lines.append(render_function(fn))
        lines.append("")
    if module.classes:
        lines += ["**Classes**", ""]
        for klass in module.classes:
            lines.extend(render_class(klass))
    return "\n".join(lines)


def compute_stats(modules: Sequence[ModuleEntry]) -> Counter[str]:
    """Aggregate counts of modules, classes, functions and methods."""
    stats: Counter[str] = Counter()
    for module in modules:
        stats["modules"] += 1
        for fn in module.functions:
            stats["functions"] += 1
            stats["async"] += int(fn.is_async)
            stats[f"kind:{fn.kind}"] += 1
        for klass in module.classes:
            for entry in [klass, *klass.nested_classes]:
                stats["classes"] += 1
                for method in entry.methods:
                    stats["methods"] += 1
                    stats["async"] += int(method.is_async)
                    stats[f"kind:{method.kind}"] += 1
    return stats


def count_callables(modules: Sequence[ModuleEntry], root: Path) -> Counter[str]:
    """Count functions and methods grouped by their ``<top>/<sub>`` path."""
    counts: Counter[str] = Counter()
    for module in modules:
        parts = module.path.relative_to(root).parts
        key = "/".join(parts[:2]) if len(parts) > 2 else (parts[0] if parts else "?")
        counts[key] += len(module.functions)
        for klass in module.classes:
            for entry in [klass, *klass.nested_classes]:
                counts[key] += len(entry.methods)
    return counts


def build_index(
    stats: Counter[str],
    root: Path,
    modules: Sequence[ModuleEntry],
) -> str:
    """Build the summary index document."""
    lines = [
        "# DayZQt - Inventaire des fonctions",
        "",
        "Genere automatiquement par `scripts/function_inventory.py`.",
        "",
        "## Statistiques globales",
        "",
        f"- Modules analyses : {stats['modules']}",
        f"- Classes : {stats['classes']}",
        f"- Fonctions de module : {stats['functions']}",
        f"- Methodes : {stats['methods']}",
        f"- Total callable : {stats['functions'] + stats['methods']}",
        f"- Fonctions async : {stats['async']}",
        "",
        "## Repartition par type",
        "",
        "| Type | Nombre |",
        "| --- | ---: |",
    ]
    for key in sorted(k for k in stats if k.startswith("kind:")):
        lines.append(f"| {key.split(':', 1)[1]} | {stats[key]} |")

    lines += [
        "",
        "## Repartition par sous-paquet",
        "",
        "| Sous-paquet | Callables |",
        "| --- | ---: |",
    ]
    for key, value in sorted(
        count_callables(modules, root).items(), key=lambda kv: (-kv[1], kv[0])
    ):
        lines.append(f"| {key} | {value} |")

    lines += [
        "",
        "## Perimetre",
        "",
        "Le script recense les fonctions de module et les methodes de classe",
        "(y compris les classes imbriquees). Les closures definies a " "l'interieur",
        "d'une autre fonction ne sont pas comptees.",
        "",
        "## Fichiers generes",
        "",
    ]
    lines.append("- core.md / gui.md / (root).md - detail par paquet")
    lines.append(
        f"- functions.tsv - "
        f"{stats['functions'] + stats['methods']} lignes, une par callable"
    )
    return "\n".join(lines) + "\n"


def build_flat_tsv(modules: Sequence[ModuleEntry], root: Path) -> str:
    """Build a flat tab-separated list of every callable for quick lookups."""
    lines = ["file\tkind\tqualname\tasync\tprivate\tline\tsignature\tdoc"]
    for module in modules:
        rel = str(module.path.relative_to(root))
        for fn in module.functions:
            lines.append(_flat_row(rel, "", fn))
        for klass in module.classes:
            for entry in [klass, *klass.nested_classes]:
                prefix = f"{klass.name}."
                if entry is not klass:
                    prefix = f"{klass.name}.{entry.name}."
                for method in entry.methods:
                    lines.append(_flat_row(rel, prefix, method))
    return "\n".join(lines) + "\n"


def _flat_row(rel: str, prefix: str, fn: FuncEntry) -> str:
    """Format one TSV row for a function entry."""
    fields = [
        rel,
        fn.kind,
        f"{prefix}{fn.name}",
        "async" if fn.is_async else "",
        "private" if fn.is_private else "",
        str(fn.lineno),
        fn.signature,
        fn.doc,
    ]
    return "\t".join(f.replace("\t", " ") for f in fields)


def main(argv: Sequence[str] | None = None) -> int:
    """Generate the inventory documents under the output directory."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", default=".", help="project root")
    parser.add_argument("--out", default="docs/functions", help="output dir")
    args = parser.parse_args(argv)

    root = Path(args.root).resolve()
    out_dir = (root / args.out).resolve()
    out_dir.mkdir(parents=True, exist_ok=True)

    modules = [parse_module(path) for path in find_sources(root)]
    stats = compute_stats(modules)

    grouped: dict[str, list[ModuleEntry]] = {}
    for module in modules:
        rel = module.path.relative_to(root)
        top = rel.parts[0] if len(rel.parts) > 1 else "(root)"
        grouped.setdefault(top, []).append(module)

    (out_dir / "README.md").write_text(
        build_index(stats, root, modules), encoding="utf-8"
    )
    (out_dir / "functions.tsv").write_text(
        build_flat_tsv(modules, root), encoding="utf-8"
    )

    for top, mods in grouped.items():
        body = [
            f"# {top} - Fonctions",
            "",
            f"{len(mods)} module(s), "
            f"{sum(len(m.functions) for m in mods)} fonction(s) de module, "
            f"{sum(len(k.methods) for m in mods for k in m.classes)} methode(s).",
            "",
        ]
        for module in mods:
            body.append(render_module(module, root))
            body.append("")
        (out_dir / f"{top}.md").write_text("\n".join(body) + "\n", encoding="utf-8")

    print(
        f"{stats['modules']} modules, {stats['functions']} fonctions, "
        f"{stats['methods']} methodes -> {out_dir}"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
