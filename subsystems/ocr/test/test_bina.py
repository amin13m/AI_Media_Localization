import os
import sys
import time
from pathlib import Path

# ----------------------------------------------------------------------
# Disable oneDNN / MKLDNN
# ----------------------------------------------------------------------

os.environ["FLAGS_use_onednn"] = "0"

import cv2
import numpy as np

from paddleocr import PaddleOCR


# ----------------------------------------------------------------------
# PATHS
# ----------------------------------------------------------------------

BASE_DIR = Path(__file__).resolve().parent.parent

MODEL_DIR = BASE_DIR / "models"
BINA_DIR = MODEL_DIR / "bina_fa"
BINA_INFERENCE_DIR = BINA_DIR / "inference"

INPUT_DIR = BASE_DIR / "input"

INPUT_IMAGE = INPUT_DIR / "test.jpg"

DEBUG_DIR = (
    BASE_DIR
    / "output"
    / "ocr_orientation_debug"
)


# ----------------------------------------------------------------------
# Configuration
# ----------------------------------------------------------------------

ROTATIONS = [0, 90, 180, 270]

CROP_PADDING = 20

SAVE_DEBUG_CROPS = True


# ----------------------------------------------------------------------
# Timing / Logging
# ----------------------------------------------------------------------

PROGRAM_START = time.perf_counter()


def elapsed():
    return time.perf_counter() - PROGRAM_START


def log(message):
    print(
        f"[{elapsed():8.2f}s] [OCR] {message}"
    )


def log_time(label, start_time):
    duration = (
        time.perf_counter()
        - start_time
    )

    print(
        f"[{elapsed():8.2f}s] [TIME] "
        f"{label}: {duration:.3f}s"
    )

    return duration


# ----------------------------------------------------------------------
# Image utilities
# ----------------------------------------------------------------------

def rotate_image(image, angle):
    """
    Rotate image clockwise.
    """

    if angle == 0:
        return image.copy()

    if angle == 90:
        return cv2.rotate(
            image,
            cv2.ROTATE_90_CLOCKWISE,
        )

    if angle == 180:
        return cv2.rotate(
            image,
            cv2.ROTATE_180,
        )

    if angle == 270:
        return cv2.rotate(
            image,
            cv2.ROTATE_90_COUNTERCLOCKWISE,
        )

    raise ValueError(
        f"Unsupported rotation: {angle}"
    )


def order_points(points):
    """
    Order quadrilateral points:

        top-left
        top-right
        bottom-right
        bottom-left
    """

    points = np.asarray(
        points,
        dtype=np.float32,
    )

    s = points.sum(axis=1)

    diff = np.diff(
        points,
        axis=1,
    ).reshape(-1)

    top_left = points[
        np.argmin(s)
    ]

    bottom_right = points[
        np.argmax(s)
    ]

    top_right = points[
        np.argmin(diff)
    ]

    bottom_left = points[
        np.argmax(diff)
    ]

    return np.array(
        [
            top_left,
            top_right,
            bottom_right,
            bottom_left,
        ],
        dtype=np.float32,
    )


def perspective_crop(
    image,
    polygon,
):
    """
    Perspective-correct a detected
    quadrilateral text region.
    """

    points = order_points(
        polygon
    )

    tl, tr, br, bl = points

    width_top = np.linalg.norm(
        tr - tl
    )

    width_bottom = np.linalg.norm(
        br - bl
    )

    height_left = np.linalg.norm(
        bl - tl
    )

    height_right = np.linalg.norm(
        br - tr
    )

    width = max(
        int(
            max(
                width_top,
                width_bottom,
            )
        ),
        1,
    )

    height = max(
        int(
            max(
                height_left,
                height_right,
            )
        ),
        1,
    )

    destination = np.array(
        [
            [0, 0],
            [width - 1, 0],
            [width - 1, height - 1],
            [0, height - 1],
        ],
        dtype=np.float32,
    )

    matrix = cv2.getPerspectiveTransform(
        points,
        destination,
    )

    crop = cv2.warpPerspective(
        image,
        matrix,
        (width, height),
        flags=cv2.INTER_CUBIC,
        borderMode=cv2.BORDER_REPLICATE,
    )

    return crop


def add_padding(
    image,
    padding,
):
    """
    Add white border around crop.
    """

    return cv2.copyMakeBorder(
        image,
        padding,
        padding,
        padding,
        padding,
        borderType=cv2.BORDER_CONSTANT,
        value=(255, 255, 255),
    )


# ----------------------------------------------------------------------
# Bina utilities
# ----------------------------------------------------------------------

