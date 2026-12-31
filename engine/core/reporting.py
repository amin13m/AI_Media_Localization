"""Processing report generation (``metadata/processing_report.json``)."""
from __future__ import annotations

from pathlib import Path
from typing import Any

from engine.core.pipeline_context import CourseLayout
from engine.models.schemas import (
    ENGINE_VERSION,
    SCHEMA_VERSION,
    STAGE_INPUT,
    STAGE_OCR,
    STAGE_ORDER,
    STAGE_TRANSLATION,
    STAGE_VOICE,
    JobRecord,
    StageRecord,
    StageStatus,
    utc_now_iso,
)

LIMITATIONS: list[str] = [
    "final_voiceover.wav is the sequential concatenation of per-cue TTS segments in subtitle order. "
    "It is not time-aligned to the subtitle timestamps or to any video, and no audio/video synchronization "
    "is implemented or verified.",
    "Video files are not processed. Supported inputs are .srt subtitles (translation + voice-over) and "
    "images (optional OCR); reference documents/audio are only recorded in the manifest.",
    "OCR runs on image files independently and its text is not fed back into the subtitle/translation/voice "
    "pipeline automatically.",
    "Translation quality is judged only by the str to dub project's heuristics (label/line-count/word-count "
    "checks). Chunks that exhaust the project's retries are saved with a quality warning; cues whose chunk "
    "failed remain in the source language (fallback) and are excluded from voice generation.",
    "TTS quality checks (Whisper similarity and duration heuristics) are those of the tts_py project. The "
    "project may reuse the last generated audio even when a check rejects it; such cases are surfaced as "
    "engine warnings, and TTS output is not a guarantee of pronunciation or naturalness.",
    "No loudness normalization, speaking-rate fitting to subtitle timings, background music handling, or "
    "video muxing is performed by the engine.",
    "Per-cue TTS synthesis is slower than synthesizing one merged text, but it is what keeps the "
    "subtitle-segment <-> audio-file mapping explicit; each section may be split into word chunks "
    "internally by the tts_py project.",
    "Checkpoint reuse is keyed by input-file hashes, engine settings and the wrapped projects' config "
    "files. Code changes inside the original projects (other than str to dub/config.py and the tts_py "
    "config files) do not invalidate stored results; use --force after changing project code or models.",
]


def _existing(path: str | Path | None) -> str | None:
    if not path:
        return None
    p = Path(path)
    return str(p) if p.is_file() else None


def _ordered_stage_names(job: JobRecord) -> list[str]:
    names = [n for n in STAGE_ORDER if n in job.stages]
    names.extend(n for n in job.stages if n not in names)
    return names


def _is_skipped(job: JobRecord, name: str) -> bool:
    rec = job.stages.get(name)
    return rec is None or rec.status == StageStatus.SKIPPED


