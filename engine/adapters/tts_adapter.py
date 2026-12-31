"""Adapter around the Persian TTS project (``tts_py``).

Verified project interface used (see ``docs/API_CONTRACTS.md``):

* ``src.utils.config.Config`` - ``load(path)``, ``data``, ``__getitem__``,
  ``get``, ``get_optional``, ``voices``, ``active_voice()``
* ``src.engine.engine_factory.EngineFactory.create(config)``
* ``src.models.voice.Voice.from_dict(data)``
* ``src.audio.normalizer.Normalizer(dictionary_file)``
* ``src.quality.quality_manager.QualityManager(minimum_similarity, config)``
* ``src.core.section_processor.SectionProcessor(engine, normalizer, quality, config_data, logger)``
* ``src.core.checkpoint.Checkpoint(folder)``
* ``src.core.dubber.Dubber(processor, checkpoint, logger, output_folder, audio_format)``
* ``src.core.queue.JsonQueue(input_folder).load_episode(file)``
* ``src.audio.merger.Merger.merge(files, output, ffmpeg="ffmpeg")``

Integration notes (all verified against the project source):

* ``SectionProcessor`` resolves its temp/output folders as
  ``Path.cwd() / config["project"]["temp_folder"]``.  The adapter therefore
  loads the project config into memory and replaces those project-folder
  entries with **absolute engine-owned paths** before handing the config to
  the processor, so nothing is ever written into the original project tree.
* Engine classes are imported lazily by ``EngineFactory`` and the quality
  stack imports ``torch``/``whisper``/``rapidfuzz`` at module import.  The
  adapter loads project modules only inside :func:`project_import_context`
  and maps missing imports to :class:`TtsDependencyError`.
* ``Dubber.process_episode`` swallows per-section exceptions and only logs
  them.  The adapter passes a capturing logger to recover those reasons and
  inspects the actual output files to build a truthful per-section result.
* The project's own ``Checkpoint``/``Dubber`` resume mechanism is used with a
  job-scoped checkpoint folder.  Section ``index`` equals the SRT cue index,
  so ``<episode_id>_Dub_<cue:04>.<fmt>`` maps 1:1 to one subtitle segment.
"""
from __future__ import annotations

import importlib
import logging
import re
import time
import wave
from pathlib import Path
from typing import Any, Sequence

from engine.adapters.base import BaseTtsAdapter
from engine.adapters.project_loader import project_import_context
from engine.core.exceptions import TtsConfigError, TtsDependencyError, TtsError
from engine.core.logging_utils import get_logger
from engine.models.schemas import TtsResult, TtsSection, TtsSectionResult
from engine.utils.files import write_json_atomic

_TTS_TOP_LEVEL = ("src",)

# name -> (module path, attribute)
_TTS_EXPORTS: dict[str, tuple[str, str]] = {
    "Config": ("src.utils.config", "Config"),
    "EngineFactory": ("src.engine.engine_factory", "EngineFactory"),
    "Voice": ("src.models.voice", "Voice"),
    "Normalizer": ("src.audio.normalizer", "Normalizer"),
    "QualityManager": ("src.quality.quality_manager", "QualityManager"),
    "SectionProcessor": ("src.core.section_processor", "SectionProcessor"),
    "Checkpoint": ("src.core.checkpoint", "Checkpoint"),
    "Dubber": ("src.core.dubber", "Dubber"),
    "JsonQueue": ("src.core.queue", "JsonQueue"),
    "Merger": ("src.audio.merger", "Merger"),
}

_SECTION_ERROR_RE = re.compile(r"Section\s+(\d+)\s+failed:\s*(.*)", re.DOTALL)
_QUALITY_WARNING_MARKERS = (
    "Using last audio",
    "Quality rejected",
    "Chunk generation error",
    "Checkpoint exists but output missing",
)


