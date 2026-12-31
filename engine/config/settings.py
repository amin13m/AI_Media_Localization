"""Engine configuration loading and validation.

Configuration is loaded from YAML (optional) with defaults derived from the
engine's location.  Environment variables can override the main paths.
"""
from __future__ import annotations

import copy
import os
from dataclasses import dataclass, field, fields
from pathlib import Path
from typing import Any

from engine.core.exceptions import ConfigurationError
from engine.models.schemas import DictMixin

ENGINE_ROOT = Path(__file__).resolve().parents[2]
PROJECTS_ROOT = ENGINE_ROOT.parent
SUBSYSTEMS_ROOT = ENGINE_ROOT / "subsystems"


def _default_project_dir(subsystem_dir: str, sibling_dir: str) -> Path:
    """Prefer the in-repository subsystem copy, falling back to a sibling checkout.

    Inside this repository the wrapped projects live under ``subsystems/``.  When
    the engine directory is used next to separate project checkouts (the layout
    it was originally developed in), the sibling directory is used instead.
    """
    candidate = SUBSYSTEMS_ROOT / subsystem_dir
    if candidate.is_dir():
        return candidate
    return PROJECTS_ROOT / sibling_dir


DEFAULT_TRANSLATION_PROJECT = _default_project_dir("translation", "str to dub")
DEFAULT_TTS_PROJECT = _default_project_dir("tts", "tts_py")
DEFAULT_OCR_PROJECT = _default_project_dir("ocr", "image_tagging")

DEFAULT_CONFIG_PATH = ENGINE_ROOT / "configs" / "engine.yaml"

ENV_OUTPUTS_DIR = "AMLE_OUTPUTS_DIR"
ENV_LOGS_DIR = "AMLE_LOGS_DIR"
ENV_TRANSLATION_PROJECT = "AMLE_TRANSLATION_PROJECT"
ENV_TTS_PROJECT = "AMLE_TTS_PROJECT"
ENV_OCR_PROJECT = "AMLE_OCR_PROJECT"
ENV_CONFIG = "AMLE_CONFIG"


def _as_path(value: Any, base: Path) -> Path:
    path = Path(str(value)).expanduser()
    if not path.is_absolute():
        path = (base / path).resolve()
    return path


def _resolve_project_dir(value: Any, default: Path, base: Path, env_name: str) -> Path:
    env_value = os.environ.get(env_name)
    if env_value:
        return _as_path(env_value, base)
    if value is None or value == "":
        return default
    return _as_path(value, base)


def _expect_mapping(value: Any, key: str) -> dict[str, Any]:
    if value is None:
        return {}
    if not isinstance(value, dict):
        raise ConfigurationError(
            f"Config section '{key}' must be a mapping", code="CONFIG_SECTION_TYPE",
            details={"section": key, "type": type(value).__name__},
        )
    return value


def _reject_unknown(section: str, data: dict[str, Any], allowed: set[str]) -> None:
    unknown = sorted(set(data) - allowed)
    if unknown:
        raise ConfigurationError(
            f"Unknown key(s) in config section '{section}': {', '.join(unknown)}",
            code="CONFIG_UNKNOWN_KEY",
            details={"section": section, "unknown_keys": unknown},
        )


@dataclass
class TranslationSettings(DictMixin):
    project_dir: Path = DEFAULT_TRANSLATION_PROJECT
    chunk_lines: int | None = None
    max_chunk_attempts: int = 2
    preflight: bool = True


@dataclass
class TtsSettings(DictMixin):
    project_dir: Path = DEFAULT_TTS_PROJECT
    config_file: str = "config/config.yaml"
    voice: str | None = None
    engine_override: str | None = None
    merge_final: bool = True


@dataclass
class OcrSettings(DictMixin):
    project_dir: Path = DEFAULT_OCR_PROJECT
    rotations: list[int] | None = None
    reuse_existing_crops: bool | None = None


@dataclass
class StageSettings(DictMixin):
    ocr: bool = True
    translation: bool = True
    voice: bool = True