def build_processing_report(job: JobRecord, layout: CourseLayout) -> dict[str, Any]:
    stages: dict[str, StageRecord] = job.stages
    stage_names = _ordered_stage_names(job)

    counts = {"completed": 0, "warning": 0, "failed": 0, "skipped": 0, "pending": 0, "running": 0}
    warnings: list[str] = []
    errors: list[str] = []
    for name in stage_names:
        record = stages[name]
        counts[record.status.value] = counts.get(record.status.value, 0) + 1
        for warning in record.warnings:
            warnings.append(f"{name}: {warning}")
        if record.error is not None:
            errors.append(f"{name}: [{record.error.code}] {record.error.message}")
        if record.status == StageStatus.FAILED and record.error is None:
            errors.append(f"{name}: stage failed without structured error information")

    # ---- artifacts actually produced by this job --------------------------
    original_subtitle = None
    input_stage = stages.get(STAGE_INPUT)
    if input_stage is not None and input_stage.status != StageStatus.SKIPPED:
        for artifact in input_stage.artifacts:
            if artifact.endswith(".srt"):
                original_subtitle = _existing(artifact)
                break

    ocr_extracted_text = None
    ocr_images: list[dict[str, Any]] = []
    ocr_section = None
    ocr_stage = stages.get(STAGE_OCR)
    if ocr_stage is not None and ocr_stage.status != StageStatus.SKIPPED:
        metrics = ocr_stage.metrics or {}
        ocr_extracted_text = _existing(metrics.get("extracted_text_file"))
        for image in metrics.get("images", []) or []:
            ocr_images.append(
                {
                    "image": image.get("image"),
                    "stem": image.get("stem"),
                    "status": image.get("status"),
                    "fields_total": image.get("fields_total"),
                    "fields_with_text": image.get("fields_with_text"),
                    "error": image.get("error"),
                    "result_json": _existing(image.get("result_json")),
                    "result_text": _existing(image.get("result_text")),
                }
            )
        if metrics:
            ocr_section = {
                "applicable": True,
                "total_images": metrics.get("total_images", 0),
                "succeeded": metrics.get("succeeded", 0),
                "failed": metrics.get("failed", 0),
                "rotations": metrics.get("rotations", []),
                "images": ocr_images,
            }

    translated_subtitle = None
    translation_section = None
    translation_stage = stages.get(STAGE_TRANSLATION)
    if translation_stage is not None and translation_stage.status != StageStatus.SKIPPED:
        metrics = translation_stage.metrics or {}
        translated_subtitle = _existing(metrics.get("translated_srt"))
        if metrics:
            translation_section = {
                "applicable": True,
                "source_srt": metrics.get("source_srt"),
                "translated_srt": translated_subtitle,
                "backend": metrics.get("backend"),
                "chunk_size": metrics.get("chunk_size"),
                "total_cues": metrics.get("total_cues", 0),
                "translatable_cues": metrics.get("translatable_cues", 0),
                "translated_cues": metrics.get("translated_cues", 0),
                "total_chunks": metrics.get("total_chunks", 0),
                "completed_chunks": metrics.get("completed_chunks", 0),
                "warning_chunks": metrics.get("warning_chunks", 0),
                "failed_chunks": metrics.get("failed_chunks", 0),
                "reused_chunks": metrics.get("reused_chunks", 0),
                "fallback_cue_indices": metrics.get("fallback_cue_indices", []),
                "alignment_issues": metrics.get("alignment_issues", []),
                "project_config": metrics.get("project_config", {}),
                "chunks": metrics.get("chunks", []),
            }

    final_voiceover = None
    segments: list[dict[str, Any]] = []
    voice_section = None
    voice_stage = stages.get(STAGE_VOICE)
    if voice_stage is not None and voice_stage.status != StageStatus.SKIPPED:
        metrics = voice_stage.metrics or {}
        if metrics:
            final_path = _existing(metrics.get("final_audio"))
            final_voiceover = final_path
            for segment in metrics.get("segments", []) or []:
                audio_file = _existing(segment.get("audio_file"))
                if audio_file:
                    segments.append(
                        {
                            "index": segment.get("index"),
                            "srt_index": segment.get("srt_index"),
                            "start": segment.get("start"),
                            "end": segment.get("end"),
                            "audio_file": audio_file,
                            "duration_sec": segment.get("duration_sec"),
                            "status": segment.get("status"),
                            "text": segment.get("text"),
                        }
                    )
            voice_section = {
                "applicable": True,
                "episode_id": metrics.get("episode_id"),
                "engine": metrics.get("engine"),
                "voice": metrics.get("voice"),
                "audio_format": metrics.get("audio_format"),
                "sections_requested": metrics.get("sections_requested", 0),
                "sections_completed": metrics.get("sections_completed", 0),
                "missing_sections": metrics.get("missing_sections", []),
                "merge_final_requested": metrics.get("merge_final_requested", True),
                "final_audio_complete": bool(metrics.get("final_audio_complete", False)),
                "final_audio": final_path,
                "merge_error": metrics.get("merge_error"),
                "speech_duration_sec": metrics.get("total_speech_duration_sec", 0.0),
                "segment_mapping": "section index == SRT cue index == '<episode_id>_Dub_<index:04>.<fmt>' suffix",
                "segments": segments,
            }

    report: dict[str, Any] = {
        "schema_version": SCHEMA_VERSION,
        "engine_version": ENGINE_VERSION,
        "generated_at": utc_now_iso(),
        "course": job.course_name,
        "job_id": job.job_id,
        "status": job.status.value,
        "input_dir": job.input_dir,
        "output_dir": str(layout.root),
        "started_at": job.started_at,
        "finished_at": job.finished_at,
        "summary": {
            "stage_counts": counts,
            "warnings_total": len(warnings),
            "errors_total": len(errors),
            "warnings": warnings,
            "errors": errors,
            "notes": {name: stages[name].note for name in stage_names if stages[name].note},
        },
        "artifacts": {
            "original_subtitle": original_subtitle,
            "translated_subtitle": translated_subtitle,
            "ocr_extracted_text": ocr_extracted_text,
            "ocr_images": ocr_images,
            "final_voiceover": final_voiceover,
            "segments": segments,
            "metadata_job": _existing(layout.job_file) or str(layout.job_file),
            "metadata_report": str(layout.report_file),
        },
        "ocr": ocr_section,
        "translation": translation_section,
        "voice": voice_section,
        "audio_timing": {
            "synchronized_with_video": False,
            "synchronized_with_subtitle_timestamps": False,
            "description": (
                "Per-cue audio segments are concatenated in subtitle order to build final_voiceover.wav. "
                "Subtitle start/end timestamps are stored as metadata only and are not used for alignment "
                "or time-stretching."
            ),
        },
        "stages": {name: stages[name].to_dict() for name in stage_names},
        "limitations": list(LIMITATIONS),
        "settings_snapshot": job.settings_snapshot,
    }
    return report
