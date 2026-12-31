from pathlib import Path

# ==============================================================
# PATHS
# ==============================================================

BASE_DIR = Path(__file__).resolve().parent
MODEL_DIR = BASE_DIR / "models"
INPUT_IMAGE = BASE_DIR / "input" / "test.jpg"

OUTPUT_DIR = BASE_DIR / "output"
DEBUG_DIR = OUTPUT_DIR / "ocr_orientation_debug"
ENGINES_DIR = BASE_DIR / "engines"

OUTPUT_JSON = OUTPUT_DIR / "ocr_results.json"
OUTPUT_TEXT = OUTPUT_DIR / "ocr_results.txt"
LOG_FILE = OUTPUT_DIR / "main.log"

# ==============================================================
# MODEL PATHS
# ==============================================================

PPOCR_DET_DIR = MODEL_DIR / "ppocrv6_det"
PPOCR_REC_DIR = MODEL_DIR / "ppocrv6_rec"
PPOCR_TEXTLINE_ORI_DIR = MODEL_DIR / "ppocrv6_textline_ori"

TESSERACT_DIR = MODEL_DIR / "tesseract_fa"
TESSERACT_EXE = TESSERACT_DIR / "tesseract.exe"
TESSDATA_DIR = TESSERACT_DIR / "tessdata"

# ==============================================================
# OCR CONFIGURATION
# ==============================================================

ROTATIONS = [0, 90, 180, 270]

# Both engines are tested for each crop at every configured angle:
# English -> PP-OCRv6; Persian -> Tesseract.
ENGLISH_LANGUAGE_LABEL = "eng"
PERSIAN_LANGUAGE_LABEL = "fas"

PPOCR_USE_TEXTLINE_ORIENTATION = True
PPOCR_USE_DOC_ORIENTATION = False
PPOCR_USE_DOC_UNWARPING = False
PPOCR_ENABLE_MKLDNN = False

TESSERACT_OEM = 1
TESSERACT_PSM = 7
TESSERACT_TIMEOUT_SECONDS = 20

MIN_CONFIDENCE = 0.0
CROP_PADDING = 20

# Reuse saved base crops and skip detection if any are present.
REUSE_EXISTING_DEBUG_CROPS = True
DEBUG_CROP_GLOB = "region_*"
SUPPORTED_IMAGE_EXTENSIONS = {
    ".png", ".jpg", ".jpeg", ".bmp", ".tif", ".tiff", ".webp"
}

SAVE_DEBUG_CROPS = True
SAVE_ROTATION_IMAGES = True

# ==============================================================
# LOGGING
# ==============================================================

LOG_LEVEL = "INFO"
