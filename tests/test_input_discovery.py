"""Tests for input directory discovery."""
from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from tests.helpers import make_srt, write_text

from engine.core.exceptions import InputValidationError
from engine.models.schemas import AssetKind
from engine.workflows.input_discovery import discover_inputs, manifest_summary


class InputDiscoveryTests(unittest.TestCase):
    def _populate(self, root: Path) -> None:
        make_srt(root / "lesson.srt", ["Hello", "World"])
        (root / "frames").mkdir(parents=True)
        (root / "frames" / "b.jpg").write_bytes(b"\xff\xd8fake-jpeg")
        (root / "img_a.png").write_bytes(b"\x89PNGfake")
        write_text(root / "notes.txt", "reference notes")
        (root / "clip.mp4").write_bytes(b"fake-video")
        write_text(root / "ignored.xyz", "unknown")
        write_text(root / ".hidden" / "skip.srt", "1\n00:00:01,000 --> 00:00:02,000\nx\n")
        write_text(root / "extra.vtt", "WEBVTT")

    def test_discovers_supported_inputs_and_records_references(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            self._populate(root)
            manifest = discover_inputs(root)
            self.assertEqual([a.relative_path for a in manifest.subtitles], ["lesson.srt"])
            self.assertEqual(
                [a.relative_path for a in manifest.images], ["frames/b.jpg", "img_a.png"]
            )
            self.assertEqual([a.kind for a in manifest.references], [AssetKind.TEXT])
            self.assertFalse(manifest.references[0].supported)
            self.assertIn("ignored.xyz", manifest.ignored_files)
            self.assertIn("clip.mp4", manifest.ignored_files)
            self.assertIn("extra.vtt", manifest.ignored_files)
            self.assertEqual(len([a for a in manifest.assets if a.supported]), 3)
            self.assertTrue(any("video file ignored" in w for w in manifest.warnings))
            self.assertTrue(any("unsupported subtitle format" in w for w in manifest.warnings))
            self.assertTrue(manifest.fingerprint)

            summary = manifest_summary(manifest)
            self.assertEqual(summary["counts"], {"subtitles": 1, "images": 2, "references": 1, "ignored": 3})
            self.assertEqual(summary["primary_subtitle"], "lesson.srt")

    def test_fingerprint_changes_with_supported_file_content_only(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            make_srt(root / "a.srt", ["Hello"])
            first = discover_inputs(root).fingerprint
            self.assertEqual(discover_inputs(root).fingerprint, first)
            write_text(root / "notes.txt", "changed reference")
            (root / "video.mp4").write_bytes(b"changed video")
            self.assertEqual(discover_inputs(root).fingerprint, first)
            make_srt(root / "a.srt", ["Hello", "Again"])
            self.assertNotEqual(discover_inputs(root).fingerprint, first)

    def test_multiple_subtitles_warns_and_picks_first(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            make_srt(root / "b_second.srt", ["B"])
            make_srt(root / "a_first.srt", ["A"])
            manifest = discover_inputs(root)
            self.assertEqual([a.relative_path for a in manifest.subtitles], ["a_first.srt", "b_second.srt"])
            self.assertTrue(any("multiple subtitle files" in w for w in manifest.warnings))

    def test_no_assets_yields_empty_manifest(self):
        with tempfile.TemporaryDirectory() as tmp:
            manifest = discover_inputs(tmp)
            self.assertEqual(manifest.assets, [])
            self.assertIsNone(manifest.fingerprint)

    def test_missing_or_non_directory_input(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            with self.assertRaises(InputValidationError) as ctx:
                discover_inputs(root / "missing")
            self.assertEqual(ctx.exception.code, "INPUT_DIR_NOT_FOUND")
            f = write_text(root / "file.txt", "x")
            with self.assertRaises(InputValidationError) as ctx:
                discover_inputs(f)
            self.assertEqual(ctx.exception.code, "INPUT_NOT_A_DIRECTORY")


if __name__ == "__main__":
    unittest.main()
