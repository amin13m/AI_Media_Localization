import os
import sys
import time
from pathlib import Path

# ============================================================
# ENVIRONMENT
# ============================================================

os.environ["FLAGS_use_onednn"] = "0"

import cv2
import numpy as np

from paddleocr import PaddleOCR


# ============================================================
# PATHS
# ============================================================

BASE_DIR = Path(__file__).resolve().parent.parent

MODEL_DIR = BASE_DIR / "models"

INPUT_IMAGE = (
    BASE_DIR
    / "input"
    / "test2.jpg"
)

PP_DET_DIR = (
    MODEL_DIR
    / "ppocrv6_det"
)

PP_REC_DIR = (
    MODEL_DIR
    / "ppocrv6_rec"
)

BINA_DIR = (
    MODEL_DIR
    / "bina_fa"
)

BINA_INFERENCE_DIR = (
    BINA_DIR
    / "inference"
)

DEBUG_DIR = (
    BASE_DIR
    / "output"
    / "test_all_debug"
)


# ============================================================
# CONFIGURATION
# ============================================================

# English confidence threshold.
#
# >= 0.90  -> accept PP-OCR result
# <  0.90  -> send to Bina
#
ENGLISH_CONFIDENCE_THRESHOLD = 0.8

# Test these orientations with Bina.
ROTATIONS = [
    0,
    90,
    180,
    270,
]

CROP_PADDING = 20

SAVE_DEBUG_CROPS = True


# ============================================================
# TIMING
# ============================================================

PROGRAM_START = time.perf_counter()


def elapsed():
    return time.perf_counter() - PROGRAM_START


def log(message):
    print(
        f"[{elapsed():8.2f}s] {message}"
    )


def timing(label, start):
    duration = (
        time.perf_counter()
        - start
    )

    log(
        f"[TIME] {label}: "
        f"{duration:.3f}s"
    )

    return duration


# ============================================================
# IMAGE UTILITIES
# ============================================================

def order_points(points):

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

    return cv2.copyMakeBorder(
        image,
        padding,
        padding,
        padding,
        padding,
        cv2.BORDER_CONSTANT,
        value=(255, 255, 255),
    )


def rotate_image(
    image,
    angle,
):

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


# ============================================================
# PADDLE OCR RESULT
# ============================================================

def extract_paddle_result(
    result,
):

    if result is None:
        return None

    try:

        data = result.json

    except Exception:

        return None

    if "res" not in data:
        return None

    res = data["res"]

    texts = res.get(
        "rec_texts",
        [],
    )

    scores = res.get(
        "rec_scores",
        [],
    )

    if not texts:
        return None

    candidates = []

    for text, score in zip(
        texts,
        scores,
    ):

        text = str(
            text
        ).strip()

        try:
            score = float(score)
        except Exception:
            continue

        if not text:
            continue

        candidates.append(
            {
                "text": text,
                "score": score,
            }
        )

    if not candidates:
        return None

    return max(
        candidates,
        key=lambda x: x["score"],
    )


# ============================================================
# BINA RESULT
# ============================================================

def extract_bina_result(
    result,
):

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

    if not text:
        return None

    try:

        score = float(
            result.get(
                "score",
                0.0,
            )
        )

    except Exception:

        score = 0.0

    return {
        "text": text,
        "score": score,
    }


# ============================================================
# RUN PP-OCR ON ONE CROP
# ============================================================

