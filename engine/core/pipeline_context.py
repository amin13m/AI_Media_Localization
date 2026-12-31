"""Per-course output layout and runtime pipeline context."""
from __future__ import annotations

import logging
from dataclasses import dataclass, field
from pathlib import Path

from engine.adapters.base import BaseOcrAdapter, BaseTranslationAdapter, BaseTtsAdapter
from engine.config.settings import EngineSettings
from engine.models.schemas import JobRecord
from engine.utils.files import sanitize_name


@dataclass(frozen=True)
class CourseLayout:
    """All engine-owned paths for one course.

    Layout (relative to ``outputs_dir/<course>/``)::

        ocr/extracted_text.json
        ocr/images/<image>/...            (raw per-image OCR project outputs)
        subtitles/original.srt
        subtitles/translated_fa.srt
        audio/segments/<episode>_Dub_<cue:04>.<fmt>
        audio/final_voiceover.wav
        metadata/job.json
        metadata/processing_report.json
        work/                             (intermediate / checkpoint files)
    """

    outputs_dir: Path
    course: str

    @classmethod
    def for_course(cls, outputs_dir: str | Path, course_name: str) -> "CourseLayout":
        sanitized = sanitize_name(str(course_name), fallback="course")
        return cls(outputs_dir=Path(outputs_dir).resolve(), course=sanitized)

    @property
    def root(self) -> Path:
        return self.outputs_dir / self.course

    @property
    def ocr_dir(self) -> Path:
        return self.root / "ocr"

    @property
    def extracted_text_file(self) -> Path:
        return self.ocr_dir / "extracted_text.json"

    @property
    def ocr_images_dir(self) -> Path:
        return self.ocr_dir / "images"

    @property
    def subtitles_dir(self) -> Path:
        return self.root / "subtitles"

    @property
    def original_srt(self) -> Path:
        return self.subtitles_dir / "original.srt"

    @property
    def translated_srt(self) -> Path:
        return self.subtitles_dir / "translated_fa.srt"

    @property
    def audio_dir(self) -> Path:
        return self.root / "audio"

    @property
    def segments_dir(self) -> Path:
        return self.audio_dir / "segments"

    @property
    def final_voiceover(self) -> Path:
        return self.audio_dir / "final_voiceover.wav"

    @property
    def metadata_dir(self) -> Path:
        return self.root / "metadata"

    @property
    def job_file(self) -> Path:
        return self.metadata_dir / "job.json"

    @property
    def report_file(self) -> Path:
        return self.metadata_dir / "processing_report.json"

    @property
    def work_dir(self) -> Path:
        return self.root / "work"

    @property
    def translation_work_dir(self) -> Path:
        return self.work_dir / "translation"

    @property
    def tts_work_dir(self) -> Path:
        return self.work_dir / "tts"

    @property
    def tts_input_dir(self) -> Path:
        return self.tts_work_dir / "input"

    @property
    def translation_result_file(self) -> Path:
        return self.translation_work_dir / "result.json"

    @property
    def tts_result_file(self) -> Path:
        return self.tts_work_dir / "result.json"

    def ensure_base(self) -> None:
        for folder in (self.root, self.metadata_dir, self.work_dir):
            folder.mkdir(parents=True, exist_ok=True)


@dataclass
class AdapterSet:
    """The three project adapters used by the workflows."""

    translation: BaseTranslationAdapter
    tts: BaseTtsAdapter
    ocr: BaseOcrAdapter


@dataclass
class PipelineContext:
    settings: EngineSettings
    layout: CourseLayout
    job: JobRecord
    adapters: AdapterSet
    job_manager: object  # JobManager (typed loosely to avoid a circular import)
    logger: logging.Logger
    # True when previous job state/artifacts may be reused; False means a
    # clean run (equivalent to --force).
    resume: bool = True
    force: bool = False
    extra: dict = field(default_factory=dict)
