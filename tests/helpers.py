"""Shared test helpers: fake adapters, wave utilities, settings factories.

Tests use only the standard library (``unittest``) plus PyYAML for the engine
configuration tests, so they can run with the base interpreter.  Tests that
exercise the *real* wrapped-project modules are skipped automatically when the
project directory or its light dependencies are unavailable.
"""
from __future__ import annotations

import importlib.util
import logging
import shutil
import sys
import wave
from pathlib import Path

# Keep test output readable: engine loggers must not fall back to the
# "lastResort" stderr handler when no logging has been configured.
_test_logger = logging.getLogger("amle")
_test_logger.addHandler(logging.NullHandler())
_test_logger.propagate = False

TESTS_DIR = Path(__file__).resolve().parent
ENGINE_ROOT = TESTS_DIR.parent
PROJECTS_ROOT = ENGINE_ROOT.parent
if str(ENGINE_ROOT) not in sys.path:
    sys.path.insert(0, str(ENGINE_ROOT))

def _project_dir(subsystem_dir: str, sibling_dir: str) -> Path:
    """In-repository subsystem copy first, sibling checkout as a fallback."""
    candidate = ENGINE_ROOT / "subsystems" / subsystem_dir
    if candidate.is_dir():
        return candidate
    return PROJECTS_ROOT / sibling_dir


STR_TO_DUB_DIR = _project_dir("translation", "str to dub")
TTS_PY_DIR = _project_dir("tts", "tts_py")
IMAGE_TAGGING_DIR = _project_dir("ocr", "image_tagging")

HAVE_PYSRT = importlib.util.find_spec("pysrt") is not None
HAVE_REQUESTS = importlib.util.find_spec("requests") is not None
HAVE_FFMPEG = shutil.which("ffmpeg") is not None
HAVE_STR_TO_DUB = STR_TO_DUB_DIR.is_dir() and HAVE_PYSRT and HAVE_REQUESTS
HAVE_TTS_PY = TTS_PY_DIR.is_dir()
HAVE_LIGHT_TTS = HAVE_TTS_PY and HAVE_FFMPEG and importlib.util.find_spec("torch") is not None

from engine.adapters.base import BaseOcrAdapter, BaseTranslationAdapter, BaseTtsAdapter  # noqa: E402
from engine.config.settings import (  # noqa: E402
    EngineSettings,
    OcrSettings,
    StageSettings,
    TranslationSettings,
    TtsSettings,
)
from engine.core.exceptions import (  # noqa: E402
    OcrExecutionError,
    TranslationBackendError,
)
from engine.models.schemas import (  # noqa: E402
    ChunkResult,
    ChunkStatus,
    OcrFieldSummary,
    OcrImageResult,
    SubtitleCue,
    TranslationResult,
    TtsResult,
    TtsSection,
    TtsSectionResult,
    utc_now_iso,
)
from engine.utils.files import read_json, sha256_file, write_json_atomic  # noqa: E402
from engine.utils.srt import parse_srt_file, write_srt_file  # noqa: E402


# --------------------------------------------------------------------------- files
def write_text(path: Path, text: str) -> Path:
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8", newline="\n")
    return path


def make_srt(path: Path, texts: list[str], *, start_sec: float = 1.0, step: float = 2.0) -> Path:
    cues: list[SubtitleCue] = []
    for i, text in enumerate(texts, start=1):
        start_ms = int((start_sec + (i - 1) * step) * 1000)
        end_ms = start_ms + int(step * 1000) - 200
        cues.append(SubtitleCue(index=i, start_ms=start_ms, end_ms=end_ms, text=text))
    return write_srt_file(path, cues)


# ---------------------------------------------------------------------------- wave
def write_wave(path: Path, seconds: float, *, rate: int = 24000, freq: float = 330.0, amplitude: float = 0.1) -> Path:
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    frames = max(1, int(rate * seconds))
    import math
    import struct

    data = bytearray()
    for i in range(frames):
        value = int(amplitude * 32767 * math.sin(2 * math.pi * freq * i / rate))
        data += struct.pack("<h", value)
    with wave.open(str(path), "wb") as handle:
        handle.setnchannels(1)
        handle.setsampwidth(2)
        handle.setframerate(rate)
        handle.writeframes(bytes(data))
    return path


