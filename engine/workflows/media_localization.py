"""Top-level media localization workflow.

Orchestrates: input discovery -> optional OCR -> subtitle translation ->
voice generation -> job finalisation + processing report.

Each stage is checkpointed in ``metadata/job.json``.  Re-running a course
resumes from the previous state: stages whose status is COMPLETED/WARNING and
whose fingerprint (inputs + settings + relevant project config) is unchanged
are reused, while failed or changed stages run again (reusing valid internal
chunk/segment artifacts where the adapters support it).
"""
from __future__ import annotations

import logging
import time
from pathlib import Path

from engine.core.exceptions import EngineError, InputValidationError
from engine.core.job_manager import JobManager
from engine.core.logging_utils import get_logger
from engine.core.pipeline_context import CourseLayout, PipelineContext
from engine.core.reporting import build_processing_report
from engine.models.schemas import (
    STAGE_INPUT,
    STAGE_OCR,
    STAGE_TRANSLATION,
    STAGE_VOICE,
    ErrorInfo,
    InputManifest,
    JobRecord,
    JobStatus,
    StageRecord,
    StageStatus,
    utc_now_iso,
)
from engine.utils.files import copy_file, sha256_file, write_json_atomic
from engine.workflows.input_discovery import discover_inputs, manifest_summary
from engine.workflows.ocr_extraction import OcrExtractionWorkflow
from engine.workflows.stage_runner import StageRunner, interrupted_error
from engine.workflows.subtitle_translation import SubtitleTranslationWorkflow
from engine.workflows.voice_generation import VoiceGenerationWorkflow


