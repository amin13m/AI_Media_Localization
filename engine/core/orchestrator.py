"""Public orchestration entry point used by the CLI and by tests."""
from __future__ import annotations

import logging
from pathlib import Path
from typing import Any

from engine.adapters.ocr_adapter import OcrAdapter
from engine.adapters.translation_adapter import TranslationAdapter
from engine.adapters.tts_adapter import TtsAdapter
from engine.config.settings import EngineSettings
from engine.core.job_manager import JobManager
from engine.core.logging_utils import JobLogHandler, get_logger
from engine.core.pipeline_context import AdapterSet, PipelineContext
from engine.core.reporting import build_processing_report
from engine.models.schemas import JobRecord
from engine.utils.files import read_json
from engine.workflows.media_localization import MediaLocalizationWorkflow


class Orchestrator:
    """Creates/resumes course jobs and runs the media localization workflow."""

    def __init__(
        self,
        settings: EngineSettings,
        *,
        adapters: AdapterSet | None = None,
        job_manager: JobManager | None = None,
        logger: logging.Logger | None = None,
    ) -> None:
        self.settings = settings
        self.logger = logger or get_logger()
        self.job_manager = job_manager or JobManager(settings.outputs_dir, self.logger)
        self._adapters = adapters

    # ----------------------------------------------------------- adapters
    def default_adapters(self) -> AdapterSet:
        tr, tts, ocr = self.settings.translation, self.settings.tts, self.settings.ocr
        return AdapterSet(
            translation=TranslationAdapter(
                project_dir=tr.project_dir,
                chunk_lines=tr.chunk_lines,
                max_chunk_attempts=tr.max_chunk_attempts,
                preflight=tr.preflight,
                logger=get_logger("adapters.translation"),
            ),
            tts=TtsAdapter(
                project_dir=tts.project_dir,
                config_file=tts.config_file,
                voice=tts.voice,
                engine_override=tts.engine_override,
                logger=get_logger("adapters.tts"),
            ),
            ocr=OcrAdapter(
                project_dir=ocr.project_dir,
                rotations=ocr.rotations,
                reuse_existing_crops=ocr.reuse_existing_crops,
                logger=get_logger("adapters.ocr"),
            ),
        )

    # ---------------------------------------------------------------- run
    def run(
        self,
        input_dir: str | Path,
        course_name: str | None = None,
        *,
        resume: bool = True,
        force: bool = False,
    ) -> JobRecord:
        input_path = Path(input_dir).expanduser().resolve()
        course = course_name if (course_name is not None and str(course_name).strip()) else (input_path.name or "course")
        layout = self.job_manager.layout(course)
        effective_force = bool(force or not resume)

        if effective_force:
            self.job_manager.clear_course(layout.course)
        if not effective_force and self.job_manager.job_exists(layout.course):
            job = self.job_manager.load(layout.course)
            self.logger.info(
                "Resuming job %s for course '%s' (previous status: %s)", job.job_id, layout.course, job.status.value
            )
            job.settings_snapshot = self.settings.snapshot()
        else:
            job = self.job_manager.create_job(layout.course, input_path, self.settings.snapshot())
            self.logger.info("Created job %s for course '%s'", job.job_id, layout.course)

        job.input_dir = str(input_path)
        job.output_dir = str(layout.root)
        layout.ensure_base()
        self.job_manager.save(job)

        adapters = self._adapters or self.default_adapters()
        ctx = PipelineContext(
            settings=self.settings,
            layout=layout,
            job=job,
            adapters=adapters,
            job_manager=self.job_manager,
            logger=self.logger,
            resume=bool(resume and not force),
            force=effective_force,
        )
        with JobLogHandler(self.settings.logs_dir, job.job_id, level="DEBUG"):
            workflow = MediaLocalizationWorkflow(ctx, self.logger)
            return workflow.run(input_path)

    # ------------------------------------------------------------ queries
    def status(self, course_name: str) -> JobRecord:
        return self.job_manager.load(course_name)

    def report(self, course_name: str) -> dict[str, Any]:
        layout = self.job_manager.layout(course_name)
        if layout.report_file.is_file():
            return read_json(layout.report_file)
        job = self.job_manager.load(course_name)
        return build_processing_report(job, layout)

    def list_courses(self) -> list[dict[str, Any]]:
        entries: list[dict[str, Any]] = []
        for layout in self.job_manager.list_layouts():
            try:
                job = self.job_manager.load(layout.course)
            except Exception:
                continue
            entries.append(
                {
                    "course": job.course_name,
                    "job_id": job.job_id,
                    "status": job.status.value,
                    "updated_at": job.updated_at,
                    "output_dir": str(layout.root),
                }
            )
        return entries
