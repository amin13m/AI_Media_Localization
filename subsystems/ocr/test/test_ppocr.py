import os

# Disable oneDNN / MKLDNN
os.environ["FLAGS_use_onednn"] = "0"

from pathlib import Path
import cv2
import numpy as np
import time
from paddleocr import PaddleOCR


BASE_DIR = Path(__file__).resolve().parent.parent
MODEL_DIR = BASE_DIR / "models"
INPUT_DIR = BASE_DIR / "input"
DEBUG_DIR = BASE_DIR / "output" / "ocr_orientation_debug"


# ----------------------------------------------------------------------
# Configuration
# ----------------------------------------------------------------------

ROTATIONS = [0, 90, 180, 270]

# Minimum confidence to consider a recognition candidate meaningful.
MIN_CONFIDENCE = 0.0

# Padding around detected text crop.
CROP_PADDING = 20

# Save intermediate crops for debugging.
SAVE_DEBUG_CROPS = True


# ----------------------------------------------------------------------
# Timing / Logging
# ----------------------------------------------------------------------

PROGRAM_START = time.perf_counter()


def elapsed():
    """
    Total elapsed time since program start.
    """
    return time.perf_counter() - PROGRAM_START


def log(message):
    """
    Standard OCR log with total elapsed time.
    """
    print(
        f"[{elapsed():8.2f}s] [OCR] {message}"
    )


def log_timing(label, start_time):
    """
    Print duration of an operation.
    """
    duration = time.perf_counter() - start_time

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
    Rotate image clockwise by 0/90/180/270 degrees.
    """
    if angle == 0:
        return image.copy()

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

    raise ValueError(
        f"Unsupported rotation: {angle}"
    )


def order_points(points):
    """
    Order quadrilateral points as:
    top-left, top-right, bottom-right, bottom-left
    """
    points = np.asarray(
        points,
        dtype=np.float32
    )

    s = points.sum(axis=1)
    diff = np.diff(
        points,
        axis=1
    ).reshape(-1)

    top_left = points[np.argmin(s)]
    bottom_right = points[np.argmax(s)]
    top_right = points[np.argmin(diff)]
    bottom_left = points[np.argmax(diff)]

    return np.array(
        [
            top_left,
            top_right,
            bottom_right,
            bottom_left,
        ],
        dtype=np.float32,
    )


def perspective_crop(image, polygon):
    """
    Convert a detected quadrilateral text region
    into a straight rectangular image.
    """
    points = order_points(polygon)

    tl, tr, br, bl = points

    width_top = np.linalg.norm(tr - tl)
    width_bottom = np.linalg.norm(br - bl)

    height_left = np.linalg.norm(bl - tl)
    height_right = np.linalg.norm(br - tr)

    width = max(
        int(max(width_top, width_bottom)),
        1,
    )

    height = max(
        int(max(height_left, height_right)),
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


def add_padding(image, padding):
    """
    Add white padding around a crop.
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
# OCR utilities
# ----------------------------------------------------------------------

def extract_best_text(result):
    """
    Extract the highest-confidence text from one PaddleOCR result.
    """
    if result is None:
        return None

    data = None

    try:
        if hasattr(result, "json"):
            data = result.json
        else:
            data = result
    except Exception:
        return None

    if data is None:
        return None

    try:
        if "res" in data:
            data = data["res"]

        texts = data.get(
            "rec_texts",
            []
        )

        scores = data.get(
            "rec_scores",
            []
        )

        if not texts or not scores:
            return None

        candidates = []

        for text, score in zip(
            texts,
            scores
        ):
            text = str(text).strip()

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
            key=lambda item: item["score"],
        )

    except Exception:
        return None


def run_single_crop_ocr(ocr, crop):
    """
    Run PaddleOCR on one transformed crop.
    """
    start_time = time.perf_counter()

    try:
        results = ocr.predict(crop)

        if not results:
            return None

        best = None

        for result in results:
            candidate = extract_best_text(
                result
            )

            if candidate is None:
                continue

            if (
                best is None
                or candidate["score"] > best["score"]
            ):
                best = candidate

        return best

    except Exception as exc:

        log(
            f"    OCR ERROR: "
            f"{type(exc).__name__}: {exc}"
        )

        return None

    finally:

        duration = (
            time.perf_counter()
            - start_time
        )

        log(
            f"    OCR inference time: "
            f"{duration:.3f}s"
        )


# ----------------------------------------------------------------------
# Main
# ----------------------------------------------------------------------

