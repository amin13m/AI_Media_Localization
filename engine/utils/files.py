"""Filesystem helpers (atomic JSON writes, hashing, safe names)."""
from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
from pathlib import Path
from typing import Any

from engine.core.exceptions import StatePersistenceError
from engine.models.schemas import to_json


def sha256_file(path: str | Path, chunk_size: int = 1024 * 1024) -> str:
    digest = hashlib.sha256()
    with open(path, "rb") as handle:
        while True:
            block = handle.read(chunk_size)
            if not block:
                break
            digest.update(block)
    return digest.hexdigest()


def sha256_text(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def sha256_json(payload: Any) -> str:
    canonical = json.dumps(payload, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    return sha256_text(canonical)


def write_text_atomic(path: str | Path, text: str, encoding: str = "utf-8") -> Path:
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp")
    try:
        tmp.write_text(text, encoding=encoding, newline="\n")
        os.replace(tmp, path)
    except OSError as exc:
        try:
            tmp.unlink(missing_ok=True)
        except OSError:
            pass
        raise StatePersistenceError(
            f"Cannot write file: {path} ({exc})", code="FILE_WRITE_FAILED",
            details={"path": str(path)},
        ) from exc
    return path


def write_json_atomic(path: str | Path, payload: Any) -> Path:
    return write_text_atomic(path, to_json(payload) + "\n")


def read_json(path: str | Path) -> Any:
    path = Path(path)
    return json.loads(path.read_text(encoding="utf-8"))


def sanitize_name(name: str, *, fallback: str = "course", max_length: int = 80) -> str:
    """Make a string safe for use as a directory / file-name component."""
    cleaned = name.strip().replace(" ", "_")
    cleaned = re.sub(r"[^\w\-\.]+", "_", cleaned, flags=re.UNICODE)
    cleaned = re.sub(r"_+", "_", cleaned).strip("._-")
    if not cleaned:
        cleaned = fallback
    return cleaned[:max_length]


def copy_file(src: str | Path, dst: str | Path) -> Path:
    src, dst = Path(src), Path(dst)
    dst.parent.mkdir(parents=True, exist_ok=True)
    if src.resolve() != dst.resolve():
        shutil.copy2(src, dst)
    return dst


def safe_rmtree(path: str | Path, *, root: str | Path) -> bool:
    """Remove ``path`` only when it is strictly inside ``root``.

    Used by ``--force`` to clear engine-owned job outputs without ever being
    able to touch source projects or unrelated directories.
    """
    path = Path(path).resolve()
    root = Path(root).resolve()
    try:
        path.relative_to(root)
    except ValueError:
        return False
    if path == root or not path.exists():
        return False
    shutil.rmtree(path, ignore_errors=False)
    return True
