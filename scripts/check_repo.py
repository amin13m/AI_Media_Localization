#!/usr/bin/env python3
"""Repository hygiene checks for the AI Media Localization Engine (stdlib only).

What is checked
---------------
* required repository files exist (docs, agent tooling, CI workflow, engine
  entry points, examples, licence, environment template);
* no committed secrets: API-key/token/private-key patterns, or ``.env`` files
  other than ``.env.example``;
* no generated media, model weights, archives, databases, caches or oversized
  files (default limit 1 MiB);
* no runtime artefacts (``outputs/``, ``logs/``, ``inputs/``, ``*_report.json``)
  or machine-specific absolute paths in first-party files (vendored
  ``subsystems/`` are excluded from the path check because their upstream
  README/code is preserved verbatim);
* when the directory is a git repository: ``.gitignore`` rules really ignore
  secrets, runtime folders, models and media, and do **not** ignore agent
  tooling, the example SRT, ``.env.example`` or the TTS ``src/models`` package;
* with ``--links``: every relative Markdown link and ``#anchor`` resolves.

The file set examined is the git index plus untracked non-ignored files when
the repository has been initialised, otherwise a conservative walk of the
working tree.  Only the Python standard library is used.
"""
from __future__ import annotations

import argparse
import os
import re
import subprocess
import sys
from pathlib import Path
from urllib.parse import unquote

REPO_ROOT = Path(__file__).resolve().parents[1]

REQUIRED_FILES = (
    "README.md",
    "LICENSE",
    "AGENTS.md",
    ".gitignore",
    ".env.example",
    "pyproject.toml",
    "requirements.txt",
    "main.py",
    "configs/engine.yaml",
    "examples/smoke_translation/episode.srt",
    "examples/README.md",
    "engine/config/settings.py",
    "engine/core/orchestrator.py",
    "engine/adapters/base.py",
    "docs/ARCHITECTURE.md",
    "docs/API_CONTRACTS.md",
    "docs/WORKFLOW.md",
    "docs/TESTING.md",
    "docs/TEST_REPORT.md",
    "docs/PROJECT_METRICS.md",
    "docs/KNOWN_LIMITATIONS.md",
    "docs/DEVELOPMENT.md",
    "scripts/collect_metrics.py",
    "scripts/measure_coverage.py",
    "scripts/check_repo.py",
    "AGENTS.md",
    ".agents/README.md",
    ".agents/instructions/architecture.md",
    ".agents/instructions/testing.md",
    ".agents/instructions/documentation.md",
    ".agents/instructions/repository-maintenance.md",
    ".agents/prompts/add-adapter.md",
    ".agents/prompts/diagnose-stage-failure.md",
    ".agents/prompts/release-checklist.md",
    ".github/copilot-instructions.md",
    ".github/workflows/tests.yml",
    "subsystems/README.md",
    "subsystems/ocr/README.md",
    "subsystems/translation/.gitignore",
    "subsystems/tts/.gitignore",
    "subsystems/ocr/.gitignore",
)

# Paths that must be ignored by git (secrets, runtime state, models, media).
EXPECTED_IGNORED = (
    ".env",
    ".env.local",
    "configs/engine.local.yaml",
    "outputs/course/metadata/job.json",
    "logs/job_1.log",
    "logs/engine.log",
    "inputs/course/episode.srt",
    "smoke_report.json",
    "audio.wav",
    "image.png",
    "clip.mp4",
    "model.pth",
    "subsystems/translation/.env",
    "subsystems/translation/input/lesson.srt",
    "subsystems/translation/output/translated_fa.srt",
    "subsystems/translation/model_cache.json",
    "subsystems/tts/.env",
    "subsystems/tts/models/xtts_v2/model.pth",
    "subsystems/tts/voices/male1.wav",
    "subsystems/tts/coqui-ai-TTS/setup.py",
    "subsystems/tts/f5env/Scripts/python.exe",
    "subsystems/tts/output/segment.wav",
    "subsystems/tts/temp/chunk.wav",
    "subsystems/tts/checkpoint/state.json",
    "subsystems/tts/logs/run.log",
    "subsystems/ocr/.venv/pyvenv.cfg",
    "subsystems/ocr/models/ppocrv6_det/inference.pdmodel",
    "subsystems/ocr/input/page.png",
    "subsystems/ocr/output/result.json",
    "__pycache__/module.cpython-311.pyc",
)

