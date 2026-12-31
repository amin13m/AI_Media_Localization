"""Unit tests for SRT utilities, filesystem helpers and engine settings."""
from __future__ import annotations

import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from tests.helpers import ENGINE_ROOT, make_srt, write_text

from engine.config.settings import (
    ENV_OCR_PROJECT,
    ENV_OUTPUTS_DIR,
    ENV_TRANSLATION_PROJECT,
    ENV_TTS_PROJECT,
    EngineSettings,
)
from engine.core.exceptions import ConfigurationError, InputValidationError, StatePersistenceError
from engine.models.schemas import SubtitleCue
from engine.utils.files import (
    read_json,
    safe_rmtree,
    sanitize_name,
    sha256_file,
    sha256_json,
    sha256_text,
    write_json_atomic,
    write_text_atomic,
)
from engine.utils.srt import (
    SrtFormatError,
    format_srt_text,
    ms_to_srt_time,
    parse_srt_file,
    parse_srt_text,
    validate_translated_srt,
    write_srt_file,
)


class SrtTests(unittest.TestCase):
    def test_ms_to_srt_time(self):
        self.assertEqual(ms_to_srt_time(0), "00:00:00,000")
        self.assertEqual(ms_to_srt_time(3_723_456), "01:02:03,456")
        with self.assertRaises(ValueError):
            ms_to_srt_time(-1)

    def test_parse_and_format_round_trip_preserves_indices_and_timestamps(self):
        text = (
            "\ufeff5\r\n00:00:01,000 --> 00:00:02,500\r\nHello\r\nworld\r\n\r\n"
            "9\r\n00:00:03,000 --> 00:00:04,000\r\nSecond cue\r\n"
        )
        cues = parse_srt_text(text)
        self.assertEqual([c.index for c in cues], [5, 9])
        self.assertEqual(cues[0].text, "Hello\nworld")
        self.assertEqual(cues[0].start_ms, 1000)
        self.assertEqual(cues[0].end_ms, 2500)
        formatted = format_srt_text(cues)
        self.assertIn("5\n00:00:01,000 --> 00:00:02,500\nHello\nworld\n", formatted)
        self.assertEqual(parse_srt_text(formatted), cues)

    def test_parse_handles_missing_index_and_position_data(self):
        text = (
            "00:00:01,000 --> 00:00:02,000 X1:10 X2:20\nOne\n\n"
            "00:00:02,000 --> 00:00:03,000\nTwo\n"
        )
        cues = parse_srt_text(text)
        self.assertEqual([c.index for c in cues], [1, 2])
        self.assertEqual([c.text for c in cues], ["One", "Two"])

    def test_parse_errors_are_explicit(self):
        with self.assertRaises(SrtFormatError):
            parse_srt_text("1\nnot a timing line\nText\n")
        with self.assertRaises(SrtFormatError):
            parse_srt_text("x\ntext\n")
        with self.assertRaises(SrtFormatError):
            parse_srt_text("1\n00:00:05,000 --> 00:00:04,000\nbackwards\n")

    def test_parse_file_supports_utf8_bom_and_cp1256(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "bom.srt"
            path.write_bytes("\ufeff1\n00:00:01,000 --> 00:00:02,000\nسلام\n".encode("utf-8"))
            cues = parse_srt_file(path)
            self.assertEqual(cues[0].text, "سلام")

            cp = Path(tmp) / "cp.srt"
            cp.write_bytes("1\n00:00:01,000 --> 00:00:02,000\nسلام\n".encode("cp1256"))
            self.assertEqual(parse_srt_file(cp)[0].text, "سلام")

    def test_parse_file_missing_raises_input_validation_error(self):
        with self.assertRaises(InputValidationError):
            parse_srt_file(Path(tempfile.gettempdir()) / "definitely-missing-amle.srt")

    def test_write_srt_file_is_utf8_without_bom(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "nested" / "out.srt"
            write_srt_file(path, [SubtitleCue(1, 1000, 2000, "متن")])
            raw = path.read_bytes()
            self.assertFalse(raw.startswith(b"\xef\xbb\xbf"))
            self.assertEqual(parse_srt_file(path)[0].text, "متن")
            self.assertFalse(path.with_suffix(".srt.tmp").exists())

    def test_validate_translated_srt(self):
        src = [SubtitleCue(1, 1000, 2000, "hello"), SubtitleCue(2, 2000, 3000, "")]
        good = [SubtitleCue(1, 1000, 2000, "سلام"), SubtitleCue(2, 2000, 3000, "")]
        self.assertEqual(validate_translated_srt(src, good), [])

        empty_text = [SubtitleCue(1, 1000, 2000, " "), SubtitleCue(2, 2000, 3000, "")]
        self.assertTrue(any("empty translated text" in p for p in validate_translated_srt(src, empty_text)))

        shifted = [SubtitleCue(1, 1100, 2000, "سلام"), SubtitleCue(2, 2000, 3000, "")]
        self.assertTrue(any("timestamp mismatch" in p for p in validate_translated_srt(src, shifted)))

        wrong_index = [SubtitleCue(7, 1000, 2000, "سلام"), SubtitleCue(2, 2000, 3000, "")]
        self.assertTrue(any("index mismatch" in p for p in validate_translated_srt(src, wrong_index)))

        self.assertTrue(validate_translated_srt(src, good[:1]))


class FilesTests(unittest.TestCase):
    def test_atomic_json_and_text_round_trip(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            p = write_json_atomic(root / "a" / "b.json", {"k": "مقدار", "n": 1})
            self.assertEqual(read_json(p), {"k": "مقدار", "n": 1})
            self.assertIn("مقدار", p.read_text(encoding="utf-8"))
            self.assertFalse(p.with_name(p.name + ".tmp").exists())
            t = write_text_atomic(root / "t.txt", "line1\nline2")
            self.assertEqual(t.read_text(encoding="utf-8"), "line1\nline2")

    def test_atomic_write_failure_is_wrapped_and_leaves_no_partial_file(self):
        with tempfile.TemporaryDirectory() as tmp:
            target = Path(tmp) / "dir_as_file"
            target.mkdir()
            with self.assertRaises(StatePersistenceError) as ctx:
                write_text_atomic(target, "data")
            self.assertEqual(ctx.exception.code, "FILE_WRITE_FAILED")

    def test_hashes(self):
        with tempfile.TemporaryDirectory() as tmp:
            p = write_text(Path(tmp) / "f.txt", "abc")
            self.assertEqual(sha256_file(p), sha256_text("abc"))
            # key ordering is canonicalised
            self.assertEqual(sha256_json({"a": 1, "b": 2}), sha256_json({"b": 2, "a": 1}))
            self.assertNotEqual(sha256_json({"a": 1}), sha256_json({"a": 2}))

    def test_sanitize_name(self):
        self.assertEqual(sanitize_name("Episode 1: Intro?"), "Episode_1_Intro")
        self.assertEqual(sanitize_name("  "), "course")
        self.assertEqual(sanitize_name("a/b\\c"), "a_b_c")
        self.assertEqual(sanitize_name("x" * 200), "x" * 80)
        self.assertEqual(sanitize_name("..", fallback="fb"), "fb")
        self.assertEqual(sanitize_name("درس اول"), "درس_اول")

    def test_safe_rmtree_refuses_paths_outside_root(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "outputs"
            inside = root / "course" / "x"
            inside.mkdir(parents=True)
            (inside / "f.txt").write_text("x", encoding="utf-8")
            outside = Path(tmp) / "outside"
            outside.mkdir()
            self.assertFalse(safe_rmtree(outside, root=root))
            self.assertTrue(outside.is_dir())
            self.assertFalse(safe_rmtree(root, root=root))
            self.assertTrue(root.is_dir())
            self.assertTrue(safe_rmtree(root / "course", root=root))
            self.assertFalse((root / "course").exists())
            self.assertFalse(safe_rmtree(root / "missing", root=root))


class SettingsTests(unittest.TestCase):
    def test_default_config_file_loads_and_points_at_existing_projects(self):
        settings = EngineSettings.load()
        self.assertEqual(settings.config_path, ENGINE_ROOT / "configs" / "engine.yaml")
        self.assertEqual(settings.outputs_dir, ENGINE_ROOT / "outputs")
        self.assertTrue(settings.stages.ocr and settings.stages.translation and settings.stages.voice)
        self.assertIsNone(settings.translation.chunk_lines)
        self.assertEqual(settings.translation.max_chunk_attempts, 2)
        self.assertIsNone(settings.tts.voice)
        self.assertIsNone(settings.tts.engine_override)
        self.assertEqual(settings.validate_project_paths(translation=True, tts=True, ocr=True), [])

    def test_from_mapping_resolves_relative_paths_against_engine_root(self):
        settings = EngineSettings.from_mapping(
            {
                "paths": {
                    "outputs_dir": "custom_out",
                    "logs_dir": "custom_logs",
                    "translation_project": "../sibling_projects/translation",
                    "tts_project": "../sibling_projects/tts",
                    "ocr_project": "../sibling_projects/ocr",
                },
                "stages": {"ocr": False, "translation": True, "voice": True},
                "translation": {"chunk_lines": 5, "max_chunk_attempts": 3, "preflight": False},
                "tts": {"config_file": "config/config.yaml", "voice": "male1", "engine_override": "XTTS", "merge_final": False},
                "ocr": {"rotations": [0, 180], "reuse_existing_crops": False},
                "logging": {"level": "debug", "console": False},
            }
        )
        self.assertEqual(settings.outputs_dir, ENGINE_ROOT / "custom_out")
        self.assertEqual(settings.translation.project_dir, ENGINE_ROOT.parent / "sibling_projects" / "translation")
        self.assertEqual(settings.tts.project_dir, ENGINE_ROOT.parent / "sibling_projects" / "tts")
        self.assertEqual(settings.ocr.project_dir, ENGINE_ROOT.parent / "sibling_projects" / "ocr")
        self.assertEqual(settings.translation.chunk_lines, 5)
        self.assertEqual(settings.translation.max_chunk_attempts, 3)
        self.assertFalse(settings.translation.preflight)
        self.assertEqual(settings.tts.voice, "male1")
        self.assertEqual(settings.tts.engine_override, "xtts")
        self.assertFalse(settings.tts.merge_final)
        self.assertFalse(settings.stages.ocr)
        self.assertEqual(settings.ocr.rotations, [0, 180])
        self.assertIs(settings.ocr.reuse_existing_crops, False)
        self.assertEqual(settings.log_level, "DEBUG")
        self.assertFalse(settings.console_log)

    def test_unknown_keys_and_bad_values_are_rejected(self):
        cases = [
            {"unknown": {}},
            {"paths": {"nope": 1}},
            {"stages": {"assembly": True}},
            {"translation": {"chunk_lines": 0}},
            {"translation": {"max_chunk_attempts": 0}},
            {"tts": {"engine_override": "bogus"}},
            {"ocr": {"rotations": [45]}},
            {"ocr": {"rotations": []}},
            {"logging": {"level": "LOUD"}},
            {"paths": "not-a-mapping"},
        ]
        for mapping in cases:
            with self.subTest(mapping=mapping):
                with self.assertRaises(ConfigurationError):
                    EngineSettings.from_mapping(mapping)

    def test_missing_explicit_config_file(self):
        with self.assertRaises(ConfigurationError) as ctx:
            EngineSettings.load(Path(tempfile.gettempdir()) / "missing-config-amle.yaml")
        self.assertEqual(ctx.exception.code, "CONFIG_NOT_FOUND")

    def test_environment_overrides(self):
        env = {
            ENV_OUTPUTS_DIR: "env_out",
            ENV_TRANSLATION_PROJECT: "env_tr",
            ENV_TTS_PROJECT: "env_tts",
            ENV_OCR_PROJECT: "env_ocr",
        }
        with mock.patch.dict(os.environ, env, clear=False):
            settings = EngineSettings.from_mapping({"paths": {"outputs_dir": "ignored"}})
        self.assertEqual(settings.outputs_dir, ENGINE_ROOT / "env_out")
        self.assertEqual(settings.translation.project_dir, ENGINE_ROOT / "env_tr")
        self.assertEqual(settings.tts.project_dir, ENGINE_ROOT / "env_tts")
        self.assertEqual(settings.ocr.project_dir, ENGINE_ROOT / "env_ocr")

    def test_validate_project_paths_reports_missing(self):
        settings = EngineSettings.from_mapping(
            {
                "paths": {
                    "translation_project": "does/not/exist",
                    "tts_project": "also/missing",
                    "ocr_project": "missing/ocr",
                }
            }
        )
        problems = settings.validate_project_paths(translation=True, tts=True, ocr=True)
        self.assertEqual(len(problems), 3)
        self.assertTrue(all("not found" in p for p in problems))

    def test_snapshot_is_json_serialisable(self):
        settings = EngineSettings.load()
        snap = settings.snapshot()
        self.assertNotIn("config_path", snap)
        self.assertNotIn("engine_root", snap)
        json.dumps(snap)


if __name__ == "__main__":
    unittest.main()
