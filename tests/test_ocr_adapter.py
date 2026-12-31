"""Tests for the OCR adapter (``image_tagging``).

The OCR project has a single entry point (``main.main()`` driven by attributes
of its top-level ``config`` module).  The adapter is tested with an injected
module bundle that follows the same contract: it reads the overridden
``config`` attributes, writes the verified ``ocr_results.json`` schema,
clears the root logger like the real project and returns 0/1.
"""
from __future__ import annotations

import importlib.util
import json
import logging
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace

from tests.helpers import IMAGE_TAGGING_DIR, write_text

from engine.adapters.ocr_adapter import OcrAdapter
from engine.core.exceptions import OcrDependencyError, OcrError, OcrExecutionError, OcrOutputError
from engine.utils.files import read_json

VALID_PAYLOAD = {
    "generated_at": "2026-01-01T00:00:00+00:00",
    "input_image": "will-be-overwritten-by-state",
    "english_engine": "PP-OCRv6",
    "persian_engine": "Tesseract",
    "rotations": [0, 90, 180, 270],
    "fields": [
        {
            "field_id": "region_00_base",
            "image_path": "region_00_base.jpg",
            "bbox": [[0, 0], [10, 0], [10, 5], [0, 5]],
            "source": "det",
            "attempts": [
                {"text": "Hello", "score": 0.95, "language": "eng", "engine": "ppocrv6", "rotation": 0, "time": 0.1},
                {"text": "Hello", "score": 0.95, "language": "eng", "engine": "ppocrv6", "rotation": 0, "time": 0.2},
            ],
            "best_result": {
                "text": "Hello world", "score": 0.97, "language": "eng", "engine": "ppocrv6",
                "rotation": 0, "error": None,
            },
        },
        {
            "field_id": "region_01_base",
            "image_path": "region_01_base.jpg",
            "bbox": None,
            "source": "det",
            "attempts": [],
            "best_result": {"text": "", "score": 0.0, "language": "fas", "engine": "tesseract", "rotation": None, "error": "empty"},
        },
    ],
}


def make_fake_ocr(state: dict):
    calls: list[dict] = state.setdefault("calls", [])
    config = SimpleNamespace(
        INPUT_IMAGE="ORIGINAL_INPUT",
        OUTPUT_DIR="ORIGINAL_OUTPUT",
        DEBUG_DIR="ORIGINAL_DEBUG",
        OUTPUT_JSON="ORIGINAL_JSON",
        OUTPUT_TEXT="ORIGINAL_TEXT",
        LOG_FILE="ORIGINAL_LOG",
        ROTATIONS=[0, 90, 180, 270],
        REUSE_EXISTING_DEBUG_CROPS=True,
        PPOCR_DET_DIR="DET",
        TESSERACT_EXE="EXE",
    )

    def main() -> int:
        calls.append(
            {
                "INPUT_IMAGE": config.INPUT_IMAGE,
                "OUTPUT_DIR": config.OUTPUT_DIR,
                "DEBUG_DIR": config.DEBUG_DIR,
                "OUTPUT_JSON": config.OUTPUT_JSON,
                "OUTPUT_TEXT": config.OUTPUT_TEXT,
                "LOG_FILE": config.LOG_FILE,
                "ROTATIONS": list(config.ROTATIONS),
                "REUSE_EXISTING_DEBUG_CROPS": config.REUSE_EXISTING_DEBUG_CROPS,
            }
        )
        # Mirror the real project's setup_logging(): it clears root handlers.
        root = logging.getLogger()
        for handler in list(root.handlers):
            root.removeHandler(handler)
        installed = logging.NullHandler()
        root.addHandler(installed)
        state["installed_handler"] = installed

        output_dir = Path(config.OUTPUT_DIR)
        output_dir.mkdir(parents=True, exist_ok=True)
        Path(config.LOG_FILE).write_text("INFO fake ocr log\n", encoding="utf-8")
        exit_code = int(state.get("exit_code", 0))
        if exit_code != 0:
            Path(config.LOG_FILE).write_text(
                "INFO starting\nERROR: fake engine crashed\nTraceback (most recent call last):\nRuntimeError: boom\n",
                encoding="utf-8",
            )
            return exit_code
        if state.get("skip_json"):
            return 0
        payload = json.loads(json.dumps(state.get("payload", VALID_PAYLOAD)))
        payload["input_image"] = str(config.INPUT_IMAGE)
        Path(config.OUTPUT_JSON).write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
        if not state.get("skip_text"):
            Path(config.OUTPUT_TEXT).write_text("Hello world\n", encoding="utf-8")
        return 0

    return SimpleNamespace(main=SimpleNamespace(main=main), config=config)