# Paths that must NOT be ignored (source, docs, agent tooling, examples).
EXPECTED_TRACKED = (
    "AGENTS.md",
    ".agents/README.md",
    ".agents/instructions/architecture.md",
    ".agents/prompts/add-adapter.md",
    ".github/copilot-instructions.md",
    ".github/workflows/tests.yml",
    ".env.example",
    "examples/smoke_translation/episode.srt",
    "README.md",
    "pyproject.toml",
    "configs/engine.yaml",
    "docs/ARCHITECTURE.md",
    "scripts/check_repo.py",
    "main.py",
    "engine/adapters/translation_adapter.py",
    "tests/helpers.py",
    "subsystems/translation/config.py",
    "subsystems/translation/modules/quality_checker.py",
    "subsystems/translation/README.md",
    "subsystems/tts/src/models/voice.py",
    "subsystems/tts/src/models/__init__.py",
    "subsystems/tts/src/engine/xtts_engine.py",
    "subsystems/tts/src/quality/quality_manager.py",
    "subsystems/tts/config/voices.yaml",
    "subsystems/tts/README.md",
    "subsystems/ocr/config.py",
    "subsystems/ocr/engines/ppocr_engine.py",
    "subsystems/ocr/test/test_all.py",
    "subsystems/ocr/README.md",
)

MAX_FILE_BYTES = 1_000_000  # 1 MiB; the largest tracked file is an upstream README

FORBIDDEN_SUFFIXES = {
    # audio / video
    ".wav", ".mp3", ".flac", ".m4a", ".ogg", ".opus", ".aac",
    ".mp4", ".mkv", ".mov", ".avi", ".webm", ".wmv", ".flv", ".m4v", ".mpg", ".mpeg",
    ".ts", ".m2ts",
    # images
    ".jpg", ".jpeg", ".png", ".bmp", ".tif", ".tiff", ".webp", ".gif",
    # subtitles other than the committed example
    ".srt", ".vtt", ".ass", ".ssa", ".sub",
    # model weights / tensors
    ".pth", ".pt", ".ckpt", ".safetensors", ".onnx", ".h5", ".pb", ".tflite",
    ".gguf", ".ggml", ".npy", ".npz", ".faiss", ".pkl", ".pickle", ".joblib",
    # compiled / archives / databases
    ".pyc", ".pyo", ".pyd", ".so", ".dll", ".exe", ".bin",
    ".zip", ".tar", ".tgz", ".gz", ".7z", ".rar", ".whl", ".egg",
    ".db", ".sqlite", ".sqlite3", ".log", ".tmp", ".bak", ".swp", ".swo",
    ".pem", ".key", ".p12", ".pfx", ".jks",
}
ALLOWED_SRT_PREFIX = "examples/"
FORBIDDEN_BASENAMES = {"id_rsa", "id_ed25519", "auth.json", "netrc", "_netrc",
                       "credentials.json", "secrets.json", "thumbs.db", ".ds_store"}
FORBIDDEN_PATH_PARTS = {"__pycache__", ".venv", "venv", "f5env", "env_xtts", "indextts_env",
                        ".pytest_cache", ".mypy_cache", ".ruff_cache", "node_modules",
                        "coqui-ai-TTS"}
RUNTIME_PREFIXES = ("outputs/", "logs/", "inputs/", "subsystems/translation/output/",
                    "subsystems/translation/input/", "subsystems/tts/output/",
                    "subsystems/tts/input/", "subsystems/tts/temp/", "subsystems/tts/checkpoint/",
                    "subsystems/tts/logs/", "subsystems/tts/failed/", "subsystems/ocr/output/",
                    "subsystems/ocr/input/")
REPORT_SUFFIX = "_report.json"

