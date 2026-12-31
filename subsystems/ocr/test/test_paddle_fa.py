
from pathlib import Path
from datetime import datetime
import time

from paddleocr import PaddleOCR


# ============================================================
# PATHS
# ============================================================

BASE_DIR = Path(__file__).resolve().parent.parent

IMAGE_PATH = BASE_DIR / "input" / "test.jpg"


# ============================================================
# LOGGER
# ============================================================

def log(message):
    now = datetime.now().strftime("%H:%M:%S.%f")[:-3]
    print(f"[{now}] [PADDLE-FA] {message}")


def elapsed(start):
    return time.perf_counter() - start


# ============================================================
# RESULT PARSER
# ============================================================

def extract_text(result):
    """
    Try to extract recognized text from PaddleOCR result.

    PaddleOCR 3.x result structure can vary slightly between
    versions, so this function is intentionally defensive.
    """

    texts = []
    scores = []

    try:
        for res in result:

            # New PaddleOCR result object
            if hasattr(res, "json"):
                data = res.json

                if callable(data):
                    data = data()

                if isinstance(data, str):
                    import json
                    data = json.loads(data)

            elif isinstance(res, dict):
                data = res

            else:
                continue

            if not isinstance(data, dict):
                continue

            # Typical structure:
            # {
            #   "res": {
            #       "rec_texts": [...],
            #       "rec_scores": [...]
            #   }
            # }

            inner = data.get("res", data)

            if not isinstance(inner, dict):
                continue

            rec_texts = inner.get("rec_texts", [])
            rec_scores = inner.get("rec_scores", [])

            if rec_texts:
                texts.extend(rec_texts)

            if rec_scores:
                scores.extend(rec_scores)

    except Exception as exc:
        log(f"WARNING: Could not parse result automatically: {exc}")

    return texts, scores


# ============================================================
# MAIN
# ============================================================

def main():

    total_start = time.perf_counter()

    print("=" * 80)
    print("PADDLEOCR PERSIAN OCR TEST")
    print("=" * 80)

    log(f"Base directory : {BASE_DIR}")
    log(f"Image          : {IMAGE_PATH}")
    log("Language       : fa")
    print()

    # --------------------------------------------------------
    # STEP 1 - CHECK PATHS
    # --------------------------------------------------------

    step_start = time.perf_counter()

    log("STEP 1/5 - Checking paths...")

    if not IMAGE_PATH.exists():
        log(f"ERROR: Image not found: {IMAGE_PATH}")
        print()
        print("=" * 80)
        print(f"TOTAL : {elapsed(total_start):.3f}s")
        print("=" * 80)
        return

    log(f"Image exists: {IMAGE_PATH}")
    log(f"Image size  : {IMAGE_PATH.stat().st_size / 1024:.2f} KB")

    log(f"Path checking completed in {elapsed(step_start):.3f}s")
    print()

    # --------------------------------------------------------
    # STEP 2 - INITIALIZE PADDLEOCR
    # --------------------------------------------------------

    step_start = time.perf_counter()

    log("STEP 2/5 - Initializing PaddleOCR...")
    log("Using Persian language: lang='fa'")
    log("Using PP-OCRv5 multilingual recognition")
    log("OneDNN/MKLDNN disabled")

    try:
        ocr = PaddleOCR(
            lang="fa",

            # Document-level processing disabled.
            # We only need normal OCR here.
            use_doc_orientation_classify=False,
            use_doc_unwarping=False,

            # Keep textline orientation disabled for this
            # first Persian OCR benchmark.
            use_textline_orientation=False,

            # Avoid the previous OneDNN/PIR issue.
            enable_mkldnn=False,
        )

    except Exception as exc:
        log(f"ERROR during PaddleOCR initialization: {exc}")

        print()
        print("=" * 80)
        print(f"TOTAL : {elapsed(total_start):.3f}s")
        print("=" * 80)

        raise

    log("PaddleOCR initialized successfully.")
    log(f"Initialization completed in {elapsed(step_start):.3f}s")
    print()

    # --------------------------------------------------------
    # STEP 3 - RUN OCR
    # --------------------------------------------------------

    step_start = time.perf_counter()

    log("STEP 3/5 - Running Persian OCR...")
    log(f"Input image: {IMAGE_PATH}")

    try:
        result = ocr.predict(
            str(IMAGE_PATH)
        )

    except Exception as exc:
        log(f"ERROR during OCR inference: {exc}")

        print()
        print("=" * 80)
        print(f"TOTAL : {elapsed(total_start):.3f}s")
        print("=" * 80)

        raise

    ocr_time = elapsed(step_start)

    log("OCR completed successfully.")
    log(f"OCR inference completed in {ocr_time:.3f}s")
    print()

    # --------------------------------------------------------
    # STEP 4 - PRINT RAW RESULT
    # --------------------------------------------------------

    step_start = time.perf_counter()

    log("STEP 4/5 - Processing OCR result...")

    print("=" * 80)
    print("PADDLEOCR RAW RESULT")
    print("=" * 80)

    print()

    try:
        for i, item in enumerate(result, start=1):
            print(f"--- Result #{i} ---")
            print(item)
            print()

    except Exception:
        print(result)

    # --------------------------------------------------------
    # EXTRACT TEXT
    # --------------------------------------------------------

    texts, scores = extract_text(result)

    print("-" * 80)
    print("EXTRACTED PERSIAN TEXT")
    print("-" * 80)

    if texts:

        valid_count = 0

        for i, text in enumerate(texts):

            if text is None:
                continue

            text = str(text).strip()

            if not text:
                continue

            valid_count += 1

            if i < len(scores):
                try:
                    score = float(scores[i])
                    print(
                        f"[{valid_count:02d}] "
                        f"{text} "
                        f"(confidence={score:.4f})"
                    )
                except Exception:
                    print(f"[{valid_count:02d}] {text}")
            else:
                print(f"[{valid_count:02d}] {text}")

        if valid_count == 0:
            print("No readable text found.")

    else:
        print("No text extracted.")

    result_processing_time = elapsed(step_start)

    log(
        f"Result processing completed in "
        f"{result_processing_time:.3f}s"
    )

    print()

    # --------------------------------------------------------
    # STEP 5 - SUMMARY
    # --------------------------------------------------------

    log("STEP 5/5 - Creating timing summary...")

    total_time = elapsed(total_start)

    print("=" * 80)
    print("TIMING SUMMARY")
    print("=" * 80)

    print(
        f"Path checking       : "
        f"{'N/A' if False else 'see above'}"
    )

    print(
        f"PaddleOCR init      : "
        f"{elapsed(step_start):.3f}s"
    )

    print(
        f"OCR inference       : "
        f"{ocr_time:.3f}s"
    )

    print(
        f"Result processing   : "
        f"{result_processing_time:.3f}s"
    )

    print(
        f"TOTAL               : "
        f"{total_time:.3f}s"
    )

    print("=" * 80)
    print("PADDLEOCR PERSIAN OCR TEST FINISHED")
    print("=" * 80)


# ============================================================
# ENTRY POINT
# ============================================================

if __name__ == "__main__":
    main()
