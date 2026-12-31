"""Tests for the TTS adapter (``tts_py``).

``tts_py``'s light modules (Config, Voice, Normalizer, Checkpoint, Dubber,
JsonQueue, Merger, Chunker, convert_audio) are the project's real code.  Only
the model-dependent classes (EngineFactory, QualityManager, SectionProcessor's
duration probe) are replaced through the adapter's documented
``module_overrides`` seam, because the model stack is not installed in the
base test interpreter.  These tests are skipped when the tts_py project, ffmpeg or an
importable torch (a CPU wheel is enough; no model is loaded) is unavailable.
"""
from __future__ import annotations

import shutil
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import yaml

from tests.helpers import (
    HAVE_LIGHT_TTS,
    TTS_PY_DIR,
    make_light_tts_overrides,
    wave_duration,
    write_wave,
)

from engine.adapters.tts_adapter import TtsAdapter
from engine.core.exceptions import TtsConfigError, TtsDependencyError, TtsError
from engine.models.schemas import TtsSection
from engine.utils.files import read_json, write_json_atomic


def _sections() -> list[TtsSection]:
    return [
        TtsSection(index=1, start=0.5, end=2.0, text="سلام دنیا"),
        TtsSection(index=3, start=3.0, end=5.0, text="این یک آزمایش است"),
        TtsSection(index=5, start=6.0, end=8.0, text="پایان"),
    ]