class OcrAdapterTests(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.root = Path(self._tmp.name)
        self.image = self.root / "frames" / "page1.jpg"
        self.image.parent.mkdir(parents=True)
        self.image.write_bytes(b"\xff\xd8fake-image-bytes")
        self.out_dir = self.root / "outputs" / "course" / "ocr" / "images" / "frames__page1"
        self.state = {}
        self.modules = make_fake_ocr(self.state)
        self.adapter = OcrAdapter(IMAGE_TAGGING_DIR, modules=self.modules)

    def tearDown(self):
        self._tmp.cleanup()

    def test_extract_parses_project_output_and_restores_config_and_root_logging(self):
        root_logger = logging.getLogger()
        saved_handlers = list(root_logger.handlers)
        ours = logging.NullHandler()
        root_logger.addHandler(ours)
        try:
            result = self.adapter.extract(self.image, self.out_dir)
            self.assertEqual(list(root_logger.handlers), saved_handlers + [ours])

            # config attributes are overridden only for the duration of the call
            cfg = self.modules.config
            self.assertEqual(cfg.INPUT_IMAGE, "ORIGINAL_INPUT")
            self.assertEqual(cfg.OUTPUT_DIR, "ORIGINAL_OUTPUT")
            self.assertEqual(cfg.DEBUG_DIR, "ORIGINAL_DEBUG")
            self.assertEqual(cfg.OUTPUT_JSON, "ORIGINAL_JSON")
            self.assertEqual(cfg.OUTPUT_TEXT, "ORIGINAL_TEXT")
            self.assertEqual(cfg.LOG_FILE, "ORIGINAL_LOG")
            self.assertEqual(cfg.ROTATIONS, [0, 90, 180, 270])
            self.assertIs(cfg.REUSE_EXISTING_DEBUG_CROPS, True)
        finally:
            if ours in root_logger.handlers:
                root_logger.removeHandler(ours)

        call = self.state["calls"][0]
        self.assertEqual(call["INPUT_IMAGE"], self.image.resolve())
        self.assertEqual(call["OUTPUT_DIR"], self.out_dir.resolve())
        self.assertEqual(call["DEBUG_DIR"], self.out_dir.resolve() / "debug")
        self.assertEqual(call["OUTPUT_JSON"], self.out_dir.resolve() / "ocr_results.json")
        self.assertEqual(call["OUTPUT_TEXT"], self.out_dir.resolve() / "ocr_results.txt")
        self.assertEqual(call["LOG_FILE"], self.out_dir.resolve() / "main.log")
        self.assertEqual(call["ROTATIONS"], [0, 90, 180, 270])

        self.assertEqual(result.status, "completed")
        self.assertEqual(result.image, str(self.image.resolve()))
        self.assertEqual(result.stem, "page1")
        self.assertEqual(result.output_dir, str(self.out_dir.resolve()))
        self.assertEqual(result.result_json, str((self.out_dir / "ocr_results.json").resolve()))
        self.assertEqual(result.result_text, str((self.out_dir / "ocr_results.txt").resolve()))
        self.assertEqual(result.log_file, str((self.out_dir / "main.log").resolve()))
        self.assertEqual(result.generated_at, "2026-01-01T00:00:00+00:00")
        self.assertEqual(result.rotations, [0, 90, 180, 270])
        self.assertEqual(len(result.image_sha256), 64)
        self.assertEqual(len(result.fields), 2)
        first, second = result.fields
        self.assertEqual(first.field_id, "region_00_base")
        self.assertEqual(first.text, "Hello world")
        self.assertEqual(first.score, 0.97)
        self.assertEqual(first.language, "eng")
        self.assertEqual(first.engine, "ppocrv6")
        self.assertEqual(first.rotation, 0)
        self.assertEqual(first.attempts, 2)
        self.assertEqual(first.bbox, [[0, 0], [10, 0], [10, 5], [0, 5]])
        self.assertEqual(first.source, "det")
        self.assertIsNone(first.error)
        self.assertEqual(second.text, "")
        self.assertIsNone(second.rotation)
        self.assertEqual(second.error, "empty")
        self.assertEqual(result.non_empty_fields, 1)
        self.assertEqual(result.payload["english_engine"], "PP-OCRv6")

        meta = read_json(self.out_dir / "ocr_engine_meta.json")
        self.assertEqual(meta["image_sha256"], result.image_sha256)
        self.assertEqual(meta["input_image"], str(self.image.resolve()))

    def test_optional_overrides_are_passed_to_project_config(self):
        adapter = OcrAdapter(IMAGE_TAGGING_DIR, rotations=[0, 180], reuse_existing_crops=False, modules=self.modules)
        adapter.extract(self.image, self.out_dir)
        call = self.state["calls"][0]
        self.assertEqual(call["ROTATIONS"], [0, 180])
        self.assertIs(call["REUSE_EXISTING_DEBUG_CROPS"], False)

        adapter.extract(self.image, self.out_dir, force=True)
        self.assertEqual(self.state["calls"][1]["ROTATIONS"], [0, 180])

    def test_existing_result_is_reused_for_same_image_and_regenerated_on_force_or_change(self):
        first = self.adapter.extract(self.image, self.out_dir)
        self.assertEqual(len(self.state["calls"]), 1)

        second = self.adapter.extract(self.image, self.out_dir, reuse_existing=True)
        self.assertEqual(len(self.state["calls"]), 1, "valid stored result must be reused without running OCR")
        self.assertEqual(second.fields, first.fields)
        self.assertEqual(second.image_sha256, first.image_sha256)

        self.adapter.extract(self.image, self.out_dir, reuse_existing=True, force=True)
        self.assertEqual(len(self.state["calls"]), 2)

        self.image.write_bytes(b"\xff\xd8different-image-bytes")
        third = self.adapter.extract(self.image, self.out_dir, reuse_existing=True)
        self.assertEqual(len(self.state["calls"]), 3)
        self.assertNotEqual(third.image_sha256, first.image_sha256)

    def test_output_dir_is_cleaned_before_a_fresh_run(self):
        self.out_dir.mkdir(parents=True)
        stale = write_text(self.out_dir / "stale.txt", "old")
        stale_debug = write_text(self.out_dir / "debug" / "region_00_base.jpg", "stale crop")
        self.adapter.extract(self.image, self.out_dir)
        self.assertFalse(stale.exists())
        self.assertFalse(stale_debug.exists())
        self.assertTrue((self.out_dir / "ocr_results.json").is_file())

    def test_nonzero_exit_raises_execution_error_with_log_tail(self):
        self.state["exit_code"] = 1
        with self.assertRaises(OcrExecutionError) as ctx:
            self.adapter.extract(self.image, self.out_dir)
        self.assertEqual(ctx.exception.code, "OCR_PROJECT_FAILED")
        self.assertEqual(ctx.exception.details["return_code"], 1)
        self.assertFalse(ctx.exception.retryable)
        self.assertIn("fake engine crashed", ctx.exception.message)
        self.assertEqual(self.modules.config.INPUT_IMAGE, "ORIGINAL_INPUT")
        self.assertEqual(self.modules.config.OUTPUT_DIR, "ORIGINAL_OUTPUT")

    def test_success_without_result_json_raises_output_error(self):
        self.state["skip_json"] = True
        with self.assertRaises(OcrOutputError) as ctx:
            self.adapter.extract(self.image, self.out_dir)
        self.assertEqual(ctx.exception.code, "OCR_OUTPUT_MISSING")

    def test_invalid_payload_schema_raises_output_error(self):
        self.state["payload"] = {"unexpected": True}
        with self.assertRaises(OcrOutputError) as ctx:
            self.adapter.extract(self.image, self.out_dir)
        self.assertEqual(ctx.exception.code, "OCR_OUTPUT_INVALID")
        self.assertFalse((self.out_dir / "ocr_engine_meta.json").exists())

        self.state["payload"] = {"fields": ["not-an-object"]}
        with self.assertRaises(OcrOutputError) as ctx:
            self.adapter.extract(self.image, self.out_dir, force=True)
        self.assertEqual(ctx.exception.code, "OCR_OUTPUT_INVALID")

    def test_missing_image_raises_before_running(self):
        with self.assertRaises(OcrError) as ctx:
            self.adapter.extract(self.root / "missing.jpg", self.out_dir)
        self.assertEqual(ctx.exception.code, "OCR_INPUT_NOT_FOUND")
        self.assertEqual(self.state["calls"], [])

    def test_invalid_test_seam_is_rejected(self):
        adapter = OcrAdapter(IMAGE_TAGGING_DIR, modules=SimpleNamespace(main=object()))
        with self.assertRaises(OcrError) as ctx:
            adapter.extract(self.image, self.out_dir)
        self.assertEqual(ctx.exception.code, "OCR_TEST_SEAM_INVALID")

    def test_missing_project_directory(self):
        adapter = OcrAdapter(self.root / "nope", preflight=False)
        with self.assertRaises(OcrError) as ctx:
            adapter.extract(self.image, self.out_dir)
        self.assertEqual(ctx.exception.code, "OCR_PROJECT_NOT_FOUND")

    def test_project_without_expected_files_is_rejected(self):
        project = self.root / "empty_project"
        project.mkdir()
        adapter = OcrAdapter(project, preflight=False)
        with self.assertRaises(OcrError) as ctx:
            adapter.extract(self.image, self.out_dir)
        self.assertEqual(ctx.exception.code, "OCR_PROJECT_INVALID")
        self.assertTrue(ctx.exception.details["missing_project_files"])


class OcrRealProjectPreflightTests(unittest.TestCase):
    def test_real_project_dependency_check_does_not_install_or_download_anything(self):
        if not (IMAGE_TAGGING_DIR / "main.py").is_file():
            self.skipTest("image_tagging project not available")
        missing = [name for name in ("cv2", "paddleocr") if importlib.util.find_spec(name) is None]
        if not missing:
            self.skipTest("OCR dependencies are installed in this interpreter")
        with tempfile.TemporaryDirectory() as tmp:
            image = Path(tmp) / "img.png"
            image.write_bytes(b"\x89PNGfake")
            adapter = OcrAdapter(IMAGE_TAGGING_DIR, preflight=True)
            with self.assertRaises(OcrDependencyError) as ctx:
                adapter.extract(image, Path(tmp) / "out")
            self.assertEqual(ctx.exception.code, "OCR_DEPENDENCY_MISSING")
            self.assertFalse(ctx.exception.retryable)
            self.assertTrue(set(missing) & set(ctx.exception.details["missing_modules"]))
            self.assertIn("cv2", ctx.exception.message)
            self.assertFalse((Path(tmp) / "out" / "ocr_results.json").exists())


if __name__ == "__main__":
    unittest.main()