def read_wave_frames(path: Path) -> tuple[tuple[int, int, int], bytes]:
    with wave.open(str(path), "rb") as handle:
        params = (handle.getnchannels(), handle.getsampwidth(), handle.getframerate())
        return params, handle.readframes(handle.getnframes())


def wave_duration(path: Path) -> float:
    with wave.open(str(path), "rb") as handle:
        return round(handle.getnframes() / float(handle.getframerate()), 4)


def concat_wavs(sources: list[Path], target: Path) -> Path:
    params = None
    frames = bytearray()
    for src in sources:
        src_params, data = read_wave_frames(Path(src))
        if params is None:
            params = src_params
        elif params != src_params:
            raise ValueError("incompatible wav params in test helper")
        frames += data
    assert params is not None
    target = Path(target)
    target.parent.mkdir(parents=True, exist_ok=True)
    with wave.open(str(target), "wb") as handle:
        handle.setnchannels(params[0])
        handle.setsampwidth(params[1])
        handle.setframerate(params[2])
        handle.writeframes(bytes(frames))
    return target


# ------------------------------------------------------------------------ settings
def make_settings(
    root: Path,
    *,
    ocr: bool = True,
    translation: bool = True,
    voice: bool = True,
    chunk_lines: int | None = None,
    max_chunk_attempts: int = 1,
    preflight: bool = False,
    merge_final: bool = True,
    engine_override: str | None = None,
    tts_voice: str | None = None,
    rotations: list[int] | None = None,
    reuse_existing_crops: bool | None = None,
    translation_project: Path | None = None,
    tts_project: Path | None = None,
    ocr_project: Path | None = None,
    tts_config_file: str = "config/config.yaml",
) -> EngineSettings:
    root = Path(root)
    proj = root / "projects"
    return EngineSettings(
        engine_root=ENGINE_ROOT,
        config_path=None,
        outputs_dir=root / "outputs",
        logs_dir=root / "logs",
        default_input_dir=root / "inputs",
        log_level="WARNING",
        console_log=False,
        stages=StageSettings(ocr=ocr, translation=translation, voice=voice),
        translation=TranslationSettings(
            project_dir=Path(translation_project) if translation_project else proj / "translation",
            chunk_lines=chunk_lines,
            max_chunk_attempts=max_chunk_attempts,
            preflight=preflight,
        ),
        tts=TtsSettings(
            project_dir=Path(tts_project) if tts_project else proj / "tts",
            config_file=tts_config_file,
            voice=tts_voice,
            engine_override=engine_override,
            merge_final=merge_final,
        ),
        ocr=OcrSettings(
            project_dir=Path(ocr_project) if ocr_project else proj / "ocr",
            rotations=rotations,
            reuse_existing_crops=reuse_existing_crops,
        ),
    )


