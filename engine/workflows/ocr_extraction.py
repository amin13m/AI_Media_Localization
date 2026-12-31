"""Optional OCR stage: images -> per-image OCR project outputs + aggregate text JSON."""
from __future__ import annotations

import logging
import time
from pathlib import Path

from engine.core.exceptions import EngineError
from engine.core.logging_utils import get_logger
from engine.core.pipeline_context import PipelineContext
from engine.models.schemas import (
    ENGINE_VERSION,
    SCHEMA_VERSION,
    STAGE_OCR,
    ErrorInfo,
    InputManifest,
    OcrImageResult,
    StageRecord,
    StageStatus,
    utc_now_iso,
)
from engine.utils.files import read_json, sanitize_name, sha256_file, sha256_json, write_json_atomic


class OcrExtractionWorkflow:
    stage_name = STAGE_OCR

    def __init__(self, ctx: PipelineContext, logger: logging.Logger | None = None) -> None:
        self.ctx = ctx
        self.settings = ctx.settings
        self.layout = ctx.layout
        self.logger = logger or get_logger("workflows.ocr")

    # ------------------------------------------------------------- planning
    def plan(self, manifest: InputManifest) -> tuple[bool, str | None]:
        if not self.settings.stages.ocr:
            return False, "OCR stage disabled in configuration (stages.ocr = false)"
        if not manifest.images:
            return False, "no image files were found in the input directory"
        return True, None

    def fingerprint(self, manifest: InputManifest) -> str:
        ocr = self.settings.ocr
        return sha256_json(
            {
                "stage": self.stage_name,
                "engine_version": ENGINE_VERSION,
                "rotations": ocr.rotations,
                "reuse_existing_crops": ocr.reuse_existing_crops,
                "project_dir": str(ocr.project_dir),
                "images": [[a.relative_path, sha256_file(a.path)] for a in manifest.images],
            }
        )

    def reuse_check(self, manifest: InputManifest) -> bool:
        path = self.layout.extracted_text_file
        if not path.is_file():
            return False
        try:
            data = read_json(path)
        except Exception:
            return False
        if not isinstance(data, dict):
            return False
        images = data.get("images")
        if not isinstance(images, list) or len(images) != len(manifest.images):
            return False
        if int(data.get("failed", 0) or 0) != 0:
            return False
        for image in images:
            if not isinstance(image, dict) or image.get("status") != "completed":
                return False
            result_json = image.get("result_json")
            if result_json and not Path(result_json).is_file():
                return False
        return True

    # ------------------------------------------------------------ execution
    @staticmethod
    def _image_summary(image: OcrImageResult) -> dict:
        data = image.to_dict()
        data.pop("payload", None)  # raw attempts stay in the per-image ocr_results.json
        return data

    def _image_dir_name(self, relative_path: str, index: int, used: set[str]) -> str:
        stem_part = Path(relative_path).with_suffix("").as_posix().replace("/", "__")
        base = sanitize_name(stem_part, fallback=f"image_{index:02d}")
        candidate = base
        suffix = 2
        while candidate.lower() in used:
            candidate = f"{base}_{suffix}"
            suffix += 1
        used.add(candidate.lower())
        return candidate

    def run(self, manifest: InputManifest, record: StageRecord, stage_force: bool) -> None:
        layout = self.layout
        force = bool(stage_force or self.ctx.force)
        started = time.perf_counter()
        layout.ocr_dir.mkdir(parents=True, exist_ok=True)
        layout.ocr_images_dir.mkdir(parents=True, exist_ok=True)
        if force:
            layout.extracted_text_file.unlink(missing_ok=True)

        images: list[OcrImageResult] = []
        used_names: set[str] = set()
        for index, asset in enumerate(manifest.images, start=1):
            image_path = Path(asset.path)
            img_dir = layout.ocr_images_dir / self._image_dir_name(asset.relative_path, index, used_names)
            try:
                result = self.ctx.adapters.ocr.extract(
                    image_path, img_dir, reuse_existing=not force, force=force
                )
            except EngineError as exc:
                self.logger.error("OCR failed for '%s': [%s] %s", asset.relative_path, exc.code, exc.message)
                result = OcrImageResult(
                    image=str(image_path), stem=image_path.stem, output_dir=str(img_dir),
                    image_sha256=sha256_file(image_path) if image_path.is_file() else None,
                    status="failed", error=f"[{exc.code}] {exc.message}",
                )
            except Exception as exc:  # adapter bug or unexpected error: isolate per image
                self.logger.exception("Unexpected OCR error for '%s'", asset.relative_path)
                result = OcrImageResult(
                    image=str(image_path), stem=image_path.stem, output_dir=str(img_dir),
                    image_sha256=sha256_file(image_path) if image_path.is_file() else None,
                    status="failed", error=f"{type(exc).__name__}: {exc}",
                )
            images.append(result)

        succeeded = [i for i in images if i.status == "completed"]
        failed = [i for i in images if i.status != "completed"]
        warnings: list[str] = []
        for image in succeeded:
            if image.non_empty_fields == 0:
                warnings.append(f"image '{image.stem}': no text field was recognized")
        errors = [f"image '{image.stem}': {image.error}" for image in failed]
        duration = round(time.perf_counter() - started, 3)

        aggregate = {
            "schema_version": SCHEMA_VERSION,
            "generated_at": utc_now_iso(),
            "course": layout.course,
            "source": "image_tagging project (PP-OCRv6 for English + Tesseract for Persian, multi-orientation)",
            "input_dir": manifest.input_dir,
            "total_images": len(images),
            "succeeded": len(succeeded),
            "failed": len(failed),
            "images": [self._image_summary(image) for image in images],
            "warnings": warnings,
            "errors": errors,
            "duration_sec": duration,
        }
        write_json_atomic(layout.extracted_text_file, aggregate)

        rotations: list[int] = []
        for image in images:
            if image.rotations:
                rotations = list(image.rotations)
                break
        if not rotations and self.settings.ocr.rotations:
            rotations = list(self.settings.ocr.rotations)

        record.metrics = {
            "total_images": len(images),
            "succeeded": len(succeeded),
            "failed": len(failed),
            "rotations": rotations,
            "extracted_text_file": str(layout.extracted_text_file),
            "duration_sec": duration,
            "images": [
                {
                    "image": image.image,
                    "stem": image.stem,
                    "status": image.status,
                    "fields_total": len(image.fields),
                    "fields_with_text": image.non_empty_fields,
                    "error": image.error,
                    "result_json": image.result_json,
                    "result_text": image.result_text,
                }
                for image in images
            ],
        }
        artifacts = [str(layout.extracted_text_file)]
        for image in succeeded:
            for candidate in (image.result_json, image.result_text):
                if candidate:
                    artifacts.append(candidate)
        record.artifacts = artifacts
        record.warnings = warnings

        if failed:
            record.status = StageStatus.FAILED
            record.error = ErrorInfo(
                error_type="OcrIncomplete",
                code="OCR_INCOMPLETE",
                message=(
                    f"OCR failed for {len(failed)} of {len(images)} image(s); "
                    f"succeeded for {len(succeeded)}. See ocr/extracted_text.json for details."
                ),
                stage=self.stage_name,
                retryable=True,
                details={
                    "failed_images": [image.stem for image in failed],
                    "errors": errors[:10],
                },
            )
        elif warnings:
            record.status = StageStatus.WARNING
        else:
            record.status = StageStatus.COMPLETED