class _CapturingLogger:
    """Forwards to a real logger while remembering messages emitted by the
    TTS project.  ``Dubber`` only reports per-section failures through
    ``logger.exception``; this wrapper recovers them."""

    def __init__(self, logger: logging.Logger, *, max_records: int = 500) -> None:
        self._logger = logger
        self._max_records = max_records
        self.records: list[tuple[str, str]] = []

    def _record(self, level: str, msg: Any, args: tuple[Any, ...]) -> str:
        text = str(msg)
        if args:
            try:
                text = text % args
            except Exception:  # pragma: no cover - defensive
                text = " ".join([text, *[str(a) for a in args]])
        if len(self.records) < self._max_records:
            self.records.append((level, text))
        return text

    def debug(self, msg: Any, *args: Any, **kwargs: Any) -> None:
        self._record("DEBUG", msg, args)
        self._logger.debug(msg, *args, **kwargs)

    def info(self, msg: Any, *args: Any, **kwargs: Any) -> None:
        self._record("INFO", msg, args)
        self._logger.info(msg, *args, **kwargs)

    def warning(self, msg: Any, *args: Any, **kwargs: Any) -> None:
        self._record("WARNING", msg, args)
        self._logger.warning(msg, *args, **kwargs)

    def error(self, msg: Any, *args: Any, **kwargs: Any) -> None:
        self._record("ERROR", msg, args)
        self._logger.error(msg, *args, **kwargs)

    def exception(self, msg: Any, *args: Any, **kwargs: Any) -> None:
        self._record("EXCEPTION", msg, args)
        self._logger.exception(msg, *args, **kwargs)

    # -- derived information -------------------------------------------------
    def section_errors(self) -> dict[int, str]:
        errors: dict[int, str] = {}
        for level, text in self.records:
            if level not in ("ERROR", "EXCEPTION"):
                continue
            match = _SECTION_ERROR_RE.search(text)
            if match:
                reason = match.group(2).strip().splitlines()[0].strip() if match.group(2).strip() else "unknown error"
                errors[int(match.group(1))] = reason[:500]
        return errors

    def quality_warnings(self, limit: int = 20) -> list[str]:
        result: list[str] = []
        seen: set[str] = set()
        for level, text in self.records:
            if level not in ("WARNING", "ERROR", "EXCEPTION"):
                continue
            if not any(marker in text for marker in _QUALITY_WARNING_MARKERS):
                continue
            first_line = text.strip().splitlines()[0].strip()
            shortened = first_line[:320] + ("..." if len(first_line) > 320 else "")
            if shortened not in seen:
                seen.add(shortened)
                result.append(shortened)
            if len(result) >= limit:
                break
        return result


def _wav_duration(path: Path) -> float | None:
    """Duration of a PCM WAV file using only the standard library."""
    try:
        with wave.open(str(path), "rb") as handle:
            rate = handle.getframerate()
            if rate <= 0:
                return None
            return round(handle.getnframes() / float(rate), 3)
    except (wave.Error, OSError, EOFError):
        return None