def main():

    program_start = time.perf_counter()

    image_path = (
        INPUT_DIR / "test.jpg"
    )

    if not image_path.exists():

        print(
            f"ERROR: Image not found: "
            f"{image_path}"
        )

        return

    if SAVE_DEBUG_CROPS:

        DEBUG_DIR.mkdir(
            parents=True,
            exist_ok=True,
        )

    print("=" * 80)
    print(
        "PP-OCRv6 MULTI-ORIENTATION TEST"
    )
    print("=" * 80)

    print(
        f"Image     : {image_path}"
    )

    print(
        f"Debug     : {DEBUG_DIR}"
    )

    print(
        f"Rotations : {ROTATIONS}"
    )

    print()

    # ------------------------------------------------------------------
    # STEP 1 - Load image
    # ------------------------------------------------------------------

    log("STEP 1/5 - Loading input image...")

    start_time = time.perf_counter()

    image = cv2.imread(
        str(image_path)
    )

    load_time = (
        time.perf_counter()
        - start_time
    )

    if image is None:

        print(
            f"ERROR: Could not read image: "
            f"{image_path}"
        )

        return

    height, width = image.shape[:2]

    log(
        f"Image loaded successfully: "
        f"{width} x {height}"
    )

    log_timing(
        "Image loading",
        start_time
    )

    print()

    # ------------------------------------------------------------------
    # STEP 2 - Initialize OCR
    # ------------------------------------------------------------------

    log(
        "STEP 2/5 - Initializing PP-OCRv6..."
    )

    start_time = time.perf_counter()

    ocr = PaddleOCR(
        text_detection_model_dir=str(
            MODEL_DIR / "ppocrv6_det"
        ),

        text_recognition_model_dir=str(
            MODEL_DIR / "ppocrv6_rec"
        ),

        textline_orientation_model_dir=str(
            MODEL_DIR / "ppocrv6_textline_ori"
        ),

        use_doc_orientation_classify=False,
        use_doc_unwarping=False,
        use_textline_orientation=True,

        enable_mkldnn=False,
    )

    log(
        "PP-OCRv6 initialized successfully."
    )

    log_timing(
        "PP-OCRv6 initialization",
        start_time
    )

    print()

    # ------------------------------------------------------------------
    # STEP 3 - Detection + first recognition
    # ------------------------------------------------------------------

    log(
        "STEP 3/5 - Running initial "
        "detection + recognition..."
    )

    start_time = time.perf_counter()

    results = ocr.predict(
        str(image_path)
    )

    initial_ocr_time = (
        time.perf_counter()
        - start_time
    )

    if not results:

        log(
            "No OCR result returned."
        )

        return

    log(
        f"Initial OCR completed in "
        f"{initial_ocr_time:.3f}s"
    )

    first_result = results[0]

    if not hasattr(
        first_result,
        "json"
    ):

        print(first_result)
        return

    data = first_result.json

    if "res" not in data:

        print(data)
        return

    res = data["res"]

    dt_polys = res.get(
        "dt_polys",
        []
    )

    original_texts = res.get(
        "rec_texts",
        []
    )

    original_scores = res.get(
        "rec_scores",
        []
    )

    orientation_angles = res.get(
        "textline_orientation_angles",
        []
    )

    log(
        f"Detected text regions: "
        f"{len(dt_polys)}"
    )

    log(
        f"Orientation results: "
        f"{len(orientation_angles)}"
    )

    log(
        f"Initial OCR time: "
        f"{initial_ocr_time:.3f}s"
    )

    print()

    # ------------------------------------------------------------------
    # Initial results
    # ------------------------------------------------------------------

    log(
        "Initial PP-OCRv6 results:"
    )

    for index, (
        text,
        score
    ) in enumerate(
        zip(
            original_texts,
            original_scores,
        )
    ):

        angle = (
            orientation_angles[index]
            if index < len(
                orientation_angles
            )
            else "N/A"
        )

        print(
            f"  [{index:02d}] "
            f"angle={angle:>3} "
            f"score={float(score):.4f} "
            f"text={text!r}"
        )

    print()

    # ------------------------------------------------------------------
    # STEP 4 - Multi-angle recognition
    # ------------------------------------------------------------------

    log(
        "STEP 4/5 - Starting "
        "multi-orientation recognition..."
    )

    print()

    final_results = []

    total_rotation_time = 0.0
    total_crop_time = 0.0

    rotation_count = 0

    for index, polygon in enumerate(
        dt_polys
    ):

        region_start = time.perf_counter()

        print("-" * 80)

        log(
            f"TEXT REGION [{index:02d}]"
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
        # Perspective crop
        # --------------------------------------------------------------

        log(
            "  Creating "
            "perspective-corrected crop..."
        )

        crop_start = time.perf_counter()

        crop = perspective_crop(
            image,
            polygon,
        )

        if (
            crop is None
            or crop.size == 0
        ):

            log(
                "  ERROR: Empty crop."
            )

            continue

        crop = add_padding(
            crop,
            CROP_PADDING,
        )

        crop_time = (
            time.perf_counter()
            - crop_start
        )

        total_crop_time += crop_time

        log(
            f"  Crop size: "
            f"{crop.shape[1]} x "
            f"{crop.shape[0]}"
        )

        log(
            f"  Crop preparation time: "
            f"{crop_time:.3f}s"
        )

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
                f"  Saved base crop: "
                f"{crop_path}"
            )

        # --------------------------------------------------------------
        # Test rotations
        # --------------------------------------------------------------

        candidates = []

        for rotation in ROTATIONS:

            log(
                f"  Testing rotation "
                f"{rotation:3d}°..."
            )

            rotation_start = (
                time.perf_counter()
            )

            rotated = rotate_image(
                crop,
                rotation,
            )

            if SAVE_DEBUG_CROPS:

                candidate_path = (
                    DEBUG_DIR
                    / (
                        f"region_{index:02d}_"
                        f"rot_{rotation:03d}.jpg"
                    )
                )

                cv2.imwrite(
                    str(candidate_path),
                    rotated,
                )

            candidate = (
                run_single_crop_ocr(
                    ocr,
                    rotated,
                )
            )

            rotation_time = (
                time.perf_counter()
                - rotation_start
            )

            total_rotation_time += (
                rotation_time
            )

            rotation_count += 1

            if candidate is None:

                log(
                    f"      → No text recognized "
                    f"| total={rotation_time:.3f}s"
                )

                continue

            text = candidate["text"]
            score = candidate["score"]

            log(
                f"      → text={text!r}, "
                f"score={score:.4f} "
                f"| total={rotation_time:.3f}s"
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
        # Select best candidate
        # --------------------------------------------------------------

        if not candidates:

            log(
                "  FINAL → "
                "No valid candidate."
            )

            final_results.append(
                {
                    "region": index,
                    "rotation": None,
                    "text": "",
                    "score": 0.0,
                    "time": (
                        time.perf_counter()
                        - region_start
                    ),
                }
            )

            continue

        best = max(
            candidates,
            key=lambda item: item[
                "score"
            ],
        )

        region_time = (
            time.perf_counter()
            - region_start
        )

        log(
            "  BEST → "
            f"rotation={best['rotation']}°, "
            f"score={best['score']:.4f}, "
            f"text={best['text']!r}"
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
                "text": best["text"],
                "score": best["score"],
                "time": region_time,
            }
        )

    # ------------------------------------------------------------------
    # STEP 5 - Final results
    # ------------------------------------------------------------------

    log(
        "STEP 5/5 - Preparing final results..."
    )

    print()

    print("=" * 80)
    print(
        "FINAL RESULTS"
    )
    print("=" * 80)

    for item in final_results:

        rotation = item[
            "rotation"
        ]

        print(
            f"[{item['region']:02d}] "
            f"rotation="
            f"{str(rotation):>3}° "
            f"score="
            f"{item['score']:.4f} "
            f"time="
            f"{item['time']:.3f}s "
            f"text="
            f"{item['text']!r}"
        )

    # ------------------------------------------------------------------
    # Timing summary
    # ------------------------------------------------------------------

    total_time = (
        time.perf_counter()
        - program_start
    )

    average_rotation_time = (
        total_rotation_time
        / rotation_count
        if rotation_count > 0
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
        f"{load_time:.3f}s"
    )

    print(
        f"PP-OCRv6 initialization    : "
        f"{initial_ocr_time:.3f}s"
    )

    print(
        f"Initial OCR               : "
        f"{initial_ocr_time:.3f}s"
    )

    print(
        f"Total crop preparation    : "
        f"{total_crop_time:.3f}s"
    )

    print(
        f"Total rotation OCR        : "
        f"{total_rotation_time:.3f}s"
    )

    print(
        f"Rotation OCR count       : "
        f"{rotation_count}"
    )

    print(
        f"Average rotation time    : "
        f"{average_rotation_time:.3f}s"
    )

    print(
        f"TOTAL PROGRAM TIME       : "
        f"{total_time:.3f}s"
    )

    print()

    print("=" * 80)
    print(
        "OCR ORIENTATION TEST FINISHED"
    )
    print("=" * 80)

    if SAVE_DEBUG_CROPS:

        print(
            f"Debug crops saved to:"
        )

        print(
            f"{DEBUG_DIR}"
        )


if __name__ == "__main__":
    main()