"""Translation stage: original SRT -> Persian SRT via the ``str to dub`` project."""
from __future__ import annotations

import logging

from engine.core.exceptions import TranslationInputError
from engine.core.logging_utils import get_logger
from engine.core.pipeline_context import PipelineContext
from engine.models.schemas import (
    ENGINE_VERSION,
    STAGE_TRANSLATION,
    ChunkStatus,
    ErrorInfo,
    InputManifest,
    StageRecord,
    StageStatus,
    TranslationResult,
)
from engine.utils.files import sha256_file, sha256_json, write_json_atomic


class SubtitleTranslationWorkflow:
    stage_name = STAGE_TRANSLATION

    def __init__(self, ctx: PipelineContext, logger: logging.Logger | None = None) -> None:
        self.ctx = ctx
        self.settings = ctx.settings
        self.layout = ctx.layout
        self.logger = logger or get_logger("workflows.translation")

    # ------------------------------------------------------------- planning
    def plan(self, manifest: InputManifest) -> tuple[bool, str | None]:
        if not self.settings.stages.translation:
            return False, "translation stage disabled in configuration (stages.translation = false)"
        if not manifest.subtitles:
            return False, "no .srt subtitle file was found in the input directory"
        return True, None

    def fingerprint(self, manifest: InputManifest) -> str:
        source = self.layout.original_srt
        cfg = self.settings.translation.project_dir / "config.py"
        tr = self.settings.translation
        return sha256_json(
            {
                "stage": self.stage_name,
                "engine_version": ENGINE_VERSION,
                "source_srt_sha256": sha256_file(source),
                "chunk_lines": tr.chunk_lines,
                "max_chunk_attempts": tr.max_chunk_attempts,
                "preflight": tr.preflight,
                "project_dir": str(tr.project_dir),
                "project_config_sha256": sha256_file(cfg) if cfg.is_file() else None,
            }
        )

    def reuse_check(self, record: StageRecord) -> bool:
        translated = self.layout.translated_srt
        if not translated.is_file() or translated.stat().st_size == 0:
            return False
        from engine.utils.srt import parse_srt_file

        try:
            cues = parse_srt_file(translated)
        except Exception:
            return False
        return len(cues) > 0

    # ------------------------------------------------------------ execution
    def run(self, manifest: InputManifest, record: StageRecord, stage_force: bool) -> None:
        layout = self.layout
        source = layout.original_srt
        if not source.is_file():
            raise TranslationInputError(
                f"Original subtitle copy not found: {source}",
                code="ORIGINAL_SUBTITLE_MISSING", details={"path": str(source)}, stage=self.stage_name,
            )

        force = bool(stage_force or self.ctx.force)
        if force:
            # Engine-owned stale artifacts of this stage only.
            layout.translated_srt.unlink(missing_ok=True)
            layout.translation_result_file.unlink(missing_ok=True)

        result: TranslationResult = self.ctx.adapters.translation.translate_srt(
            source_srt=source,
            work_dir=layout.translation_work_dir,
            translated_srt_path=layout.translated_srt,
            reuse_existing=not force,
            force=force,
        )
        write_json_atomic(layout.translation_result_file, result)

        completed_chunks = sum(
            1 for c in result.chunks if c.status in (ChunkStatus.COMPLETED, ChunkStatus.REUSED)
        )
        record.metrics = {
            "source_srt": str(source),
            "translated_srt": result.translated_srt,
            "backend": result.backend,
            "chunk_size": result.chunk_size,
            "total_cues": result.total_cues,
            "translatable_cues": result.translatable_cues,
            "translated_cues": result.translated_cues,
            "total_chunks": len(result.chunks),
            "completed_chunks": completed_chunks,
            "warning_chunks": len(result.warning_chunks),
            "failed_chunks": len(result.failed_chunks),
            "reused_chunks": len(result.reused_chunks),
            "fallback_cue_indices": list(result.fallback_cue_indices),
            "fallback_cue_texts": dict(result.fallback_cue_texts),
            "alignment_issues": list(result.alignment_issues),
            "chunk_errors": list(result.errors)[:30],
            "project_config": dict(result.config_snapshot),
            "result_file": str(layout.translation_result_file),
            "duration_sec": round(result.duration_sec, 3),
            "chunks": [
                {
                    "number": c.number,
                    "line_count": c.line_count,
                    "status": c.status.value,
                    "attempts": c.attempts,
                    "reused": c.reused,
                    "warning_reason": c.warning_reason,
                    "error": c.error,
                    "source_cue_indices": list(c.source_cue_indices),
                }
                for c in result.chunks
            ],
        }
        record.artifacts = [
            p for p in (result.translated_srt, str(layout.translation_result_file)) if p
        ]
        record.warnings = list(result.warnings)

        failed_numbers = [c.number for c in result.failed_chunks]
        if result.translated_cues == 0:
            record.status = StageStatus.FAILED
            message = "No subtitle cue could be translated into Persian"
            if result.errors:
                message += ": " + "; ".join(result.errors[:3])
            record.error = ErrorInfo(
                error_type="TranslationIncomplete",
                code="TRANSLATION_NO_OUTPUT",
                message=message,
                stage=self.stage_name,
                retryable=True,
                details={
                    "failed_chunks": failed_numbers,
                    "chunk_errors": list(result.errors)[:10],
                    "total_cues": result.total_cues,
                },
            )
        elif failed_numbers:
            record.status = StageStatus.FAILED
            record.error = ErrorInfo(
                error_type="TranslationIncomplete",
                code="TRANSLATION_INCOMPLETE",
                message=(
                    f"{len(failed_numbers)} of {len(result.chunks)} translation chunk(s) failed; "
                    f"{result.translated_cues} of {result.translatable_cues} cue(s) were translated. "
                    "Failed cues remain in the source language and are excluded from voice generation."
                ),
                stage=self.stage_name,
                retryable=True,
                details={
                    "failed_chunks": failed_numbers,
                    "chunk_errors": list(result.errors)[:10],
                    "fallback_cue_indices": list(result.fallback_cue_indices)[:100],
                    "translated_cues": result.translated_cues,
                    "translatable_cues": result.translatable_cues,
                },
            )
        elif result.warnings or result.fallback_cue_indices or result.alignment_issues or result.errors:
            record.status = StageStatus.WARNING
        else:
            record.status = StageStatus.COMPLETED
