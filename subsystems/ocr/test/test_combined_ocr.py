
import os
import time
import json
from pathlib import Path

# ============================================================
# Disable oneDNN BEFORE importing PaddleOCR
# ============================================================
os.environ["FLAGS_use_onednn"] = "0"

import cv2
import numpy as np

from paddleocr import PaddleOCR
from hezar.models import Model


# ============================================================
# PATHS
# ============================================================

BASE_DIR = Path(__file__).resolve().parent.parent

IMAGE_PATH = BASE_DIR / "input" / "test.jpg"

MODEL_DIR = BASE_DIR / "models"

PADDLE_DET_DIR = MODEL_DIR / "ppocrv6_det"
PADDLE_REC_DIR = MODEL_DIR / "ppocrv6_rec"

TROCR_DIR = MODEL_DIR / "trocr-base-fa-v2"

OUTPUT_DIR = BASE_DIR / "output_combined"
OUTPUT_DIR.mkdir(exist_ok=True)


# ============================================================
# SETTINGS
# ============================================================

ROTATIONS = [0, 90, 180, 270]

MIN_CROP_WIDTH = 20
MIN_CROP_HEIGHT = 10


# ============================================================
# LOGGING
# ============================================================

def log(message):
    print(f"[COMBINED] {message}")


# ============================================================
# ROTATE
# ============================================================

def rotate_image(image, angle):

    if angle == 0:
        return image

    if angle == 90:
        return cv2.rotate(
            image,
            cv2.ROTATE_90_CLOCKWISE
        )

    if angle == 180:
        return cv2.rotate(
            image,
            cv2.ROTATE_180
        )

    if angle == 270:
        return cv2.rotate(
            image,
            cv2.ROTATE_90_COUNTERCLOCKWISE
        )

    return image


# ============================================================
# CROP POLYGON
# ============================================================

def crop_polygon(image, polygon):

    polygon = np.array(
        polygon,
        dtype=np.float32
    )

    x_min = int(np.floor(np.min(polygon[:, 0])))
    y_min = int(np.floor(np.min(polygon[:, 1])))

    x_max = int(np.ceil(np.max(polygon[:, 0])))
    y_max = int(np.ceil(np.max(polygon[:, 1])))

    h, w = image.shape[:2]

    x_min = max(0, x_min)
    y_min = max(0, y_min)

    x_max = min(w, x_max)
    y_max = min(h, y_max)

    if x_max <= x_min or y_max <= y_min:
        return None

    crop = image[
        y_min:y_max,
        x_min:x_max
    ]

    if crop.shape[1] < MIN_CROP_WIDTH:
        return None

    if crop.shape[0] < MIN_CROP_HEIGHT:
        return None

    return crop


# ============================================================
# HEZAR OCR
# ============================================================

def recognize(model, crop):

    # Hezar accepts image arrays / paths.
    result = model.predict([crop])

    if not result:
        return ""

    item = result[0]

    if isinstance(item, dict):
        text = item.get("text", "")
        return str(text).strip()

    return str(item).strip()


# ============================================================
# EXTRACT PADDLE POLYGONS
# ============================================================

def extract_polygons(results):

    all_polygons = []

    for result in results:

        data = None

        if hasattr(result, "json"):

            try:

                data = result.json

                if callable(data):
                    data = data()

            except Exception:
                data = None

        if data is None:
            continue

        if isinstance(data, str):

            try:
                data = json.loads(data)

            except Exception:
                continue

        if not isinstance(data, dict):
            continue

        res = data.get("res", data)

        polygons = res.get("dt_polys")

        if polygons is None:
            polygons = res.get("rec_polys")

        if polygons is None:
            polygons = res.get("rec_boxes")

        if polygons is not None:

            all_polygons.extend(
                polygons
            )

    return all_polygons


# ============================================================
# MAIN
# ============================================================

