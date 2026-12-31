"""Adapter around the multilingual OCR project (``image_tagging``).

Verified project interface used (see ``docs/API_CONTRACTS.md``):

* ``main.main() -> int`` - the only entry point of the OCR project
  (``0`` success, ``1`` fatal error, ``130`` interrupted).  It is fully
  path-driven through the top-level ``config`` module (``INPUT_IMAGE``,
  ``OUTPUT_DIR``, ``DEBUG_DIR``, ``OUTPUT_JSON``, ``OUTPUT_TEXT``,
  ``LOG_FILE``, ``ROTATIONS``, ``REUSE_EXISTING_DEBUG_CROPS``, ...).
* Output JSON schema written by ``main.write_outputs``:
  ``{generated_at, input_image, english_engine, persian_engine, rotations,
  fields:[{field_id, image_path, bbox, source, attempts[], best_result{...}}]}``

The project has no function that accepts an image path.  The adapter
therefore imports the project's own ``main``/``config`` modules in an
isolated import context, temporarily overrides the path attributes on the
imported ``config`` module (never the file on disk), calls ``main.main()``
and restores everything afterwards.  The project's ``setup_logging()`` clears
the root logger; the adapter snapshots and restores root handlers as well.

Because all paths are explicit, no OCR project file or project folder is
written to: every output goes under the engine-owned ``output_dir``.
"""
from __future__ import annotations

import importlib
import importlib.util
import json
import logging
import shutil
import time
from pathlib import Path
from types import SimpleNamespace
from typing import Any

from engine.adapters.base import BaseOcrAdapter
from engine.adapters.project_loader import project_import_context
from engine.core.exceptions import OcrDependencyError, OcrError, OcrExecutionError, OcrOutputError
from engine.core.logging_utils import get_logger
from engine.models.schemas import OcrFieldSummary, OcrImageResult
from engine.utils.files import read_json, sha256_file, write_json_atomic

_OCR_TOP_LEVEL = ("config", "engines", "main")
_OCR_REQUIRED_MODULES = ("cv2", "paddleocr", "numpy")
_OCR_REQUIRED_FILES = ("main.py", "config.py", "engines/ppocr_engine.py", "engines/tesseract_engine.py")
_MISSING = object()


def _tail(path: Path, max_lines: int = 8, max_chars: int = 1200) -> str:
    try:
        lines = path.read_text(encoding="utf-8", errors="replace").strip().splitlines()
    except OSError:
        return ""
    tail = "\n".join(lines[-max_lines:])
    return tail[-max_chars:]