def extract_bina_result(result):
    """
    Extract text + score from Bina result.

    Expected:

        {
            "text": "...",
            "score": 0.95
        }
    """

    if result is None:
        return None

    if not isinstance(
        result,
        dict,
    ):
        return None

    text = str(
        result.get(
            "text",
            "",
        )
    ).strip()

    score = result.get(
        "score",
        None,
    )

    if not text:
        return None

    try:
        score = float(score)
    except Exception:
        score = 0.0

    return {
        "text": text,
        "score": score,
    }


def run_bina(
    bina,
    image,
):
    """
    Run Bina on ONE cropped image.

    Bina's wrapper accepts an image path,
    therefore the crop is temporarily saved.
    """

    start_time = time.perf_counter()

    temp_path = (
        DEBUG_DIR
        / "_bina_temp.jpg"
    )

    try:

        cv2.imwrite(
            str(temp_path),
            image,
        )

        results = bina.predict(
            str(temp_path)
        )

        if not results:
            return None

        best = None

        for result in results:

            candidate = (
                extract_bina_result(
                    result
                )
            )

            if candidate is None:
                continue

            if (
                best is None
                or candidate["score"]
                > best["score"]
            ):
                best = candidate

        return best

    except Exception as exc:

        log(
            "      BINA ERROR: "
            f"{type(exc).__name__}: "
            f"{exc}"
        )

        return None

    finally:

        duration = (
            time.perf_counter()
            - start_time
        )

        log(
            f"      Bina inference time: "
            f"{duration:.3f}s"
        )


# ----------------------------------------------------------------------
# Main
# ----------------------------------------------------------------------

