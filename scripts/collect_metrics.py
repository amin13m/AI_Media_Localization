#!/usr/bin/env python3
"""Collect reproducible, evidence-based source metrics for the repository.

Uses only the Python standard library (``ast`` + ``tokenize``).  The numbers
reported by this script are the ones documented in ``docs/PROJECT_METRICS.md``.

Counting rules
--------------
* Files are selected from explicit repository-relative roots.  Generated and
  runtime directories (``outputs``, ``logs``, ``inputs``, ``.git``, virtual
  environments, caches, model/audio/image assets) are never inspected.
* ``physical_lines``  : every line in the file (including blanks/comments).
* ``source_lines``    : non-blank lines minus lines whose stripped form starts
                        with ``#`` (docstrings are counted as source).
* ``logical_lines``   : ``tokenize.NEWLINE`` tokens; a statement spread over
                        several physical lines counts once and each simple
                        statement on a ``;``-separated line counts once.
* ``classes``         : ``ast.ClassDef`` nodes (all nesting levels).
* ``functions``       : ``ast.FunctionDef`` + ``ast.AsyncFunctionDef`` nodes;
                        ``methods`` are those defined directly inside a class
                        body, the rest are ``other_functions`` (nested
                        functions included).  Lambdas are not counted.
* ``packages``        : directories containing ``__init__.py``.
* ``modules``         : Python files (one module per file, including package
                        markers; ``modules_without_init`` excludes those).

The script prints a Markdown summary by default and JSON with ``--json``.
"""
from __future__ import annotations

import argparse
import ast
import io
import json
import sys
import tokenize
from dataclasses import asdict, dataclass
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]


@dataclass
class CodeMetrics:
    files: int = 0
    physical_lines: int = 0
    source_lines: int = 0
    logical_lines: int = 0
    blank_lines: int = 0
    comment_lines: int = 0
    classes: int = 0
    functions: int = 0
    methods: int = 0
    other_functions: int = 0
    packages: int = 0
    modules: int = 0

    def add(self, other: "CodeMetrics") -> None:
        for key, value in asdict(other).items():
            setattr(self, key, getattr(self, key) + value)


# Directory names that are never source, regardless of where they appear.
ALWAYS_IGNORED_PARTS = {"__pycache__", ".venv", "venv", "f5env", "env_xtts",
                        "indextts_env", ".git", "node_modules", ".mypy_cache",
                        ".pytest_cache", ".ruff_cache"}
# Repository-relative runtime/asset directories.  These are matched by path so
# that a *source* package called ``models`` (subsystems/tts/src/models) is kept.
IGNORED_PREFIXES = (
    "outputs", "logs", "inputs",
    "subsystems/tts/models", "subsystems/tts/output", "subsystems/tts/temp",
    "subsystems/tts/checkpoint", "subsystems/tts/logs", "subsystems/tts/failed",
    "subsystems/tts/voices", "subsystems/tts/input", "subsystems/tts/coqui-ai-TTS",
    "subsystems/ocr/models", "subsystems/ocr/output", "subsystems/ocr/input",
    "subsystems/ocr/debug",
    "subsystems/translation/output", "subsystems/translation/input",
    "subsystems/translation/debug",
)


def _is_ignored(rel: Path) -> bool:
    """Return True when a repository-relative path is not project source."""
    if set(rel.parts) & ALWAYS_IGNORED_PARTS:
        return True
    posix = rel.as_posix()
    return any(posix == prefix or posix.startswith(prefix + "/") for prefix in IGNORED_PREFIXES)


def python_files(rel_root: str) -> list[Path]:
    root = REPO_ROOT / rel_root
    if root.is_file():
        return [root] if root.suffix == ".py" else []
    if not root.is_dir():
        return []
    files = []
    for path in sorted(root.rglob("*.py")):
        rel = path.relative_to(REPO_ROOT)
        if _is_ignored(rel):
            continue
        files.append(path)
    return files


def measure_python_file(path: Path) -> CodeMetrics:
    rel = path.relative_to(REPO_ROOT)
    text = path.read_text(encoding="utf-8")
    lines = text.splitlines()
    blank = sum(1 for line in lines if not line.strip())
    comment = sum(1 for line in lines if line.strip().startswith("#"))
    logical = 0
    for tok in tokenize.generate_tokens(io.StringIO(text).readline):
        if tok.type == tokenize.NEWLINE:
            logical += 1

    tree = ast.parse(text, filename=str(rel))
    classes = 0
    methods = 0
    other_functions = 0

    def visit(node: ast.AST, in_class: bool) -> None:
        nonlocal classes, methods, other_functions
        for child in ast.iter_child_nodes(node):
            if isinstance(child, ast.ClassDef):
                classes += 1
                visit(child, True)
            elif isinstance(child, (ast.FunctionDef, ast.AsyncFunctionDef)):
                if in_class:
                    methods += 1
                    visit(child, False)
                else:
                    other_functions += 1
                    visit(child, False)
            else:
                visit(child, in_class)

    visit(tree, False)
    is_package_marker = path.name == "__init__.py"
    metrics = CodeMetrics(
        files=1,
        physical_lines=len(lines),
        source_lines=len(lines) - blank - comment,
        logical_lines=logical,
        blank_lines=blank,
        comment_lines=comment,
        classes=classes,
        functions=methods + other_functions,
        methods=methods,
        other_functions=other_functions,
        packages=0,
        modules=0 if is_package_marker else 1,
    )
    return metrics


def measure_python(rel_root: str) -> CodeMetrics:
    total = CodeMetrics()
    for path in python_files(rel_root):
        total.add(measure_python_file(path))
    total.packages = count_packages(rel_root)
    return total