@dataclass
class EngineSettings(DictMixin):
    engine_root: Path = ENGINE_ROOT
    config_path: Path | None = None
    outputs_dir: Path = ENGINE_ROOT / "outputs"
    logs_dir: Path = ENGINE_ROOT / "logs"
    default_input_dir: Path = ENGINE_ROOT / "inputs"
    log_level: str = "INFO"
    console_log: bool = True
    stages: StageSettings = field(default_factory=StageSettings)
    translation: TranslationSettings = field(default_factory=TranslationSettings)
    tts: TtsSettings = field(default_factory=TtsSettings)
    ocr: OcrSettings = field(default_factory=OcrSettings)

    # ------------------------------------------------------------------ load
    @classmethod
    def load(cls, config_path: str | Path | None = None) -> "EngineSettings":
        path: Path | None
        if config_path is not None:
            path = Path(config_path).expanduser()
            if not path.is_absolute():
                path = (Path.cwd() / path).resolve()
            if not path.is_file():
                raise ConfigurationError(
                    f"Config file not found: {path}", code="CONFIG_NOT_FOUND",
                    details={"path": str(path)},
                )
        else:
            env_path = os.environ.get(ENV_CONFIG)
            if env_path:
                path = _as_path(env_path, ENGINE_ROOT)
                if not path.is_file():
                    raise ConfigurationError(
                        f"Config file not found (from {ENV_CONFIG}): {path}",
                        code="CONFIG_NOT_FOUND", details={"path": str(path)},
                    )
            elif DEFAULT_CONFIG_PATH.is_file():
                path = DEFAULT_CONFIG_PATH
            else:
                path = None

        data: dict[str, Any] = {}
        if path is not None:
            data = cls._read_yaml(path)
            if data is None:
                data = {}
            if not isinstance(data, dict):
                raise ConfigurationError(
                    f"Config root must be a mapping: {path}", code="CONFIG_ROOT_TYPE"
                )
        return cls.from_mapping(data, config_path=path)

    @staticmethod
    def _read_yaml(path: Path) -> dict[str, Any]:
        try:
            import yaml  # PyYAML is the only third-party dependency of the engine
        except ImportError as exc:  # pragma: no cover - environment dependent
            raise ConfigurationError(
                "PyYAML is required to load YAML configuration files. "
                "Install it with 'pip install PyYAML' or use built-in defaults.",
                code="CONFIG_DEPENDENCY_MISSING",
            ) from exc
        try:
            return yaml.safe_load(path.read_text(encoding="utf-8")) or {}
        except Exception as exc:
            raise ConfigurationError(
                f"Invalid YAML in config file {path}: {exc}", code="CONFIG_PARSE_ERROR",
                details={"path": str(path)},
            ) from exc

    @classmethod
    def from_mapping(cls, data: dict[str, Any], *, config_path: Path | None = None) -> "EngineSettings":
        data = copy.deepcopy(data or {})
        _reject_unknown(
            "<root>", data,
            {"paths", "stages", "translation", "tts", "ocr", "logging"},
        )
        base = ENGINE_ROOT

        paths = _expect_mapping(data.get("paths"), "paths")
        _reject_unknown(
            "paths", paths,
            {"outputs_dir", "logs_dir", "default_input_dir",
             "translation_project", "tts_project", "ocr_project"},
        )
        outputs_dir = (
            _as_path(paths["outputs_dir"], base) if paths.get("outputs_dir") else ENGINE_ROOT / "outputs"
        )
        if os.environ.get(ENV_OUTPUTS_DIR):
            outputs_dir = _as_path(os.environ[ENV_OUTPUTS_DIR], base)
        logs_dir = _as_path(paths["logs_dir"], base) if paths.get("logs_dir") else ENGINE_ROOT / "logs"
        if os.environ.get(ENV_LOGS_DIR):
            logs_dir = _as_path(os.environ[ENV_LOGS_DIR], base)
        default_input_dir = (
            _as_path(paths["default_input_dir"], base)
            if paths.get("default_input_dir") else ENGINE_ROOT / "inputs"
        )

        stages_raw = _expect_mapping(data.get("stages"), "stages")
        _reject_unknown("stages", stages_raw, {"ocr", "translation", "voice"})
        stages = StageSettings(
            ocr=bool(stages_raw.get("ocr", True)),
            translation=bool(stages_raw.get("translation", True)),
            voice=bool(stages_raw.get("voice", True)),
        )

        tr_raw = _expect_mapping(data.get("translation"), "translation")
        _reject_unknown("translation", tr_raw, {"chunk_lines", "max_chunk_attempts", "preflight"})
        chunk_lines = tr_raw.get("chunk_lines")
        if chunk_lines is not None:
            try:
                chunk_lines = int(chunk_lines)
            except (TypeError, ValueError) as exc:
                raise ConfigurationError(
                    "translation.chunk_lines must be null or a positive integer",
                    code="CONFIG_VALUE_ERROR",
                ) from exc
            if chunk_lines < 1:
                raise ConfigurationError(
                    "translation.chunk_lines must be >= 1", code="CONFIG_VALUE_ERROR"
                )
        max_attempts = tr_raw.get("max_chunk_attempts", 2)
        try:
            max_attempts = int(max_attempts)
        except (TypeError, ValueError) as exc:
            raise ConfigurationError(
                "translation.max_chunk_attempts must be an integer >= 1",
                code="CONFIG_VALUE_ERROR",
            ) from exc
        if max_attempts < 1:
            raise ConfigurationError(
                "translation.max_chunk_attempts must be >= 1", code="CONFIG_VALUE_ERROR"
            )
        translation = TranslationSettings(
            project_dir=_resolve_project_dir(
                paths.get("translation_project"), DEFAULT_TRANSLATION_PROJECT, base, ENV_TRANSLATION_PROJECT
            ),
            chunk_lines=chunk_lines,
            max_chunk_attempts=max_attempts,
            preflight=bool(tr_raw.get("preflight", True)),
        )

        tts_raw = _expect_mapping(data.get("tts"), "tts")
        _reject_unknown(
            "tts", tts_raw,
            {"config_file", "voice", "engine_override", "merge_final"},
        )
        config_file = tts_raw.get("config_file") or "config/config.yaml"
        engine_override = tts_raw.get("engine_override")
        if engine_override is not None:
            engine_override = str(engine_override).strip().lower() or None
            if engine_override not in (None, "f5", "xtts", "mana", "vits_fa"):
                raise ConfigurationError(
                    f"tts.engine_override must be one of f5/xtts/mana/vits_fa or null, got {engine_override!r}",
                    code="CONFIG_VALUE_ERROR",
                )
        tts = TtsSettings(
            project_dir=_resolve_project_dir(
                paths.get("tts_project"), DEFAULT_TTS_PROJECT, base, ENV_TTS_PROJECT
            ),
            config_file=str(config_file),
            voice=(str(tts_raw["voice"]) if tts_raw.get("voice") else None),
            engine_override=engine_override,
            merge_final=bool(tts_raw.get("merge_final", True)),
        )

        ocr_raw = _expect_mapping(data.get("ocr"), "ocr")
        _reject_unknown("ocr", ocr_raw, {"rotations", "reuse_existing_crops"})
        rotations = ocr_raw.get("rotations")
        if rotations is not None:
            if not isinstance(rotations, (list, tuple)) or not rotations:
                raise ConfigurationError(
                    "ocr.rotations must be a non-empty list of angles (0, 90, 180, 270) or null",
                    code="CONFIG_VALUE_ERROR",
                )
            try:
                rotations = [int(r) for r in rotations]
            except (TypeError, ValueError) as exc:
                raise ConfigurationError(
                    "ocr.rotations must contain integers", code="CONFIG_VALUE_ERROR"
                ) from exc
            if any(r not in (0, 90, 180, 270) for r in rotations):
                raise ConfigurationError(
                    "ocr.rotations supports only 0, 90, 180, 270 (see OCR project's rotate_image)",
                    code="CONFIG_VALUE_ERROR",
                )
        reuse = ocr_raw.get("reuse_existing_crops")
        if reuse is not None:
            reuse = bool(reuse)
        ocr = OcrSettings(
            project_dir=_resolve_project_dir(
                paths.get("ocr_project"), DEFAULT_OCR_PROJECT, base, ENV_OCR_PROJECT
            ),
            rotations=rotations,
            reuse_existing_crops=reuse,
        )

        logging_raw = _expect_mapping(data.get("logging"), "logging")
        _reject_unknown("logging", logging_raw, {"level", "console"})
        log_level = str(logging_raw.get("level", "INFO")).upper()
        if log_level not in {"DEBUG", "INFO", "WARNING", "WARN", "ERROR", "CRITICAL"}:
            raise ConfigurationError(
                f"logging.level must be one of DEBUG/INFO/WARNING/ERROR/CRITICAL, got {log_level!r}",
                code="CONFIG_VALUE_ERROR",
            )

        return cls(
            engine_root=ENGINE_ROOT,
            config_path=config_path,
            outputs_dir=outputs_dir,
            logs_dir=logs_dir,
            default_input_dir=default_input_dir,
            log_level=log_level,
            console_log=bool(logging_raw.get("console", True)),
            stages=stages,
            translation=translation,
            tts=tts,
            ocr=ocr,
        )

    # --------------------------------------------------------------- helpers
    def validate_project_paths(self, *, translation: bool = False, tts: bool = False, ocr: bool = False) -> list[str]:
        """Return a list of problems for requested project paths."""
        problems: list[str] = []
        if translation:
            p = Path(self.translation.project_dir)
            if not p.is_dir():
                problems.append(f"translation project directory not found: {p}")
        if tts:
            p = Path(self.tts.project_dir)
            if not p.is_dir():
                problems.append(f"TTS project directory not found: {p}")
            cfg = Path(self.tts.config_file)
            if not cfg.is_absolute():
                cfg = p / cfg
            if p.is_dir() and not cfg.is_file():
                problems.append(f"TTS project config file not found: {cfg}")
        if ocr:
            p = Path(self.ocr.project_dir)
            if not p.is_dir():
                problems.append(f"OCR project directory not found: {p}")
            elif not (p / "main.py").is_file():
                problems.append(f"OCR project main.py not found in: {p}")
        return problems

    def snapshot(self) -> dict[str, Any]:
        """Serialisable snapshot (no secrets) stored with each job."""
        data = self.to_dict()
        data.pop("config_path", None)
        data.pop("engine_root", None)
        return data
