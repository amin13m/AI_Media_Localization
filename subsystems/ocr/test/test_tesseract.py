
import os
import time
from pathlib import Path

# ==============================================================
# ENVIRONMENT
# ==============================================================

os.environ["FLAGS_use_onednn"] = "0"

import cv2
import numpy as np
import pytesseract

from pytesseract import Output
from paddleocr import PaddleOCR


# ==============================================================
# PATHS
# ==============================================================

BASE_DIR = Path(__file__).resolve().parent.parent

MODEL_DIR = BASE_DIR / "models"

TESSERACT_DIR = MODEL_DIR / "tesseract_fa"
TESSERACT_EXE = TESSERACT_DIR / "tesseract.exe"

TESSDATA_DIR = TESSERACT_DIR / "tessdata"
PERSIAN_MODEL = TESSDATA_DIR / "fas.traineddata"

INPUT_IMAGE = BASE_DIR / "input" / "test.jpg"

DEBUG_DIR = BASE_DIR / "output" / "ocr_orientation_debug"


# ==============================================================
# CONFIGURATION
# ==============================================================

ROTATIONS = [0, 90, 180, 270]

CROP_PADDING = 20

SAVE_DEBUG_CROPS = True

# Do not put --tessdata-dir here.
# TESSDATA_PREFIX is configured before Tesseract is invoked.
TESSERACT_CONFIG = "--oem 1 --psm 7"


# ==============================================================
# TIMING / LOGGING
# ==============================================================

PROGRAM_START = time.perf_counter()


def elapsed():
    return time.perf_counter() - PROGRAM_START


def log(message):
    print(f"[{elapsed():8.2f}s] [OCR] {message}", flush=True)


# ==============================================================
# TESSERACT INITIALIZATION
# ==============================================================

def initialize_tesseract():
    """
    Configure Tesseract and verify Persian OCR before
    initializing the slower PaddleOCR detector.
    """

    log("Checking Tesseract paths...")

    if not TESSERACT_EXE.is_file():
        raise FileNotFoundError(
            f"Tesseract executable not found:\n{TESSERACT_EXE}"
        )

    if not TESSDATA_DIR.is_dir():
        raise FileNotFoundError(
            f"Tessdata directory not found:\n{TESSDATA_DIR}"
        )

    if not PERSIAN_MODEL.is_file():
        raise FileNotFoundError(
            f"Persian model not found:\n{PERSIAN_MODEL}"
        )

    # Use the exact executable installed inside the project.
    pytesseract.pytesseract.tesseract_cmd = str(TESSERACT_EXE)

    # Tesseract must locate fas.traineddata in this directory.
    os.environ["TESSDATA_PREFIX"] = str(TESSDATA_DIR)

    log(f"Executable: {TESSERACT_EXE}")
    log(f"Tessdata: {TESSDATA_DIR}")
    log(f"Persian model exists: {PERSIAN_MODEL.is_file()}")

    # Check the executable.
    version = pytesseract.get_tesseract_version()
    log(f"Tesseract version: {version}")

    # Check languages using the configured environment.
    languages = pytesseract.get_languages()

    log(f"Available languages: {languages}")

    if "fas" not in languages:
        raise RuntimeError(
            "Tesseract cannot find the Persian language model 'fas'. "
            f"Available languages: {languages}"
        )

    # Run a real OCR test before the expensive detector initialization.
    test_image_path = DEBUG_DIR / "region_00_base.jpg"

    if not test_image_path.is_file():
        # A previously saved crop is optional. If it does not exist,
        # create a small test image to check that the model loads.
        test_image = np.full(
            (100, 300),
            255,
            dtype=np.uint8,
        )
    else:
        test_image = cv2.imread(
            str(test_image_path),
            cv2.IMREAD_GRAYSCALE,
        )

        if test_image is None:
            raise RuntimeError(
                f"Could not read test crop: {test_image_path}"
            )

    try:
        pytesseract.image_to_string(
            test_image,
            lang="fas",
            config=TESSERACT_CONFIG,
        )

    except Exception as exc:
        raise RuntimeError(
            "Tesseract failed its Persian OCR initialization test. "
            "The main image will not be processed."
        ) from exc

    log("Tesseract Persian OCR initialization successful.")


