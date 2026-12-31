from __future__ import annotations

import logging
from pathlib import Path
from typing import Any

import cv2
import numpy as np

import config


class PaddleEnglishEngine:
    """
    English OCR using PaddleOCR with local detection and recognition models.

    The crop is already a detected text field. PaddleOCR's pipeline is run on
    that crop and recognition text/scores are collected from its result.
    """

    language = "eng"

    def __init__(self) -> None:
        self.logger = logging.getLogger("ocr.paddle_english")
        self.det_model_dir = Path(config.PADDLE_DET_MODEL_DIR)
        self.rec_model_dir = Path(config.PADDLE_ENG_REC_MODEL_DIR)
        self.ocr = None

    def initialize(self) -> None:
        if not self.det_model_dir.exists():
            raise FileNotFoundError(
                f"Paddle detection model directory not found: {self.det_model_dir}"
            )
        if not self.rec_model_dir.exists():
            raise FileNotFoundError(
                "Paddle English recognition model directory not found: "
                f"{self.rec_model_dir}. Set PADDLE_ENG_REC_MODEL_DIR in config.py."
            )

        from paddleocr import PaddleOCR

        # PaddleOCR 3.x API. Local models are used; no language fallback is intended.
        self.ocr = PaddleOCR(
            text_detection_model_dir=str(self.det_model_dir),
            text_recognition_model_dir=str(self.rec_model_dir),
            lang=config.PADDLE_LANG,
            use_doc_orientation_classify=False,
            use_doc_unwarping=False,
            use_textline_orientation=config.PADDLE_USE_TEXTLINE_ORIENTATION,
        )
        self.logger.info("Paddle English engine initialized.")
        self.logger.info("Detection model: %s", self.det_model_dir)
        self.logger.info("Recognition model: %s", self.rec_model_dir)

    @staticmethod
    def _extract_result(result: Any) -> tuple[str, float]:
        """
        Extract text and confidence from common PaddleOCR 3.x result shapes.
        PaddleOCR pipeline result JSON commonly contains res.rec_texts and
        res.rec_scores. If multiple snippets are found, join them in order.
        """
        if not result:
            return "", 0.0

        first = result[0] if isinstance(result, (list, tuple)) else result
        payload = None

        if hasattr(first, "json"):
            payload = first.json
        elif isinstance(first, dict):
            payload = first

        if not isinstance(payload, dict):
            return "", 0.0

        if "res" in payload and isinstance(payload["res"], dict):
            payload = payload["res"]

        texts = payload.get("rec_texts") or []
        scores = payload.get("rec_scores") or []

        if isinstance(texts, str):
            texts = [texts]
        if isinstance(scores, (float, int)):
            scores = [scores]

        clean_texts = []
        clean_scores = []

        for index, text in enumerate(texts):
            text = str(text).strip()
            if not text:
                continue
            clean_texts.append(text)
            try:
                score = float(scores[index])
                clean_scores.append(score)
            except (IndexError, TypeError, ValueError):
                pass

        text = " ".join(clean_texts).strip()
        score = sum(clean_scores) / len(clean_scores) if clean_scores else 0.0
        return text, score

    def recognize(
        self, image: np.ndarray, language: str, field_id: str, rotation: int
    ) -> dict[str, Any]:
        if language != "eng":
            raise ValueError(f"PaddleEnglishEngine only supports 'eng', got {language!r}")

        if self.ocr is None:
            self.initialize()

        if image is None or image.size == 0:
            return {
                "text": "", "score": 0.0, "language": "eng",
                "rotation": rotation, "error": "empty image",
            }

        self.logger.info(
            "[EN START] field=%s rotation=%d", field_id, rotation
        )

        # PaddleOCR 3.x predict() accepts an image array as input.
        result = self.ocr.predict(image)
        text, score = self._extract_result(result)

        self.logger.info(
            "[EN DONE] field=%s rotation=%d score=%.4f text=%r",
            field_id, rotation, score, text,
        )
        return {
            "text": text,
            "score": round(score, 6),
            "language": "eng",
            "rotation": rotation,
            "error": None if text else "no text recognized",
        }