# ------------------------------------------------------------------ fake adapters
class FakeTranslationAdapter(BaseTranslationAdapter):
    """In-memory translation adapter with configurable outcomes.

    ``fail_positions`` are 1-based positions among the non-empty source cues
    that should be left as fallback (untranslated) and reported as a failed
    chunk.  ``mode='raise'`` simulates an unreachable backend.
    """

    def __init__(self) -> None:
        self.calls: list[dict] = []
        self.mode = "ok"  # ok | raise | crash
        self.fail_positions: set[int] = set()
        self.warning = False
        self.alignment_issue = False

    def translate_srt(self, source_srt, work_dir, translated_srt_path, *, reuse_existing=True, force=False):
        source_srt = Path(source_srt)
        work_dir = Path(work_dir)
        translated_srt_path = Path(translated_srt_path)
        self.calls.append(
            {
                "source_srt": source_srt,
                "work_dir": work_dir,
                "translated_srt_path": translated_srt_path,
                "reuse_existing": bool(reuse_existing),
                "force": bool(force),
            }
        )
        if self.mode == "raise":
            raise TranslationBackendError(
                "Ollama backend is not reachable (fake)", code="TRANSLATION_BACKEND_UNREACHABLE", stage="translation"
            )
        if self.mode == "crash":
            raise RuntimeError("fake adapter crash")

        cues = parse_srt_file(source_srt)
        work_dir.mkdir(parents=True, exist_ok=True)
        (work_dir / "fake_chunk_marker.txt").write_text("fake", encoding="utf-8")

        out_cues: list[SubtitleCue] = []
        translatable = 0
        translated = 0
        fallback_cue_indices: list[int] = []
        fallback_cue_texts: dict[str, str] = {}
        for cue in cues:
            if not cue.text.strip():
                out_cues.append(SubtitleCue(cue.index, cue.start_ms, cue.end_ms, cue.text))
                continue
            translatable += 1
            if translatable in self.fail_positions:
                fallback_cue_indices.append(cue.index)
                fallback_cue_texts[str(cue.index)] = cue.text
                out_cues.append(SubtitleCue(cue.index, cue.start_ms, cue.end_ms, cue.text))
            else:
                translated += 1
                out_cues.append(
                    SubtitleCue(cue.index, cue.start_ms, cue.end_ms, f"ترجمه {cue.index}: {cue.text}")
                )

        total_chunks = max(1, (translatable + 1) // 2)
        chunks: list[ChunkResult] = []
        for number in range(1, total_chunks + 1):
            status = ChunkStatus.COMPLETED
            warning_reason = None
            error = None
            if number == 1 and fallback_cue_indices:
                status = ChunkStatus.FAILED
                error = "fake chunk failure"
            elif number == 1 and self.warning:
                status = ChunkStatus.SAVED_WITH_WARNING
                warning_reason = "Word difference >40.0%"
            chunks.append(
                ChunkResult(
                    number=number, line_count=2, status=status, warning_reason=warning_reason,
                    error=error, attempts=2, source_cue_indices=[],
                )
            )

        warnings: list[str] = []
        errors: list[str] = []
        if self.warning:
            warnings.append("chunk 1: saved with quality warning after max retries (Word difference >40.0%)")
        if fallback_cue_indices:
            warnings.append(
                f"{len(fallback_cue_indices)} cue(s) could not be translated and remain in the source language"
            )
            errors.append("chunk 1: fake chunk failure")
        if self.alignment_issue:
            warnings.append("chunk 1: expected 2 translated line(s), got 1; cue(s) kept in original language")
        translated_srt = None
        if translated > 0:
            write_srt_file(translated_srt_path, out_cues)
            translated_srt = str(translated_srt_path)
        else:
            errors.append("no cues were translated; translated SRT was not written")
        return TranslationResult(
            source_srt=str(source_srt),
            translated_srt=translated_srt,
            chunk_size=20,
            total_cues=len(cues),
            translatable_cues=translatable,
            translated_cues=translated,
            chunks=chunks,
            warnings=warnings,
            errors=errors,
            alignment_issues=["fake alignment issue"] if self.alignment_issue else [],
            fallback_cue_indices=fallback_cue_indices,
            fallback_cue_texts=fallback_cue_texts,
            backend="fake-ollama",
        )


class FakeTtsAdapter(BaseTtsAdapter):
    def __init__(self) -> None:
        self.calls: list[dict] = []
        self.fail_indices: set[int] = set()
        self.merge_error = False
        self.engine = "fake-tts"
        self.voice = "fake-voice"
        self._fail_save: dict[int, tuple[bytes, int]] = {}

    def synthesize(self, episode_id, tts_input_path, sections, audio_dir, *, force=False, merge_final=True, final_audio_path=None):
        sections = sorted(list(sections), key=lambda s: s.index)
        audio_dir = Path(audio_dir)
        tts_input_path = Path(tts_input_path)
        final_path = Path(final_audio_path) if final_audio_path else audio_dir.parent / "final_voiceover.wav"
        self.calls.append(
            {
                "episode_id": episode_id,
                "sections": list(sections),
                "audio_dir": audio_dir,
                "force": bool(force),
                "merge_final": bool(merge_final),
                "final_audio_path": final_path,
                "tts_input_path": tts_input_path,
            }
        )
        audio_dir.mkdir(parents=True, exist_ok=True)
        write_json_atomic(
            tts_input_path,
            {"episode_id": episode_id, "sections": [{"index": s.index, "text": s.text, "start": s.start, "end": s.end} for s in sections]},
        )
        if force:
            for stale in audio_dir.glob(f"{episode_id}_Dub_*"):
                stale.unlink(missing_ok=True)
        final_path.unlink(missing_ok=True)

        segments: list[TtsSectionResult] = []
        missing: list[int] = []
        errors: list[str] = []
        files: list[Path] = []
        total = 0.0
        for section in sections:
            path = audio_dir / f"{episode_id}_Dub_{section.index:04d}.wav"
            if section.index in self.fail_indices:
                path.unlink(missing_ok=True)
                missing.append(section.index)
                errors.append(f"section {section.index}: fake failure")
                segments.append(
                    TtsSectionResult(index=section.index, srt_index=section.index, start=section.start, end=section.end, text=section.text, status="failed", error="fake failure")
                )
                continue
            if not path.is_file():  # existing segment files are reused on resume
                write_wave(path, 0.12 + 0.01 * len(section.text))
            duration = wave_duration(path)
            total += duration
            files.append(path)
            segments.append(
                TtsSectionResult(index=section.index, srt_index=section.index, start=section.start, end=section.end, text=section.text, audio_file=str(path), status="completed", duration_sec=duration)
            )

        warnings: list[str] = []
        merge_error = None
        final_audio = None
        final_complete = False
        if merge_final and not missing and files:
            if self.merge_error:
                merge_error = "RuntimeError: fake ffmpeg failure"
                warnings.append(f"final voiceover merge failed: {merge_error}")
            else:
                concat_wavs(files, final_path)
                final_audio = str(final_path)
                final_complete = True

        return TtsResult(
            episode_id=episode_id,
            input_json=str(tts_input_path),
            audio_format="wav",
            voice=self.voice,
            engine=self.engine,
            segments=segments,
            missing_sections=missing,
            final_audio=final_audio,
            final_audio_complete=final_complete,
            merge_error=merge_error,
            checkpoint_file=None,
            duration_sec=round(total, 3),
            warnings=warnings,
            errors=errors,
        )


class FakeOcrAdapter(BaseOcrAdapter):
    def __init__(self) -> None:
        self.calls: list[dict] = []
        self.fail_stems: set[str] = set()
        self.empty_stems: set[str] = set()

    def extract(self, image_path, output_dir, *, reuse_existing=True, force=False):
        image_path = Path(image_path)
        output_dir = Path(output_dir)
        self.calls.append(
            {"image": image_path, "output_dir": output_dir, "reuse_existing": bool(reuse_existing), "force": bool(force)}
        )
        if image_path.stem in self.fail_stems:
            raise OcrExecutionError(
                f"OCR project failed for {image_path.name} with return code 1: fake dependency error",
                code="OCR_PROJECT_FAILED",
                details={"return_code": 1, "image": str(image_path)},
                stage="ocr",
            )
        output_dir.mkdir(parents=True, exist_ok=True)
        fields: list[OcrFieldSummary] = []
        raw_fields = []
        if image_path.stem not in self.empty_stems:
            fields.append(
                OcrFieldSummary(
                    field_id="region_00_base", text=f"text of {image_path.stem}", score=0.97,
                    language="eng", engine="ppocrv6", rotation=0, attempts=8,
                )
            )
            raw_fields.append(
                {
                    "field_id": "region_00_base", "image_path": str(output_dir / "debug" / "region_00_base.jpg"),
                    "bbox": None, "source": "test",
                    "attempts": [{"text": "x", "score": 0.9, "language": "eng", "engine": "ppocrv6", "rotation": 0, "time": 0.01}],
                    "best_result": {"text": f"text of {image_path.stem}", "score": 0.97, "language": "eng", "engine": "ppocrv6", "rotation": 0, "error": None},
                }
            )
        payload = {
            "generated_at": utc_now_iso(),
            "input_image": str(image_path),
            "english_engine": "PP-OCRv6",
            "persian_engine": "Tesseract",
            "rotations": [0, 90, 180, 270],
            "fields": raw_fields,
        }
        result_json = output_dir / "ocr_results.json"
        write_json_atomic(result_json, payload)
        result_text = output_dir / "ocr_results.txt"
        result_text.write_text("fake ocr text\n", encoding="utf-8")
        return OcrImageResult(
            image=str(image_path), stem=image_path.stem, output_dir=str(output_dir),
            result_json=str(result_json), result_text=str(result_text),
            image_sha256=sha256_file(image_path), generated_at=payload["generated_at"],
            rotations=[0, 90, 180, 270], fields=fields, payload=payload,
            status="completed", duration_sec=0.01,
        )


# --------------------------------------------------- light tts_py module overrides
def make_light_tts_overrides():
    """Overrides for the heavy ``tts_py`` classes, using the project's real light
    classes (Config, Voice, Normalizer, Checkpoint, Dubber, JsonQueue, Merger,
    convert_audio, Chunker).  Only the model-dependent pieces are replaced."""
    state: dict = {
        "engines": [],
        "generate_calls": [],
        "quality_calls": [],
        "quality_args": [],
        "process_calls": [],
        "unloaded": 0,
        "fail_sections": set(),
    }

    class LightEngine:
        def __init__(self, config):
            self.config = config
            self.loaded = False
            self.voice = None
            self.engine_name = config.get("tts", "engine")
            self.name = "LightEngine"
            self.unload_calls = 0
            state["engines"].append(self)

        def load(self):
            self.loaded = True

        def unload(self):
            self.loaded = False
            self.unload_calls += 1
            state["unloaded"] += 1

        def set_voice(self, voice):
            self.voice = voice

        def prepare_voice(self, voice):
            self.voice = voice

        def generate(self, text, output_file, speed=None):
            state["generate_calls"].append(
                {"text": text, "output_file": output_file, "engine": self.engine_name, "voice": getattr(self.voice, "name", None)}
            )
            seconds = max(0.05, 0.02 * max(1, len(text.split())))
            write_wave(Path(output_file), seconds, freq=330.0)
            return output_file

    class LightEngineFactory:
        @staticmethod
        def create(config):
            return LightEngine(config)

    class LightQuality:
        def __init__(self, minimum_similarity=85, config=None):
            state["quality_args"].append({"minimum_similarity": minimum_similarity, "config": config})

        def check(self, text, audio_file, duration):
            state["quality_calls"].append({"text": text, "audio_file": audio_file, "duration": duration})
            return {"ok": True, "score": 100.0}

    class LightSectionProcessor:
        """Mirrors tts_py.src.core.section_processor.SectionProcessor but with
        ``AudioInfo.duration`` replaced by stdlib ``wave`` so it runs without
        torchaudio/TorchCodec."""

        def __init__(self, engine, normalizer, quality, config, logger):
            import importlib

            chunker_mod = importlib.import_module("src.core.chunker")
            merger_mod = importlib.import_module("src.audio.merger")
            converter_mod = importlib.import_module("src.audio.converter")
            self._merge = merger_mod.Merger.merge
            self._convert = converter_mod.convert_audio
            self.engine = engine
            self.normalizer = normalizer
            self.quality = quality
            self.logger = logger
            self.chunker = chunker_mod.Chunker(max_words=config["chunk"]["max_words"])
            self.retry_count = config["quality"]["max_retry"]
            self.temp_folder = Path.cwd() / config["project"]["temp_folder"]
            self.output_folder = Path.cwd() / config["project"]["output_folder"]
            self.audio_format = str(config["audio"].get("format", "mp3")).lower()
            self.audio_bitrate = config["audio"].get("bitrate", "192k")
            self.temp_folder.mkdir(parents=True, exist_ok=True)
            self.output_folder.mkdir(parents=True, exist_ok=True)

        def process(self, episode, section, voice_name=None):
            state["process_calls"].append(
                {"episode_id": episode.episode_id, "index": section.index, "text": section.text, "voice_name": voice_name}
            )
            if section.index in state["fail_sections"]:
                raise RuntimeError(f"fake processor failure for section {section.index}")
            text = self.normalizer.normalize(section.text)
            chunks = self.chunker.split(text)
            generated = []
            for i, chunk in enumerate(chunks):
                output_wav = self.temp_folder / f"{episode.episode_id}_{section.index:04}_{i:04}.wav"
                output_wav.unlink(missing_ok=True)
                self.engine.generate(text=chunk, output_file=str(output_wav))
                duration = wave_duration(output_wav)
                result = self.quality.check(chunk, str(output_wav), duration)
                if not result["ok"]:
                    raise RuntimeError(f"quality rejected chunk {i}")
                generated.append(output_wav)
            merged_wav = self.temp_folder / f"{episode.episode_id}_{section.index:04}.wav"
            self._merge(generated, merged_wav, ffmpeg="ffmpeg")
            final_file = self.output_folder / f"{episode.episode_id}_Dub_{section.index:04}.{self.audio_format}"
            self._convert(str(merged_wav), str(final_file), audio_format=self.audio_format, bitrate=self.audio_bitrate)
            return str(final_file)

    overrides = {
        "EngineFactory": LightEngineFactory,
        "QualityManager": LightQuality,
        "SectionProcessor": LightSectionProcessor,
    }
    return overrides, state
