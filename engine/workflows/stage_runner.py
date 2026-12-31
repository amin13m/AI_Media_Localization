"""Shared stage execution helper: checkpoint reuse, status transitions, error capture."""
from __future__ import annotations

import logging
import time
from typing import Callable, Optional

from engine.core.exceptions import EngineError
from engine.core.job_manager import JobManager
from engine.models.schemas import (
    ErrorInfo,
    JobRecord,
    StageRecord,
    StageStatus,
    utc_now_iso,
)

REUSABLE_STATUSES = (StageStatus.COMPLETED, StageStatus.WARNING)

ExecuteFn = Callable[[StageRecord, bool], None]
ReuseCheckFn = Callable[[StageRecord], bool]


class StageRunner:
    """Executes one stage of a job with explicit state transitions.

    * A stage is reused (not executed again) when resuming, its stored
      fingerprint equals the current fingerprint, its stored status is
      COMPLETED/WARNING and the optional ``reuse_check`` validates its
      artifacts on disk.
    * Otherwise the stage executes.  ``stage_force`` (passed to the stage
      body) is true when the job is forced or when the stored fingerprint
      differs from the current one, meaning stale engine-owned artifacts
      should be discarded.
    * Exceptions are converted to ``ErrorInfo`` and persisted; the job keeps
      going so independent stages can still run.
    """

    def __init__(self, job: JobRecord, job_manager: JobManager, logger: logging.Logger) -> None:
        self.job = job
        self.job_manager = job_manager
        self.logger = logger

    def run(
        self,
        name: str,
        *,
        optional: bool,
        fingerprint: str | None,
        execute: ExecuteFn,
        reuse_check: Optional[ReuseCheckFn] = None,
        can_reuse: bool = True,
    ) -> tuple[StageRecord, bool]:
        job = self.job
        record = job.stage(name, optional=optional)
        record.optional = bool(optional)

        previous_fingerprint = record.fingerprint
        fingerprint_changed = bool(
            previous_fingerprint is not None and fingerprint is not None and previous_fingerprint != fingerprint
        )

        reusable = (
            can_reuse
            and not fingerprint_changed
            and record.status in REUSABLE_STATUSES
            and fingerprint is not None
            and record.fingerprint == fingerprint
        )
        if reusable and reuse_check is not None:
            try:
                reusable = bool(reuse_check(record))
            except Exception as exc:  # defensive: invalid stored artifacts -> re-run
                self.logger.warning("Reuse check for stage '%s' failed: %s; stage will run again", name, exc)
                reusable = False

        if reusable:
            self.logger.info(
                "Stage '%s' reused from checkpoint: status=%s attempts=%d fingerprint=%s",
                name, record.status.value, record.attempts, (fingerprint or "")[:12],
            )
            record.note = f"reused from previous run (job checkpoint, fingerprint {fingerprint[:12]})"
            self.job_manager.save(job)
            return record, False

        stage_force = bool(fingerprint_changed)
        if fingerprint_changed:
            self.logger.info("Stage '%s' inputs/settings changed since last run; stale artifacts will be regenerated", name)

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
        record.fingerprint = fingerprint
        self.job_manager.save(job)

        started = time.perf_counter()
        try:
            execute(record, stage_force)
            if record.status == StageStatus.RUNNING:  # stage body did not decide
                record.status = StageStatus.WARNING if record.warnings else StageStatus.COMPLETED
        except EngineError as exc:
            record.status = StageStatus.FAILED
            record.error = exc.to_error_info(stage=name)
            self.logger.error("Stage '%s' failed: [%s] %s", name, exc.code, exc.message)
        except Exception as exc:  # unexpected error -> structured + persisted
            import traceback as _traceback

            tb = "".join(_traceback.format_exception(type(exc), exc, exc.__traceback__))
            if len(tb) > 8000:
                tb = tb[:8000] + "\n... [truncated]"
            record.status = StageStatus.FAILED
            record.error = ErrorInfo(
                error_type=type(exc).__name__,
                code="UNEXPECTED_STAGE_ERROR",
                message=f"Unexpected error in stage '{name}': {type(exc).__name__}: {exc}",
                stage=name,
                timestamp=utc_now_iso(),
                retryable=False,
                details={},
                traceback=tb,
            )
            self.logger.exception("Stage '%s' crashed unexpectedly", name)

        record.finished_at = utc_now_iso()
        record.duration_sec = round(time.perf_counter() - started, 3)
        self.job_manager.save(job)
        self.logger.info(
            "Stage '%s' finished: status=%s duration=%.2fs warnings=%d%s",
            name, record.status.value, record.duration_sec, len(record.warnings),
            f" error=[{record.error.code}] {record.error.message}" if record.error else "",
        )
        return record, True

    def skip(self, name: str, *, optional: bool, note: str) -> StageRecord:
        """Record a stage as intentionally skipped (nothing to do / disabled)."""
        record = self.job.stage(name, optional=optional)
        record.optional = bool(optional)
        record.status = StageStatus.SKIPPED
        record.started_at = None
        record.finished_at = None
        record.duration_sec = None
        record.error = None
        record.warnings = []
        record.artifacts = []
        record.metrics = {}
        record.fingerprint = None
        record.note = note
        self.logger.info("Stage '%s' skipped: %s", name, note)
        self.job_manager.save(self.job)
        return record


def interrupted_error(stage: str) -> ErrorInfo:
    return ErrorInfo(
        error_type="KeyboardInterrupt",
        code="INTERRUPTED",
        message=f"Stage '{stage}' was interrupted before completion",
        stage=stage,
        retryable=True,
    )
