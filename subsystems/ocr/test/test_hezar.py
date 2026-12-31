from pathlib import Path
from time import perf_counter

from hezar.models import Model


BASE_DIR = Path(__file__).resolve().parent.parent
MODEL_DIR = BASE_DIR / "models" / "hezar_crnn_fa"
INPUT_DIR = BASE_DIR / "input"


def log(message):
    print(f"[HEZAR] {message}")


def format_time(seconds):
    return f"{seconds:.3f}s"


def main():

    total_start = perf_counter()

    print("=" * 80)
    print("HEZAR PERSIAN OCR TEST")
    print("=" * 80)

    # ================================================================
    # STEP 1 - PATH CHECK
    # ================================================================

    step_start = perf_counter()

    image_path = INPUT_DIR / "test2.jpg"

    log("STEP 1/4 - Checking paths...")
    log(f"Model : {MODEL_DIR}")
    log(f"Image : {image_path}")

    if not image_path.exists():
        print(f"ERROR: Image not found: {image_path}")
        return

    if not MODEL_DIR.exists():
        print(f"ERROR: Model directory not found: {MODEL_DIR}")
        return

    path_time = perf_counter() - step_start

    log("Paths OK.")
    log(f"Path check completed in {format_time(path_time)}")
    print()

    # ================================================================
    # STEP 2 - MODEL LOAD
    # ================================================================

    step_start = perf_counter()

    log("STEP 2/4 - Loading Hezar Persian OCR model...")
    log("Calling Model.load()...")

    model = Model.load(str(MODEL_DIR))

    model_load_time = perf_counter() - step_start

    log("Model loaded successfully.")
    log(
        f"Model loading completed in "
        f"{format_time(model_load_time)}"
    )
    print()

    # ================================================================
    # STEP 3 - OCR
    # ================================================================

    step_start = perf_counter()

    log("STEP 3/4 - Running Persian OCR...")
    log(f"Input: {image_path}")

    result = model.predict([str(image_path)])

    ocr_time = perf_counter() - step_start

    log("OCR completed successfully.")
    log(
        f"OCR inference completed in "
        f"{format_time(ocr_time)}"
    )
    print()

    # ================================================================
    # STEP 4 - RESULT
    # ================================================================

    step_start = perf_counter()

    print("=" * 80)
    print("HEZAR RESULT")
    print("=" * 80)

    print()
    print("Raw result:")
    print(result)
    print()

    print("-" * 80)
    print("EXTRACTED TEXT")
    print("-" * 80)

    found_text = False

    if isinstance(result, list):

        for index, item in enumerate(result):

            if isinstance(item, dict):

                text = item.get("text")

                if text is not None:

                    found_text = True

                    print(
                        f"[{index:02d}] "
                        f"{text!r}"
                    )

    if not found_text:
        print("No text field found.")

    result_time = perf_counter() - step_start

    log(
        f"Result processing completed in "
        f"{format_time(result_time)}"
    )

    # ================================================================
    # TIMING SUMMARY
    # ================================================================

    total_time = perf_counter() - total_start

    print()
    print("=" * 80)
    print("TIMING SUMMARY")
    print("=" * 80)

    print(
        f"Path checking     : "
        f"{format_time(path_time)}"
    )

    print(
        f"Model loading     : "
        f"{format_time(model_load_time)}"
    )

    print(
        f"OCR inference     : "
        f"{format_time(ocr_time)}"
    )

    print(
        f"Result processing : "
        f"{format_time(result_time)}"
    )

    print(
        f"TOTAL             : "
        f"{format_time(total_time)}"
    )

    print("=" * 80)
    print("HEZAR TEST FINISHED")
    print("=" * 80)


if __name__ == "__main__":
    main()