class MediaLocalizationWorkflow:
    def __init__(self, ctx: PipelineContext, logger: logging.Logger | None = None) -> None:
        self.ctx = ctx
        self.settings = ctx.settings
        self.layout: CourseLayout = ctx.layout
        self.job: JobRecord = ctx.job
        self.job_manager: JobManager = ctx.job_manager
        self.logger = logger or ctx.logger or get_logger("workflows")
        self.runner = StageRunner(self.job, self.job_manager, self.logger)

    # ================================================================== run
    def run(self, input_dir: str | Path) -> JobRecord:
        job = self.job
        job.status = JobStatus.RUNNING
        if not job.started_at:
            job.started_at = utc_now_iso()
        job.finished_at = None
        self.job_manager.save(job)
        try:
            manifest = self._run_input_stage(Path(input_dir))
            if manifest is None:
                return self._finalize()
            self._run_ocr_stage(manifest)
            translation_record = self._run_translation_stage(manifest)
            self._run_voice_stage(translation_record)
            return self._finalize()
        except KeyboardInterrupt:
            self._mark_interrupted()
            raise
        except Exception as exc:
            self._mark_crashed(exc)
            raise

    # ============================================================ input stage
    def _run_input_stage(self, input_dir: Path) -> InputManifest | None:
        job = self.job
        layout = self.layout
        record = job.stage(STAGE_INPUT, optional=False)
        record.status = StageStatus.RUNNING
        record.started_at = utc_now_iso()
        record.finished_at = None
        record.duration_sec = None
        record.attempts = int(record.attempts or 0) + 1
        record.error = None
        record.warnings = []
        record.artifacts = []
        record.metrics = {}
        record.note = None
        record.fingerprint = None
        self.job_manager.save(job)
        started = time.perf_counter()
        try:
            manifest = discover_inputs(input_dir)
            if not manifest.subtitles and not manifest.images:
                raise InputValidationError(
                    "No processable input found in the input directory: expected at least one .srt subtitle "
                    "or image file (.png .jpg .jpeg .bmp .tif .tiff .webp).",
                    code="INPUT_EMPTY",
                    details={
                        "input_dir": manifest.input_dir,
                        "ignored_files": list(manifest.ignored_files)[:50],
                        "reference_files": [a.relative_path for a in manifest.references][:50],
                    },
                )
            artifacts: list[str] = []
            if manifest.subtitles:
                primary = manifest.subtitles[0]
                layout.subtitles_dir.mkdir(parents=True, exist_ok=True)
                src, dst = Path(primary.path), layout.original_srt
                if not dst.is_file() or sha256_file(src) != sha256_file(dst):
                    copy_file(src, dst)
                artifacts.append(str(dst))
            record.fingerprint = manifest.fingerprint
            record.metrics = manifest_summary(manifest)
            record.artifacts = artifacts
            record.warnings = list(manifest.warnings)
            record.status = StageStatus.WARNING if record.warnings else StageStatus.COMPLETED
            self.logger.info(
                "Input discovered: dir=%s subtitles=%d images=%d references=%d ignored=%d primary_subtitle=%s",
                manifest.input_dir, len(manifest.subtitles), len(manifest.images),
                len(manifest.references), len(manifest.ignored_files),
                manifest.subtitles[0].relative_path if manifest.subtitles else None,
            )
            return manifest
        except EngineError as exc:
            record.status = StageStatus.FAILED
            record.error = exc.to_error_info(stage=STAGE_INPUT)
            self.logger.error("Input stage failed: [%s] %s", exc.code, exc.message)
            return None
        except Exception as exc:
            wrapped = EngineError(
                f"Unexpected error during input discovery: {type(exc).__name__}: {exc}",
                code="INPUT_UNEXPECTED", stage=STAGE_INPUT, cause=exc,
            )
            record.status = StageStatus.FAILED
            record.error = wrapped.to_error_info(stage=STAGE_INPUT)
            self.logger.exception("Input stage crashed unexpectedly")
            return None
        finally:
            record.finished_at = utc_now_iso()
            record.duration_sec = round(time.perf_counter() - started, 3)
            self.job_manager.save(job)

    # ============================================================== helpers
    def _skip_stage(self, name: str, *, optional: bool, note: str) -> StageRecord:
        previous = self.job.stages.get(name)
        if previous is not None and previous.status in (StageStatus.COMPLETED, StageStatus.WARNING, StageStatus.FAILED):
            if previous.artifacts:
                note = (
                    note
                    + f". Artifacts from the previous run remain on disk under {self.layout.root} "
                    "but are not part of this run (use --force to clear the course output)"
                )
        return self.runner.skip(name, optional=optional, note=note)

    @property
    def _can_reuse(self) -> bool:
        return bool(self.ctx.resume and not self.ctx.force)

    # ================================================================ OCR
    def _run_ocr_stage(self, manifest: InputManifest) -> StageRecord:
        workflow = OcrExtractionWorkflow(self.ctx, self.logger)
        applicable, note = workflow.plan(manifest)
        if not applicable:
            return self._skip_stage(STAGE_OCR, optional=True, note=note or "OCR stage is not applicable")
        fingerprint = workflow.fingerprint(manifest)
        record, _executed = self.runner.run(
            STAGE_OCR,
            optional=True,
            fingerprint=fingerprint,
            execute=lambda rec, stage_force: workflow.run(manifest, rec, stage_force),
            reuse_check=lambda rec: workflow.reuse_check(manifest),
            can_reuse=self._can_reuse,
        )
        return record

    # ========================================================== translation
    def _run_translation_stage(self, manifest: InputManifest) -> StageRecord:
        workflow = SubtitleTranslationWorkflow(self.ctx, self.logger)
        applicable, note = workflow.plan(manifest)
        if not applicable:
            return self._skip_stage(STAGE_TRANSLATION, optional=True, note=note or "translation stage is not applicable")
        fingerprint = workflow.fingerprint(manifest)
        record, _executed = self.runner.run(
            STAGE_TRANSLATION,
            optional=False,
            fingerprint=fingerprint,
            execute=lambda rec, stage_force: workflow.run(manifest, rec, stage_force),
            reuse_check=workflow.reuse_check,
            can_reuse=self._can_reuse,
        )
        return record

    # ================================================================ voice
    def _run_voice_stage(self, translation_record: StageRecord) -> StageRecord:
        workflow = VoiceGenerationWorkflow(self.ctx, self.logger)
        applicable, note = workflow.plan(translation_record)
        if not applicable:
            return self._skip_stage(STAGE_VOICE, optional=True, note=note or "voice stage is not applicable")
        try:
            sections = workflow.build_sections(translation_record)
        except EngineError as exc:
            record = self.job.stage(STAGE_VOICE, optional=False)
            record.optional = False
            record.status = StageStatus.FAILED
            record.started_at = utc_now_iso()
            record.finished_at = record.started_at
            record.attempts = int(record.attempts or 0) + 1
            record.error = exc.to_error_info(stage=STAGE_VOICE)
            record.warnings = []
            record.note = None
            record.metrics = {}
            record.artifacts = []
            self.job_manager.save(self.job)
            self.logger.error("Voice stage failed before synthesis: [%s] %s", exc.code, exc.message)
            return record
        if not sections:
            return self._skip_stage(
                STAGE_VOICE, optional=True,
                note="no translated cues are eligible for voice generation (all cues are empty or fallback)",
            )
        fingerprint = workflow.fingerprint(sections)
        record, _executed = self.runner.run(
            STAGE_VOICE,
            optional=False,
            fingerprint=fingerprint,
            execute=lambda rec, stage_force: workflow.run(sections, rec, stage_force),
            reuse_check=lambda rec: workflow.reuse_check(sections),
            can_reuse=self._can_reuse,
        )
        return record

    # ============================================================ finalising
    def _has_substantive_outputs(self) -> bool:
        job, layout = self.job, self.layout
        tr = job.stages.get(STAGE_TRANSLATION)
        if (
            tr is not None
            and tr.status != StageStatus.SKIPPED
            and int((tr.metrics or {}).get("translated_cues", 0) or 0) > 0
            and layout.translated_srt.is_file()
        ):
            return True
        ocr = job.stages.get(STAGE_OCR)
        if (
            ocr is not None
            and ocr.status != StageStatus.SKIPPED
            and int((ocr.metrics or {}).get("succeeded", 0) or 0) > 0
            and layout.extracted_text_file.is_file()
        ):
            return True
        voice = job.stages.get(STAGE_VOICE)
        if voice is not None and voice.status != StageStatus.SKIPPED:
            for segment in (voice.metrics or {}).get("segments", []) or []:
                audio_file = segment.get("audio_file")
                if segment.get("status") == "completed" and audio_file and Path(audio_file).is_file():
                    return True
        return False

    def _compute_job_status(self) -> JobStatus:
        stages = list(self.job.stages.values())
        failed = [s for s in stages if s.status == StageStatus.FAILED]
        incomplete = [s for s in stages if s.status in (StageStatus.PENDING, StageStatus.RUNNING)]
        warned = [s for s in stages if s.status == StageStatus.WARNING]
        if failed or incomplete:
            return JobStatus.PARTIAL if self._has_substantive_outputs() else JobStatus.FAILED
        if warned:
            return JobStatus.COMPLETED_WITH_WARNINGS
        return JobStatus.COMPLETED

    def _finalize(self) -> JobRecord:
        job, layout = self.job, self.layout
        job.finished_at = utc_now_iso()
        job.status = self._compute_job_status()
        self.job_manager.save(job)
        report = build_processing_report(job, layout)
        write_json_atomic(layout.report_file, report)
        self.logger.info(
            "Job %s finished: status=%s warnings=%d errors=%d report=%s",
            job.job_id, job.status.value, report["summary"]["warnings_total"],
            report["summary"]["errors_total"], layout.report_file,
        )
        return job

    def _mark_interrupted(self) -> None:
        now = utc_now_iso()
        for record in self.job.stages.values():
            if record.status == StageStatus.RUNNING:
                record.status = StageStatus.FAILED
                record.error = interrupted_error(record.name)
                record.finished_at = now
        self._finalize()

    def _mark_crashed(self, exc: BaseException) -> None:
        now = utc_now_iso()
        for record in self.job.stages.values():
            if record.status == StageStatus.RUNNING:
                record.status = StageStatus.FAILED
                record.error = ErrorInfo(
                    error_type=type(exc).__name__,
                    code="UNEXPECTED_ORCHESTRATOR_ERROR",
                    message=f"{type(exc).__name__}: {exc}",
                    stage=record.name,
                    timestamp=now,
                    retryable=False,
                )
                record.finished_at = now
        try:
            self._finalize()
        except Exception:  # pragma: no cover - never mask the original error
            self.logger.exception("Failed to persist job state after an orchestrator error")
