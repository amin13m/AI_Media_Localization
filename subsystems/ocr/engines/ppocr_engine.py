from __future__ import annotations

import logging
from pathlib import Path
from typing import Any

import cv2
import numpy as np
from paddleocr import PaddleOCR

import config


class PPOCREngine:
    """PP-OCRv6 engine used for English recognition and text detection."""

    def __init__(self) -> None:
        self.logger = logging.getLogger("ocr.ppocr")
        self.ocr = None

    def initialize(self) -> None:
        required_paths = (
            config.PPOCR_DET_DIR,
            config.PPOCR_REC_DIR,
            config.PPOCR_TEXTLINE_ORI_DIR,
        )
        for path in required_paths:
            if not Path(path).exists():
                raise FileNotFoundError(f"PP-OCR model path not found: {path}")

        self.logger.info("Loading PP-OCRv6 models...")
        self.logger.info("Detection model: %s", config.PPOCR_DET_DIR)
        self.logger.info("Recognition model: %s", config.PPOCR_REC_DIR)
        self.logger.info("Textline orientation model: %s", config.PPOCR_TEXTLINE_ORI_DIR)

        self.ocr = PaddleOCR(
            text_detection_model_dir=str(config.PPOCR_DET_DIR),
            text_recognition_model_dir=str(config.PPOCR_REC_DIR),
            textline_orientation_model_dir=str(config.PPOCR_TEXTLINE_ORI_DIR),
            use_doc_orientation_classify=config.PPOCR_USE_DOC_ORIENTATION,
            use_doc_unwarping=config.PPOCR_USE_DOC_UNWARPING,
            use_textline_orientation=config.PPOCR_USE_TEXTLINE_ORIENTATION,
            enable_mkldnn=config.PPOCR_ENABLE_MKLDNN,
        )
        self.logger.info("PP-OCRv6 initialized successfully.")

    def _ensure_initialized(self) -> None:
        if self.ocr is None:
            self.initialize()

    @staticmethod
    def extract_text_candidates(result: Any) -> list[dict[str, Any]]:
        if result is None:
            return []

        data = getattr(result, "json", result)
        if callable(data):
            try:
                data = data()
            except Exception:
                return []

        if not isinstance(data, dict):
            return []

        if isinstance(data.get("res"), dict):
            data = data["res"]

        texts = data.get("rec_texts", []) or []
        scores = data.get("rec_scores", []) or []

        candidates = []
        for text, score in zip(texts, scores):
            text = str(text).strip()
            try:
                score = float(score)
            except (TypeError, ValueError):
                continue

            if text:
                candidates.append({
                    "text": text,
                    "score": score,
                })
        return candidates

    def recognize(self, image: np.ndarray, field_id: str, rotation: int) -> dict[str, Any]:
        self._ensure_initialized()
        self.logger.info(
            "[PPOCR START] field=%s language=eng rotation=%d",
            field_id, rotation
        )

        try:
            outputs = self.ocr.predict(image)
            candidates = []
            for output in outputs or []:
                candidates.extend(self.extract_text_candidates(output))

            if not candidates:
                result = {
                    "text": "",
                    "score": 0.0,
                    "language": "eng",
                    "engine": "ppocrv6",
                    "rotation": rotation,
                    "error": None,
                }
            else:
                best = max(candidates, key=lambda item: item["score"])
                result = {
                    "text": best["text"],
                    "score": float(best["score"]),
                    "language": "eng",
                    "engine": "ppocrv6",
                    "rotation": rotation,
                    "error": None,
                }

            self.logger.info(
                "[PPOCR DONE] field=%s rotation=%d score=%.4f text=%r",
                field_id, rotation, result["score"], result["text"]
            )
            return result

        except Exception as exc:
            self.logger.exception(
                "[PPOCR ERROR] field=%s rotation=%d: %s",
                field_id, rotation, exc
            )
            return {
                "text": "",
                "score": 0.0,
                "language": "eng",
                "engine": "ppocrv6",
                "rotation": rotation,
                "error": f"{type(exc).__name__}: {exc}",
            }

    def detect_and_save_crops(self, image_path: Path, debug_dir: Path) -> list[dict[str, Any]]:
        """Detect regions with PP-OCRv6 and save perspective-corrected crops."""
        self._ensure_initialized()

        image = cv2.imread(str(image_path))
        if image is None:
            raise FileNotFoundError(f"Could not read input image: {image_path}")

        self.logger.info("[DETECTION START] image=%s", image_path)
        outputs = self.ocr.predict(str(image_path))
        if not outputs:
            self.logger.warning("PP-OCRv6 returned no detection output.")
            return []

        first = outputs[0]
        data = getattr(first, "json", first)
        if callable(data):
            data = data()
        if not isinstance(data, dict):
            raise RuntimeError("Unexpected PP-OCRv6 output structure.")

        data = data.get("res", data)
        polygons = data.get("dt_polys", []) or []
        self.logger.info("[DETECTION DONE] regions=%d", len(polygons))

        debug_dir.mkdir(parents=True, exist_ok=True)
        fields = []
        height, width = image.shape[:2]

        for index, polygon in enumerate(polygons):
            points = np.asarray(polygon, dtype=np.float32).reshape(-1, 2)
            if len(points) < 4:
                self.logger.warning("Skipping malformed polygon %d", index)
                continue

            x1 = max(0, int(np.floor(points[:, 0].min())))
            y1 = max(0, int(np.floor(points[:, 1].min())))
            x2 = min(width, int(np.ceil(points[:, 0].max())))
            y2 = min(height, int(np.ceil(points[:, 1].max())))
            if x2 <= x1 or y2 <= y1:
                continue

            # Use perspective rectification for quadrilaterals; fallback to bounding crop.
            crop = image[y1:y2, x1:x2]
            if len(points) == 4:
                crop = self._perspective_crop(image, points)

            if crop is None or crop.size == 0:
                continue

            padding = int(config.CROP_PADDING)
            crop = cv2.copyMakeBorder(
                crop, padding, padding, padding, padding,
                cv2.BORDER_CONSTANT, value=(255, 255, 255)
            )

            field_id = f"region_{index:02d}"
            crop_path = debug_dir / f"{field_id}_base.jpg"
            if config.SAVE_DEBUG_CROPS:
                if not cv2.imwrite(str(crop_path), crop):
                    self.logger.warning("Could not save crop: %s", crop_path)
                    continue

            self.logger.info(
                "[CROP SAVED] field=%s box=(%d,%d,%d,%d) path=%s",
                field_id, x1, y1, x2, y2, crop_path
            )
            fields.append({
                "field_id": field_id,
                "image_path": str(crop_path),
                "bbox": [x1, y1, x2, y2],
                "source": "ppocrv6_detection",
            })

        return fields

    @staticmethod
    def _perspective_crop(image: np.ndarray, polygon: np.ndarray) -> np.ndarray:
        pts = PPOCREngine._order_points(polygon)
        tl, tr, br, bl = pts

        width = max(
            1,
            int(max(np.linalg.norm(tr - tl), np.linalg.norm(br - bl)))
        )
        height = max(
            1,
            int(max(np.linalg.norm(bl - tl), np.linalg.norm(br - tr)))
        )

        destination = np.array([
            [0, 0],
            [width - 1, 0],
            [width - 1, height - 1],
            [0, height - 1],
        ], dtype=np.float32)

        matrix = cv2.getPerspectiveTransform(pts, destination)
        return cv2.warpPerspective(
            image, matrix, (width, height),
            flags=cv2.INTER_CUBIC,
            borderMode=cv2.BORDER_REPLICATE,
        )

    @staticmethod
    def _order_points(points: np.ndarray) -> np.ndarray:
        points = np.asarray(points, dtype=np.float32)
        sums = points.sum(axis=1)
        differences = points[:, 1] - points[:, 0]
        tl = points[np.argmin(sums)]
        br = points[np.argmax(sums)]
        tr = points[np.argmin(differences)]
        bl = points[np.argmax(differences)]
        return np.array([tl, tr, br, bl], dtype=np.float32)