def run_english_ocr(
    ocr,
    crop,
):

    try:

        results = ocr.predict(
            crop
        )

    except Exception as exc:

        log(
            "[EN] OCR ERROR: "
            f"{type(exc).__name__}: "
            f"{exc}"
        )

        return None

    if not results:
        return None

    best = None

    for result in results:

        candidate = (
            extract_paddle_result(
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


# ============================================================
# RUN BINA ON ONE IMAGE
# ============================================================

def run_bina(
    bina,
    image,
    temp_path,
):

    try:

        cv2.imwrite(
            str(temp_path),
            image,
        )

        results = bina.predict(
            str(temp_path)
        )

    except Exception as exc:

        log(
            "[FA] Bina ERROR: "
            f"{type(exc).__name__}: "
            f"{exc}"
        )

        return None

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


# ============================================================
# MAIN
# ============================================================

def main():

    print("=" * 80)

    print(
        "MULTI-LANGUAGE OCR"
    )

    print(
        "PP-OCRv6 ENGLISH + BINA PERSIAN"
    )

    print("=" * 80)

    print(
        f"Image      : {INPUT_IMAGE}"
    )

    print(
        f"Threshold  : "
        f"{ENGLISH_CONFIDENCE_THRESHOLD}"
    )

    print(
        f"Rotations  : {ROTATIONS}"
    )

    print()

    # ========================================================
    # STEP 1 - CHECK PATHS
    # ========================================================

    log(
        "STEP 1/7 - Checking paths..."
    )

    required_paths = [
        INPUT_IMAGE,
        PP_DET_DIR,
        PP_REC_DIR,
        BINA_DIR,
        BINA_INFERENCE_DIR,
    ]

    for path in required_paths:

        if not path.exists():

            print(
                f"[ERROR] Missing path:\n"
                f"        {path}"
            )

            return

    if SAVE_DEBUG_CROPS:

        DEBUG_DIR.mkdir(
            parents=True,
            exist_ok=True,
        )

    log(
        "All required paths exist."
    )

    print()

    # ========================================================
    # STEP 2 - LOAD IMAGE
    # ========================================================

    log(
        "STEP 2/7 - Loading image..."
    )

    start = time.perf_counter()

    image = cv2.imread(
        str(INPUT_IMAGE)
    )

    image_time = (
        time.perf_counter()
        - start
    )

    if image is None:

        print(
            "[ERROR] Could not load image."
        )

        return

    h, w = image.shape[:2]

    log(
        f"Image size: "
        f"{w} x {h}"
    )

    log(
        f"Image loading: "
        f"{image_time:.3f}s"
    )

    print()

    # ========================================================
    # STEP 3 - INITIALIZE PP-OCRv6
    # ========================================================

    log(
        "STEP 3/7 - Initializing PP-OCRv6..."
    )

    start = time.perf_counter()

    try:

        ocr = PaddleOCR(

            text_detection_model_dir=str(
                PP_DET_DIR
            ),

            text_recognition_model_dir=str(
                PP_REC_DIR
            ),

            use_doc_orientation_classify=False,

            use_doc_unwarping=False,

            use_textline_orientation=False,

            enable_mkldnn=False,
        )

    except Exception as exc:

        print(
            "[ERROR] PP-OCR initialization failed:"
        )

        print(exc)

        return

    pp_init_time = (
        time.perf_counter()
        - start
    )

    log(
        "PP-OCRv6 initialized."
    )

    log(
        f"PP-OCR initialization: "
        f"{pp_init_time:.3f}s"
    )

    print()

    # ========================================================
    # STEP 4 - INITIAL DETECTION + ENGLISH
    # ========================================================

    log(
        "STEP 4/7 - Running "
        "PP-OCRv6 detection + English OCR..."
    )

    start = time.perf_counter()

    try:

        results = ocr.predict(
            str(INPUT_IMAGE)
        )

    except Exception as exc:

        print(
            "[ERROR] PP-OCR failed:"
        )

        print(exc)

        return

    pp_full_time = (
        time.perf_counter()
        - start
    )

    if not results:

        log(
            "No PP-OCR result."
        )

        return

    first_result = results[0]

    try:

        data = first_result.json

    except Exception:

        print(
            "[ERROR] Invalid PP-OCR result."
        )

        return

    if "res" not in data:

        print(data)

        return

    res = data["res"]

    dt_polys = res.get(
        "dt_polys",
        [],
    )

    rec_texts = res.get(
        "rec_texts",
        [],
    )

    rec_scores = res.get(
        "rec_scores",
        [],
    )

    log(
        f"Detected regions: "
        f"{len(dt_polys)}"
    )

    log(
        f"PP-OCR full pass: "
        f"{pp_full_time:.3f}s"
    )

    print()

    # ========================================================
    # STEP 5 - CLASSIFY BOXES
    # ========================================================

    log(
        "STEP 5/7 - Classifying "
        "English vs possible Persian..."
    )

    accepted_english = []

    suspicious = []

    for index, polygon in enumerate(
        dt_polys
    ):

        text = ""

        score = 0.0

        if index < len(
            rec_texts
        ):

            text = str(
                rec_texts[index]
            ).strip()

        if index < len(
            rec_scores
        ):

            try:

                score = float(
                    rec_scores[index]
                )

            except Exception:

                score = 0.0

        item = {
            "region": index,
            "polygon": polygon,
            "text": text,
            "score": score,
        }

        if (
            score >=
            ENGLISH_CONFIDENCE_THRESHOLD
        ):

            accepted_english.append(
                item
            )

        else:

            suspicious.append(
                item
            )

        print(
            f"[{index:02d}] "
            f"score={score:.4f} "
            f"-> "
            f"{'ENGLISH/ACCEPT' if score >= ENGLISH_CONFIDENCE_THRESHOLD else 'SUSPICIOUS/FA'} "
            f"text={text!r}"
        )

    print()

    log(
        f"Accepted English boxes: "
        f"{len(accepted_english)}"
    )

    log(
        f"Suspicious boxes for Bina: "
        f"{len(suspicious)}"
    )

    print()

    # ========================================================
    # STEP 6 - INITIALIZE BINA ONLY IF NEEDED
    # ========================================================

    bina = None

    bina_init_time = 0.0

    if suspicious:

        log(
            "STEP 6/7 - Initializing "
            "Bina Persian OCR..."
        )

        start = time.perf_counter()

        sys.path.insert(
            0,
            str(BINA_DIR),
        )

        try:

            from bina_text_recognition import (
                BinaTextRecognition
            )

            bina = BinaTextRecognition(
                str(
                    BINA_INFERENCE_DIR
                ),
                device="cpu",
            )

        except Exception as exc:

            print(
                "[ERROR] Could not initialize Bina:"
            )

            print(exc)

            return

        bina_init_time = (
            time.perf_counter()
            - start
        )

        log(
            "Bina initialized."
        )

        log(
            f"Bina initialization: "
            f"{bina_init_time:.3f}s"
        )

    else:

        log(
            "STEP 6/7 - No suspicious boxes. "
            "Bina is not needed."
        )

    print()

    # ========================================================
    # BINA RECOGNITION
    # ========================================================

    final_results = []

    total_crop_time = 0.0

    total_bina_time = 0.0

    bina_calls = 0

    # --------------------------------------------------------
    # Accepted English
    # --------------------------------------------------------

    for item in accepted_english:

        final_results.append(
            {
                "region": item["region"],
                "language": "EN",
                "rotation": 0,
                "text": item["text"],
                "score": item["score"],
            }
        )

    # --------------------------------------------------------
    # Suspicious -> Bina
    # --------------------------------------------------------

    temp_path = (
        DEBUG_DIR
        / "_bina_temp.jpg"
    )

    for item in suspicious:

        index = item[
            "region"
        ]

        polygon = np.asarray(
            item["polygon"],
            dtype=np.float32,
        )

        print("-" * 80)

        log(
            f"[FA] REGION [{index:02d}]"
        )

        log(
            f"[FA] PP-OCR text="
            f"{item['text']!r}, "
            f"score="
            f"{item['score']:.4f}"
        )

        # ----------------------------------------------------
        # Crop
        # ----------------------------------------------------

        crop_start = (
            time.perf_counter()
        )

        crop = perspective_crop(
            image,
            polygon,
        )

        crop = add_padding(
            crop,
            CROP_PADDING,
        )

        crop_time = (
            time.perf_counter()
            - crop_start
        )

        total_crop_time += (
            crop_time
        )

        log(
            f"[FA] Crop size="
            f"{crop.shape[1]} x "
            f"{crop.shape[0]}"
        )

        log(
            f"[FA] Crop time="
            f"{crop_time:.3f}s"
        )

        if SAVE_DEBUG_CROPS:

            base_path = (
                DEBUG_DIR
                / (
                    f"region_{index:02d}"
                    "_base.jpg"
                )
            )

            cv2.imwrite(
                str(base_path),
                crop,
            )

        # ----------------------------------------------------
        # Four rotations
        # ----------------------------------------------------

        bina_candidates = []

        for rotation in ROTATIONS:

            log(
                f"[FA] Rotation "
                f"{rotation}° -> Bina"
            )

            rotation_start = (
                time.perf_counter()
            )

            rotated = rotate_image(
                crop,
                rotation,
            )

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

            bina_start = (
                time.perf_counter()
            )

            candidate = run_bina(
                bina,
                rotated,
                temp_path,
            )

            bina_time = (
                time.perf_counter()
                - bina_start
            )

            total_bina_time += (
                bina_time
            )

            bina_calls += 1

            rotation_time = (
                time.perf_counter()
                - rotation_start
            )

            if candidate is None:

                log(
                    f"[FA]   -> "
                    f"No result "
                    f"| {rotation_time:.3f}s"
                )

                continue

            log(
                f"[FA]   -> "
                f"text={candidate['text']!r} "
                f"score="
                f"{candidate['score']:.4f} "
                f"| {rotation_time:.3f}s"
            )

            bina_candidates.append(
                {
                    "rotation": rotation,
                    "text": candidate[
                        "text"
                    ],
                    "score": candidate[
                        "score"
                    ],
                    "time": rotation_time,
                }
            )

        # ----------------------------------------------------
        # Select Bina best
        # ----------------------------------------------------

        if bina_candidates:

            best = max(
                bina_candidates,
                key=lambda x:
                    x["score"],
            )

            log(
                f"[FA] BEST -> "
                f"rotation="
                f"{best['rotation']}° "
                f"score="
                f"{best['score']:.4f} "
                f"text="
                f"{best['text']!r}"
            )

            final_results.append(
                {
                    "region": index,
                    "language": "FA",
                    "rotation": best[
                        "rotation"
                    ],
                    "text": best[
                        "text"
                    ],
                    "score": best[
                        "score"
                    ],
                }
            )

        else:

            log(
                "[FA] No valid Bina result."
            )

            final_results.append(
                {
                    "region": index,
                    "language": "FA",
                    "rotation": None,
                    "text": "",
                    "score": 0.0,
                }
            )

    # ========================================================
    # STEP 7 - FINAL RESULTS
    # ========================================================

    log(
        "STEP 7/7 - Final results..."
    )

    print()

    print("=" * 80)

    print(
        "FINAL MULTI-LANGUAGE RESULTS"
    )

    print("=" * 80)

    # Sort according to original region
    final_results.sort(
        key=lambda x:
            x["region"]
    )

    for item in final_results:

        print(
            f"[{item['region']:02d}] "
            f"lang={item['language']:>2} "
            f"rotation="
            f"{str(item['rotation']):>3}° "
            f"score="
            f"{item['score']:.4f} "
            f"text="
            f"{item['text']!r}"
        )

    # ========================================================
    # TIMING
    # ========================================================

    total_program_time = (
        time.perf_counter()
        - PROGRAM_START
    )

    average_bina_time = (
        total_bina_time
        / bina_calls
        if bina_calls
        else 0.0
    )

    print()

    print("=" * 80)

    print(
        "TIMING SUMMARY"
    )

    print("=" * 80)

    print(
        f"Image loading             : "
        f"{image_time:.3f}s"
    )

    print(
        f"PP-OCR initialization     : "
        f"{pp_init_time:.3f}s"
    )

    print(
        f"PP-OCR detection+English  : "
        f"{pp_full_time:.3f}s"
    )

    print(
        f"Bina initialization       : "
        f"{bina_init_time:.3f}s"
    )

    print(
        f"Total crop preparation    : "
        f"{total_crop_time:.3f}s"
    )

    print(
        f"Total Bina inference      : "
        f"{total_bina_time:.3f}s"
    )

    print(
        f"Bina calls                : "
        f"{bina_calls}"
    )

    print(
        f"Average Bina call         : "
        f"{average_bina_time:.3f}s"
    )

    print(
        f"TOTAL PROGRAM TIME        : "
        f"{total_program_time:.3f}s"
    )

    print()

    print("=" * 80)

    print(
        "MULTI-LANGUAGE OCR FINISHED"
    )

    print("=" * 80)

    if SAVE_DEBUG_CROPS:

        print()

        print(
            "Debug files:"
        )

        print(
            DEBUG_DIR
        )


# ============================================================
# ENTRY POINT
# ============================================================

if __name__ == "__main__":
    main()