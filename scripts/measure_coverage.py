#!/usr/bin/env python3
"""Measure stdlib-only line coverage of the engine while running the test suite.

``coverage.py`` is not a dependency of this project and is not installed in the
reference environment, so this script uses the standard library ``trace``
module plus ``dis.findlinestarts`` to compute an executable-line coverage
estimate.

Scope: ``engine/**/*.py`` and ``main.py``.  Tests, wrapped subsystems and
scripts are not part of the denominator.  The result is line coverage (not
branch coverage) and is intentionally reported as an estimate: ``trace`` does
not see code executed in subprocesses (the suite runs the CLI in-process) and
only records lines that are compiled into code objects.

Usage::

    python -X utf8 scripts/measure_coverage.py [--json]

This is slower than a normal test run (line tracing overhead).
"""
from __future__ import annotations

import argparse
import io
import json
import sys
import sysconfig
import time
import trace
import types
import unittest
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]


def executable_lines(path: Path) -> set[int]:
    """Line numbers of code objects compiled from ``path`` (via co_lines)."""
    source = path.read_text(encoding="utf-8")
    code = compile(source, str(path), "exec")
    lines: set[int] = set()
    stack = [code]
    while stack:
        current = stack.pop()
        for _start, _end, lineno in current.co_lines():
            if lineno is not None:
                lines.add(lineno)
        for const in current.co_consts:
            if isinstance(const, types.CodeType):
                stack.append(const)
    return lines


def target_files() -> list[Path]:
    files = [REPO_ROOT / "main.py"]
    files.extend(sorted((REPO_ROOT / "engine").rglob("*.py")))
    return files


def run(argv: list[str] | None = None) -> dict:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--json", action="store_true")
    args = parser.parse_args(argv)

    if str(REPO_ROOT) not in sys.path:
        sys.path.insert(0, str(REPO_ROOT))

    paths = sysconfig.get_paths()
    ignoredirs = [paths["stdlib"], paths["purelib"], paths["platlib"]]
    tracer = trace.Trace(count=True, trace=False, ignoredirs=ignoredirs)

    loader = unittest.defaultTestLoader
    suite = loader.discover(str(REPO_ROOT / "tests"), top_level_dir=str(REPO_ROOT))
    stream = io.StringIO()
    started = time.perf_counter()

    def run_tests() -> unittest.result.TestResult:
        runner = unittest.TextTestRunner(stream=stream, verbosity=1)
        return runner.run(suite)

    result = tracer.runfunc(run_tests)
    duration = time.perf_counter() - started

    counts = tracer.results().counts
    executed_by_file: dict[str, set[int]] = {}
    for (filename, lineno), count in counts.items():
        if count <= 0:
            continue
        try:
            resolved = str(Path(filename).resolve())
        except OSError:
            continue
        executed_by_file.setdefault(resolved, set()).add(lineno)

    files_report = []
    total_executable = 0
    total_executed = 0
    for path in target_files():
        executable = executable_lines(path)
        executed = executable & executed_by_file.get(str(path.resolve()), set())
        total_executable += len(executable)
        total_executed += len(executed)
        files_report.append({
            "file": path.relative_to(REPO_ROOT).as_posix(),
            "executable_lines": len(executable),
            "executed_lines": len(executed),
            "coverage_percent": round(100.0 * len(executed) / len(executable), 1) if executable else 0.0,
        })

    report = {
        "method": "stdlib trace.Trace(count=True) + co_lines(); line coverage, not branch coverage",
        "scope": "engine/**/*.py and main.py",
        "tests_run": result.testsRun,
        "failures": len(result.failures),
        "errors": len(result.errors),
        "skipped": len(result.skipped),
        "suite_duration_under_trace_sec": round(duration, 2),
        "executable_lines": total_executable,
        "executed_lines": total_executed,
        "coverage_percent": round(100.0 * total_executed / total_executable, 1) if total_executable else 0.0,
        "files": files_report,
    }
    if args.json:
        print(json.dumps(report, indent=2))
    else:
        print(f"tests: {report['tests_run']} run, {report['failures']} failures, "
              f"{report['errors']} errors, {report['skipped']} skipped, "
              f"{report['suite_duration_under_trace_sec']} s under trace")
        print(f"line coverage ({report['scope']}): {report['executed_lines']}/"
              f"{report['executable_lines']} executable lines = {report['coverage_percent']}%")
        print()
        print("| File | Executable | Executed | Coverage |")
        print("|---|---:|---:|---:|")
        for item in report["files"]:
            print(f"| `{item['file']}` | {item['executable_lines']} | {item['executed_lines']} | "
                  f"{item['coverage_percent']}% |")
    return report


if __name__ == "__main__":
    run()
