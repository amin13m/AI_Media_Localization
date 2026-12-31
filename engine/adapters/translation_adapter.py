"""Adapter around the *SRT to Persian Translation Pipeline* (``str to dub``).

Verified project interface used (see ``docs/API_CONTRACTS.md``):

* ``modules.srt_reader.SRTReader.read(path) -> list[str]``
* ``modules.chunker.Chunker.split(lines, size=20) -> list[list[str]]``
* ``modules.file_manager.FileManager.save_text(path, text)`` / ``load_text(path)``
* ``modules.translation_service.TranslationService().translate_chunk(chunk, output_file) -> bool``
* project ``config`` module: ``MODEL``, ``OLLAMA_URL``, ``MAX_RETRY``,
  ``WORD_DIFFERENCE``, ``TEMPERATURE``, ``TOP_P``, ``CHUNK_LINES`` (unused).

The project does not export a translated SRT; it only writes per-chunk text
files.  This adapter therefore drives the project's own chunk pipeline and
re-assembles a Persian SRT from the original cue indices/timestamps in the
engine layer.
"""
from __future__ import annotations

import importlib
import json
import logging
import re
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path
from types import SimpleNamespace
from typing import Any

from engine.adapters.base import BaseTranslationAdapter
from engine.adapters.project_loader import project_import_context
from engine.core.exceptions import (
    AdapterDependencyError,
    TranslationBackendError,
    TranslationError,
    TranslationInputError,
    TranslationOutputError,
)
from engine.core.logging_utils import get_logger
from engine.models.schemas import (
    ChunkResult,
    ChunkStatus,
    SubtitleCue,
    TranslationResult,
)
from engine.utils.srt import (
    SrtFormatError,
    parse_srt_file,
    validate_translated_srt,
    write_srt_file,
)

_TRANSLATION_TOP_LEVEL = ("config", "modules")


