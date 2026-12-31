from __future__ import annotations

import csv
import io
import logging
import subprocess
from pathlib import Path
from typing import Any

import cv2
import numpy as np

import config


class TesseractEngine:
    """Tesseract engine used for Persian recognition only."""

    def __init__(self) -> None:
        self.logger = logging.getLogger("ocr.tesseract")
        self.exe = Path(config.TESSERACT_EXE)
        self.tessdata = Path(config.TESSDATA_DIR)
        self._validate_paths()

    def _validate_paths(self) -> None:
        if not self.exe.is_file():
            raise FileNotFoundError(f"Tesseract executable not found: {self.exe}")
        if not self.tessdata.is_dir():
            raise FileNotFoundError(f"Tessdata directory not found: {self.tessdata}")

        model = self.tessdata / "fas.traineddata"
        if not model.is_file():
            raise FileNotFoundError(f"Persian traineddata not found: {model}")

        self.logger.info("Tesseract executable: %s", self.exe)
        self.logger.info("Persian model: %s", model)

    @staticmethod
    def _prepare_image(image: np.ndarray) -> np.ndarray:
        gray = (
            cv2.cvtColor(image, cv2.COLOR_BGR2GRAY)
            if image.ndim == 3 else image.copy()
        )
        height, width = gray.shape[:2]
        if height < 50:
            scale = max(2, int(np.ceil(60 / max(height, 1))))
            gray = cv2.resize(
                gray, (width * scale, height * scale),
                interpolation=cv2.INTER_CUBIC,
            )
        return gray

    def recognize(self, image: np.ndarray, field_id: str, rotation: int) -> dict[str, Any]:
        prepared = self._prepare_image(image)
        success, encoded = cv2.imencode(".png", prepared)
        if not success:
            raise RuntimeError("Could not encode image for Tesseract.")

        command = [
            str(self.exe), "stdin", "stdout",
            "--tessdata-dir", str(self.tessdata),
            "-l", "fas",
            "--oem", str(config.TESSERACT_OEM),
            "--psm", str(config.TESSERACT_PSM),
            "tsv",
        ]

        self.logger.info(
            "[TESSERACT START] field=%s language=fas rotation=%d",
            field_id, rotation
        )

        try:
            process = subprocess.run(
                command,
                input=encoded.tobytes(),
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                timeout=config.TESSERACT_TIMEOUT_SECONDS,
                check=False,
            )
        except subprocess.TimeoutExpired:
            return {
                "text": "", "score": 0.0, "language": "fas",
                "engine": "tesseract", "rotation": rotation,
                "error": "Tesseract timed out",
            }

        stderr = process.stderr.decode("utf-8", errors="replace").strip()
        if process.returncode != 0:
            self.logger.error(
                "[TESSERACT ERROR] field=%s rotation=%d rc=%d error=%s",
                field_id, rotation, process.returncode, stderr
            )
            return {
                "text": "", "score": 0.0, "language": "fas",
                "engine": "tesseract", "rotation": rotation,
                "error": stderr or f"exit code {process.returncode}",
            }

        tsv = process.stdout.decode("utf-8", errors="replace")
        words = []
        confidences = []

        reader = csv.DictReader(io.StringIO(tsv), delimiter="\t")
        for row in reader:
            text = (row.get("text") or "").strip()
            try:
                confidence = float(row.get("conf", "-1"))
            except (TypeError, ValueError):
                continue
            if text and confidence >= 0:
                words.append(text)
                confidences.append(confidence)

        text = " ".join(words).strip()
        score = sum(confidences) / len(confidences) if confidences else 0.0

        result = {
            "text": text,
            "score": float(score) / 100.0,
            "language": "fas",
            "engine": "tesseract",
            "rotation": rotation,
            "error": None,
        }

        self.logger.info(
            "[TESSERACT DONE] field=%s rotation=%d score=%.4f text=%r",
            field_id, rotation, result["score"], text
        )
        return result