class TtsAdapter(BaseTtsAdapter):
    def __init__(
        self,
        project_dir: str | Path,
        *,
        config_file: str = "config/config.yaml",
        voice: str | None = None,
        engine_override: str | None = None,
        ffmpeg: str | None = None,
        module_overrides: dict[str, Any] | None = None,
        logger: logging.Logger | None = None,
    ) -> None:
        self.project_dir = Path(project_dir).resolve()
        self.config_file = str(config_file)
        self.voice = voice
        self.engine_override = (engine_override or "").strip().lower() or None
        self.ffmpeg = ffmpeg
        # Test seam: replace selected project classes while the adapter logic
        # and the remaining real project classes stay untouched.
        self._module_overrides = dict(module_overrides or {})
        self.logger = logger or get_logger("adapters.tts")

    # ------------------------------------------------------------------ API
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
        started = time.perf_counter()
        episode_id = str(episode_id).strip()
        if not episode_id:
            raise TtsError("episode_id must not be empty", code="TTS_INVALID_ARGUMENT", stage="voice")
        sections = sorted(list(sections), key=lambda s: s.index)
        if not sections:
            raise TtsError(
                "No TTS sections were provided", code="TTS_NO_SECTIONS", stage="voice",
            )
        seen: set[int] = set()
        for section in sections:
            if section.index < 1:
                raise TtsError(
                    f"Invalid TTS section index {section.index}; section indices are SRT cue indices >= 1",
                    code="TTS_INVALID_SECTIONS", details={"index": section.index}, stage="voice",
                )
            if section.index in seen:
                raise TtsError(
                    f"Duplicate TTS section index {section.index}",
                    code="TTS_INVALID_SECTIONS", details={"index": section.index}, stage="voice",
                )
            seen.add(section.index)
            if not section.text.strip():
                raise TtsError(
                    f"TTS section {section.index} has empty text",
                    code="TTS_INVALID_SECTIONS", details={"index": section.index}, stage="voice",
                )

        tts_input_path = Path(tts_input_path).resolve()
        audio_dir = Path(audio_dir).resolve()
        work_root = tts_input_path.parent.parent
        temp_dir = work_root / "temp"
        checkpoint_dir = work_root / "checkpoint"
        final_path = Path(final_audio_path).resolve() if final_audio_path else (audio_dir.parent / "final_voiceover.wav")
        for folder in (tts_input_path.parent, temp_dir, checkpoint_dir, audio_dir):
            folder.mkdir(parents=True, exist_ok=True)

        # TTS input JSON in the exact schema read by JsonQueue.load_episode
        # (with explicit ``text`` so no other field is picked up).
        payload = {
            "episode_id": episode_id,
            "sections": [
                {"index": s.index, "text": s.text, "start": s.start, "end": s.end}
                for s in sections
            ],
        }
        write_json_atomic(tts_input_path, payload)

        if not self.project_dir.is_dir():
            raise TtsError(
                f"TTS project directory not found: {self.project_dir}",
                code="TTS_PROJECT_NOT_FOUND", details={"project_dir": str(self.project_dir)}, stage="voice",
            )

        try:
            with project_import_context(self.project_dir, _TTS_TOP_LEVEL):
                bundle = self._load_project_modules()
                return self._run(
                    bundle,
                    started=started,
                    episode_id=episode_id,
                    sections=sections,
                    tts_input_path=tts_input_path,
                    audio_dir=audio_dir,
                    temp_dir=temp_dir,
                    checkpoint_dir=checkpoint_dir,
                    final_path=final_path,
                    force=force,
                    merge_final=merge_final,
                )
        except TtsError:
            raise
        except ModuleNotFoundError as exc:
            raise TtsDependencyError(
                f"TTS project dependency missing: {exc.name}. Run the engine with an interpreter "
                "that has the TTS project's environment installed (e.g. tts_py/f5env).",
                code="TTS_DEPENDENCY_MISSING",
                details={"missing_module": exc.name, "project_dir": str(self.project_dir)},
                cause=exc, stage="voice",
            ) from exc
        except Exception as exc:
            raise TtsError(
                f"Unexpected error while running the TTS project: {type(exc).__name__}: {exc}",
                code="TTS_UNEXPECTED", details={"project_dir": str(self.project_dir)},
                cause=exc, stage="voice",
            ) from exc

    # ------------------------------------------------------------- internals
    def _load_project_modules(self):
        from types import SimpleNamespace

        resolved: dict[str, Any] = {}
        for name, (module_path, attr) in _TTS_EXPORTS.items():
            if name in self._module_overrides:
                resolved[name] = self._module_overrides[name]
                continue
            module = importlib.import_module(module_path)
            resolved[name] = getattr(module, attr)
        return SimpleNamespace(**resolved)

    def _run(
        self,
        bundle: Any,
        *,
        started: float,
        episode_id: str,
        sections: list[TtsSection],
        tts_input_path: Path,
        audio_dir: Path,
        temp_dir: Path,
        checkpoint_dir: Path,
        final_path: Path,
        force: bool,
        merge_final: bool,
    ) -> TtsResult:
        logger = self.logger
        config_file = Path(self.config_file)
        if not config_file.is_absolute():
            config_file = self.project_dir / config_file
        if not config_file.is_file():
            raise TtsConfigError(
                f"TTS project config file not found: {config_file}",
                code="TTS_CONFIG_NOT_FOUND", details={"config_file": str(config_file)}, stage="voice",
            )

        # ---- load the project's own config (read-only) ----------------------
        try:
            config = bundle.Config()
            config.load(str(config_file))
        except Exception as exc:
            raise TtsConfigError(
                f"Failed to load TTS config {config_file}: {exc}",
                code="TTS_CONFIG_INVALID", details={"config_file": str(config_file)}, cause=exc, stage="voice",
            ) from exc

        data = config.data
        if not isinstance(data, dict) or "project" not in data or "tts" not in data:
            raise TtsConfigError(
                f"TTS config {config_file} is missing required 'project'/'tts' sections",
                code="TTS_CONFIG_INVALID", details={"config_file": str(config_file)}, stage="voice",
            )

        # Redirect *all* project output folders to engine-owned absolute
        # paths.  SectionProcessor computes ``Path.cwd() / temp_folder`` and
        # pathlib keeps the absolute path unchanged.
        project = data.setdefault("project", {})
        project["temp_folder"] = str(temp_dir)
        project["output_folder"] = str(audio_dir)
        project["checkpoint_folder"] = str(checkpoint_dir)
        project["input_folder"] = str(tts_input_path.parent)
        for folder in (temp_dir, audio_dir, checkpoint_dir):
            folder.mkdir(parents=True, exist_ok=True)

        if self.engine_override:
            data.setdefault("tts", {})["engine"] = self.engine_override
        engine_name = str(config.get_optional("tts", "engine", default="") or "")
        audio_format = str(config.get_optional("audio", "format", default="mp3") or "mp3").lower()
        if audio_format not in ("wav", "mp3"):
            raise TtsConfigError(
                f"Unsupported TTS audio format '{audio_format}' (the project supports 'wav' and 'mp3')",
                code="TTS_CONFIG_INVALID", details={"audio": {"format": audio_format}}, stage="voice",
            )
        audio_bitrate = config.get_optional("audio", "bitrate", default="192k")
        quality_config = config.get_optional("quality", default={}) or {}

        # ---- resolve the voice from the project's voices.yaml ---------------
        voices = getattr(config, "voices", None)
        if not isinstance(voices, dict) or not voices:
            raise TtsConfigError(
                "TTS voices.yaml was not loaded by Config (missing or empty)",
                code="TTS_CONFIG_INVALID", details={"config_file": str(config_file)}, stage="voice",
            )
        voice_map = voices.get("voices") or {}
        default_voice = voices.get("default")
        voice_name = self.voice or default_voice
        if not voice_name or voice_name not in voice_map:
            raise TtsConfigError(
                f"TTS voice '{voice_name}' is not defined in voices.yaml (available: {', '.join(sorted(voice_map)) or 'none'})",
                code="TTS_VOICE_NOT_FOUND",
                details={"voice": voice_name, "available_voices": sorted(voice_map)},
                stage="voice",
            )
        try:
            voice = bundle.Voice.from_dict(voice_map[voice_name])
        except Exception as exc:
            raise TtsConfigError(
                f"Invalid voice definition for '{voice_name}': {exc}",
                code="TTS_VOICE_INVALID", details={"voice": voice_name}, cause=exc, stage="voice",
            ) from exc

        # ---- output layout & optional cleanup --------------------------------
        def expected_output(index: int) -> Path:
            return audio_dir / f"{episode_id}_Dub_{index:04d}.{audio_format}"

        checkpoint_file = checkpoint_dir / f"{episode_id}.json"
        pre_existing = {s.index: expected_output(s.index).is_file() for s in sections}

        if force:
            logger.info("Force mode: removing previous TTS artifacts for episode %s", episode_id)
            for section in sections:
                expected_output(section.index).unlink(missing_ok=True)
            # Also drop outputs of sections that are no longer requested and
            # outputs left over from a different audio format.
            for stale_output in audio_dir.glob(f"{episode_id}_Dub_*"):
                if stale_output.is_file():
                    stale_output.unlink(missing_ok=True)
            checkpoint_file.unlink(missing_ok=True)
            for leftover in temp_dir.glob(f"{episode_id}_*"):
                if leftover.is_file():
                    leftover.unlink(missing_ok=True)

        # The final voiceover is regenerated (or intentionally absent) on every
        # execution of this stage; never leave a stale file behind.
        final_path.unlink(missing_ok=True)

        capture = _CapturingLogger(logger)
        engine: Any = None
        try:
            try:
                engine = bundle.EngineFactory.create(config)
                engine.load()
                engine.set_voice(voice)
                normalizer = bundle.Normalizer(str(self.project_dir / "config" / "dictionary.json"))
                quality = bundle.QualityManager(
                    minimum_similarity=quality_config.get("min_similarity", 85),
                    config=config.data,
                )
                processor = bundle.SectionProcessor(engine, normalizer, quality, config.data, capture)
                checkpoint = bundle.Checkpoint(str(checkpoint_dir))
                dubber = bundle.Dubber(
                    processor,
                    checkpoint,
                    capture,
                    output_folder=str(audio_dir),
                    audio_format=audio_format,
                )
                queue = bundle.JsonQueue(str(tts_input_path.parent))
                episode = queue.load_episode(tts_input_path)
            except TtsError:
                raise
            except ModuleNotFoundError as exc:
                raise TtsDependencyError(
                    f"TTS project dependency missing: {exc.name}",
                    code="TTS_DEPENDENCY_MISSING",
                    details={"missing_module": exc.name}, cause=exc, stage="voice",
                ) from exc
            except Exception as exc:
                raise TtsError(
                    f"TTS setup failed: {type(exc).__name__}: {exc}",
                    code="TTS_SETUP_FAILED",
                    details={"engine": engine_name, "voice": voice_name, "config_file": str(config_file)},
                    cause=exc, stage="voice",
                ) from exc

            loaded_indices = [int(s.index) for s in episode.sections]
            requested_indices = [s.index for s in sections]
            if loaded_indices != requested_indices:
                raise TtsError(
                    "JsonQueue.load_episode did not preserve the requested sections: "
                    f"requested={requested_indices} loaded={loaded_indices}",
                    code="TTS_INPUT_MISMATCH",
                    details={"requested": requested_indices, "loaded": loaded_indices}, stage="voice",
                )

            logger.info(
                "TTS started: episode=%s engine=%s voice=%s sections=%d format=%s force=%s",
                episode_id, engine_name, voice_name, len(sections), audio_format, force,
            )
            try:
                dubber.process_episode(episode)
            except Exception as exc:
                raise TtsError(
                    f"TTS processing aborted: {type(exc).__name__}: {exc}",
                    code="TTS_EXECUTION_FAILED",
                    details={"engine": engine_name, "voice": voice_name, "episode_id": episode_id},
                    cause=exc, stage="voice",
                ) from exc
        finally:
            if engine is not None:
                try:
                    engine.unload()
                except Exception as exc:  # pragma: no cover - defensive
                    logger.warning("TTS engine unload failed: %s", exc)

        # ---- truthful per-section result from actual output files ------------
        section_errors = capture.section_errors()
        section_results: list[TtsSectionResult] = []
        missing_sections: list[int] = []
        errors: list[str] = []
        segment_files: list[Path] = []
        warnings: list[str] = []

        for section in sections:
            path = expected_output(section.index)
            if path.is_file() and path.stat().st_size > 0:
                duration = _wav_duration(path) if audio_format == "wav" else None
                section_results.append(
                    TtsSectionResult(
                        index=section.index,
                        srt_index=section.index,
                        start=section.start,
                        end=section.end,
                        text=section.text,
                        audio_file=str(path),
                        status="completed",
                        duration_sec=duration,
                    )
                )
                segment_files.append(path)
            else:
                reason = section_errors.get(section.index, "no output file was produced")
                missing_sections.append(section.index)
                errors.append(f"section {section.index}: {reason}")
                section_results.append(
                    TtsSectionResult(
                        index=section.index,
                        srt_index=section.index,
                        start=section.start,
                        end=section.end,
                        text=section.text,
                        status="failed",
                        error=reason,
                    )
                )

        warnings.extend(capture.quality_warnings())
        reused_count = sum(
            1 for s in section_results if s.completed and pre_existing.get(s.index, False)
        )

        # ---- merge final voiceover (TTS project's own Merger) -----------------
        final_audio: str | None = None
        final_audio_complete = False
        merge_error: str | None = None
        if merge_final and not missing_sections and segment_files:
            try:
                bundle.Merger.merge(
                    [str(p) for p in segment_files],
                    str(final_path),
                    ffmpeg=self.ffmpeg or "ffmpeg",
                )
                if final_path.is_file() and final_path.stat().st_size > 0:
                    final_audio = str(final_path)
                    final_audio_complete = True
                else:
                    raise RuntimeError("ffmpeg reported success but produced no final voiceover file")
            except Exception as exc:
                merge_error = f"{type(exc).__name__}: {exc}"
                warnings.append(f"final voiceover merge failed: {merge_error}")
                final_path.unlink(missing_ok=True)
        elif merge_final and missing_sections:
            logger.warning(
                "Final voiceover was not merged because %d section(s) are missing: %s",
                len(missing_sections), missing_sections,
            )

        duration_total = round(sum(s.duration_sec or 0.0 for s in section_results), 3)
        result = TtsResult(
            episode_id=episode_id,
            input_json=str(tts_input_path),
            audio_format=audio_format,
            voice=voice_name,
            engine=engine_name or "unknown",
            segments=section_results,
            missing_sections=missing_sections,
            final_audio=final_audio,
            final_audio_complete=final_audio_complete,
            merge_error=merge_error,
            checkpoint_file=str(checkpoint_file) if checkpoint_file.is_file() else None,
            duration_sec=duration_total,
            warnings=warnings,
            errors=errors,
        )
        logger.info(
            "TTS finished: episode=%s sections=%d completed=%d missing=%d reused=%d final_audio=%s merge_error=%s duration=%.2fs",
            episode_id, len(sections), len(segment_files), len(missing_sections), reused_count,
            bool(final_audio), bool(merge_error), time.perf_counter() - started,
        )
        return result
