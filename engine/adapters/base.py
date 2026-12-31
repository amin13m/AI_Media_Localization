"""Explicit adapter interfaces used by the workflows."""
from __future__ import annotations

from abc import ABC, abstractmethod
from pathlib import Path
from typing import Sequence

from engine.models.schemas import OcrImageResult, TranslationResult, TtsResult, TtsSection


class BaseTranslationAdapter(ABC):
    """Adapter around the SRT-to-Persian translation project."""

    @abstractmethod
    def translate_srt(
        self,
        source_srt: Path,
        work_dir: Path,
        translated_srt_path: Path,
        *,
        reuse_existing: bool = True,
        force: bool = False,
    ) -> TranslationResult:
        """Translate ``source_srt`` into Persian.

        Must write the translated subtitle (same cue indices and timestamps)
        to ``translated_srt_path`` when at least one cue was translated, keep
        intermediate chunk files under ``work_dir`` and return a structured
        result.  Existing valid chunk files may be reused when
        ``reuse_existing`` is true and ``force`` is false.
        """


class BaseTtsAdapter(ABC):
    """Adapter around the Persian TTS project."""

    @abstractmethod
    def synthesize(
        self,
        episode_id: str,
        tts_input_path: Path,
        sections: Sequence[TtsSection],
        audio_dir: Path,
        *,
        force: bool = False,
        merge_final: bool = True,
        final_audio_path: Path | None = None,
    ) -> TtsResult:
        """Generate one audio segment per section and (optionally) merge them.

        The project's checkpoint/recovery mechanism is used with a job-scoped
        checkpoint folder so interrupted jobs can resume.  Segment ``index``
        equals the SRT cue index, so ``<episode_id>_Dub_<index:04>.<fmt>``
        preserves the subtitle-segment <-> audio-file relationship 1:1.
        """


class BaseOcrAdapter(ABC):
    """Adapter around the multilingual OCR project."""

    @abstractmethod
    def extract(
        self,
        image_path: Path,
        output_dir: Path,
        *,
        reuse_existing: bool = True,
        force: bool = False,
    ) -> OcrImageResult:
        """Run the OCR pipeline for one image, writing all outputs under
        ``output_dir``.  Raises an ``OcrError`` subclass on failure."""