def count_packages(rel_root: str) -> int:
    root = REPO_ROOT / rel_root
    if not root.is_dir():
        return 0
    count = 0
    for init in root.rglob("__init__.py"):
        rel = init.relative_to(REPO_ROOT)
        if _is_ignored(rel):
            continue
        count += 1
    return count


def markdown_files() -> list[Path]:
    files = []
    for pattern in ("README.md", "docs/*.md", "examples/*.md", "subsystems/*/README.md",
                    "subsystems/README.md", "AGENTS.md", ".agents/**/*.md", "scripts/*.md"):
        for path in sorted(REPO_ROOT.glob(pattern)):
            if path.is_file() and not _is_ignored(path.relative_to(REPO_ROOT)):
                files.append(path)
    return files


def count_markdown_lines(files: list[Path]) -> int:
    total = 0
    for path in files:
        total += len(path.read_text(encoding="utf-8").splitlines())
    return total


def build_report() -> dict:
    categories = {
        "engine": measure_python("engine"),
        "cli": measure_python("main.py"),
        "tests": measure_python("tests"),
        "subsystems": measure_python("subsystems"),
        "scripts": measure_python("scripts"),
    }
    code_total = CodeMetrics()
    for metrics in categories.values():
        code_total.add(metrics)

    docs = markdown_files()
    doc_groups: dict[str, dict[str, int]] = {}
    for label, pattern in (
        ("root_docs", ("README.md", "AGENTS.md")),
        ("docs_dir", ("docs/*.md",)),
        ("subsystem_readmes", ("subsystems/*/README.md", "subsystems/README.md")),
        ("agent_docs", (".agents/**/*.md",)),
        ("examples", ("examples/*.md",)),
        ("scripts", ("scripts/*.md",)),
    ):
        group_files = []
        for pat in pattern:
            for path in sorted(REPO_ROOT.glob(pat)):
                if path.is_file() and path in docs:
                    group_files.append(path)
        doc_groups[label] = {
            "files": len(group_files),
            "lines": count_markdown_lines(group_files),
        }

    docs_total_files = len(docs)
    docs_total_lines = count_markdown_lines(docs)

    # integration surface: concrete adapter classes in engine/adapters
    adapter_classes = []
    for name in ("translation_adapter.py", "tts_adapter.py", "ocr_adapter.py"):
        tree = ast.parse((REPO_ROOT / "engine" / "adapters" / name).read_text(encoding="utf-8"))
        adapter_classes.extend(
            n.name for n in tree.body
            if isinstance(n, ast.ClassDef) and n.name.endswith("Adapter")
        )

    # stage names declared as constants in engine/models/schemas.py
    schemas_src = (REPO_ROOT / "engine" / "models" / "schemas.py").read_text(encoding="utf-8")
    stage_constants = sorted(
        line.split("=", 1)[0].strip()
        for line in schemas_src.splitlines()
        if line.startswith("STAGE_") and not line.startswith("STAGE_ORDER")
    )

    report = {
        "assessment_reference_date": "2026-07-14",
        "repo_root": REPO_ROOT.name,
        "categories": {name: asdict(m) for name, m in categories.items()},
        "code_total": asdict(code_total),
        "engine_with_cli": asdict(_sum(categories["engine"], categories["cli"])),
        "docs": {
            "total_files": docs_total_files,
            "total_lines": docs_total_lines,
            "groups": doc_groups,
            "files": [str(p.relative_to(REPO_ROOT)).replace("\\", "/") for p in docs],
        },
        "adapters": adapter_classes,
        "stage_constants": stage_constants,
    }
    return report


def _sum(a: CodeMetrics, b: CodeMetrics) -> CodeMetrics:
    total = CodeMetrics()
    total.add(a)
    total.add(b)
    return total


def print_markdown(report: dict) -> None:
    print("| Category | Files | Physical | Source | Logical | Classes | Functions (methods) | Packages | Modules |")
    print("|---|---:|---:|---:|---:|---:|---:|---:|---:|")
    labels = {"engine": "Engine (`engine/`)", "cli": "CLI entry (`main.py`)",
              "tests": "Tests (`tests/`)", "subsystems": "Subsystems (`subsystems/`)",
              "scripts": "Tooling scripts (`scripts/`)"}
    for key, label in labels.items():
        m = report["categories"][key]
        print(f"| {label} | {m['files']} | {m['physical_lines']} | {m['source_lines']} | "
              f"{m['logical_lines']} | {m['classes']} | {m['functions']} ({m['methods']}) | "
              f"{m['packages']} | {m['modules']} |")
    t = report["code_total"]
    print(f"| **Total** | **{t['files']}** | **{t['physical_lines']}** | **{t['source_lines']}** | "
          f"**{t['logical_lines']}** | **{t['classes']}** | **{t['functions']} ({t['methods']})** | "
          f"**{t['packages']}** | **{t['modules']}** |")
    print()
    print("| Documentation group | Files | Lines |")
    print("|---|---:|---:|")
    for key, group in report["docs"]["groups"].items():
        print(f"| {key} | {group['files']} | {group['lines']} |")
    print(f"| **Total Markdown** | **{report['docs']['total_files']}** | **{report['docs']['total_lines']}** |")
    print()
    print("Adapters:", ", ".join(report["adapters"]))
    print("Stage constants:", ", ".join(report["stage_constants"]))


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--json", action="store_true", help="print the full report as JSON")
    args = parser.parse_args(argv)
    report = build_report()
    if args.json:
        print(json.dumps(report, indent=2, ensure_ascii=False))
    else:
        print_markdown(report)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
