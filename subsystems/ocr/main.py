from __future__ import annotations

import json
import logging
import os
import sys
import time
from datetime import datetime
from pathlib import Path
from typing import Any

# Match the known working PP-OCRv6 test configuration.
os.environ["FLAGS_use_onednn"] = "0"

import cv2

import config
from engines.ppocr_engine import PPOCREngine
from engines.tesseract_engine import TesseractEngine


PROGRAM_START = time.perf_counter()


# ==============================================================
# TIMING / LOGGING
# ==============================================================

class ElapsedFormatter(logging.Formatter):
    def format(self, record: logging.LogRecord) -> str:
        return f"[{time.perf_counter() - PROGRAM_START:8.2f}s] [OCR] {record.getMessage()}"


def setup_logging() -> None:
    config.OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
    formatter = ElapsedFormatter()

    console = logging.StreamHandler(sys.stdout)
    console.setFormatter(formatter)

    file_handler = logging.FileHandler(config.LOG_FILE, encoding="utf-8")
    file_handler.setFormatter(formatter)

    root = logging.getLogger()
    root.handlers.clear()
    root.setLevel(getattr(logging, config.LOG_LEVEL.upper(), logging.INFO))
    root.addHandler(console)
    root.addHandler(file_handler)


def log(message: str) -> None:
    logging.getLogger("ocr.main").info(message)


def log_error(message: str) -> None:
    logging.getLogger("ocr.main").error(message)


def log_timing(label: str, start: float) -> float:
    duration = time.perf_counter() - start
    log(f"[TIME] {label}: {duration:.3f}s")
    return duration


def print_header() -> None:
    print("=" * 80)
    print("PP-OCRv6 ENGLISH + TESSERACT PERSIAN | MULTI-ORIENTATION OCR")
    print("=" * 80)
    print(f"Image      : {config.INPUT_IMAGE}")
    print(f"Debug      : {config.DEBUG_DIR}")
    print(f"PP-OCR det : {config.PPOCR_DET_DIR}")
    print(f"PP-OCR rec : {config.PPOCR_REC_DIR}")
    print(f"Tesseract  : {config.TESSERACT_EXE}")
    print(f"Rotations  : {config.ROTATIONS}")
    print("English    : PP-OCRv6")
    print("Persian    : Tesseract")
    print("=" * 80, flush=True)


# ==============================================================
# IMAGE UTILITIES
# ==============================================================

def rotate_image(image, angle: int):
    if angle == 0:
        return image.copy()
    if angle == 90:
        return cv2.rotate(image, cv2.ROTATE_90_CLOCKWISE)
    if angle == 180:
        return cv2.rotate(image, cv2.ROTATE_180)
    if angle == 270:
        return cv2.rotate(image, cv2.ROTATE_90_COUNTERCLOCKWISE)
    raise ValueError(f"Unsupported rotation: {angle}")


# ==============================================================
# DEBUG CROP REUSE
# ==============================================================

def discover_existing_crops() -> list[dict[str, Any]]:
    if not config.DEBUG_DIR.is_dir():
        return []

    paths = sorted(
        (
            p for p in config.DEBUG_DIR.glob(config.DEBUG_CROP_GLOB)
            if p.is_file() and p.suffix.lower() in config.SUPPORTED_IMAGE_EXTENSIONS
        ),
        key=lambda p: p.name.lower(),
    )

    fields = []
    for path in paths:
        name = path.stem.lower()
        # Exclude all derived rotation/preprocessing files.
        if "_rot" in name or "_rotation" in name or "_preprocessed" in name:
            continue
        fields.append({
            "field_id": path.stem,
            "image_path": str(path),
            "bbox": None,
            "source": "reused_debug_crop",
        })
    return fields


# ==============================================================
# MULTI-ENGINE RECOGNITION
# ==============================================================