# (label, compiled regex).  The matched text is never printed.
SECRET_PATTERNS = (
    ("private-key block", re.compile(r"-----BEGIN (?:[A-Z0-9 ]+ )?PRIVATE KEY-----")),
    ("AWS access key id", re.compile(r"\bAKIA[0-9A-Z]{16}\b")),
    ("GitHub token", re.compile(r"\b(?:ghp|gho|ghu|ghs|ghr)_[A-Za-z0-9]{30,}\b")),
    ("GitHub fine-grained token", re.compile(r"\bgithub_pat_[A-Za-z0-9_]{20,}\b")),
    ("sk- API key", re.compile(r"\bsk-(?:or-v1-|proj-)?[A-Za-z0-9_-]{24,}\b")),
    ("Slack token", re.compile(r"\bxox[baprs]-[A-Za-z0-9-]{10,}\b")),
    ("Google API key", re.compile(r"\bAIza[0-9A-Za-z_\-]{35}\b")),
    ("hard-coded credential assignment", re.compile(
        r"(?i)\b(?:api[_-]?key|secret[_-]?key|access[_-]?token|auth[_-]?token|password|passwd)"
        r"\s*[:=]\s*['\"][A-Za-z0-9_./+\-]{16,}['\"]")),
)

# Absolute machine paths in first-party files (not vendored subsystems).
MACHINE_PATH_RE = re.compile(r"\b[A-Za-z]:\\|/(?:Users|home)/[A-Za-z0-9_.-]+/")

TEXT_SUFFIXES = {".py", ".md", ".txt", ".yaml", ".yml", ".toml", ".json", ".cfg", ".ini",
                 ".bat", ".cmd", ".ps1", ".sh", ".srt", ".html", ".css", ".js", ".gitignore",
                 ".example", ".gitattributes", ""}


def _git(args: list[str]) -> subprocess.CompletedProcess[bytes]:
    return subprocess.run(["git", *args], cwd=str(REPO_ROOT), stdout=subprocess.PIPE,
                          stderr=subprocess.PIPE)


def has_git_repo() -> bool:
    return (REPO_ROOT / ".git").exists()


def candidate_files() -> list[Path]:
    """Files that would be committed: index + untracked non-ignored, or a walk."""
    if has_git_repo():
        proc = _git(["ls-files", "-z", "--cached", "--others", "--exclude-standard"])
        if proc.returncode == 0:
            names = [n for n in proc.stdout.decode("utf-8", "replace").split("\0") if n]
            return sorted(p for p in (REPO_ROOT / n for n in names) if p.is_file())
    found: list[Path] = []
    for dirpath, dirnames, filenames in os.walk(REPO_ROOT):
        dirnames[:] = sorted(d for d in dirnames if d not in {
            ".git", "__pycache__", ".venv", "venv", "f5env", "env_xtts", "indextts_env",
            "node_modules", "coqui-ai-TTS"})
        rel_dir = Path(dirpath).relative_to(REPO_ROOT).as_posix()
        if rel_dir in ("outputs", "logs", "inputs"):
            dirnames[:] = []
            continue
        for filename in sorted(filenames):
            found.append(Path(dirpath) / filename)
    return sorted(p for p in found if p.is_file())


def is_allowed_env_example(path: Path) -> bool:
    return path.name == ".env.example"


def is_env_file(path: Path) -> bool:
    return path.name == ".env" or (path.name.startswith(".env.") and not is_allowed_env_example(path))


def looks_text(path: Path) -> bool:
    if path.suffix.lower() in TEXT_SUFFIXES or path.name in {".gitignore", ".env.example", "LICENSE"}:
        return True
    try:
        with path.open("rb") as handle:
            return b"\0" not in handle.read(1024)
    except OSError:
        return False