class OcrAdapter(BaseOcrAdapter):
    def __init__(
        self,
        project_dir: str | Path,
        *,
        rotations: list[int] | None = None,
        reuse_existing_crops: bool | None = None,
        preflight: bool = True,
        modules: SimpleNamespace | None = None,
        logger: logging.Logger | None = None,
    ) -> None:
        self.project_dir = Path(project_dir).resolve()
        self.rotations = list(rotations) if rotations is not None else None
        self.reuse_existing_crops = reuse_existing_crops
        self.preflight = bool(preflight)
        # Test seam: a SimpleNamespace(main=<module with main()>, config=<module>)
        # with the same contract as the real OCR project modules.
        self._modules = modules
        self.logger = logger or get_logger("adapters.ocr")

    # ------------------------------------------------------------------ API
    def extract(
        self,
        image_path: Path,
        output_dir: Path,
        *,
        reuse_existing: bool = True,
        force: bool = False,
    ) -> OcrImageResult:
        started = time.perf_counter()
        image_path = Path(image_path).resolve()
        output_dir = Path(output_dir).resolve()
        if not image_path.is_file():
            raise OcrError(
                f"OCR input image not found: {image_path}", code="OCR_INPUT_NOT_FOUND",
                details={"image": str(image_path)}, stage="ocr",
            )

        debug_dir = output_dir / "debug"
        result_json = output_dir / "ocr_results.json"
        result_text = output_dir / "ocr_results.txt"
        log_file = output_dir / "main.log"
        meta_file = output_dir / "ocr_engine_meta.json"

        image_hash = sha256_file(image_path)
        output_dir.mkdir(parents=True, exist_ok=True)

        # ---- resume: reuse a previous validated result for the same image ----
        if reuse_existing and not force and meta_file.is_file() and result_json.is_file():
            try:
                meta = read_json(meta_file)
                if (
                    isinstance(meta, dict)
                    and meta.get("image_sha256") == image_hash
                    and meta.get("input_image") == str(image_path)
                ):
                    payload = read_json(result_json)
                    result = self._build_result(
                        payload, image_path, output_dir, debug_dir, result_json, result_text,
                        log_file, image_hash, started,
                    )
                    self.logger.info("OCR result reused from %s", result_json)
                    return result
            except (OSError, ValueError, OcrError):
                self.logger.warning("Existing OCR output in %s is unreadable; re-running", output_dir)

        # ---- clean the engine-owned per-image folder before a fresh run ------
        for entry in list(output_dir.iterdir()):
            if entry.is_dir():
                shutil.rmtree(entry)
            else:
                entry.unlink(missing_ok=True)
        output_dir.mkdir(parents=True, exist_ok=True)
        debug_dir.mkdir(parents=True, exist_ok=True)

        return_code = self._execute(image_path, output_dir, debug_dir, result_json, result_text, log_file)

        if return_code != 0:
            tail = _tail(log_file)
            error_cls = OcrExecutionError
            message = (
                f"OCR project failed for {image_path.name} with return code {return_code}"
                + (f": {tail}" if tail else " (see main.log)")
            )
            raise error_cls(
                message, code="OCR_PROJECT_FAILED",
                details={"return_code": return_code, "image": str(image_path), "log_file": str(log_file)},
                retryable=False, stage="ocr",
            )

        if not result_json.is_file():
            raise OcrOutputError(
                f"OCR project returned success but did not write {result_json}",
                code="OCR_OUTPUT_MISSING", details={"result_json": str(result_json)}, stage="ocr",
            )
        try:
            payload = read_json(result_json)
        except (OSError, ValueError) as exc:
            raise OcrOutputError(
                f"OCR output JSON is unreadable: {result_json} ({exc})",
                code="OCR_OUTPUT_INVALID", details={"result_json": str(result_json)}, cause=exc, stage="ocr",
            ) from exc

        result = self._build_result(
            payload, image_path, output_dir, debug_dir, result_json, result_text,
            log_file, image_hash, started,
        )
        write_json_atomic(
            meta_file,
            {
                "input_image": str(image_path),
                "image_sha256": image_hash,
                "image_size_bytes": image_path.stat().st_size,
                "generated_at": result.generated_at,
                "result_json": str(result_json),
                "result_text": str(result_text) if result_text.is_file() else None,
                "log_file": str(log_file) if log_file.is_file() else None,
            },
        )
        return result

    # ------------------------------------------------------------- internals
    def _preflight_dependencies(self) -> None:
        missing = [name for name in _OCR_REQUIRED_MODULES if importlib.util.find_spec(name) is None]
        missing_files = [rel for rel in _OCR_REQUIRED_FILES if not (self.project_dir / rel).is_file()]
        if missing or missing_files:
            details: dict[str, Any] = {"missing_modules": missing, "project_dir": str(self.project_dir)}
            if missing_files:
                details["missing_project_files"] = missing_files
            parts: list[str] = []
            if missing:
                parts.append(
                    "missing Python modules: " + ", ".join(missing)
                    + " (install the OCR project's requirements in the interpreter running the engine; "
                    "the engine never downloads or installs dependencies automatically)"
                )
            if missing_files:
                parts.append("missing project files: " + ", ".join(missing_files))
            raise OcrDependencyError(
                "OCR project cannot run in this interpreter: " + "; ".join(parts),
                code="OCR_DEPENDENCY_MISSING", details=details, retryable=False, stage="ocr",
            )

    @staticmethod
    def _check_assets(config_mod: Any) -> list[str]:
        problems: list[str] = []
        for attr in ("PPOCR_DET_DIR", "PPOCR_REC_DIR", "PPOCR_TEXTLINE_ORI_DIR", "TESSDATA_DIR"):
            path = getattr(config_mod, attr, None)
            if path is None or not Path(path).is_dir():
                problems.append(f"{attr} directory not found: {path}")
        exe = getattr(config_mod, "TESSERACT_EXE", None)
        if exe is None or not Path(exe).is_file():
            problems.append(f"TESSERACT_EXE not found: {exe}")
        tessdata = getattr(config_mod, "TESSDATA_DIR", None)
        if tessdata is not None and not (Path(tessdata) / "fas.traineddata").is_file():
            problems.append(f"Persian traineddata not found: {Path(tessdata) / 'fas.traineddata'}")
        return problems

    def _execute(
        self,
        image_path: Path,
        output_dir: Path,
        debug_dir: Path,
        result_json: Path,
        result_text: Path,
        log_file: Path,
    ) -> int:
        if self._modules is not None:
            if not hasattr(self._modules, "main") or not hasattr(self._modules, "config"):
                raise OcrError(
                    "Injected OCR modules must expose 'main' and 'config'",
                    code="OCR_TEST_SEAM_INVALID", stage="ocr",
                )
            return self._invoke_main(
                self._modules.main, self._modules.config,
                image_path, output_dir, debug_dir, result_json, result_text, log_file,
            )

        if not self.project_dir.is_dir():
            raise OcrError(
                f"OCR project directory not found: {self.project_dir}",
                code="OCR_PROJECT_NOT_FOUND", details={"project_dir": str(self.project_dir)}, stage="ocr",
            )
        if self.preflight:
            self._preflight_dependencies()
        elif not all((self.project_dir / rel).is_file() for rel in _OCR_REQUIRED_FILES):
            missing = [rel for rel in _OCR_REQUIRED_FILES if not (self.project_dir / rel).is_file()]
            raise OcrError(
                "OCR project is missing expected files: " + ", ".join(missing),
                code="OCR_PROJECT_INVALID", details={"missing_project_files": missing}, stage="ocr",
            )

        # NOTE: project modules imported here (config, engines.*, main) import
        # cv2/paddleocr; any missing module surfaces as OcrDependencyError.
        try:
            with project_import_context(self.project_dir, _OCR_TOP_LEVEL):
                config_mod = importlib.import_module("config")
                if self.preflight:
                    problems = self._check_assets(config_mod)
                    if problems:
                        raise OcrDependencyError(
                            "OCR project model assets are missing: " + "; ".join(problems),
                            code="OCR_ASSETS_MISSING", details={"problems": problems}, stage="ocr",
                        )
                main_mod = importlib.import_module("main")
                return self._invoke_main(
                    main_mod, config_mod, image_path, output_dir, debug_dir,
                    result_json, result_text, log_file,
                )
        except OcrError:
            raise
        except ModuleNotFoundError as exc:
            raise OcrDependencyError(
                f"OCR project dependency missing: {exc.name}. "
                "Install the OCR project's requirements (opencv-python, paddleocr, numpy, ...) in the "
                "interpreter running the engine; the engine never installs dependencies automatically.",
                code="OCR_DEPENDENCY_MISSING",
                details={"missing_module": exc.name, "project_dir": str(self.project_dir)},
                cause=exc, stage="ocr",
            ) from exc
        except Exception as exc:
            raise OcrError(
                f"Unexpected error while running the OCR project: {type(exc).__name__}: {exc}",
                code="OCR_UNEXPECTED", details={"project_dir": str(self.project_dir)},
                cause=exc, stage="ocr",
            ) from exc

    def _invoke_main(
        self,
        main_mod: Any,
        config_mod: Any,
        image_path: Path,
        output_dir: Path,
        debug_dir: Path,
        result_json: Path,
        result_text: Path,
        log_file: Path,
    ) -> int:
        overrides: dict[str, Any] = {
            "INPUT_IMAGE": image_path,
            "OUTPUT_DIR": output_dir,
            "DEBUG_DIR": debug_dir,
            "OUTPUT_JSON": result_json,
            "OUTPUT_TEXT": result_text,
            "LOG_FILE": log_file,
        }
        if self.rotations is not None:
            overrides["ROTATIONS"] = list(self.rotations)
        if self.reuse_existing_crops is not None:
            overrides["REUSE_EXISTING_DEBUG_CROPS"] = bool(self.reuse_existing_crops)

        saved_attrs = {name: getattr(config_mod, name, _MISSING) for name in overrides}
        root_logger = logging.getLogger()
        saved_handlers = list(root_logger.handlers)
        saved_level = root_logger.level

        self.logger.info("Running OCR for %s -> %s", image_path.name, output_dir)
        try:
            for name, value in overrides.items():
                setattr(config_mod, name, value)
            return int(main_mod.main())
        finally:
            for name, old_value in saved_attrs.items():
                if old_value is _MISSING:
                    try:
                        delattr(config_mod, name)
                    except AttributeError:
                        pass
                else:
                    setattr(config_mod, name, old_value)
            # The OCR project's setup_logging() clears and replaces root
            # handlers.  Remove the ones it installed and restore ours.
            for handler in list(root_logger.handlers):
                if handler not in saved_handlers:
                    root_logger.removeHandler(handler)
                    try:
                        handler.close()
                    except Exception:  # pragma: no cover - defensive
                        pass
            for handler in saved_handlers:
                if handler not in root_logger.handlers:
                    root_logger.addHandler(handler)
            root_logger.setLevel(saved_level)

    def _build_result(
        self,
        payload: Any,
        image_path: Path,
        output_dir: Path,
        debug_dir: Path,
        result_json: Path,
        result_text: Path,
        log_file: Path,
        image_hash: str,
        started: float,
    ) -> OcrImageResult:
        if not isinstance(payload, dict) or not isinstance(payload.get("fields"), list):
            raise OcrOutputError(
                f"OCR output JSON does not match the verified schema (expected an object with a 'fields' list): {result_json}",
                code="OCR_OUTPUT_INVALID", details={"result_json": str(result_json)}, stage="ocr",
            )
        fields: list[OcrFieldSummary] = []
        for index, raw in enumerate(payload["fields"]):
            if not isinstance(raw, dict):
                raise OcrOutputError(
                    f"OCR output field #{index} is not an object: {result_json}",
                    code="OCR_OUTPUT_INVALID", details={"result_json": str(result_json), "field_index": index}, stage="ocr",
                )
            best = raw.get("best_result")
            if not isinstance(best, dict):
                best = {}
            rotation: int | None
            try:
                rotation = int(best["rotation"]) if best.get("rotation") is not None else None
            except (TypeError, ValueError):
                rotation = None
            try:
                score = float(best.get("score") or 0.0)
            except (TypeError, ValueError):
                score = 0.0
            fields.append(
                OcrFieldSummary(
                    field_id=str(raw.get("field_id") or ""),
                    text=str(best.get("text") or ""),
                    score=score,
                    language=best.get("language"),
                    engine=best.get("engine"),
                    rotation=rotation,
                    error=best.get("error"),
                    bbox=raw.get("bbox"),
                    source=raw.get("source"),
                    attempts=len(raw.get("attempts") or []),
                )
            )
        rotations: list[int] = []
        for value in payload.get("rotations") or []:
            try:
                rotations.append(int(value))
            except (TypeError, ValueError):
                continue
        return OcrImageResult(
            image=str(image_path),
            stem=image_path.stem,
            output_dir=str(output_dir),
            result_json=str(result_json),
            result_text=str(result_text) if result_text.is_file() else None,
            log_file=str(log_file) if log_file.is_file() else None,
            debug_dir=str(debug_dir),
            image_sha256=image_hash,
            generated_at=payload.get("generated_at"),
            rotations=rotations,
            fields=fields,
            payload=payload,
            status="completed",
            error=None,
            duration_sec=round(time.perf_counter() - started, 3),
        )