def main():

    total_start = time.perf_counter()

    print("=" * 80)
    print("PADDLEOCR DETECTION + HEZAR TROCR PERSIAN RECOGNITION")
    print("=" * 80)

    # ========================================================
    # STEP 1
    # ========================================================

    log("STEP 1/6 - Checking paths...")

    paths = {
        "Image": IMAGE_PATH,
        "PaddleOCR detector": PADDLE_DET_DIR,
        "TrOCR Persian": TROCR_DIR,
    }

    for name, path in paths.items():

        if path.exists():

            log(
                f"OK: {name}: {path}"
            )

        else:

            log(
                f"ERROR: {name} not found: {path}"
            )

            return

    # ========================================================
    # STEP 2 - PADDLE DETECTOR
    # ========================================================

    log(
        "STEP 2/6 - Loading PaddleOCR detector..."
    )

    start = time.perf_counter()

    ocr = PaddleOCR(
        text_detection_model_dir=str(
            PADDLE_DET_DIR
        ),

        # Required by PaddleOCR initialization,
        # but recognition will NOT be used.
        text_recognition_model_dir=str(
            PADDLE_REC_DIR
        ),

        use_doc_orientation_classify=False,
        use_doc_unwarping=False,
        use_textline_orientation=False,

        enable_mkldnn=False,
    )

    paddle_load_time = (
        time.perf_counter() - start
    )

    log(
        f"PaddleOCR loaded in "
        f"{paddle_load_time:.3f}s"
    )

    # ========================================================
    # STEP 3 - HEZAR TROCR
    # ========================================================

    log(
        "STEP 3/6 - Loading Persian TrOCR..."
    )

    start = time.perf_counter()

    try:

        persian_ocr = Model.load(
            str(TROCR_DIR)
        )

    except Exception as exc:

        log(
            f"ERROR loading TrOCR: {exc}"
        )

        return

    trocr_load_time = (
        time.perf_counter() - start
    )

    log(
        f"Persian TrOCR loaded in "
        f"{trocr_load_time:.3f}s"
    )

    # ========================================================
    # STEP 4 - READ IMAGE
    # ========================================================

    log(
        "STEP 4/6 - Reading image..."
    )

    image = cv2.imread(
        str(IMAGE_PATH)
    )

    if image is None:

        log(
            f"ERROR: Could not read image: "
            f"{IMAGE_PATH}"
        )

        return

    log(
        f"Image size: "
        f"{image.shape[1]} x {image.shape[0]}"
    )

    # ========================================================
    # STEP 5 - DETECTION
    # ========================================================

    log(
        "STEP 5/6 - Running PaddleOCR detection..."
    )

    start = time.perf_counter()

    results = ocr.predict(
        str(IMAGE_PATH)
    )

    detection_time = (
        time.perf_counter() - start
    )

    log(
        f"Detection completed in "
        f"{detection_time:.3f}s"
    )

    # --------------------------------------------------------
    # Extract polygons
    # --------------------------------------------------------

    all_polygons = extract_polygons(
        results
    )

    log(
        f"Detected text regions: "
        f"{len(all_polygons)}"
    )

    if not all_polygons:

        log(
            "ERROR: No text polygons found."
        )

        return

    # ========================================================
    # STEP 6 - PERSIAN RECOGNITION
    # ========================================================

    log(
        "STEP 6/6 - Running Persian TrOCR..."
    )

    print()

    final_results = []

    recognition_start = time.perf_counter()

    for index, polygon in enumerate(
        all_polygons,
        start=1
    ):

        print("-" * 80)

        log(
            f"TEXT REGION #{index}"
        )

        crop = crop_polygon(
            image,
            polygon
        )

        if crop is None:

            log(
                "Crop invalid - skipped."
            )

            continue

        log(
            f"Crop size: "
            f"{crop.shape[1]} x "
            f"{crop.shape[0]}"
        )

        # ----------------------------------------------------
        # Save original crop
        # ----------------------------------------------------

        original_path = (
            OUTPUT_DIR
            / f"text_{index:03d}_original.jpg"
        )

        cv2.imwrite(
            str(original_path),
            crop
        )

        candidates = []

        # ----------------------------------------------------
        # Test orientations
        # ----------------------------------------------------

        for angle in ROTATIONS:

            candidate_start = (
                time.perf_counter()
            )

            rotated = rotate_image(
                crop,
                angle
            )

            try:

                text = recognize(
                    persian_ocr,
                    rotated
                )

                elapsed = (
                    time.perf_counter()
                    - candidate_start
                )

                text = text.strip()

                log(
                    f"  rotation={angle:3d}° "
                    f"time={elapsed:.3f}s "
                    f"text={text!r}"
                )

                candidates.append({
                    "angle": angle,
                    "text": text,
                    "time": elapsed,
                })

                # Save candidate
                candidate_path = (
                    OUTPUT_DIR
                    / f"text_{index:03d}_{angle}.jpg"
                )

                cv2.imwrite(
                    str(candidate_path),
                    rotated
                )

            except Exception as exc:

                log(
                    f"  rotation={angle:3d}° "
                    f"ERROR: {exc}"
                )

        # ----------------------------------------------------
        # Select best candidate
        # ----------------------------------------------------

        valid_candidates = [
            item
            for item in candidates
            if item["text"]
        ]

        if not valid_candidates:

            log(
                "  >>> FINAL: No text recognized."
            )

            continue

        # ----------------------------------------------------
        # Temporary scoring
        #
        # We do NOT yet trust confidence from Hezar.
        # For this benchmark we prefer:
        # 1. Non-empty
        # 2. More meaningful characters
        #
        # This will be replaced by a Persian-aware
        # scoring system after seeing the real output.
        # ----------------------------------------------------

        def candidate_score(item):

            text = item["text"]

            # Remove whitespace
            compact = "".join(
                text.split()
            )

            # Basic useful-character score
            useful = sum(
                1
                for ch in compact
                if ch.isalnum()
            )

            return (
                useful,
                len(compact)
            )

        best = max(
            valid_candidates,
            key=candidate_score
        )

        final_results.append({
            "index": index,
            "text": best["text"],
            "rotation": best["angle"],
            "crop": str(original_path),
        })

        log(
            f"  >>> FINAL: "
            f"{best['text']!r} "
            f"(rotation={best['angle']}°)"
        )

    recognition_time = (
        time.perf_counter()
        - recognition_start
    )

    # ========================================================
    # FINAL RESULTS
    # ========================================================

    print()

    print("=" * 80)
    print("FINAL OCR RESULTS")
    print("=" * 80)

    if not final_results:

        print(
            "No text recognized."
        )

    else:

        for item in final_results:

            print(
                f"[{item['index']:02d}] "
                f"{item['text']} "
                f"(rotation={item['rotation']}°)"
            )

    # ========================================================
    # TIMING
    # ========================================================

    total_time = (
        time.perf_counter()
        - total_start
    )

    print()

    print("=" * 80)
    print("TIMING")
    print("=" * 80)

    print(
        f"PaddleOCR load  : "
        f"{paddle_load_time:.3f}s"
    )

    print(
        f"TrOCR load      : "
        f"{trocr_load_time:.3f}s"
    )

    print(
        f"Detection       : "
        f"{detection_time:.3f}s"
    )

    print(
        f"Recognition     : "
        f"{recognition_time:.3f}s"
    )

    print(
        f"Total           : "
        f"{total_time:.3f}s"
    )

    print()

    print(
        f"Output directory:"
    )

    print(
        OUTPUT_DIR
    )

    print()

    print("=" * 80)
    print("DONE")
    print("=" * 80)


if __name__ == "__main__":
    main()