def scan_files(files: list[Path]) -> list[str]:
    problems: list[str] = []

    for rel in REQUIRED_FILES:
        if not (REPO_ROOT / rel).is_file():
            problems.append(f"required file missing: {rel}")

    for path in files:
        rel = path.relative_to(REPO_ROOT).as_posix()
        lower = rel.lower()
        name = path.name
        try:
            size = path.stat().st_size
        except OSError as exc:  # pragma: no cover - defensive
            problems.append(f"{rel}: cannot stat ({exc})")
            continue

        if is_env_file(path):
            problems.append(f"environment/secret file must not be committed: {rel}")
        if lower.endswith(REPORT_SUFFIX) and not lower.startswith("examples/"):
            problems.append(f"generated report file must not be committed: {rel}")
        if name.lower() in FORBIDDEN_BASENAMES:
            problems.append(f"forbidden file name: {rel}")
        suffix = path.suffix.lower()
        if suffix in FORBIDDEN_SUFFIXES:
            if suffix == ".srt" and lower.startswith(ALLOWED_SRT_PREFIX):
                pass  # committed example input
            else:
                problems.append(f"forbidden file type ({suffix}): {rel}")
        parts = set(Path(rel).parts)
        bad_parts = sorted(parts & FORBIDDEN_PATH_PARTS)
        if bad_parts:
            problems.append(f"cache/vendored environment path ({', '.join(bad_parts)}): {rel}")
        if rel.startswith(RUNTIME_PREFIXES):
            problems.append(f"runtime artefact path: {rel}")
        if size > MAX_FILE_BYTES:
            problems.append(f"file larger than {MAX_FILE_BYTES} bytes ({size}): {rel}")

        if not looks_text(path):
            continue
        try:
            text = path.read_text(encoding="utf-8", errors="replace")
        except OSError as exc:  # pragma: no cover - defensive
            problems.append(f"{rel}: cannot read ({exc})")
            continue
        for lineno, line in enumerate(text.splitlines(), start=1):
            for label, pattern in SECRET_PATTERNS:
                if pattern.search(line):
                    problems.append(f"{rel}:{lineno}: possible secret ({label})")
        if not rel.startswith("subsystems/") and rel not in {
            "scripts/check_repo.py", ".gitignore", "subsystems/README.md",
        }:
            for lineno, line in enumerate(text.splitlines(), start=1):
                if MACHINE_PATH_RE.search(line):
                    problems.append(f"{rel}:{lineno}: machine-specific absolute path")
    return problems


def check_ignores() -> list[str]:
    problems: list[str] = []
    if not has_git_repo():
        return problems

    def ignored(path: str) -> bool | None:
        proc = _git(["check-ignore", "-q", "--", path])
        if proc.returncode == 0:
            return True
        if proc.returncode == 1:
            return False
        return None

    for path in EXPECTED_IGNORED:
        state = ignored(path)
        if state is None:
            problems.append(f"git check-ignore failed for {path!r}; not a git repository?")
        elif not state:
            problems.append(f"NOT ignored but should be (secret/runtime/asset rule missing): {path}")
    for path in EXPECTED_TRACKED:
        state = ignored(path)
        if state is None:
            problems.append(f"git check-ignore failed for {path!r}; not a git repository?")
        elif state:
            problems.append(f"ignored but must be tracked (over-broad ignore rule): {path}")
    return problems


# --------------------------------------------------------------------------- links
FENCE_RE = re.compile(r"^(```+|~~~+)")
HEADING_RE = re.compile(r"^(#{1,6})\s+(.*?)\s*#*\s*$")
INLINE_CODE_RE = re.compile(r"`+[^`]*`+")
INLINE_LINK_RE = re.compile(r"!?\[[^\]]*\]\(\s*<?([^()<>\s]+)>?(?:\s+[\"'][^\"']*[\"'])?\s*\)")
REF_LINK_RE = re.compile(r"^\[([^\]]+)\]:\s*<?(\S+?)>?(?:\s+[\"'].*[\"'])?\s*$")


def github_slug(text: str) -> str:
    """Approximate GitHub heading slug: lowercase, drop punctuation, spaces -> '-'."""
    text = text.strip().lower()
    text = re.sub(r"<[^>]+>", "", text)          # inline HTML tags
    text = re.sub(r"!?\[([^\]]*)\]\([^)]*\)", r"\1", text)  # markdown links -> label
    text = text.replace("`", "")
    text = re.sub(r"[^\w\s-]", "", text, flags=re.UNICODE)
    return text.replace(" ", "-")