def process_fields(
    fields: list[dict[str, Any]],
    ppocr: PPOCREngine,
    tesseract: TesseractEngine,
) -> list[dict[str, Any]]:
    rotations = tuple(config.ROTATIONS)
    total = len(fields) * len(rotations) * 2
    completed = 0
    all_results = []

    log("STEP 5/6 - Running English + Persian recognition...")
    log(f"Fields: {len(fields)} | Languages per rotation: 2 | Rotations: {list(rotations)}")
    log(f"Total OCR attempts: {total}")

    recognition_start = time.perf_counter()

    for field_index, field in enumerate(fields, start=1):
        field_id = field["field_id"]
        crop_path = Path(field["image_path"])
        image = cv2.imread(str(crop_path), cv2.IMREAD_COLOR)

        print()
        log("-" * 70)
        log(f"FIELD [{field_index:02d}/{len(fields):02d}] {field_id}")
        log(f"Image: {crop_path}")

        if image is None:
            log_error(f"Could not read crop: {crop_path}")
            all_results.append({
                **field,
                "attempts": [],
                "best_result": {
                    "text": "", "score": 0.0,
                    "language": None, "engine": None,
                    "rotation": None,
                    "error": f"Could not read image: {crop_path}",
                },
            })
            continue

        height, width = image.shape[:2]
        log(f"Crop size: {width} x {height}")

        attempts = []
        best = None

        for rotation in rotations:
            rotated = rotate_image(image, rotation)

            if config.SAVE_DEBUG_CROPS and config.SAVE_ROTATION_IMAGES and rotation != 0:
                rotation_path = config.DEBUG_DIR / f"{field_id}_rot{rotation}.jpg"
                if cv2.imwrite(str(rotation_path), rotated):
                    log(f"Saved rotated crop: {rotation_path.name}")

            # Every angle is tested with both engines.
            for language, engine in (
                ("eng", ppocr),
                ("fas", tesseract),
            ):
                completed += 1
                percentage = completed / max(total, 1) * 100
                log(
                    f"[{completed}/{total} - {percentage:5.1f}%] "
                    f"language={language} rotation={rotation}"
                )

                attempt_start = time.perf_counter()
                if language == "eng":
                    candidate = engine.recognize(rotated, field_id, rotation)
                else:
                    candidate = engine.recognize(rotated, field_id, rotation)
                candidate["time"] = round(time.perf_counter() - attempt_start, 4)
                attempts.append(candidate)

                text = str(candidate.get("text") or "").strip()
                score = float(candidate.get("score") or 0.0)

                if text:
                    log(
                        f"  RESULT | engine={candidate.get('engine')} "
                        f"| score={score:.4f} | time={candidate['time']:.2f}s "
                        f"| text={text!r}"
                    )
                elif candidate.get("error"):
                    log(
                        f"  ERROR  | engine={candidate.get('engine')} "
                        f"| {candidate['error']}"
                    )
                else:
                    log(
                        f"  EMPTY  | engine={candidate.get('engine')} "
                        f"| no text recognized"
                    )

                if best is None or score > float(best.get("score") or 0.0):
                    best = candidate
                    log(
                        f"  NEW BEST | language={best.get('language')} "
                        f"| engine={best.get('engine')} "
                        f"| rotation={best.get('rotation')} "
                        f"| score={float(best.get('score') or 0.0):.4f}"
                    )

        # Keep the best candidate across both languages and every rotation.
        if best is None:
            best = {
                "text": "", "score": 0.0, "language": None,
                "engine": None, "rotation": None,
                "error": "No OCR attempts were run",
            }

        all_results.append({
            **field,
            "attempts": attempts,
            "best_result": best,
        })

        log(
            f"FIELD BEST | language={best.get('language')} "
            f"| engine={best.get('engine')} "
            f"| rotation={best.get('rotation')} "
            f"| score={float(best.get('score') or 0.0):.4f} "
            f"| text={str(best.get('text') or '')!r}"
        )

    log_timing("All recognition attempts", recognition_start)
    return all_results


# ==============================================================
# OUTPUT
# ==============================================================

