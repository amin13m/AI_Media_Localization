"""Isolated in-process import context for the three projects.

Two of the source projects expose top-level modules named ``config`` (the SRT
translation project and the OCR project) and all three are written to be run
with their own directory as the working directory.  Importing them naively
into one interpreter would cause ``sys.modules`` collisions.

``project_import_context`` temporarily:
  * removes any cached modules that share the project's top-level names,
  * prepends the project directory to ``sys.path``,
  * changes the working directory to the project root,
and restores everything afterwards.  A process-wide lock serialises access
because ``sys.path``, ``sys.modules`` and the cwd are process-global.
"""
from __future__ import annotations

import contextlib
import importlib
import os
import sys
import threading
from pathlib import Path
from typing import Iterable, Iterator

PROJECT_IMPORT_LOCK = threading.RLock()


def _matches(module_name: str, top_level_names: tuple[str, ...]) -> bool:
    return any(module_name == top or module_name.startswith(top + ".") for top in top_level_names)


@contextlib.contextmanager
def project_import_context(
    project_dir: str | Path,
    top_level_names: Iterable[str],
    *,
    change_cwd: bool = True,
) -> Iterator[None]:
    project_dir = Path(project_dir).resolve()
    names = tuple(top_level_names)
    with PROJECT_IMPORT_LOCK:
        saved_modules = {
            name: module for name, module in list(sys.modules.items()) if _matches(name, names)
        }
        for name in saved_modules:
            sys.modules.pop(name, None)
        saved_path = list(sys.path)
        try:
            saved_cwd = os.getcwd()
        except OSError:  # pragma: no cover - defensive
            saved_cwd = None
        sys.path.insert(0, str(project_dir))
        if change_cwd:
            os.chdir(project_dir)
        try:
            yield
        finally:
            # Drop modules imported inside the context so they don't leak into
            # other projects' namespaces.
            for name in [n for n in list(sys.modules) if _matches(n, names) and n not in saved_modules]:
                sys.modules.pop(name, None)
            sys.modules.update(saved_modules)
            sys.path[:] = saved_path
            if saved_cwd is not None:
                try:
                    os.chdir(saved_cwd)
                except OSError:  # pragma: no cover - defensive
                    pass


def import_from_project(project_dir: str | Path, top_level: str, dotted_name: str):
    """Import ``dotted_name`` while the project's directory is first on sys.path."""
    with project_import_context(project_dir, (top_level,)):
        return importlib.import_module(dotted_name)
