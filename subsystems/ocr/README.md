# OCR subsystem (`image_tagging`)

Multilingual OCR project copied unmodified from the development workspace (upstream
`image_tagging`). It performs text-field detection and runs two recognition engines per crop:
PP-OCRv6 for English and Tesseract for Persian, across configured rotations
(`ROTATIONS = [0, 90, 180, 270]` by default).

## Files

| Path | Purpose |
|---|---|
| `main.py` | CLI/in-process entry (`main() -> int`): loads an image, detects text regions, rotates crops, runs PP-OCRv6 + Tesseract, writes JSON/TXT/debug outputs |
| `config.py` | Paths, model asset locations, rotations, engine options, logging configuration |
| `engines/` | `ppocr_engine.py`, `paddle_detector.py`, `paddle_english_engine.py`, `tesseract_engine.py` |
| `test/` | Original developer experiment scripts (preserved for reference; not used by the engine or its test suite) |

## Required assets and dependencies (not committed)

- Python: `opencv-python` (`cv2`), `paddleocr` (with PaddlePaddle), `numpy`.
- Model assets referenced in `config.py`:
  - `models/ppocrv6_det/`, `models/ppocrv6_rec/`, `models/ppocrv6_textline_ori/`
  - `models/tesseract_fa/` with `tesseract.exe` and `tessdata/` (bundled Persian Tesseract)
- The upstream project had a local virtual environment (`.venv/ppocr`) and sample images
  (`input/`); neither is committed.

Without these, `OcrAdapter` preflight reports `OCR_DEPENDENCY_MISSING` (Python modules) or
`OCR_ASSETS_MISSING` (model assets) without installing or downloading anything.

Side effects relevant to embedders: `main.setup_logging()` clears root logger handlers;
outputs are written to the paths configured on the top-level `config` module. The engine's
`OcrAdapter` snapshots/restores `config` attributes and root logging handlers around each
call and redirects `INPUT_IMAGE`, `OUTPUT_DIR`, `DEBUG_DIR`, `OUTPUT_JSON`, `OUTPUT_TEXT`
and `LOG_FILE` to engine-owned per-image folders. Verified details are in
[../../docs/API_CONTRACTS.md](../../docs/API_CONTRACTS.md).
