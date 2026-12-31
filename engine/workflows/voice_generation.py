"""Voice stage: Persian SRT -> per-cue TTS segments -> concatenated voice-over.

Every translated cue (excluding fallback cues that could not be translated)
becomes one TTS "section" whose ``index`` equals the SRT cue index.  The TTS
project therefore produces ``<course>_Dub_<cue:04>.<fmt>`` for each cue,
which keeps the subtitle-segment <-> audio-file relationship explicit.

The final ``audio/final_voiceover.wav`` is a sequential concatenation of the
segment files in cue order.  It is **not** time-aligned to the subtitle
timestamps or to any video; no synchronization is implemented or claimed.
"""
from __future__ import annotations

import logging
from pathlib import Path

from engine.core.exceptions import TtsError
from engine.core.logging_utils import get_logger
from engine.core.pipeline_context import PipelineContext
from engine.models.schemas import (
    ENGINE_VERSION,
    STAGE_VOICE,
    ErrorInfo,
    StageRecord,
    StageStatus,
    TtsResult,
    TtsSection,
)
from engine.utils.files import read_json, sha256_file, sha256_json, sha256_text, write_json_atomic
from engine.utils.srt import parse_srt_file


class VoiceGenerationWorkflow:
    stage_name = STAGE_VOICE

    def __init__(self, ctx: PipelineContext, logger: logging.Logger | None = None) -> None:
        self.ctx = ctx
        self.settings = ctx.settings
        self.layout = ctx.layout
        self.logger = logger or get_logger("workflows.voice")

    # ------------------------------------------------------------- planning
    def plan(self, translation_record: StageRecord | None) -> tuple[bool, str | None]:
        if not self.settings.stages.voice:
            return False, "voice stage disabled in configuration (stages.voice = false)"
        if translation_record is None or translation_record.status == StageStatus.SKIPPED:
            return False, (
                "the translation stage was not run in this job, so no translated subtitle is available "
                "for voice generation"
            )
        if translation_record.status in (StageStatus.PENDING, StageStatus.RUNNING):
            return False, "the translation stage did not finish, so no translated subtitle is available"
        if not self.layout.translated_srt.is_file():
            return False, (
                "translated subtitle is not available "
                f"({self.layout.translated_srt.name}); the voice stage requires a translation output"
            )
        if translation_record.status == StageStatus.FAILED:
            if int((translation_record.metrics or {}).get("translated_cues", 0) or 0) == 0:
                return False, "translation produced no usable cues, so there is nothing to voice"
        return True, None

    def build_sections(self, translation_record: StageRecord | None) -> list[TtsSection]:
        cues = parse_srt_file(self.layout.translated_srt)
        fallback: set[int] = set()
        if translation_record is not None:
            for value in translation_record.metrics.get("fallback_cue_indices", []) or []:
                try:
                    fallback.add(int(value))
                except (TypeError, ValueError):
                    continue
        sections: list[TtsSection] = []
        seen: set[int] = set()
        for cue in cues:
            text = " ".join(cue.text.split()).strip()
            if not text or cue.index in fallback:
                continue
            if cue.index in seen:
                raise TtsError(
                    f"The translated subtitle contains duplicate cue index {cue.index}; "
                    "cannot map SRT cues to TTS segments 1:1",
                    code="TTS_DUPLICATE_CUE_INDEX",
                    details={"cue_index": cue.index, "translated_srt": str(self.layout.translated_srt)},
                    stage=self.stage_name,
                )
            seen.add(cue.index)
            sections.append(
                TtsSection(index=cue.index, start=cue.start_sec, end=cue.end_sec, text=text)
            )
        return sections

    def _tts_config_hash(self) -> str | None:
        tts = self.settings.tts
        config_file = Path(tts.config_file)
        if not config_file.is_absolute():
            config_file = Path(tts.project_dir) / config_file
        if not config_file.is_file():
            return None
        voices = Path(tts.project_dir) / "config" / "voices.yaml"
        dictionary = Path(tts.project_dir) / "config" / "dictionary.json"
        return sha256_json(
            {
                "config": sha256_file(config_file),
                "voices": sha256_file(voices) if voices.is_file() else None,
                "dictionary": sha256_file(dictionary) if dictionary.is_file() else None,
            }
        )

    def fingerprint(self, sections: list[TtsSection]) -> str:
        tts = self.settings.tts
        return sha256_json(
            {
                "stage": self.stage_name,
                "engine_version": ENGINE_VERSION,
                "episode_id": self.layout.course,
                "translated_srt_sha256": sha256_file(self.layout.translated_srt),
                "sections": [[s.index, sha256_text(s.text)] for s in sections],
                "voice": tts.voice,
                "engine_override": tts.engine_override,
                "merge_final": bool(tts.merge_final),
                "tts_config_sha256": self._tts_config_hash(),
                "project_dir": str(tts.project_dir),
            }
        )

    def reuse_check(self, sections: list[TtsSection]) -> bool:
        result_file = self.layout.tts_result_file
        if not result_file.is_file():
            return False
        try:
            result = TtsResult.from_dict(read_json(result_file))
        except Exception:
            return False
        if result.episode_id != self.layout.course:
            return False
        if [s.index for s in result.segments] != [s.index for s in sections]:
            return False
        for segment in result.segments:
            if not segment.completed or not segment.audio_file or not Path(segment.audio_file).is_file():
                return False
        if self.settings.tts.merge_final:
            if not result.final_audio_complete or result.merge_error:
                return False
            if not result.final_audio or not Path(result.final_audio).is_file():
                return False
        return True

    # ------------------------------------------------------------ execution
    def _clean_stage_artifacts(self) -> None:
        layout = self.layout
        layout.final_voiceover.unlink(missing_ok=True)
        layout.tts_result_file.unlink(missing_ok=True)
        if layout.segments_dir.is_dir():
            for stale in layout.segments_dir.glob(f"{layout.course}_Dub_*"):
                if stale.is_file():
                    stale.unlink(missing_ok=True)

    def run(self, sections: list[TtsSection], record: StageRecord, stage_force: bool) -> None:
        layout = self.layout
        force = bool(stage_force or self.ctx.force)
        if force:
            self._clean_stage_artifacts()

        episode_id = layout.course
        input_path = layout.tts_input_dir / f"{episode_id}.json"
        result: TtsResult = self.ctx.adapters.tts.synthesize(
            episode_id=episode_id,
            tts_input_path=input_path,
            sections=sections,
            audio_dir=layout.segments_dir,
            force=force,
            merge_final=bool(self.settings.tts.merge_final),
            final_audio_path=layout.final_voiceover,
        )
        write_json_atomic(layout.tts_result_file, result)

        produced = result.produced_segments
        record.metrics = {
            "episode_id": episode_id,
            "engine": result.engine,
            "voice": result.voice,
            "audio_format": result.audio_format,
            "tts_input_json": result.input_json,
            "tts_checkpoint_file": result.checkpoint_file,
            "sections_requested": len(sections),
            "sections_completed": len(produced),
            "missing_sections": list(result.missing_sections),
            "final_audio": result.final_audio,
            "final_audio_complete": bool(result.final_audio_complete),
            "merge_final_requested": bool(self.settings.tts.merge_final),
            "merge_error": result.merge_error,
            "total_speech_duration_sec": round(result.duration_sec, 3),
            "result_file": str(layout.tts_result_file),
            "segments": [
                {
                    "index": s.index,
                    "srt_index": s.srt_index,
                    "start": s.start,
                    "end": s.end,
                    "text": s.text,
                    "audio_file": s.audio_file,
                    "status": s.status,
                    "duration_sec": s.duration_sec,
                    "error": s.error,
                }
                for s in result.segments
            ],
        }
        artifacts = [s.audio_file for s in produced if s.audio_file]
        if result.final_audio:
            artifacts.append(result.final_audio)
        artifacts.append(str(layout.tts_result_file))
        record.artifacts = [a for a in artifacts if a]
        record.warnings = list(result.warnings)

        if result.missing_sections or result.errors:
            record.status = StageStatus.FAILED
            record.error = ErrorInfo(
                error_type="TtsIncomplete",
                code="TTS_INCOMPLETE",
                message=(
                    f"{len(result.missing_sections)} of {len(sections)} TTS section(s) have no audio output; "
                    "the final voice-over was not merged."
                ),
                stage=self.stage_name,
                retryable=True,
                details={
                    "missing_sections": list(result.missing_sections),
                    "errors": list(result.errors)[:10],
                },
            )
        elif result.merge_error:
            record.status = StageStatus.WARNING
            record.note = "all TTS segments were generated, but the final voice-over merge failed"
        elif result.warnings:
            record.status = StageStatus.WARNING
        else:
            record.status = StageStatus.COMPLETED
