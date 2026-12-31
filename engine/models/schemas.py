"""Typed data structures shared by the orchestration engine.

Every structure here is JSON-serialisable through :meth:`to_dict` so that job
state, stage results and reports can be persisted and reloaded on resume.
"""
from __future__ import annotations

import dataclasses
import json
from dataclasses import dataclass, field
from datetime import datetime, timezone
from enum import Enum
from pathlib import Path
from typing import Any


SCHEMA_VERSION = "1.0"
ENGINE_VERSION = "1.0.0"

# Canonical stage names.
STAGE_INPUT = "input"
STAGE_OCR = "ocr"
STAGE_TRANSLATION = "translation"
STAGE_VOICE = "voice"
STAGE_ORDER = (STAGE_INPUT, STAGE_OCR, STAGE_TRANSLATION, STAGE_VOICE)


def utc_now_iso() -> str:
    """Return the current UTC timestamp in ISO-8601 format."""
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


class JobStatus(str, Enum):
    PENDING = "pending"
    RUNNING = "running"
    COMPLETED = "completed"
    COMPLETED_WITH_WARNINGS = "completed_with_warnings"
    PARTIAL = "partial"
    FAILED = "failed"


class StageStatus(str, Enum):
    PENDING = "pending"
    RUNNING = "running"
    COMPLETED = "completed"
    WARNING = "warning"
    FAILED = "failed"
    SKIPPED = "skipped"


class AssetKind(str, Enum):
    SUBTITLE = "subtitle"
    IMAGE = "image"
    TEXT = "text"
    AUDIO = "audio"
    UNKNOWN = "unknown"


class ChunkStatus(str, Enum):
    COMPLETED = "completed"
    SAVED_WITH_WARNING = "saved_with_warning"
    FAILED = "failed"
    REUSED = "reused"