def write_outputs(results: list[dict[str, Any]]) -> None:
    log("STEP 6/6 - Writing JSON and TXT output...")

    payload = {
        "generated_at": datetime.now().astimezone().isoformat(),
        "input_image": str(config.INPUT_IMAGE),
        "english_engine": "PP-OCRv6",
        "persian_engine": "Tesseract",
        "rotations": list(config.ROTATIONS),
        "fields": results,
    }

    config.OUTPUT_JSON.parent.mkdir(parents=True, exist_ok=True)
    config.OUTPUT_JSON.write_text(
        json.dumps(payload, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )

    lines = []
    for field in results:
        best = field.get("best_result") or {}
        lines.append(
            f"[{field['field_id']}] "
            f"language={best.get('language')} "
            f"engine={best.get('engine')} "
            f"rotation={best.get('rotation')} "
            f"score={float(best.get('score') or 0.0):.4f} "
            f"text={str(best.get('text') or '')}"
        )

    config.OUTPUT_TEXT.write_text(
        "\n".join(lines) + ("\n" if lines else ""),
        encoding="utf-8",
    )

    log(f"JSON saved: {config.OUTPUT_JSON}")
    log(f"TXT saved : {config.OUTPUT_TEXT}")


# ==============================================================
# MAIN
# ==============================================================

def main() -> int:
    setup_logging()
    print_header()

    try:
        log("STEP 1/6 - Checking paths and configuration...")

        if not config.INPUT_IMAGE.is_file():
            raise FileNotFoundError(f"Input image not found: {config.INPUT_IMAGE}")

        for model_path in (
            config.PPOCR_DET_DIR,
            config.PPOCR_REC_DIR,
            config.PPOCR_TEXTLINE_ORI_DIR,
        ):
            if not model_path.exists():
                raise FileNotFoundError(f"PP-OCR model path not found: {model_path}")

        if not config.TESSERACT_EXE.is_file():
            raise FileNotFoundError(f"Tesseract executable not found: {config.TESSERACT_EXE}")

        if not (config.TESSDATA_DIR / "fas.traineddata").is_file():
            raise FileNotFoundError(
                f"Persian traineddata not found: {config.TESSDATA_DIR / 'fas.traineddata'}"
            )

        config.DEBUG_DIR.mkdir(parents=True, exist_ok=True)
        log("All configured paths are valid.")

        log("STEP 2/6 - Checking saved debug crops...")
        fields = (
            discover_existing_crops()
            if config.REUSE_EXISTING_DEBUG_CROPS
            else []
        )

        if fields:
            log(f"Found {len(fields)} reusable crop(s); skipping detection.")
            for field in fields:
                log(f"  REUSE | {field['field_id']} | {field['image_path']}")
        else:
            log("No reusable crops found. Detection will run.")

        log("Initializing PP-OCRv6 engine...")
        ppocr_start = time.perf_counter()
        ppocr = PPOCREngine()
        ppocr.initialize()
        log_timing("PP-OCRv6 initialization", ppocr_start)

        log("Initializing Persian Tesseract engine...")
        tesseract_start = time.perf_counter()
        tesseract = TesseractEngine()
        log_timing("Tesseract initialization", tesseract_start)

        if not fields:
            log("STEP 3/6 - Detecting text regions with PP-OCRv6...")
            detection_start = time.perf_counter()
            fields = ppocr.detect_and_save_crops(
                config.INPUT_IMAGE,
                config.DEBUG_DIR,
            )
            log_timing("Text detection and crop saving", detection_start)

        if not fields:
            log("No text regions found; writing empty output files.")
            write_outputs([])
            log(f"Total runtime: {time.perf_counter() - PROGRAM_START:.2f}s")
            return 0

        log("STEP 4/6 - Preparing engines for each crop...")
        log("English recognition: PP-OCRv6 | Persian recognition: Tesseract")
        results = process_fields(fields, ppocr, tesseract)

        write_outputs(results)

        print()
        print("=" * 80)
        print("FINAL OCR RESULTS - BEST SCORE PER FIELD")
        print("=" * 80)

        for field in results:
            best = field.get("best_result") or {}
            print(
                f"[{field['field_id']}] "
                f"language={best.get('language')} "
                f"engine={best.get('engine')} "
                f"rotation={best.get('rotation')} "
                f"score={float(best.get('score') or 0.0):.4f} "
                f"text={str(best.get('text') or '')!r}"
            )

        print("=" * 80)
        log(f"Processed fields: {len(results)}")
        log(f"JSON output: {config.OUTPUT_JSON}")
        log(f"TXT output : {config.OUTPUT_TEXT}")
        log(f"Log file   : {config.LOG_FILE}")
        log(f"TOTAL PROGRAM TIME: {time.perf_counter() - PROGRAM_START:.2f}s")
        log("OCR PIPELINE FINISHED")
        return 0

    except KeyboardInterrupt:
        log_error("Execution interrupted by user.")
        return 130

    except Exception as exc:
        log_error(f"FATAL ERROR: {type(exc).__name__}: {exc}")
        logging.getLogger("ocr.main").exception("Traceback:")
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
