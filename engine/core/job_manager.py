"""Job persistence and course output-directory management."""
from __future__ import annotations

import logging
import secrets
from datetime import datetime, timezone
from pathlib import Path

from engine.core.exceptions import JobNotFoundError, StatePersistenceError
from engine.core.logging_utils import get_logger
from engine.core.pipeline_context import CourseLayout
from engine.models.schemas import JobRecord, JobStatus, utc_now_iso
from engine.utils.files import safe_rmtree, write_json_atomic


def new_job_id(course: str) -> str:
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    return f"{course}-{stamp}-{secrets.token_hex(2)}"


class JobManager:
    """Reads and writes ``outputs/<course>/metadata/job.json``."""

    def __init__(self, outputs_dir: str | Path, logger: logging.Logger | None = None) -> None:
        self.outputs_dir = Path(outputs_dir).resolve()
        self.outputs_dir.mkdir(parents=True, exist_ok=True)
        self.logger = logger or get_logger("jobs")

    # ------------------------------------------------------------- layout
    def layout(self, course_name: str) -> CourseLayout:
        return CourseLayout.for_course(self.outputs_dir, course_name)

    def list_layouts(self) -> list[CourseLayout]:
        layouts: list[CourseLayout] = []
        for entry in sorted(self.outputs_dir.iterdir(), key=lambda p: p.name.lower()):
            if entry.is_dir() and (entry / "metadata" / "job.json").is_file():
                layouts.append(CourseLayout(outputs_dir=self.outputs_dir, course=entry.name))
        return layouts

    # --------------------------------------------------------------- jobs
    def job_exists(self, course_name: str) -> bool:
        return self.layout(course_name).job_file.is_file()

    def create_job(self, course_name: str, input_dir: Path, settings_snapshot: dict) -> JobRecord:
        layout = self.layout(course_name)
        job = JobRecord(
            job_id=new_job_id(layout.course),
            course_name=layout.course,
            status=JobStatus.PENDING,
            input_dir=str(Path(input_dir).resolve()),
            output_dir=str(layout.root),
            settings_snapshot=dict(settings_snapshot),
        )
        self.save(job)
        return job

    def load(self, course_name: str) -> JobRecord:
        layout = self.layout(course_name)
        if not layout.job_file.is_file():
            raise JobNotFoundError(
                f"No job found for course '{layout.course}' at {layout.job_file}. "
                "Run 'python main.py run --course <course> --input <dir>' first.",
                code="JOB_NOT_FOUND", details={"course": layout.course, "job_file": str(layout.job_file)},
            )
        try:
            import json

            data = json.loads(layout.job_file.read_text(encoding="utf-8"))
            return JobRecord.from_dict(data)
        except Exception as exc:
            raise StatePersistenceError(
                f"Job state file is unreadable or corrupt: {layout.job_file} ({exc})",
                code="JOB_STATE_CORRUPT", details={"job_file": str(layout.job_file)}, cause=exc,
            ) from exc

    def save(self, job: JobRecord) -> None:
        layout = self.layout(job.course_name)
        layout.metadata_dir.mkdir(parents=True, exist_ok=True)
        job.updated_at = utc_now_iso()
        write_json_atomic(layout.job_file, job)

    def clear_course(self, course_name: str) -> bool:
        """Remove the entire engine-owned output folder of a course."""
        layout = self.layout(course_name)
        removed = safe_rmtree(layout.root, root=self.outputs_dir)
        if removed:
            self.logger.info("Cleared previous course output: %s", layout.root)
        return removed