# ==============================================================
# IMAGE UTILITIES
# ==============================================================

def rotate_image(image, angle):
    """Rotate an image clockwise."""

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

    raise ValueError(f"Unsupported rotation: {angle}")


def order_points(points):
    """Order four points as top-left, top-right, bottom-right, bottom-left."""

    points = np.asarray(points, dtype=np.float32)

    if points.shape != (4, 2):
        raise ValueError(
            f"Expected polygon shape (4, 2), got {points.shape}"
        )

    sums = points.sum(axis=1)
    differences = points[:, 1] - points[:, 0]

    top_left = points[np.argmin(sums)]
    bottom_right = points[np.argmax(sums)]

    top_right = points[np.argmin(differences)]
    bottom_left = points[np.argmax(differences)]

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
    """Correct the perspective of a detected text region."""

    points = order_points(polygon)

    top_left, top_right, bottom_right, bottom_left = points

    width = max(
        1,
        int(
            max(
                np.linalg.norm(top_right - top_left),
                np.linalg.norm(bottom_right - bottom_left),
            )
        ),
    )

    height = max(
        1,
        int(
            max(
                np.linalg.norm(bottom_left - top_left),
                np.linalg.norm(bottom_right - top_right),
            )
        ),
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

    return cv2.warpPerspective(
        image,
        matrix,
        (width, height),
        flags=cv2.INTER_CUBIC,
        borderMode=cv2.BORDER_REPLICATE,
    )


def add_padding(image, padding):
    """Add a white border to the image."""

    if image.ndim == 2:
        border_value = 255
    else:
        border_value = (255, 255, 255)

    return cv2.copyMakeBorder(
        image,
        padding,
        padding,
        padding,
        padding,
        cv2.BORDER_CONSTANT,
        value=border_value,
    )


# ==============================================================
# TESSERACT RECOGNITION
# ==============================================================

def run_tesseract(image):
    """
    Recognize Persian text in one crop.

    Returns:
        {
            "text": str,
            "score": float
        }

    Returns None when no usable text is found.
    """

    if image is None or image.size == 0:
        return None

    try:
        if image.ndim == 3:
            gray = cv2.cvtColor(
                image,
                cv2.COLOR_BGR2GRAY,
            )
        else:
            gray = image.copy()

        # Enlarge small text regions.
        height, width = gray.shape[:2]

        if height < 50:
            scale = max(
                2,
                int(np.ceil(60 / max(height, 1))),
            )

            gray = cv2.resize(
                gray,
                (width * scale, height * scale),
                interpolation=cv2.INTER_CUBIC,
            )

        data = pytesseract.image_to_data(
            gray,
            lang="fas",
            config=TESSERACT_CONFIG,
            output_type=Output.DICT,
        )

        words = []
        confidences = []

        for text, confidence in zip(
            data["text"],
            data["conf"],
        ):
            text = str(text).strip()

            if not text:
                continue

            try:
                confidence = float(confidence)
            except (TypeError, ValueError):
                continue

            if confidence < 0:
                continue

            words.append(text)
            confidences.append(confidence)

        recognized_text = " ".join(words).strip()

        if not recognized_text:
            return None

        average_confidence = (
            sum(confidences) / len(confidences)
            if confidences
            else 0.0
        )

        return {
            "text": recognized_text,
            "score": average_confidence,
        }

    except Exception as exc:
        log(
            f"Tesseract error: {type(exc).__name__}: {exc}"
        )

        return None


# ==============================================================
# MAIN
# ==============================================================

def main():

    print("=" * 80)
    print("PP-OCRv6 DETECTION + TESSERACT PERSIAN RECOGNITION")
    print("=" * 80)

    print(f"Image: {INPUT_IMAGE}")
    print(f"Tesseract: {TESSERACT_EXE}")
    print(f"Persian model: {PERSIAN_MODEL}")
    print(f"Rotations: {ROTATIONS}")
    print()

    # ----------------------------------------------------------
    # STEP 1: Check paths and Tesseract
    # ----------------------------------------------------------

    log("STEP 1/6 - Checking paths and Tesseract...")

    if not INPUT_IMAGE.is_file():
        print(f"[ERROR] Input image not found: {INPUT_IMAGE}")
        return

    if SAVE_DEBUG_CROPS:
        DEBUG_DIR.mkdir(
            parents=True,
            exist_ok=True,
        )

    try:
        initialize_tesseract()

    except Exception as exc:
        print()
        print("[ERROR] Tesseract initialization failed.")
        print(f"{type(exc).__name__}: {exc}")

        if exc.__cause__ is not None:
            print("Underlying error:")
            print(repr(exc.__cause__))

        return

    print()

    # ----------------------------------------------------------
    # STEP 2: Load image
    # ----------------------------------------------------------

    log("STEP 2/6 - Loading image...")

    start = time.perf_counter()

    image = cv2.imread(str(INPUT_IMAGE))

    image_time = time.perf_counter() - start

    if image is None:
        print(f"[ERROR] Could not read image: {INPUT_IMAGE}")
        return

    image_height, image_width = image.shape[:2]

    log(f"Image size: {image_width} x {image_height}")
    log(f"Image loading time: {image_time:.3f}s")
    print()

    # ----------------------------------------------------------
    # STEP 3: Initialize PP-OCRv6 detector
    # ----------------------------------------------------------

    log("STEP 3/6 - Initializing PP-OCRv6 detector...")

    detector_start = time.perf_counter()

    try:
        ocr = PaddleOCR(
            text_detection_model_dir=str(
                MODEL_DIR / "ppocrv6_det"
            ),
            use_doc_orientation_classify=False,
            use_doc_unwarping=False,
            use_textline_orientation=False,
            enable_mkldnn=False,
        )

    except Exception as exc:
        print("[ERROR] Could not initialize PP-OCRv6:")
        print(f"{type(exc).__name__}: {exc}")
        return

    detector_init_time = (
        time.perf_counter() - detector_start
    )

    log(f"Detector initialization: {detector_init_time:.3f}s")
    print()

    # ----------------------------------------------------------
    # STEP 4: Detect text regions
    # ----------------------------------------------------------

    log("STEP 4/6 - Detecting text regions...")

    detection_start = time.perf_counter()

    try:
        detection_results = ocr.predict(
            str(INPUT_IMAGE)
        )

    except Exception as exc:
        print("[ERROR] Text detection failed:")
        print(f"{type(exc).__name__}: {exc}")
        return

    detection_time = time.perf_counter() - detection_start

    if not detection_results:
        log("No detection results.")
        return

    first_result = detection_results[0]

    if not hasattr(first_result, "json"):
        print("[ERROR] Unexpected PaddleOCR result format.")
        print(first_result)
        return

    result_json = first_result.json

    if "res" not in result_json:
        print("[ERROR] Missing 'res' in PaddleOCR output.")
        print(result_json)
        return

    result_data = result_json["res"]

    polygons = result_data.get("dt_polys", [])
    detection_scores = result_data.get("dt_scores", [])

    log(f"Detection time: {detection_time:.3f}s")
    log(f"Detected regions: {len(polygons)}")

    if len(polygons) == 0:
        log("No text regions detected.")
        return

    print()

    # ----------------------------------------------------------
    # STEP 5: Recognize every crop at four angles
    # ----------------------------------------------------------

    log("STEP 5/6 - Running multi-angle recognition...")

    final_results = []

    total_crop_time = 0.0
    total_recognition_time = 0.0
    recognition_count = 0

    for index, polygon in enumerate(polygons):

        region_start = time.perf_counter()

        print("-" * 80)
        log(f"TEXT REGION [{index:02d}]")

        polygon = np.asarray(
            polygon,
            dtype=np.float32,
        )

        log(f"Polygon: {polygon.astype(int).tolist()}")

        if index < len(detection_scores):
            try:
                log(
                    f"Detection score: "
                    f"{float(detection_scores[index]):.4f}"
                )
            except (TypeError, ValueError):
                pass

        # Create the perspective-corrected crop.
        crop_start = time.perf_counter()

        try:
            crop = perspective_crop(
                image,
                polygon,
            )

            if crop is None or crop.size == 0:
                log("Empty crop; skipping region.")

                final_results.append(
                    {
                        "region": index,
                        "rotation": None,
                        "text": "",
                        "score": 0.0,
                        "time": time.perf_counter() - region_start,
                    }
                )
                continue

            crop = add_padding(
                crop,
                CROP_PADDING,
            )

        except Exception as exc:
            log(f"Crop error: {type(exc).__name__}: {exc}")

            final_results.append(
                {
                    "region": index,
                    "rotation": None,
                    "text": "",
                    "score": 0.0,
                    "time": time.perf_counter() - region_start,
                }
            )
            continue

        crop_time = time.perf_counter() - crop_start
        total_crop_time += crop_time

        log(
            f"Crop size: {crop.shape[1]} x {crop.shape[0]}"
        )
        log(f"Crop preparation time: {crop_time:.3f}s")

        if SAVE_DEBUG_CROPS:
            base_path = DEBUG_DIR / f"region_{index:02d}_base.jpg"

            if not cv2.imwrite(str(base_path), crop):
                log(f"WARNING: Failed to save {base_path}")

        candidates = []

        for rotation in ROTATIONS:

            log(f"Testing rotation {rotation} degrees...")

            rotated = rotate_image(
                crop,
                rotation,
            )

            if SAVE_DEBUG_CROPS:
                rotation_path = (
                    DEBUG_DIR
                    / f"region_{index:02d}_rot_{rotation:03d}.jpg"
                )

                cv2.imwrite(
                    str(rotation_path),
                    rotated,
                )

            recognition_start = time.perf_counter()

            candidate = run_tesseract(rotated)

            recognition_time = (
                time.perf_counter() - recognition_start
            )

            total_recognition_time += recognition_time
            recognition_count += 1

            if candidate is None:
                log(
                    f"  No text returned "
                    f"({recognition_time:.3f}s)"
                )
                continue

            log(
                f"  Text: {candidate['text']!r}; "
                f"confidence={candidate['score']:.2f}; "
                f"time={recognition_time:.3f}s"
            )

            candidates.append(
                {
                    "rotation": rotation,
                    "text": candidate["text"],
                    "score": candidate["score"],
                    "time": recognition_time,
                }
            )

        region_time = time.perf_counter() - region_start

        if not candidates:
            log("BEST: No valid candidate.")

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
            key=lambda item: item["score"],
        )

        log(
            f"BEST: rotation={best['rotation']} degrees; "
            f"confidence={best['score']:.2f}; "
            f"text={best['text']!r}"
        )

        final_results.append(
            {
                "region": index,
                "rotation": best["rotation"],
                "text": best["text"],
                "score": best["score"],
                "time": region_time,
            }
        )

    # ----------------------------------------------------------
    # STEP 6: Print results and timing
    # ----------------------------------------------------------

    log("STEP 6/6 - Preparing final results...")

    print()
    print("=" * 80)
    print("FINAL TESSERACT PERSIAN RESULTS")
    print("=" * 80)

    for item in final_results:
        print(
            f"[{item['region']:02d}] "
            f"rotation={str(item['rotation']):>3} "
            f"confidence={item['score']:.2f} "
            f"time={item['time']:.3f}s "
            f"text={item['text']!r}"
        )

    total_program_time = time.perf_counter() - PROGRAM_START

    average_recognition_time = (
        total_recognition_time / recognition_count
        if recognition_count
        else 0.0
    )

    print()
    print("=" * 80)
    print("TIMING SUMMARY")
    print("=" * 80)

    print(f"Image loading: {image_time:.3f}s")
    print(f"Detector initialization: {detector_init_time:.3f}s")
    print(f"Text detection: {detection_time:.3f}s")
    print(f"Crop preparation: {total_crop_time:.3f}s")
    print(f"Tesseract recognition: {total_recognition_time:.3f}s")
    print(f"Recognition calls: {recognition_count}")
    print(f"Average recognition call: {average_recognition_time:.3f}s")
    print(f"Total program time: {total_program_time:.3f}s")

    print()
    print("=" * 80)
    print("PP-OCRv6 + TESSERACT PERSIAN FINISHED")
    print("=" * 80)

    if SAVE_DEBUG_CROPS:
        print(f"Debug crops: {DEBUG_DIR}")


# ==============================================================
# ENTRY POINT
# ==============================================================

if __name__ == "__main__":
    main()