def markdown_without_fences(text: str) -> str:
    lines: list[str] = []
    fence: str | None = None
    for line in text.splitlines():
        marker = FENCE_RE.match(line.lstrip())
        if marker:
            token = marker.group(1)[:3]
            if fence is None:
                fence = token
                lines.append("")
                continue
            if token == fence:
                fence = None
                lines.append("")
                continue
        lines.append("" if fence is not None else line)
    return "\n".join(lines)


def anchors_of(markdown_file: Path) -> set[str]:
    text = markdown_file.read_text(encoding="utf-8", errors="replace")
    anchors: set[str] = set()
    seen: dict[str, int] = {}
    for line in markdown_without_fences(text).splitlines():
        match = HEADING_RE.match(line)
        if not match:
            continue
        base = github_slug(match.group(2))
        if not base:
            continue
        count = seen.get(base, 0)
        anchor = base if count == 0 else f"{base}-{count}"
        seen[base] = count + 1
        anchors.add(anchor)
    return anchors


def extract_links(text: str) -> list[str]:
    clean = markdown_without_fences(text)
    links: list[str] = []
    for line in clean.splitlines():
        ref = REF_LINK_RE.match(line)
        if ref:
            links.append(ref.group(2))
            continue
        without_code = INLINE_CODE_RE.sub("", line)
        for match in INLINE_LINK_RE.finditer(without_code):
            links.append(match.group(1))
    return links


def check_links(files: list[Path]) -> tuple[list[str], int]:
    problems: list[str] = []
    md_files = [p for p in files if p.suffix.lower() == ".md"]
    anchor_cache: dict[Path, set[str]] = {}
    checked = 0
    for path in md_files:
        rel = path.relative_to(REPO_ROOT).as_posix()
        text = path.read_text(encoding="utf-8", errors="replace")
        for target in extract_links(text):
            target = target.strip()
            if not target or target.startswith(("http://", "https://", "mailto:", "tel:", "data:")):
                continue
            if target.startswith("#"):
                target_path, fragment = "", target[1:]
            else:
                before, _, fragment = target.partition("#")
                target_path = unquote(before)
            checked += 1
            if target_path:
                if any(ch in target_path for ch in "<>{}"):
                    continue  # placeholder in a template/snippet
                resolved = (path.parent / target_path).resolve()
            else:
                resolved = path.resolve()
            try:
                resolved.relative_to(REPO_ROOT.resolve())
            except ValueError:
                problems.append(f"{rel}: link escapes the repository: {target}")
                continue
            if not resolved.exists():
                problems.append(f"{rel}: broken relative link: {target}")
                continue
            if fragment and resolved.suffix.lower() == ".md" and resolved.is_file():
                key = resolved
                if key not in anchor_cache:
                    anchor_cache[key] = anchors_of(key)
                wanted = fragment if fragment in anchor_cache[key] else unquote(fragment)
                if wanted not in anchor_cache[key]:
                    problems.append(f"{rel}: missing heading anchor: {target}")
    return problems, checked


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Repository hygiene checks (stdlib only).")
    parser.add_argument("--links", action="store_true",
                        help="also validate relative Markdown links and heading anchors")
    args = parser.parse_args(argv)

    files = candidate_files()
    problems = scan_files(files)
    problems += check_ignores()
    link_count = 0
    if args.links:
        link_problems, link_count = check_links(files)
        problems += link_problems

    print(f"check_repo: scanned {len(files)} candidate files"
          + (" (git index + untracked non-ignored)" if has_git_repo() else " (working tree walk)"))
    print(f"check_repo: required files {len(REQUIRED_FILES)}, ignore expectations "
          f"{len(EXPECTED_IGNORED) + len(EXPECTED_TRACKED)}"
          + (f", markdown links {link_count}" if args.links else ""))
    if problems:
        print(f"check_repo: FAILED with {len(problems)} problem(s):")
        for problem in problems:
            print(f"  - {problem}")
        return 1
    print("check_repo: OK")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