@unittest.skipUnless(HAVE_LIGHT_TTS, "tts_py project, ffmpeg or torch not available")
class TtsAdapterRealLightModulesTests(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.root = Path(self._tmp.name)
        self.overrides, self.state = make_light_tts_overrides()
        self.audio_dir = self.root / "outputs" / "lesson" / "audio" / "segments"
        self.input_path = self.root / "outputs" / "lesson" / "work" / "tts" / "input" / "lesson.json"
        self.final_path = self.root / "outputs" / "lesson" / "audio" / "final_voiceover.wav"
        self.episode_id = "lesson"

    def tearDown(self):
        self._tmp.cleanup()

    def adapter(self, **kwargs) -> TtsAdapter:
        kwargs.setdefault("module_overrides", self.overrides)
        return TtsAdapter(TTS_PY_DIR, **kwargs)

    def run_adapter(self, adapter: TtsAdapter | None = None, sections=None, **kwargs):
        adapter = adapter or self.adapter()
        return adapter.synthesize(
            episode_id=self.episode_id,
            tts_input_path=self.input_path,
            sections=sections if sections is not None else _sections(),
            audio_dir=self.audio_dir,
            final_audio_path=self.final_path,
            **kwargs,
        )

    # ------------------------------------------------------------------ happy
    def test_generates_one_segment_per_section_and_merges_final_voiceover(self):
        result = self.run_adapter()

        self.assertEqual(result.episode_id, "lesson")
        self.assertEqual(result.audio_format, "wav")
        self.assertEqual(result.voice, "male1")
        self.assertEqual(result.engine, "mana")
        self.assertEqual(result.input_json, str(self.input_path.resolve()))
        self.assertEqual(result.missing_sections, [])
        self.assertEqual(result.errors, [])
        self.assertEqual(result.warnings, [])
        self.assertEqual(result.merge_error, None)
        self.assertTrue(result.final_audio_complete)
        self.assertEqual(result.final_audio, str(self.final_path.resolve()))
        self.assertTrue(self.final_path.is_file())
        self.assertTrue(Path(result.checkpoint_file).is_file())

        # 1:1 mapping: segment index == SRT cue index == file suffix
        self.assertEqual([s.index for s in result.segments], [1, 3, 5])
        self.assertEqual([s.srt_index for s in result.segments], [1, 3, 5])
        self.assertEqual(
            [Path(s.audio_file).name for s in result.segments],
            ["lesson_Dub_0001.wav", "lesson_Dub_0003.wav", "lesson_Dub_0005.wav"],
        )
        for segment in result.segments:
            self.assertEqual(segment.status, "completed")
            self.assertTrue(Path(segment.audio_file).is_file())
            self.assertIsNotNone(segment.duration_sec)
            self.assertGreater(segment.duration_sec, 0.0)
            self.assertAlmostEqual(segment.duration_sec, wave_duration(Path(segment.audio_file)), places=2)
        self.assertAlmostEqual(result.duration_sec, sum(s.duration_sec for s in result.segments), places=2)
        final_duration = wave_duration(self.final_path)
        self.assertAlmostEqual(final_duration, result.duration_sec, delta=0.15)

        # TTS input JSON matches the project's JsonQueue schema and is stored
        # under the engine-owned work directory, never inside tts_py.
        payload = read_json(self.input_path)
        self.assertEqual(payload["episode_id"], "lesson")
        self.assertEqual(
            payload["sections"],
            [
                {"index": 1, "text": "سلام دنیا", "start": 0.5, "end": 2.0},
                {"index": 3, "text": "این یک آزمایش است", "start": 3.0, "end": 5.0},
                {"index": 5, "text": "پایان", "start": 6.0, "end": 8.0},
            ],
        )

        # Real project pipeline was driven: generate -> quality -> merge -> checkpoint
        self.assertEqual(len(self.state["engines"]), 1)
        engine = self.state["engines"][0]
        self.assertTrue(engine.loaded is False and engine.unload_calls == 1)
        self.assertEqual(engine.engine_name, "mana")
        # Voice.from_dict uses the display "name" from voices.yaml
        self.assertEqual(engine.voice.name, "Male Voice 1")
        self.assertEqual(engine.voice.ref_audio, "voices/male1.wav")
        self.assertEqual(len(self.state["process_calls"]), 3)
        self.assertEqual([c["index"] for c in self.state["process_calls"]], [1, 3, 5])
        self.assertEqual(len(self.state["quality_calls"]), 3)
        self.assertEqual(self.state["quality_args"][0]["minimum_similarity"], 85)
        # SectionProcessor received engine-owned absolute temp folder (not project folder)
        quality_cfg = self.state["quality_args"][0]["config"]
        self.assertTrue(Path(quality_cfg["project"]["temp_folder"]).is_absolute())
        self.assertTrue(Path(quality_cfg["project"]["output_folder"]).is_absolute())
        self.assertTrue(Path(quality_cfg["project"]["checkpoint_folder"]).is_absolute())
        self.assertTrue((self.root / "outputs" / "lesson" / "work" / "tts" / "temp").is_dir())
        self.assertTrue((self.root / "outputs" / "lesson" / "work" / "tts" / "checkpoint").is_dir())
        # nothing written into the original project tree
        self.assertFalse((TTS_PY_DIR / "temp" / "lesson_0001.wav").exists())

    def test_engine_override_is_applied_to_project_config(self):
        result = self.run_adapter(self.adapter(engine_override="xtts"))
        self.assertEqual(result.engine, "xtts")
        self.assertEqual(self.state["generate_calls"][0]["engine"], "xtts")
        self.assertTrue(Path(result.checkpoint_file).is_file())

    def test_voice_can_be_selected_from_voices_yaml(self):
        result = self.run_adapter(self.adapter(voice="male1"))
        self.assertEqual(result.voice, "male1")
        self.assertEqual(self.state["engines"][0].voice.name, "Male Voice 1")

    def test_chunking_uses_project_chunker_inside_section_processor(self):
        # custom project config (absolute path) with a tiny chunk size to force
        # several chunks inside one section; voices/dictionary still come from the project.
        project_cfg = yaml.safe_load((TTS_PY_DIR / "config" / "config.yaml").read_text(encoding="utf-8"))
        project_cfg.setdefault("chunk", {})["max_words"] = 3
        project_cfg.setdefault("quality", {})["max_retry"] = 1
        custom_cfg = self.root / "custom_tts.yaml"
        custom_cfg.write_text(yaml.safe_dump(project_cfg, allow_unicode=True), encoding="utf-8")

        # tts_py's Chunker only starts a new chunk at sentence-punctuation
        # boundaries once max_words is reached, so the text has 3 sentences.
        sections = [TtsSection(index=2, start=1.0, end=4.0, text="یک دو سه چهار. پنج شش هفت هشت. نه ده یازده دوازده")]
        result = self.run_adapter(self.adapter(config_file=str(custom_cfg)), sections=sections)

        self.assertEqual(result.missing_sections, [])
        self.assertEqual(len(result.segments), 1)
        self.assertEqual(len(self.state["generate_calls"]), 3)
        self.assertEqual(len(self.state["quality_calls"]), 3)
        self.assertAlmostEqual(
            wave_duration(Path(result.segments[0].audio_file)),
            sum(wave_duration(Path(c["output_file"])) for c in self.state["generate_calls"]),
            delta=0.1,
        )
        self.assertEqual(Path(result.final_audio), self.final_path.resolve())

    # --------------------------------------------------------------- failures
    def test_failed_section_is_captured_from_dubber_logger_and_not_merged(self):
        self.state["fail_sections"] = {3}
        result = self.run_adapter()

        self.assertEqual(result.missing_sections, [3])
        self.assertEqual(len(result.errors), 1)
        self.assertIn("section 3", result.errors[0])
        self.assertIn("fake processor failure for section 3", result.errors[0])
        by_index = {s.index: s for s in result.segments}
        self.assertEqual(by_index[3].status, "failed")
        self.assertIsNone(by_index[3].audio_file)
        self.assertIn("fake processor failure", by_index[3].error)
        self.assertEqual(by_index[1].status, "completed")
        self.assertEqual(by_index[5].status, "completed")
        self.assertTrue((self.audio_dir / "lesson_Dub_0001.wav").is_file())
        self.assertTrue((self.audio_dir / "lesson_Dub_0005.wav").is_file())
        # final voiceover must not silently contain an incomplete sequence
        self.assertIsNone(result.final_audio)
        self.assertFalse(result.final_audio_complete)
        self.assertIsNone(result.merge_error)
        self.assertFalse(self.final_path.exists())
        self.assertEqual(self.state["engines"][0].unload_calls, 1)

    def test_merge_failure_is_reported_as_warning_not_as_missing_segments(self):
        class FailingMerger:
            @staticmethod
            def merge(files, output, ffmpeg="ffmpeg"):
                raise RuntimeError("ffmpeg merge exploded (fake)")

        overrides = dict(self.overrides)
        overrides["Merger"] = FailingMerger
        result = self.run_adapter(self.adapter(module_overrides=overrides))

        self.assertEqual(result.missing_sections, [])
        self.assertEqual(len(result.produced_segments), 3)
        self.assertIsNone(result.final_audio)
        self.assertFalse(result.final_audio_complete)
        self.assertIn("ffmpeg merge exploded (fake)", result.merge_error)
        self.assertTrue(any("final voiceover merge failed" in w for w in result.warnings))
        self.assertFalse(self.final_path.exists())

    def test_quality_warnings_logged_by_project_are_surfaced(self):
        BaseProcessor = self.overrides["SectionProcessor"]

        class WarningProcessor(BaseProcessor):
            def process(self, episode, section, voice_name=None):
                self.logger.warning("Quality rejected chunk 0 for section %s. Using last audio.", section.index)
                return super().process(episode, section, voice_name)

        overrides = dict(self.overrides)
        overrides["SectionProcessor"] = WarningProcessor
        # use a short single section so there is exactly one chunk
        sections = [TtsSection(index=1, start=0.5, end=2.0, text="سلام")]
        result = self.run_adapter(self.adapter(module_overrides=overrides), sections=sections)
        self.assertEqual(result.missing_sections, [])
        self.assertTrue(any("Using last audio" in w for w in result.warnings))
        self.assertTrue(result.final_audio_complete)

    def test_aborted_processing_raises_structured_error_and_unloads_engine(self):
        class AbortingDubber:
            def __init__(self, processor, checkpoint, logger, output_folder="output", audio_format="mp3"):
                pass

            def process_episode(self, episode):
                raise RuntimeError("disk full (fake)")

        overrides = dict(self.overrides)
        overrides["Dubber"] = AbortingDubber
        with self.assertRaises(TtsError) as ctx:
            self.run_adapter(self.adapter(module_overrides=overrides))
        self.assertEqual(ctx.exception.code, "TTS_EXECUTION_FAILED")
        self.assertEqual(ctx.exception.stage, "voice")
        self.assertIn("disk full (fake)", ctx.exception.message)
        self.assertEqual(self.state["engines"][0].unload_calls, 1)

    # ------------------------------------------------------- reuse / cleanup
    def test_existing_outputs_are_reused_and_force_regenerates(self):
        first = self.run_adapter()
        self.assertEqual(len(self.state["generate_calls"]), 3)
        final_mtime = self.final_path.stat().st_mtime_ns

        # Second run without force: Dubber skips sections whose output exists,
        # the adapter still re-merges the final voiceover.
        self.state["generate_calls"].clear()
        self.state["process_calls"].clear()
        second = self.run_adapter()
        self.assertEqual(self.state["generate_calls"], [])
        self.assertEqual(self.state["process_calls"], [])
        self.assertEqual(second.missing_sections, [])
        self.assertTrue(second.final_audio_complete)
        self.assertEqual([s.duration_sec for s in second.segments], [s.duration_sec for s in first.segments])
        self.assertTrue(self.final_path.is_file())
        self.assertGreaterEqual(self.final_path.stat().st_mtime_ns, final_mtime)

        # Third run with force: stale outputs are removed and regenerated.
        self.state["generate_calls"].clear()
        third = self.run_adapter(force=True)
        self.assertEqual(len(self.state["generate_calls"]), 3)
        self.assertEqual(len(third.produced_segments), 3)
        self.assertTrue(self.final_path.is_file())

    def test_force_removes_stale_output_for_section_no_longer_requested(self):
        self.run_adapter()
        self.assertTrue((self.audio_dir / "lesson_Dub_0005.wav").is_file())
        sections = _sections()[:2]
        result = self.run_adapter(sections=sections, force=True)
        self.assertEqual([s.index for s in result.segments], [1, 3])
        self.assertFalse((self.audio_dir / "lesson_Dub_0005.wav").exists())
        self.assertTrue(result.final_audio_complete)
        # final voiceover only has the durations of the requested sections
        self.assertAlmostEqual(wave_duration(self.final_path), result.duration_sec, delta=0.15)

    def test_stale_final_voiceover_is_removed_when_merge_fails(self):
        self.run_adapter()
        self.assertTrue(self.final_path.is_file())
        self.state["fail_sections"] = {3}
        result = self.run_adapter(force=True)
        self.assertEqual(result.missing_sections, [3])
        self.assertFalse(self.final_path.exists())

    def test_merge_final_false_skips_merger(self):
        result = self.run_adapter(merge_final=False)
        self.assertIsNone(result.final_audio)
        self.assertFalse(result.final_audio_complete)
        self.assertIsNone(result.merge_error)
        self.assertEqual(len(result.produced_segments), 3)
        self.assertFalse(self.final_path.exists())

    # ----------------------------------------------------------- validation
    def test_argument_validation_happens_before_project_setup(self):
        adapter = self.adapter()
        with self.assertRaises(TtsError) as ctx:
            adapter.synthesize("lesson", self.input_path, [], self.audio_dir)
        self.assertEqual(ctx.exception.code, "TTS_NO_SECTIONS")

        with self.assertRaises(TtsError) as ctx:
            adapter.synthesize("  ", self.input_path, _sections(), self.audio_dir)
        self.assertEqual(ctx.exception.code, "TTS_INVALID_ARGUMENT")

        dup = [TtsSection(1, 0, 1, "a"), TtsSection(1, 1, 2, "b")]
        with self.assertRaises(TtsError) as ctx:
            adapter.synthesize("lesson", self.input_path, dup, self.audio_dir)
        self.assertEqual(ctx.exception.code, "TTS_INVALID_SECTIONS")

        zero = [TtsSection(0, 0, 1, "a")]
        with self.assertRaises(TtsError) as ctx:
            adapter.synthesize("lesson", self.input_path, zero, self.audio_dir)
        self.assertEqual(ctx.exception.code, "TTS_INVALID_SECTIONS")

        blank = [TtsSection(1, 0, 1, "  ")]
        with self.assertRaises(TtsError) as ctx:
            adapter.synthesize("lesson", self.input_path, blank, self.audio_dir)
        self.assertEqual(ctx.exception.code, "TTS_INVALID_SECTIONS")
        self.assertEqual(self.state["engines"], [])

    def test_unknown_voice_raises_config_error(self):
        with self.assertRaises(TtsConfigError) as ctx:
            self.run_adapter(self.adapter(voice="missing_voice"))
        self.assertEqual(ctx.exception.code, "TTS_VOICE_NOT_FOUND")
        self.assertEqual(ctx.exception.details["voice"], "missing_voice")
        self.assertIn("male1", ctx.exception.details["available_voices"])
        self.assertEqual(self.state["engines"], [])

    def test_missing_config_file_raises_config_error(self):
        with self.assertRaises(TtsConfigError) as ctx:
            self.run_adapter(self.adapter(config_file="config/nope.yaml"))
        self.assertEqual(ctx.exception.code, "TTS_CONFIG_NOT_FOUND")

    def test_missing_project_directory_raises_tts_error(self):
        adapter = TtsAdapter(self.root / "no_such_tts_project", module_overrides=self.overrides)
        with self.assertRaises(TtsError) as ctx:
            self.run_adapter(adapter)
        self.assertEqual(ctx.exception.code, "TTS_PROJECT_NOT_FOUND")

    def test_missing_dependency_maps_to_dependency_error(self):
        adapter = TtsAdapter(TTS_PY_DIR)
        with mock.patch(
            "engine.adapters.tts_adapter.importlib.import_module",
            side_effect=ModuleNotFoundError("No module named 'torch'", name="torch"),
        ):
            with self.assertRaises(TtsDependencyError) as ctx:
                self.run_adapter(adapter)
        self.assertEqual(ctx.exception.code, "TTS_DEPENDENCY_MISSING")
        self.assertEqual(ctx.exception.details["missing_module"], "torch")


if __name__ == "__main__":
    unittest.main()