class TranslationAdapter(BaseTranslationAdapter):
    def __init__(
        self,
        project_dir: str | Path,
        *,
        chunk_lines: int | None = None,
        max_chunk_attempts: int = 2,
        preflight: bool = True,
        modules: SimpleNamespace | None = None,
        logger: logging.Logger | None = None,
    ) -> None:
        self.project_dir = Path(project_dir).resolve()
        self.chunk_lines = chunk_lines
        self.max_chunk_attempts = max(1, int(max_chunk_attempts))
        self.preflight = bool(preflight)
        self._injected_modules = modules
        self.logger = logger or get_logger("adapters.translation")

    # ------------------------------------------------------------------ API
    def translate_srt(
        self,
        source_srt: Path,
        work_dir: Path,
        translated_srt_path: Path,
        *,
        reuse_existing: bool = True,
        force: bool = False,
    ) -> TranslationResult:
        source_srt = Path(source_srt).resolve()
        work_dir = Path(work_dir).resolve()
        translated_srt_path = Path(translated_srt_path).resolve()
        if not source_srt.is_file():
            raise TranslationInputError(
                f"SRT file not found: {source_srt}", code="SRT_NOT_FOUND",
                details={"path": str(source_srt)},
            )
        if not self.project_dir.is_dir():
            raise TranslationError(
                f"Translation project directory not found: {self.project_dir}",
                code="TRANSLATION_PROJECT_NOT_FOUND",
                details={"project_dir": str(self.project_dir)},
            )

        if self._injected_modules is not None:
            return self._run(
                self._injected_modules, source_srt, work_dir, translated_srt_path,
                reuse_existing=reuse_existing, force=force,
            )

        try:
            with project_import_context(self.project_dir, _TRANSLATION_TOP_LEVEL):
                bundle = self._load_project_modules()
                return self._run(
                    bundle, source_srt, work_dir, translated_srt_path,
                    reuse_existing=reuse_existing, force=force,
                )
        except (TranslationError,):
            raise
        except ModuleNotFoundError as exc:
            raise AdapterDependencyError(
                f"Translation project dependency missing: {exc.name}. "
                "Install the translation project's requirements (pysrt, requests) "
                "in the interpreter running the engine.",
                code="TRANSLATION_DEPENDENCY_MISSING",
                details={"missing_module": exc.name, "project_dir": str(self.project_dir)},
                cause=exc, stage="translation",
            ) from exc
        except Exception as exc:  # project code raised an unexpected error
            raise TranslationError(
                f"Unexpected error while running the translation project: {type(exc).__name__}: {exc}",
                code="TRANSLATION_UNEXPECTED",
                details={"project_dir": str(self.project_dir)},
                cause=exc, stage="translation",
            ) from exc

    # ------------------------------------------------------------- internals
    def _load_project_modules(self) -> SimpleNamespace:
        config = importlib.import_module("config")
        srt_reader = importlib.import_module("modules.srt_reader")
        chunker = importlib.import_module("modules.chunker")
        translator_mod = importlib.import_module("modules.translator")
        service_mod = importlib.import_module("modules.translation_service")
        file_manager_mod = importlib.import_module("modules.file_manager")
        return SimpleNamespace(
            config=config,
            SRTReader=srt_reader.SRTReader,
            Chunker=chunker.Chunker,
            Translator=translator_mod.Translator,
            TranslationService=service_mod.TranslationService,
            FileManager=file_manager_mod.FileManager,
        )

    def _preflight_backend(self, cfg: Any) -> None:
        url = str(getattr(cfg, "OLLAMA_URL", "http://localhost:11434/api/chat"))
        model = str(getattr(cfg, "MODEL", ""))
        parsed = urllib.parse.urlparse(url)
        tags_url = urllib.parse.urlunparse((parsed.scheme or "http", parsed.netloc, "/api/tags", "", "", ""))
        try:
            with urllib.request.urlopen(tags_url, timeout=5) as response:  # noqa: S310 - local backend URL
                payload = json.loads(response.read().decode("utf-8", errors="replace"))
        except (urllib.error.URLError, OSError, ValueError) as exc:
            raise TranslationBackendError(
                f"Translation backend is not reachable at {tags_url}: {exc}. "
                "Start Ollama and make sure the configured model is installed.",
                code="TRANSLATION_BACKEND_UNREACHABLE",
                details={"tags_url": tags_url, "ollama_url": url, "model": model},
                retryable=True, stage="translation", cause=exc if isinstance(exc, BaseException) else None,
            ) from exc

        names = set()
        for entry in payload.get("models", []) if isinstance(payload, dict) else []:
            if isinstance(entry, dict):
                for key in ("name", "model"):
                    if entry.get(key):
                        names.add(str(entry[key]))
        if model:
            accepted = {model, f"{model}:latest"} if ":" not in model else {model}
            if model.endswith(":latest"):
                accepted.add(model[: -len(":latest")])
            if not (names & accepted):
                raise TranslationBackendError(
                    f"Ollama model '{model}' is not installed (available: {', '.join(sorted(names)[:15]) or 'none'}).",
                    code="TRANSLATION_MODEL_MISSING",
                    details={"model": model, "available_models": sorted(names)[:50], "tags_url": tags_url},
                    retryable=False, stage="translation",
                )

    def _run(
        self,
        bundle: SimpleNamespace,
        source_srt: Path,
        work_dir: Path,
        translated_srt_path: Path,
        *,
        reuse_existing: bool,
        force: bool,
    ) -> TranslationResult:
        started = time.perf_counter()
        logger = self.logger
        cfg = bundle.config
        file_manager = bundle.FileManager
        srt_reader = bundle.SRTReader
        chunker = bundle.Chunker

        # Read the project's effective configuration (never modified).
        snapshot: dict[str, Any] = {}
        for key in ("MODEL", "OLLAMA_URL", "MAX_RETRY", "WORD_DIFFERENCE", "TEMPERATURE", "TOP_P", "CHUNK_LINES"):
            if hasattr(cfg, key):
                snapshot[key] = getattr(cfg, key)

        if self.preflight:
            self._preflight_backend(cfg)

        # --- parse source cues with the engine's SRT parser ------------------
        source_cues = parse_srt_file(source_srt)
        if not source_cues:
            raise TranslationInputError(
                f"SRT file contains no cues: {source_srt}", code="SRT_EMPTY",
                details={"path": str(source_srt)},
            )

        # --- read subtitle lines with the project's own SRTReader ------------
        lines = [str(line) for line in srt_reader.read(str(source_srt))]
        filtered_cues: list[SubtitleCue] = [
            cue for cue in source_cues if cue.text.replace("\n", " ").strip()
        ]
        if len(filtered_cues) != len(lines):
            raise TranslationInputError(
                "The translation project's SRTReader returned a different number of lines "
                f"({len(lines)}) than the engine's SRT parser found non-empty cues ({len(filtered_cues)}).",
                code="SRT_READER_MISMATCH",
                details={"source": str(source_srt), "project_lines": len(lines), "engine_cues": len(filtered_cues)},
            )

        chunks_dir = work_dir / "chunks"
        translated_dir = work_dir / "translated"
        reports_dir = work_dir / "reports"
        for folder in (chunks_dir, translated_dir, reports_dir):
            folder.mkdir(parents=True, exist_ok=True)
        report_log = reports_dir / "quality_report.log"

        if force:
            # Only files inside the engine-owned work_dir are removed.
            for old in translated_dir.glob("chunk_*_fa.txt"):
                old.unlink(missing_ok=True)
            for old in chunks_dir.glob("chunk_*.txt"):
                old.unlink(missing_ok=True)
            report_log.unlink(missing_ok=True)

        # --- chunk with the project's Chunker --------------------------------
        if self.chunk_lines is None:
            # Mirror main.py: Chunker.split(lines) -> project default (20).
            chunks = chunker.split(lines)
        else:
            chunks = chunker.split(lines, self.chunk_lines)
        chunks = [list(c) for c in chunks]
        effective_chunk_size = self.chunk_lines or (len(chunks[0]) if chunks else 20)

        logger.info(
            "Translation started: file=%s lines=%d chunks=%d chunk_size=%s model=%s max_retry=%s",
            source_srt.name, len(lines), len(chunks), effective_chunk_size,
            snapshot.get("MODEL"), snapshot.get("MAX_RETRY"),
        )

        service = None
        chunk_results: list[ChunkResult] = []
        translated_by_line: list[str | None] = [None] * len(filtered_cues)
        warnings: list[str] = []
        errors: list[str] = []
        alignment_issues: list[str] = []

        line_cursor = 0
        for number, chunk in enumerate(chunks, start=1):
            line_count = len(chunk)
            cue_slice = filtered_cues[line_cursor:line_cursor + line_count]
            chunk_file = chunks_dir / f"chunk_{number:03}.txt"
            translated_file = translated_dir / f"chunk_{number:03}_fa.txt"
            file_manager.save_text(chunk_file, "\n".join(chunk))

            status: ChunkStatus | None = None
            warning_reason: str | None = None
            error: str | None = None
            attempts = 0
            reused = False
            translated_lines: list[str] | None = None

            # ---- checkpoint: reuse an already valid chunk file --------------
            if reuse_existing and not force and translated_file.is_file():
                existing = file_manager.load_text(translated_file)
                candidate = [ln.strip() for ln in str(existing).strip().splitlines()] if str(existing).strip() else []
                if len(candidate) == line_count and all(candidate):
                    translated_lines = candidate
                    reused = True
                    attempts = 1
                    status = ChunkStatus.REUSED
                    warning_reason = self._warning_reason_for_chunk(report_log, translated_file.stem)
                    if warning_reason:
                        status = ChunkStatus.SAVED_WITH_WARNING
                    logger.info("Chunk %d/%d reused from %s", number, len(chunks), translated_file.name)

            if status is None:
                if service is None:
                    service = bundle.TranslationService()
                last_error = "TranslationService.translate_chunk returned False"
                for attempt in range(1, self.max_chunk_attempts + 1):
                    attempts = attempt
                    translated_file.unlink(missing_ok=True)
                    offset = report_log.stat().st_size if report_log.is_file() else 0
                    logger.info("Chunk %d/%d attempt %d/%d (%d lines)", number, len(chunks), attempt, self.max_chunk_attempts, line_count)
                    ok = bool(service.translate_chunk(chunk, translated_file))
                    if ok and translated_file.is_file():
                        raw = str(file_manager.load_text(translated_file))
                        candidate = [ln.strip() for ln in raw.strip().splitlines()] if raw.strip() else []
                        new_warning = self._read_new_warning(report_log, offset)
                        if new_warning:
                            status = ChunkStatus.SAVED_WITH_WARNING
                            warning_reason = new_warning
                        else:
                            status = ChunkStatus.COMPLETED
                        translated_lines = candidate
                        last_error = ""
                        break
                    if ok and not translated_file.is_file():
                        last_error = "translate_chunk returned True but no output file was written"
                    else:
                        last_error = (
                            "translate_chunk returned False: the translator request failed "
                            f"(model={snapshot.get('MODEL')}, url={snapshot.get('OLLAMA_URL')}). "
                            "See engine log / project stdout for the project's error message."
                        )
                    logger.warning("Chunk %d/%d attempt %d failed: %s", number, len(chunks), attempt, last_error)
                if status is None:
                    status = ChunkStatus.FAILED
                    error = last_error

            # ---- validate the chunk's line alignment -------------------------
            if status in (ChunkStatus.COMPLETED, ChunkStatus.SAVED_WITH_WARNING, ChunkStatus.REUSED):
                if translated_lines is None or len(translated_lines) != line_count or not all(translated_lines):
                    got = 0 if translated_lines is None else len(translated_lines)
                    issue = (
                        f"chunk {number}: expected {line_count} translated line(s), got {got}; "
                        "cue(s) kept in original language and marked as fallback"
                    )
                    alignment_issues.append(issue)
                    warnings.append(issue)
                    translated_lines = None
            elif status == ChunkStatus.FAILED:
                errors.append(f"chunk {number}: {error}")

            if status == ChunkStatus.SAVED_WITH_WARNING:
                warnings.append(
                    f"chunk {number}: saved with quality warning after max retries ({warning_reason})"
                )
            if status == ChunkStatus.REUSED and warning_reason is None:
                warning_reason = None

            if translated_lines is not None:
                for offset, text_line in enumerate(translated_lines):
                    cue = cue_slice[offset]
                    # Keep cue association 1:1; translated line replaces cue text.
                    translated_by_line[line_cursor + offset] = text_line

            chunk_results.append(
                ChunkResult(
                    number=number,
                    line_count=line_count,
                    status=status,
                    chunk_file=str(chunk_file),
                    translated_file=str(translated_file) if translated_file.is_file() else None,
                    warning_reason=warning_reason,
                    error=error,
                    attempts=attempts,
                    reused=reused,
                    source_cue_indices=[c.index for c in cue_slice],
                )
            )
            line_cursor += line_count

        # ---- assemble the translated SRT with original indices/timestamps ---
        result_cues: list[SubtitleCue] = []
        fallback_cue_indices: list[int] = []
        fallback_cue_texts: dict[str, str] = {}
        line_index = 0
        translated_count = 0
        for cue in source_cues:
            if cue.text.replace("\n", " ").strip():
                translated = translated_by_line[line_index]
                line_index += 1
                if translated is None:
                    fallback_cue_indices.append(cue.index)
                    fallback_cue_texts[str(cue.index)] = cue.text
                    result_cues.append(SubtitleCue(cue.index, cue.start_ms, cue.end_ms, cue.text))
                else:
                    translated_count += 1
                    result_cues.append(SubtitleCue(cue.index, cue.start_ms, cue.end_ms, translated))
            else:
                result_cues.append(SubtitleCue(cue.index, cue.start_ms, cue.end_ms, cue.text))

        if fallback_cue_indices:
            warnings.append(
                f"{len(fallback_cue_indices)} cue(s) could not be translated and remain in the source "
                f"language (cue indices: {fallback_cue_indices[:30]}); they are flagged in metadata "
                "and are excluded from voice generation."
            )

        translated_srt: str | None = None
        if translated_count > 0:
            write_srt_file(translated_srt_path, result_cues)
            # Structural self-check of the written file.
            parsed_back = parse_srt_file(translated_srt_path)
            problems = validate_translated_srt(source_cues, parsed_back)
            # Fallback cues legitimately keep source text (non-empty), so only
            # structural checks can fail here; any failure is a writer bug.
            structural = [p for p in problems if "empty translated text" not in p]
            if structural:
                raise TranslationOutputError(
                    "Translated SRT failed structural validation: " + "; ".join(structural[:5]),
                    code="TRANSLATED_SRT_INVALID",
                    details={"problems": structural[:20], "path": str(translated_srt_path)},
                    stage="translation",
                )
            translated_srt = str(translated_srt_path)
        else:
            errors.append("no cues were translated; translated SRT was not written")

        duration = time.perf_counter() - started
        result = TranslationResult(
            source_srt=str(source_srt),
            translated_srt=translated_srt,
            chunk_size=int(effective_chunk_size),
            total_cues=len(source_cues),
            translatable_cues=len(filtered_cues),
            translated_cues=translated_count,
            chunks=chunk_results,
            warnings=warnings,
            errors=errors,
            alignment_issues=alignment_issues,
            fallback_cue_indices=fallback_cue_indices,
            fallback_cue_texts=fallback_cue_texts,
            config_snapshot=snapshot,
            backend=f"ollama:{snapshot.get('MODEL', '')}" if snapshot.get("MODEL") else "ollama",
            duration_sec=duration,
        )
        logger.info(
            "Translation finished: file=%s translated_cues=%d/%d chunks=%d failed_chunks=%d warning_chunks=%d reused=%d duration=%.2fs",
            source_srt.name, translated_count, len(filtered_cues), len(chunks),
            len(result.failed_chunks), len(result.warning_chunks), len(result.reused_chunks), duration,
        )
        return result

    # ------------------------------------------------------------- log helpers
    @staticmethod
    def _read_new_warning(report_log: Path, offset: int) -> str | None:
        if not report_log.is_file():
            return None
        size = report_log.stat().st_size
        if size <= offset:
            return None
        try:
            with open(report_log, "rb") as handle:
                handle.seek(offset)
                appended = handle.read(size - offset).decode("utf-8", errors="replace")
        except OSError:
            return None
        if "WARNING" not in appended:
            return None
        match = re.search(r"Reason\s*:\s*(.+)", appended)
        return match.group(1).strip() if match else "quality warning"

    @staticmethod
    def _warning_reason_for_chunk(report_log: Path, chunk_stem: str) -> str | None:
        """Find the last recorded quality warning for a chunk in the project log."""
        if not report_log.is_file():
            return None
        try:
            text = report_log.read_text(encoding="utf-8", errors="replace")
        except OSError:
            return None
        reason: str | None = None
        for block in text.split("=" * 70):
            if f"Chunk      : {chunk_stem}" in block and "WARNING" in block:
                match = re.search(r"Reason\s*:\s*(.+)", block)
                reason = match.group(1).strip() if match else "quality warning"
        return reason