def _serialise(value: Any) -> Any:
    if isinstance(value, Enum):
        return value.value
    if isinstance(value, Path):
        return str(value)
    if dataclasses.is_dataclass(value) and not isinstance(value, type):
        return {f.name: _serialise(getattr(value, f.name)) for f in dataclasses.fields(value)}
    if isinstance(value, dict):
        return {str(k): _serialise(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [_serialise(v) for v in value]
    return value


class DictMixin:
    """Adds ``to_dict`` based on dataclass fields."""

    def to_dict(self) -> dict[str, Any]:
        return _serialise(self)


def to_json(payload: Any, *, indent: int = 2) -> str:
    return json.dumps(_serialise(payload), ensure_ascii=False, indent=indent)


# ---------------------------------------------------------------------------
# Errors
# ---------------------------------------------------------------------------

@dataclass
class ErrorInfo(DictMixin):
    error_type: str
    code: str
    message: str
    stage: str | None = None
    timestamp: str = field(default_factory=utc_now_iso)
    retryable: bool = False
    details: dict[str, Any] = field(default_factory=dict)
    traceback: str | None = None

    @classmethod
    def from_dict(cls, data: dict[str, Any] | None) -> "ErrorInfo | None":
        if not data:
            return None
        return cls(
            error_type=data.get("error_type", "Error"),
            code=data.get("code", "UNKNOWN"),
            message=data.get("message", ""),
            stage=data.get("stage"),
            timestamp=data.get("timestamp") or utc_now_iso(),
            retryable=bool(data.get("retryable", False)),
            details=dict(data.get("details") or {}),
            traceback=data.get("traceback"),
        )


# ---------------------------------------------------------------------------
# Input discovery
# ---------------------------------------------------------------------------

@dataclass
class InputAsset(DictMixin):
    kind: AssetKind
    path: str
    name: str
    relative_path: str
    size_bytes: int
    supported: bool
    note: str | None = None

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "InputAsset":
        return cls(
            kind=AssetKind(data.get("kind", AssetKind.UNKNOWN.value)),
            path=data["path"],
            name=data["name"],
            relative_path=data.get("relative_path", data["name"]),
            size_bytes=int(data.get("size_bytes", 0)),
            supported=bool(data.get("supported", False)),
            note=data.get("note"),
        )


@dataclass
class InputManifest(DictMixin):
    input_dir: str
    discovered_at: str = field(default_factory=utc_now_iso)
    assets: list[InputAsset] = field(default_factory=list)
    ignored_files: list[str] = field(default_factory=list)
    fingerprint: str | None = None
    warnings: list[str] = field(default_factory=list)

    def by_kind(self, kind: AssetKind) -> list[InputAsset]:
        return [a for a in self.assets if a.kind == kind]

    @property
    def subtitles(self) -> list[InputAsset]:
        return self.by_kind(AssetKind.SUBTITLE)

    @property
    def images(self) -> list[InputAsset]:
        return self.by_kind(AssetKind.IMAGE)

    @property
    def references(self) -> list[InputAsset]:
        return [a for a in self.assets if a.kind in (AssetKind.TEXT, AssetKind.AUDIO)]

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "InputManifest":
        return cls(
            input_dir=data["input_dir"],
            discovered_at=data.get("discovered_at") or utc_now_iso(),
            assets=[InputAsset.from_dict(a) for a in data.get("assets", [])],
            ignored_files=list(data.get("ignored_files") or []),
            fingerprint=data.get("fingerprint"),
            warnings=list(data.get("warnings") or []),
        )


# ---------------------------------------------------------------------------
# Subtitle structures
# ---------------------------------------------------------------------------

@dataclass
class SubtitleCue(DictMixin):
    index: int
    start_ms: int
    end_ms: int
    text: str = ""

    @property
    def start_sec(self) -> float:
        return self.start_ms / 1000.0

    @property
    def end_sec(self) -> float:
        return self.end_ms / 1000.0

    def identity(self) -> tuple[int, int, int]:
        return (self.index, self.start_ms, self.end_ms)

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "SubtitleCue":
        return cls(
            index=int(data["index"]),
            start_ms=int(data["start_ms"]),
            end_ms=int(data["end_ms"]),
            text=data.get("text", ""),
        )


# ---------------------------------------------------------------------------
# Translation results
# ---------------------------------------------------------------------------

@dataclass
class ChunkResult(DictMixin):
    number: int
    line_count: int
    status: ChunkStatus
    chunk_file: str | None = None
    translated_file: str | None = None
    warning_reason: str | None = None
    error: str | None = None
    attempts: int = 1
    reused: bool = False
    source_cue_indices: list[int] = field(default_factory=list)

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "ChunkResult":
        return cls(
            number=int(data["number"]),
            line_count=int(data.get("line_count", 0)),
            status=ChunkStatus(data["status"]),
            chunk_file=data.get("chunk_file"),
            translated_file=data.get("translated_file"),
            warning_reason=data.get("warning_reason"),
            error=data.get("error"),
            attempts=int(data.get("attempts", 1)),
            reused=bool(data.get("reused", False)),
            source_cue_indices=[int(i) for i in data.get("source_cue_indices", [])],
        )


@dataclass
class TranslationResult(DictMixin):
    source_srt: str
    translated_srt: str | None = None
    chunk_size: int = 20
    total_cues: int = 0
    translatable_cues: int = 0
    translated_cues: int = 0
    chunks: list[ChunkResult] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    errors: list[str] = field(default_factory=list)
    alignment_issues: list[str] = field(default_factory=list)
    fallback_cue_indices: list[int] = field(default_factory=list)
    fallback_cue_texts: dict[str, str] = field(default_factory=dict)
    config_snapshot: dict[str, Any] = field(default_factory=dict)
    backend: str = ""
    duration_sec: float = 0.0

    @property
    def failed_chunks(self) -> list[ChunkResult]:
        return [c for c in self.chunks if c.status == ChunkStatus.FAILED]

    @property
    def warning_chunks(self) -> list[ChunkResult]:
        return [c for c in self.chunks if c.status == ChunkStatus.SAVED_WITH_WARNING]

    @property
    def reused_chunks(self) -> list[ChunkResult]:
        return [c for c in self.chunks if c.reused]

    @property
    def has_translated_output(self) -> bool:
        return bool(self.translated_srt) and self.translated_cues > 0

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "TranslationResult":
        return cls(
            source_srt=data["source_srt"],
            translated_srt=data.get("translated_srt"),
            chunk_size=int(data.get("chunk_size", 20)),
            total_cues=int(data.get("total_cues", 0)),
            translatable_cues=int(data.get("translatable_cues", 0)),
            translated_cues=int(data.get("translated_cues", 0)),
            chunks=[ChunkResult.from_dict(c) for c in data.get("chunks", [])],
            warnings=list(data.get("warnings") or []),
            errors=list(data.get("errors") or []),
            alignment_issues=list(data.get("alignment_issues") or []),
            fallback_cue_indices=[int(i) for i in data.get("fallback_cue_indices", [])],
            fallback_cue_texts={str(k): str(v) for k, v in (data.get("fallback_cue_texts") or {}).items()},
            config_snapshot=dict(data.get("config_snapshot") or {}),
            backend=data.get("backend", ""),
            duration_sec=float(data.get("duration_sec", 0.0)),
        )


# ---------------------------------------------------------------------------
# TTS results
# ---------------------------------------------------------------------------

@dataclass
class TtsSection(DictMixin):
    """One subtitle segment handed to the TTS project.

    ``index`` is the SRT cue index so the link between subtitle segments and
    generated audio files is preserved 1:1.
    """

    index: int
    start: float
    end: float
    text: str

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "TtsSection":
        return cls(
            index=int(data["index"]),
            start=float(data.get("start", 0.0)),
            end=float(data.get("end", 0.0)),
            text=str(data.get("text", "")),
        )


@dataclass
class TtsSectionResult(DictMixin):
    index: int
    srt_index: int
    start: float
    end: float
    text: str
    audio_file: str | None = None
    status: str = "missing"
    duration_sec: float | None = None
    error: str | None = None

    @property
    def completed(self) -> bool:
        return self.status == "completed" and bool(self.audio_file)

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "TtsSectionResult":
        return cls(
            index=int(data["index"]),
            srt_index=int(data.get("srt_index", data["index"])),
            start=float(data.get("start", 0.0)),
            end=float(data.get("end", 0.0)),
            text=str(data.get("text", "")),
            audio_file=data.get("audio_file"),
            status=data.get("status", "missing"),
            duration_sec=data.get("duration_sec"),
            error=data.get("error"),
        )


@dataclass
class TtsResult(DictMixin):
    episode_id: str
    input_json: str
    audio_format: str = "wav"
    voice: str | None = None
    engine: str | None = None
    segments: list[TtsSectionResult] = field(default_factory=list)
    missing_sections: list[int] = field(default_factory=list)
    final_audio: str | None = None
    final_audio_complete: bool = False
    merge_error: str | None = None
    checkpoint_file: str | None = None
    duration_sec: float = 0.0
    warnings: list[str] = field(default_factory=list)
    errors: list[str] = field(default_factory=list)

    @property
    def complete(self) -> bool:
        return not self.missing_sections and not self.errors

    @property
    def produced_segments(self) -> list[TtsSectionResult]:
        return [s for s in self.segments if s.completed]

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "TtsResult":
        return cls(
            episode_id=data["episode_id"],
            input_json=data.get("input_json", ""),
            audio_format=data.get("audio_format", "wav"),
            voice=data.get("voice"),
            engine=data.get("engine"),
            segments=[TtsSectionResult.from_dict(s) for s in data.get("segments", [])],
            missing_sections=[int(i) for i in data.get("missing_sections", [])],
            final_audio=data.get("final_audio"),
            final_audio_complete=bool(data.get("final_audio_complete", False)),
            merge_error=data.get("merge_error"),
            checkpoint_file=data.get("checkpoint_file"),
            duration_sec=float(data.get("duration_sec", 0.0)),
            warnings=list(data.get("warnings") or []),
            errors=list(data.get("errors") or []),
        )


# ---------------------------------------------------------------------------
# OCR results
# ---------------------------------------------------------------------------

@dataclass
class OcrFieldSummary(DictMixin):
    field_id: str
    text: str = ""
    score: float = 0.0
    language: str | None = None
    engine: str | None = None
    rotation: int | None = None
    error: str | None = None
    bbox: list[Any] | None = None
    source: str | None = None
    attempts: int = 0

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "OcrFieldSummary":
        return cls(
            field_id=data.get("field_id", ""),
            text=str(data.get("text") or ""),
            score=float(data.get("score") or 0.0),
            language=data.get("language"),
            engine=data.get("engine"),
            rotation=data.get("rotation"),
            error=data.get("error"),
            bbox=data.get("bbox"),
            source=data.get("source"),
            attempts=int(data.get("attempts", 0)),
        )


@dataclass
class OcrImageResult(DictMixin):
    image: str
    stem: str
    output_dir: str
    result_json: str | None = None
    result_text: str | None = None
    log_file: str | None = None
    debug_dir: str | None = None
    image_sha256: str | None = None
    generated_at: str | None = None
    rotations: list[int] = field(default_factory=list)
    fields: list[OcrFieldSummary] = field(default_factory=list)
    payload: dict[str, Any] = field(default_factory=dict)
    status: str = "completed"
    error: str | None = None
    duration_sec: float = 0.0

    @property
    def non_empty_fields(self) -> int:
        return sum(1 for f in self.fields if f.text.strip())

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "OcrImageResult":
        return cls(
            image=data.get("image", ""),
            stem=data.get("stem", ""),
            output_dir=data.get("output_dir", ""),
            result_json=data.get("result_json"),
            result_text=data.get("result_text"),
            log_file=data.get("log_file"),
            debug_dir=data.get("debug_dir"),
            image_sha256=data.get("image_sha256"),
            generated_at=data.get("generated_at"),
            rotations=[int(r) for r in data.get("rotations", [])],
            fields=[OcrFieldSummary.from_dict(f) for f in data.get("fields", [])],
            payload=dict(data.get("payload") or {}),
            status=data.get("status", "completed"),
            error=data.get("error"),
            duration_sec=float(data.get("duration_sec", 0.0)),
        )


@dataclass
class OcrResult(DictMixin):
    images: list[OcrImageResult] = field(default_factory=list)
    extracted_text_file: str | None = None
    total_images: int = 0
    succeeded: int = 0
    failed: int = 0
    duration_sec: float = 0.0
    warnings: list[str] = field(default_factory=list)
    errors: list[str] = field(default_factory=list)

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "OcrResult":
        return cls(
            images=[OcrImageResult.from_dict(i) for i in data.get("images", [])],
            extracted_text_file=data.get("extracted_text_file"),
            total_images=int(data.get("total_images", 0)),
            succeeded=int(data.get("succeeded", 0)),
            failed=int(data.get("failed", 0)),
            duration_sec=float(data.get("duration_sec", 0.0)),
            warnings=list(data.get("warnings") or []),
            errors=list(data.get("errors") or []),
        )


# ---------------------------------------------------------------------------
# Job state
# ---------------------------------------------------------------------------

@dataclass
class StageRecord(DictMixin):
    name: str
    optional: bool = False
    status: StageStatus = StageStatus.PENDING
    started_at: str | None = None
    finished_at: str | None = None
    duration_sec: float | None = None
    attempts: int = 0
    fingerprint: str | None = None
    error: ErrorInfo | None = None
    warnings: list[str] = field(default_factory=list)
    artifacts: list[str] = field(default_factory=list)
    metrics: dict[str, Any] = field(default_factory=dict)
    note: str | None = None

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "StageRecord":
        return cls(
            name=data.get("name", ""),
            optional=bool(data.get("optional", False)),
            status=StageStatus(data.get("status", StageStatus.PENDING.value)),
            started_at=data.get("started_at"),
            finished_at=data.get("finished_at"),
            duration_sec=data.get("duration_sec"),
            attempts=int(data.get("attempts", 0)),
            fingerprint=data.get("fingerprint"),
            error=ErrorInfo.from_dict(data.get("error")),
            warnings=list(data.get("warnings") or []),
            artifacts=list(data.get("artifacts") or []),
            metrics=dict(data.get("metrics") or {}),
            note=data.get("note"),
        )


@dataclass
class JobRecord(DictMixin):
    job_id: str
    course_name: str
    schema_version: str = SCHEMA_VERSION
    engine_version: str = ENGINE_VERSION
    created_at: str = field(default_factory=utc_now_iso)
    updated_at: str = field(default_factory=utc_now_iso)
    started_at: str | None = None
    finished_at: str | None = None
    status: JobStatus = JobStatus.PENDING
    input_dir: str | None = None
    output_dir: str | None = None
    settings_snapshot: dict[str, Any] = field(default_factory=dict)
    stages: dict[str, StageRecord] = field(default_factory=dict)
    notes: list[str] = field(default_factory=list)

    def stage(self, name: str, *, optional: bool = False) -> StageRecord:
        if name not in self.stages:
            self.stages[name] = StageRecord(name=name, optional=optional)
        return self.stages[name]

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "JobRecord":
        stages = {}
        for name, value in (data.get("stages") or {}).items():
            rec = StageRecord.from_dict({**value, "name": value.get("name", name)})
            stages[name] = rec
        return cls(
            job_id=data["job_id"],
            course_name=data.get("course_name", data["job_id"]),
            schema_version=data.get("schema_version", SCHEMA_VERSION),
            engine_version=data.get("engine_version", ENGINE_VERSION),
            created_at=data.get("created_at") or utc_now_iso(),
            updated_at=data.get("updated_at") or utc_now_iso(),
            started_at=data.get("started_at"),
            finished_at=data.get("finished_at"),
            status=JobStatus(data.get("status", JobStatus.PENDING.value)),
            input_dir=data.get("input_dir"),
            output_dir=data.get("output_dir"),
            settings_snapshot=dict(data.get("settings_snapshot") or {}),
            stages=stages,
            notes=list(data.get("notes") or []),
        )
