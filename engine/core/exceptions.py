"""Structured exception hierarchy for the localization engine."""
from __future__ import annotations

import traceback as _traceback
from typing import Any

from engine.models.schemas import ErrorInfo, utc_now_iso


class EngineError(Exception):
    """Base class for all errors raised by the orchestration engine.

    Attributes:
        code: stable machine-readable identifier (e.g. ``TRANSLATION_BACKEND``).
        message: human readable description.
        details: structured context (paths, counts, backend response, ...).
        retryable: whether retrying the same operation may reasonably succeed.
        stage: logical stage name the error belongs to.
    """

    default_code = "ENGINE_ERROR"
    retryable = False

    def __init__(
        self,
        message: str,
        *,
        code: str | None = None,
        details: dict[str, Any] | None = None,
        retryable: bool | None = None,
        stage: str | None = None,
        cause: BaseException | None = None,
    ) -> None:
        super().__init__(message)
        self.message = str(message)
        self.code = code or self.default_code
        self.details = dict(details or {})
        self.retryable = self.retryable if retryable is None else bool(retryable)
        self.stage = stage
        self.cause = cause

    def __str__(self) -> str:  # pragma: no cover - trivial
        return self.message

    def to_error_info(self, stage: str | None = None, *, include_traceback: bool = True) -> ErrorInfo:
        tb = None
        if include_traceback:
            tb = "".join(_traceback.format_exception(type(self), self, self.__traceback__))
            if len(tb) > 8000:
                tb = tb[:8000] + "\n... [truncated]"
        return ErrorInfo(
            error_type=type(self).__name__,
            code=self.code,
            message=self.message,
            stage=stage or self.stage,
            timestamp=utc_now_iso(),
            retryable=self.retryable,
            details=dict(self.details),
            traceback=tb,
        )


class ConfigurationError(EngineError):
    default_code = "CONFIGURATION_ERROR"


class InputValidationError(EngineError):
    default_code = "INPUT_VALIDATION_ERROR"


class JobNotFoundError(EngineError):
    default_code = "JOB_NOT_FOUND"


class StatePersistenceError(EngineError):
    default_code = "STATE_PERSISTENCE_ERROR"


class CheckpointError(EngineError):
    default_code = "CHECKPOINT_ERROR"


class AdapterError(EngineError):
    default_code = "ADAPTER_ERROR"


class AdapterDependencyError(AdapterError):
    """A required third-party dependency for a project is not installed."""

    default_code = "ADAPTER_DEPENDENCY_MISSING"


# --- Translation -----------------------------------------------------------

class TranslationError(AdapterError):
    default_code = "TRANSLATION_ERROR"


class TranslationBackendError(TranslationError):
    """The local LLM backend (Ollama) is unreachable or missing the model."""

    default_code = "TRANSLATION_BACKEND"
    retryable = True


class TranslationInputError(TranslationError):
    default_code = "TRANSLATION_INPUT"


class TranslationOutputError(TranslationError):
    default_code = "TRANSLATION_OUTPUT"


# --- TTS -------------------------------------------------------------------

class TtsError(AdapterError):
    default_code = "TTS_ERROR"


class TtsDependencyError(TtsError):
    default_code = "TTS_DEPENDENCY_MISSING"


class TtsConfigError(TtsError):
    default_code = "TTS_CONFIG"


class TtsMergeError(TtsError):
    default_code = "TTS_MERGE"


# --- OCR -------------------------------------------------------------------

class OcrError(AdapterError):
    default_code = "OCR_ERROR"


class OcrDependencyError(OcrError):
    default_code = "OCR_DEPENDENCY_MISSING"


class OcrExecutionError(OcrError):
    default_code = "OCR_EXECUTION"


class OcrOutputError(OcrError):
    default_code = "OCR_OUTPUT"
