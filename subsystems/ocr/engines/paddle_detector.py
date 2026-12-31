from __future__ import annotations

import logging
from pathlib import Path
from typing import Any

import cv2
import numpy as np


class PaddleDetector:
    """PaddleOCR 3.x text-region detector adapter."""

    def __init__(self, model_dir: Path, use_gpu: bool = False, lang: str = "en") -> None:
        self.logger = logging.getLogger("ocr.paddle_detector")
        self.model_dir = Path(model_dir)
        self.use_gpu = use_gpu
        self.lang = lang
        self.ocr = None

    def initialize(self) -> None:
        if not self.model_dir.exists():
            raise FileNotFoundError(
                f"Paddle detection model directory not found: {self.model_dir}"
            )

        from paddleocr import PaddleOCR

        self.ocr = PaddleOCR(
            text_detection_model_dir=str(self.model_dir),
            lang=self.lang,
            use_doc_orientation_classify=False,
            use_doc_unwarping=False,
            use_textline_orientation=False,
        )
        self.logger.info("Paddle detector initialized: %s", self.model_dir)

    def detect_crops(self, image_path: Path, debug_dir: Path) -> list[dict[str, Any]]:
        if self.ocr is None:
            self.initialize()

        image = cv2.imread(str(image_path))
        if image is None:
            raise FileNotFoundError(f"Could not read input image: {image_path}")

        self.logger.info("[DETECTION START] %s", image_path)
        result = self.ocr.predict(str(image_path))
        if not result:
            return []

        first = result[0]
        payload = first.json if hasattr(first, "json") else first
        if not isinstance(payload, dict):
            raise RuntimeError("Unexpected PaddleOCR detection result format.")
        if "res" in payload and isinstance(payload["res"], dict):
            payload = payload["res"]

        polygons = payload.get("dt_polys", [])
        debug_dir.mkdir(parents=True, exist_ok=True)

        fields = []
        height, width = image.shape[:2]

        for index, polygon in enumerate(polygons):
            points = np.asarray(polygon, dtype=np.float32).reshape(-1, 2)
            x1 = max(0, int(np.floor(points[:, 0].min())))
            y1 = max(0, int(np.floor(points[:, 1].min())))
            x2 = min(width, int(np.ceil(points[:, 0].max())))
            y2 = min(height, int(np.ceil(points[:, 1].max())))

            if x2 <= x1 or y2 <= y1:
                self.logger.warning("Skipping invalid region %d", index)
                continue

            crop = image[y1:y2, x1:x2]
            field_id = f"region_{index:02d}"
            crop_path = debug_dir / f"{field_id}_base.jpg"

            if not cv2.imwrite(str(crop_path), crop):
                self.logger.warning("Could not save crop: %s", crop_path)
                continue

            self.logger.info(
                "[CROP SAVED] %s box=(%d,%d,%d,%d)",
                crop_path.name, x1, y1, x2, y2,
            )
            fields.append({
                "field_id": field_id,
                "image_path": str(crop_path),
                "bbox": [x1, y1, x2, y2],
                "source": "paddle_detection",
            })

        self.logger.info("[DETECTION DONE] regions=%d", len(fields))
        return fields