def main():

    print("=" * 80)

    print(
        "PP-OCRv6 DETECTION + "
        "BINA PERSIAN RECOGNITION"
    )

    print("=" * 80)

    print(
        f"Image       : {INPUT_IMAGE}"
    )

    print(
        f"Bina        : {BINA_DIR}"
    )

    print(
        f"Rotations   : {ROTATIONS}"
    )

    print()

    # ==================================================================
    # STEP 1
    # ==================================================================

    log(
        "STEP 1/6 - Checking paths..."
    )

    if not INPUT_IMAGE.exists():

        print(
            f"[ERROR] Image not found:\n"
            f"        {INPUT_IMAGE}"
        )

        return

    if not BINA_DIR.exists():

        print(
            f"[ERROR] Bina model not found:\n"
            f"        {BINA_DIR}"
        )

        return

    if not BINA_INFERENCE_DIR.exists():

        print(
            "[ERROR] Bina inference directory "
            "not found:"
        )

        print(
            f"        {BINA_INFERENCE_DIR}"
        )

        return

    if SAVE_DEBUG_CROPS:

        DEBUG_DIR.mkdir(
            parents=True,
            exist_ok=True,
        )

    log(
        "All paths OK."
    )

    print()

    # ==================================================================
    # STEP 2 - Load image
    # ==================================================================

    log(
        "STEP 2/6 - Loading image..."
    )

    image_start = (
        time.perf_counter()
    )

    image = cv2.imread(
        str(INPUT_IMAGE)
    )

    image_time = (
        time.perf_counter()
        - image_start
    )

    if image is None:

        print(
            "[ERROR] Could not read image."
        )

        return

    height, width = (
        image.shape[:2]
    )

    log(
        f"Image size: "
        f"{width} x {height}"
    )

    log(
        f"Image loading time: "
        f"{image_time:.3f}s"
    )

    print()

    # ==================================================================
    # STEP 3 - Initialize PP-OCRv6 DETECTOR
    # ==================================================================

    log(
        "STEP 3/6 - Initializing "
        "PP-OCRv6 detector..."
    )

    detector_start = (
        time.perf_counter()
    )

    try:

        ocr = PaddleOCR(

            # ----------------------------------------------------------
            # Detection ONLY
            # ----------------------------------------------------------

            text_detection_model_dir=str(
                MODEL_DIR
                / "ppocrv6_det"
            ),

            # We intentionally do NOT use
            # the generic recognition model.

            use_doc_orientation_classify=False,

            use_doc_unwarping=False,

            use_textline_orientation=False,

            enable_mkldnn=False,
        )

    except Exception as exc:

        print(
            "[ERROR] Could not initialize "
            "PP-OCRv6 detector:"
        )

        print(exc)

        return

    detector_init_time = (
        time.perf_counter()
        - detector_start
    )

    log(
        "PP-OCRv6 detector initialized."
    )

    log(
        f"Detector initialization time: "
        f"{detector_init_time:.3f}s"
    )

    print()

    # ==================================================================
    # STEP 4 - Initialize Bina
    # ==================================================================

    log(
        "STEP 4/6 - Initializing "
        "Bina Persian recognizer..."
    )

    bina_init_start = (
        time.perf_counter()
    )

    sys.path.insert(
        0,
        str(BINA_DIR),
    )

    try:

        from bina_text_recognition import (
            BinaTextRecognition
        )

    except Exception as exc:

        print(
            "[ERROR] Could not import "
            "BinaTextRecognition:"
        )

        print(exc)

        return

    log(
        "Bina wrapper imported."
    )

    try:

        bina = BinaTextRecognition(
            str(BINA_INFERENCE_DIR),
            device="cpu",
        )

    except Exception as exc:

        print(
            "[ERROR] Could not initialize "
            "Bina:"
        )

        print(exc)

        return

    bina_init_time = (
        time.perf_counter()
        - bina_init_start
    )

    log(
        "Bina initialized successfully."
    )

    log(
        f"Bina initialization time: "
        f"{bina_init_time:.3f}s"
    )

    print()

    # ==================================================================
    # STEP 5 - DETECTION
    # ==================================================================

    log(
        "STEP 5/6 - Running "
        "PP-OCRv6 text detection..."
    )

    detection_start = (
        time.perf_counter()
    )

    try:

        detection_results = (
            ocr.predict(
                str(INPUT_IMAGE)
            )
        )

    except Exception as exc:

        print(
            "[ERROR] Detection failed:"
        )

        print(exc)

        return

    detection_time = (
        time.perf_counter()
        - detection_start
    )

    if not detection_results:

        log(
            "No detection result."
        )

        return

    first_result = (
        detection_results[0]
    )

    if not hasattr(
        first_result,
        "json",
    ):

        print(
            "[ERROR] Unexpected "
            "PaddleOCR result."
        )

        print(first_result)

        return

    data = first_result.json

    if "res" not in data:

        print(data)

        return

    res = data["res"]

    dt_polys = res.get(
        "dt_polys",
        [],
    )

    detection_scores = res.get(
        "dt_scores",
        [],
    )

    log(
        f"Detection completed in "
        f"{detection_time:.3f}s"
    )

    log(
        f"Detected text regions: "
        f"{len(dt_polys)}"
    )

    print()

    if len(dt_polys) == 0:

        log(
            "No text regions detected."
        )

        return

    # ==================================================================
    # Multi-angle Bina recognition
    # ==================================================================

    log(
        "Starting multi-orientation "
        "Bina recognition..."
    )

    print()

    final_results = []

    total_crop_time = 0.0

    total_bina_time = 0.0

    recognition_count = 0

    for index, polygon in enumerate(
        dt_polys
    ):

        region_start = (
            time.perf_counter()
        )

        print("-" * 80)

        log(
            f"TEXT REGION "
            f"[{index:02d}]"
        )

        polygon = np.asarray(
            polygon,
            dtype=np.float32,
        )

        log(
            "Polygon: "
            + str(
                polygon.astype(
                    int
                ).tolist()
            )
        )

        # --------------------------------------------------------------
        # Detection confidence
        # --------------------------------------------------------------

        if index < len(
            detection_scores
        ):

            try:

                det_score = float(
                    detection_scores[index]
                )

            except Exception:

                det_score = 0.0

            log(
                f"Detection score: "
                f"{det_score:.4f}"
            )

        # --------------------------------------------------------------
        # Perspective crop
        # --------------------------------------------------------------

        crop_start = (
            time.perf_counter()
        )

        try:

            crop = perspective_crop(
                image,
                polygon,
            )

            if (
                crop is None
                or crop.size == 0
            ):

                log(
                    "ERROR: Empty crop."
                )

                continue

            crop = add_padding(
                crop,
                CROP_PADDING,
            )

        except Exception as exc:

            log(
                "Crop ERROR: "
                f"{type(exc).__name__}: "
                f"{exc}"
            )

            continue

        crop_time = (
            time.perf_counter()
            - crop_start
        )

        total_crop_time += crop_time

        log(
            f"Crop size: "
            f"{crop.shape[1]} x "
            f"{crop.shape[0]}"
        )

        log(
            f"Crop preparation time: "
            f"{crop_time:.3f}s"
        )

        # --------------------------------------------------------------
        # Save base crop
        # --------------------------------------------------------------

        if SAVE_DEBUG_CROPS:

            crop_path = (
                DEBUG_DIR
                / (
                    f"region_{index:02d}"
                    "_base.jpg"
                )
            )

            cv2.imwrite(
                str(crop_path),
                crop,
            )

            log(
                f"Saved base crop: "
                f"{crop_path}"
            )

        # --------------------------------------------------------------
        # 4 rotations
        # --------------------------------------------------------------

        candidates = []

        for rotation in ROTATIONS:

            log(
                f"  Testing Bina rotation "
                f"{rotation:3d}°..."
            )

            rotation_start = (
                time.perf_counter()
            )

            rotated = rotate_image(
                crop,
                rotation,
            )

            # ----------------------------------------------------------
            # Save rotated crop
            # ----------------------------------------------------------

            if SAVE_DEBUG_CROPS:

                rotation_path = (
                    DEBUG_DIR
                    / (
                        f"region_{index:02d}_"
                        f"rot_{rotation:03d}.jpg"
                    )
                )

                cv2.imwrite(
                    str(rotation_path),
                    rotated,
                )

            # ----------------------------------------------------------
            # Bina
            # ----------------------------------------------------------

            bina_start = (
                time.perf_counter()
            )

            candidate = run_bina(
                bina,
                rotated,
            )

            bina_time = (
                time.perf_counter()
                - bina_start
            )

            total_bina_time += (
                bina_time
            )

            recognition_count += 1

            rotation_time = (
                time.perf_counter()
                - rotation_start
            )

            if candidate is None:

                log(
                    f"      → No text "
                    f"| total="
                    f"{rotation_time:.3f}s"
                )

                continue

            text = candidate[
                "text"
            ]

            score = candidate[
                "score"
            ]

            log(
                f"      → text="
                f"{text!r}, "
                f"score="
                f"{score:.4f} "
                f"| total="
                f"{rotation_time:.3f}s"
            )

            candidates.append(
                {
                    "rotation": rotation,
                    "text": text,
                    "score": score,
                    "time": rotation_time,
                }
            )

        # --------------------------------------------------------------
        # Best candidate
        # --------------------------------------------------------------

        region_time = (
            time.perf_counter()
            - region_start
        )

        if not candidates:

            log(
                "  BEST → "
                "No valid Bina candidate."
            )

            final_results.append(
                {
                    "region": index,
                    "rotation": None,
                    "text": "",
                    "score": 0.0,
                    "time": region_time,
                }
            )

            continue

        best = max(
            candidates,
            key=lambda item:
                item["score"],
        )

        log(
            "  BEST → "
            f"rotation="
            f"{best['rotation']}°, "
            f"score="
            f"{best['score']:.4f}, "
            f"text="
            f"{best['text']!r}"
        )

        log(
            f"  Region total time: "
            f"{region_time:.3f}s"
        )

        final_results.append(
            {
                "region": index,
                "rotation": best[
                    "rotation"
                ],
                "text": best[
                    "text"
                ],
                "score": best[
                    "score"
                ],
                "time": region_time,
            }
        )

    # ==================================================================
    # STEP 6 - Final results
    # ==================================================================

    log(
        "STEP 6/6 - Preparing "
        "final results..."
    )

    print()

    print("=" * 80)

    print(
        "FINAL BINA RESULTS"
    )

    print("=" * 80)

    for item in final_results:

        print(
            f"[{item['region']:02d}] "
            f"rotation="
            f"{str(item['rotation']):>3}° "
            f"score="
            f"{item['score']:.4f} "
            f"time="
            f"{item['time']:.3f}s "
            f"text="
            f"{item['text']!r}"
        )

    # ==================================================================
    # Timing summary
    # ==================================================================

    total_program_time = (
        time.perf_counter()
        - PROGRAM_START
    )

    average_bina_time = (
        total_bina_time
        / recognition_count
        if recognition_count > 0
        else 0.0
    )

    print()

    print("=" * 80)

    print(
        "TIMING SUMMARY"
    )

    print("=" * 80)

    print(
        f"Image loading              : "
        f"{image_time:.3f}s"
    )

    print(
        f"PP-OCRv6 detector init     : "
        f"{detector_init_time:.3f}s"
    )

    print(
        f"Bina initialization        : "
        f"{bina_init_time:.3f}s"
    )

    print(
        f"PP-OCRv6 detection         : "
        f"{detection_time:.3f}s"
    )

    print(
        f"Total crop preparation     : "
        f"{total_crop_time:.3f}s"
    )

    print(
        f"Total Bina recognition     : "
        f"{total_bina_time:.3f}s"
    )

    print(
        f"Bina recognition count     : "
        f"{recognition_count}"
    )

    print(
        f"Average Bina recognition   : "
        f"{average_bina_time:.3f}s"
    )

    print(
        f"TOTAL PROGRAM TIME         : "
        f"{total_program_time:.3f}s"
    )

    print()

    print("=" * 80)

    print(
        "PP-OCRv6 DETECTION + "
        "BINA RECOGNITION FINISHED"
    )

    print("=" * 80)

    if SAVE_DEBUG_CROPS:

        print()

        print(
            "Debug crops saved to:"
        )

        print(
            DEBUG_DIR
        )


# ----------------------------------------------------------------------
# Entry point
# ----------------------------------------------------------------------

if __name__ == "__main__":
    main()