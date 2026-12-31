"""End-to-end workflow / orchestration tests with fake stage adapters.

These tests exercise the real engine code: input discovery, workflow
orchestration, stage checkpointing, resume/force behaviour, status rules,
artifact validation, report generation and job persistence.
"""
from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path

from tests.helpers import (
    FakeOcrAdapter,
    FakeTranslationAdapter,
    FakeTtsAdapter,
    concat_wavs,
    make_settings,
    make_srt,
    wave_duration,
    write_text,
)

from engine.core.exceptions import StatePersistenceError
from engine.core.job_manager import JobManager
from engine.core.orchestrator import Orchestrator
from engine.core.pipeline_context import AdapterSet
from engine.models.schemas import JobStatus, StageStatus
from engine.utils.files import read_json
from engine.utils.srt import parse_srt_file

UPDATED_SRT_TEXTS = ["Hello world", "Second line", "Third line", "Fourth line"]


class WorkflowTestCase(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.root = Path(self._tmp.name)
        self.input_dir = self.root / "inputs" / "lesson"
        self.input_dir.mkdir(parents=True)
        self.srt_path = make_srt(self.input_dir / "episode.srt", ["Hello world", "Second line", "Third line"])
        self.settings = make_settings(self.root)
        self.translation = FakeTranslationAdapter()
        self.tts = FakeTtsAdapter()
        self.ocr = FakeOcrAdapter()
        self.job_manager = JobManager(self.settings.outputs_dir)

    def tearDown(self):
        self._tmp.cleanup()

    def orchestrator(self, settings=None, adapters=None) -> Orchestrator:
        return Orchestrator(
            settings or self.settings,
            adapters=adapters or AdapterSet(self.translation, self.tts, self.ocr),
            job_manager=self.job_manager,
        )

    @property
    def layout(self):
        return self.job_manager.layout("lesson")

    def report(self) -> dict:
        return read_json(self.layout.report_file)

    def job_json(self) -> dict:
        return read_json(self.layout.job_file)


class FullPipelineTests(WorkflowTestCase):
    def test_full_pipeline_subtitles_only(self):
        job = self.orchestrator().run(self.input_dir, "lesson")

        self.assertEqual(job.status, JobStatus.COMPLETED)
        self.assertEqual(list(job.stages), ["input", "ocr", "translation", "voice"])
        self.assertEqual(job.stages["input"].status, StageStatus.COMPLETED)
        self.assertEqual(job.stages["input"].optional, False)
        self.assertEqual(job.stages["ocr"].status, StageStatus.SKIPPED)
        self.assertTrue(job.stages["ocr"].optional)
        self.assertIn("no image files", job.stages["ocr"].note)
        self.assertEqual(job.stages["translation"].status, StageStatus.COMPLETED)
        self.assertEqual(job.stages["voice"].status, StageStatus.COMPLETED)
        self.assertEqual(job.stages["voice"].error, None)
        self.assertTrue(job.finished_at)
        self.assertEqual(self.ocr.calls, [])

        layout = self.layout
        # --- expected output layout --------------------------------------
        for path in (
            layout.original_srt,
            layout.translated_srt,
            layout.final_voiceover,
            layout.job_file,
            layout.report_file,
            layout.translation_result_file,
            layout.tts_result_file,
            layout.tts_input_dir / "lesson.json",
            layout.segments_dir / "lesson_Dub_0001.wav",
            layout.segments_dir / "lesson_Dub_0002.wav",
            layout.segments_dir / "lesson_Dub_0003.wav",
            layout.translation_work_dir / "fake_chunk_marker.txt",
        ):
            self.assertTrue(path.is_file(), f"missing expected output: {path}")
        self.assertEqual(layout.original_srt.read_bytes(), self.srt_path.read_bytes())

        # translated SRT keeps indices/timestamps and has 3 Persian cues
        src = parse_srt_file(self.srt_path)
        out = parse_srt_file(layout.translated_srt)
        self.assertEqual([c.index for c in out], [1, 2, 3])
        self.assertEqual([(c.start_ms, c.end_ms) for c in out], [(c.start_ms, c.end_ms) for c in src])
        self.assertTrue(all("ترجمه" in c.text for c in out))

        # TTS input JSON: sections 1:1 with SRT cues
        tts_input = read_json(layout.tts_input_dir / "lesson.json")
        self.assertEqual(tts_input["episode_id"], "lesson")
        self.assertEqual([s["index"] for s in tts_input["sections"]], [1, 2, 3])
        for section, cue in zip(tts_input["sections"], out):
            self.assertEqual(section["text"], " ".join(cue.text.split()))
            self.assertEqual(section["start"], cue.start_sec)
            self.assertEqual(section["end"], cue.end_sec)

        # voice metrics: 1:1 segment <-> cue mapping
        voice = job.stages["voice"].metrics
        self.assertEqual(voice["sections_requested"], 3)
        self.assertEqual(voice["sections_completed"], 3)
        self.assertEqual([s["index"] for s in voice["segments"]], [1, 2, 3])
        self.assertEqual([s["srt_index"] for s in voice["segments"]], [1, 2, 3])
        self.assertTrue(voice["final_audio_complete"])
        self.assertEqual(voice["merge_error"], None)
        self.assertEqual(Path(voice["final_audio"]), layout.final_voiceover.resolve())

        # final voiceover is the sequential concatenation of the segments
        segment_files = [Path(s["audio_file"]) for s in voice["segments"]]
        expected_final = self.root / "expected_final.wav"
        concat_wavs(segment_files, expected_final)
        self.assertAlmostEqual(wave_duration(layout.final_voiceover), wave_duration(expected_final), delta=0.02)

        # translation metrics
        tr = job.stages["translation"].metrics
        self.assertEqual(tr["total_cues"], 3)
        self.assertEqual(tr["translatable_cues"], 3)
        self.assertEqual(tr["translated_cues"], 3)
        self.assertEqual(tr["fallback_cue_indices"], [])
        self.assertEqual(tr["backend"], "fake-ollama")

        # --- processing report --------------------------------------------
        report = self.report()
        self.assertEqual(report["status"], "completed")
        self.assertEqual(report["job_id"], job.job_id)
        self.assertEqual(report["course"], "lesson")
        self.assertEqual(report["summary"]["stage_counts"]["completed"], 3)
        self.assertEqual(report["summary"]["stage_counts"]["skipped"], 1)
        self.assertEqual(report["summary"]["warnings_total"], 0)
        self.assertEqual(report["summary"]["errors_total"], 0)
        artifacts = report["artifacts"]
        self.assertEqual(artifacts["original_subtitle"], str(layout.original_srt.resolve()))
        self.assertEqual(artifacts["translated_subtitle"], str(layout.translated_srt.resolve()))
        self.assertEqual(artifacts["final_voiceover"], str(layout.final_voiceover.resolve()))
        self.assertEqual([s["srt_index"] for s in artifacts["segments"]], [1, 2, 3])
        self.assertIsNone(artifacts["ocr_extracted_text"])
        self.assertIsNone(report["ocr"])
        self.assertTrue(report["translation"]["applicable"])
        self.assertTrue(report["voice"]["applicable"])
        self.assertEqual(report["voice"]["sections_completed"], 3)
        self.assertIn("index == SRT cue index", report["voice"]["segment_mapping"])
        # No synchronization is claimed anywhere
        self.assertIs(report["audio_timing"]["synchronized_with_video"], False)
        self.assertIs(report["audio_timing"]["synchronized_with_subtitle_timestamps"], False)
        self.assertTrue(any("not time-aligned" in item for item in report["limitations"]))

        # --- job.json persistence and reload --------------------------------
        data = self.job_json()
        self.assertEqual(data["job_id"], job.job_id)
        self.assertEqual(data["status"], "completed")
        self.assertEqual([s["status"] for s in data["stages"].values()], ["completed", "skipped", "completed", "completed"])
        reloaded = self.orchestrator().status("lesson")
        self.assertEqual(reloaded.job_id, job.job_id)
        self.assertEqual(reloaded.status, JobStatus.COMPLETED)
        self.assertEqual(reloaded.stages["voice"].metrics["sections_completed"], 3)
        # Persian text is stored unescaped (UTF-8, ensure_ascii=False)
        self.assertIn("ترجمه", layout.job_file.read_text(encoding="utf-8"))
        self.assertIn("ترجمه", layout.report_file.read_text(encoding="utf-8"))
        # per-job log file exists
        self.assertTrue((self.settings.logs_dir / f"job_{job.job_id}.log").is_file())

    def test_input_manifest_records_references_and_warns_about_video(self):
        write_text(self.input_dir / "notes.txt", "reference")
        (self.input_dir / "clip.mp4").write_bytes(b"fake")
        job = self.orchestrator().run(self.input_dir, "lesson")
        self.assertEqual(job.status, JobStatus.COMPLETED_WITH_WARNINGS)
        self.assertEqual(job.stages["input"].status, StageStatus.WARNING)
        self.assertTrue(any("video file ignored" in w for w in job.stages["input"].warnings))
        metrics = job.stages["input"].metrics
        self.assertEqual(metrics["counts"]["references"], 1)
        self.assertEqual(metrics["counts"]["ignored"], 1)
        self.assertEqual(metrics["primary_subtitle"], "episode.srt")
        report = self.report()
        self.assertTrue(any("video file ignored" in w for w in report["summary"]["warnings"]))
        self.assertEqual(job.stages["translation"].status, StageStatus.COMPLETED)

    def test_course_name_is_sanitised(self):
        job = self.orchestrator().run(self.input_dir, "My Course / 1")
        self.assertEqual(job.course_name, "My_Course_1")
        self.assertTrue((self.settings.outputs_dir / "My_Course_1" / "metadata" / "job.json").is_file())
        self.assertEqual(job.stages["voice"].status, StageStatus.COMPLETED)


class OcrStageTests(WorkflowTestCase):
    def _add_images(self):
        (self.input_dir / "frames").mkdir()
        (self.input_dir / "page_a.png").write_bytes(b"\x89PNG-a")
        (self.input_dir / "frames" / "page_b.jpg").write_bytes(b"\xff\xd8-b")

    def test_images_are_ocrd_and_aggregated(self):
        self._add_images()
        job = self.orchestrator().run(self.input_dir, "lesson")
        self.assertEqual(job.status, JobStatus.COMPLETED)
        self.assertEqual(job.stages["ocr"].status, StageStatus.COMPLETED)
        self.assertTrue(job.stages["ocr"].optional)
        self.assertEqual(len(self.ocr.calls), 2)
        # deterministic order: relative path, case-insensitive
        # ("frames/page_b.jpg" sorts before "page_a.png")
        self.assertEqual(
            [c["image"].name for c in self.ocr.calls], ["page_b.jpg", "page_a.png"]
        )
        aggregate = read_json(self.layout.extracted_text_file)
        self.assertEqual(aggregate["total_images"], 2)
        self.assertEqual(aggregate["succeeded"], 2)
        self.assertEqual(aggregate["failed"], 0)
        self.assertEqual([i["stem"] for i in aggregate["images"]], ["page_b", "page_a"])
        self.assertEqual(aggregate["images"][0]["fields"][0]["text"], "text of page_b")
        self.assertEqual(aggregate["images"][1]["fields"][0]["text"], "text of page_a")
        for image in aggregate["images"]:
            self.assertTrue(Path(image["result_json"]).is_file())
            self.assertEqual(Path(image["result_json"]).parent.parent, (self.layout.ocr_images_dir).resolve())
        report = self.report()
        self.assertTrue(report["ocr"]["applicable"])
        self.assertEqual(report["ocr"]["succeeded"], 2)
        self.assertEqual(report["artifacts"]["ocr_extracted_text"], str(self.layout.extracted_text_file.resolve()))
        self.assertEqual(len(report["artifacts"]["ocr_images"]), 2)
        # OCR is independent from the subtitle pipeline
        self.assertEqual(job.stages["translation"].status, StageStatus.COMPLETED)

    def test_partial_ocr_failure_marks_stage_failed_and_job_partial(self):
        self._add_images()
        self.ocr.fail_stems = {"page_b"}
        job = self.orchestrator().run(self.input_dir, "lesson")
        self.assertEqual(job.stages["ocr"].status, StageStatus.FAILED)
        self.assertEqual(job.stages["ocr"].error.code, "OCR_INCOMPLETE")
        self.assertEqual(job.status, JobStatus.PARTIAL)
        aggregate = read_json(self.layout.extracted_text_file)
        self.assertEqual(aggregate["succeeded"], 1)
        self.assertEqual(aggregate["failed"], 1)
        by_stem = {i["stem"]: i for i in aggregate["images"]}
        self.assertEqual(by_stem["page_b"]["status"], "failed")
        self.assertIn("fake dependency error", by_stem["page_b"]["error"])
        self.assertTrue(Path(by_stem["page_a"]["result_json"]).is_file())
        report = self.report()
        self.assertTrue(any("ocr:" in e and "OCR_INCOMPLETE" in e for e in report["summary"]["errors"]))
        # other stages still ran
        self.assertEqual(job.stages["translation"].status, StageStatus.COMPLETED)
        self.assertEqual(job.stages["voice"].status, StageStatus.COMPLETED)
        self.assertTrue(self.layout.final_voiceover.is_file())

    def test_ocr_image_without_text_produces_warning(self):
        self._add_images()
        self.ocr.empty_stems = {"page_a"}
        job = self.orchestrator().run(self.input_dir, "lesson")
        self.assertEqual(job.stages["ocr"].status, StageStatus.WARNING)
        self.assertTrue(any("no text field was recognized" in w for w in job.stages["ocr"].warnings))
        self.assertEqual(job.status, JobStatus.COMPLETED_WITH_WARNINGS)

    def test_ocr_stage_reused_on_resume_after_success(self):
        self._add_images()
        first = self.orchestrator().run(self.input_dir, "lesson")
        self.assertEqual(first.status, JobStatus.COMPLETED)
        self.assertEqual(len(self.ocr.calls), 2)
        second = self.orchestrator().run(self.input_dir, "lesson")
        self.assertEqual(len(self.ocr.calls), 2)
        self.assertIn("reused from previous run", second.stages["ocr"].note)
        self.assertEqual(second.status, JobStatus.COMPLETED)

    def test_ocr_stage_runs_again_after_failure_on_resume(self):
        self._add_images()
        self.ocr.fail_stems = {"page_b"}
        first = self.orchestrator().run(self.input_dir, "lesson")
        self.assertEqual(first.stages["ocr"].status, StageStatus.FAILED)
        self.ocr.fail_stems = set()
        second = self.orchestrator().run(self.input_dir, "lesson")
        self.assertEqual(second.stages["ocr"].status, StageStatus.COMPLETED)
        self.assertEqual(second.status, JobStatus.COMPLETED)
        # both images are handed to the adapter again on the retried stage
        # without force; the real adapter reuses page_a's valid stored result
        # internally (meta hash match) and only runs OCR for page_b.
        self.assertEqual(len(self.ocr.calls), 4)
        self.assertEqual(self.ocr.calls[-1]["image"].name, "page_a.png")
        self.assertTrue(self.ocr.calls[-1]["reuse_existing"])
        self.assertFalse(self.ocr.calls[-1]["force"])


class TranslationStageTests(WorkflowTestCase):
    def test_partial_translation_failure_is_partial_and_fallback_cues_are_not_voiced(self):
        self.translation.fail_positions = {2}
        job = self.orchestrator().run(self.input_dir, "lesson")

        tr = job.stages["translation"]
        self.assertEqual(tr.status, StageStatus.FAILED)
        self.assertEqual(tr.error.code, "TRANSLATION_INCOMPLETE")
        self.assertTrue(tr.error.retryable)
        self.assertEqual(tr.metrics["translated_cues"], 2)
        self.assertEqual(tr.metrics["translatable_cues"], 3)
        self.assertEqual(tr.metrics["failed_chunks"], 1)
        self.assertEqual(tr.metrics["fallback_cue_indices"], [2])
        self.assertIn("2", tr.metrics["fallback_cue_texts"])
        self.assertEqual(tr.metrics["fallback_cue_texts"]["2"], "Second line")

        # translated SRT exists with the source text kept for cue 2
        out = parse_srt_file(self.layout.translated_srt)
        self.assertEqual([c.index for c in out], [1, 2, 3])
        self.assertEqual(out[1].text, "Second line")
        self.assertIn("ترجمه", out[0].text)
        self.assertIn("ترجمه", out[2].text)

        # voice stage uses only the 2 translated cues; indices stay = SRT cue indices
        voice = job.stages["voice"]
        self.assertEqual(voice.status, StageStatus.COMPLETED)
        self.assertEqual(voice.metrics["sections_requested"], 2)
        self.assertEqual(voice.metrics["sections_completed"], 2)
        self.assertEqual([s["index"] for s in voice.metrics["segments"]], [1, 3])
        self.assertEqual(len(self.tts.calls), 1)
        self.assertEqual([s.index for s in self.tts.calls[0]["sections"]], [1, 3])
        self.assertTrue((self.layout.segments_dir / "lesson_Dub_0001.wav").is_file())
        self.assertFalse((self.layout.segments_dir / "lesson_Dub_0002.wav").exists())
        self.assertTrue((self.layout.segments_dir / "lesson_Dub_0003.wav").is_file())
        self.assertTrue(self.layout.final_voiceover.is_file())
        expected = wave_duration(self.layout.segments_dir / "lesson_Dub_0001.wav") + wave_duration(
            self.layout.segments_dir / "lesson_Dub_0003.wav"
        )
        self.assertAlmostEqual(wave_duration(self.layout.final_voiceover), expected, delta=0.02)

        self.assertEqual(job.status, JobStatus.PARTIAL)
        self.assertTrue(job.stages["input"].status == StageStatus.COMPLETED)
        report = self.report()
        self.assertEqual(report["status"], "partial")
        self.assertEqual(report["translation"]["fallback_cue_indices"], [2])
        self.assertTrue(any("translation:" in e and "TRANSLATION_INCOMPLETE" in e for e in report["summary"]["errors"]))

    def test_resume_after_translation_failure_revoices_changed_translated_srt(self):
        self.translation.fail_positions = {2}
        first = self.orchestrator().run(self.input_dir, "lesson")
        self.assertEqual(first.status, JobStatus.PARTIAL)
        self.assertEqual(len(self.translation.calls), 1)
        self.assertEqual(len(self.tts.calls), 1)

        self.translation.fail_positions = set()
        second = self.orchestrator().run(self.input_dir, "lesson")
        self.assertEqual(second.job_id, first.job_id)
        self.assertEqual(second.status, JobStatus.COMPLETED)
        self.assertEqual(second.stages["translation"].status, StageStatus.COMPLETED)
        self.assertEqual(second.stages["translation"].attempts, 2)
        self.assertEqual(len(self.translation.calls), 2)
        # reuse_existing=True on the failed stage retry (fingerprint unchanged)
        self.assertTrue(self.translation.calls[-1]["reuse_existing"])
        self.assertFalse(self.translation.calls[-1]["force"])

        # translated SRT changed -> voice fingerprint changed -> regenerated with force
        self.assertEqual(len(self.tts.calls), 2)
        self.assertTrue(self.tts.calls[-1]["force"])
        self.assertEqual([s.index for s in self.tts.calls[-1]["sections"]], [1, 2, 3])
        self.assertEqual(second.stages["voice"].status, StageStatus.COMPLETED)
        self.assertEqual([s["index"] for s in second.stages["voice"].metrics["segments"]], [1, 2, 3])
        self.assertTrue((self.layout.segments_dir / "lesson_Dub_0002.wav").is_file())
        self.assertAlmostEqual(
            wave_duration(self.layout.final_voiceover),
            sum(wave_duration(self.layout.segments_dir / f"lesson_Dub_{i:04d}.wav") for i in (1, 2, 3)),
            delta=0.02,
        )

    def test_total_translation_failure_fails_job_and_skips_voice(self):
        self.translation.mode = "raise"
        job = self.orchestrator().run(self.input_dir, "lesson")
        tr = job.stages["translation"]
        self.assertEqual(tr.status, StageStatus.FAILED)
        self.assertEqual(tr.error.code, "TRANSLATION_BACKEND_UNREACHABLE")
        self.assertEqual(job.stages["voice"].status, StageStatus.SKIPPED)
        self.assertIn("translation", job.stages["voice"].note)
        self.assertEqual(job.status, JobStatus.FAILED)
        self.assertEqual(self.tts.calls, [])
        self.assertFalse(self.layout.translated_srt.exists())
        self.assertFalse(self.layout.final_voiceover.exists())
        report = self.report()
        self.assertEqual(report["status"], "failed")
        self.assertIsNone(report["artifacts"]["translated_subtitle"])
        self.assertIsNone(report["voice"])
        self.assertFalse(report["artifacts"]["segments"])

    def test_translation_warning_marks_job_completed_with_warnings(self):
        self.translation.warning = True
        job = self.orchestrator().run(self.input_dir, "lesson")
        self.assertEqual(job.stages["translation"].status, StageStatus.WARNING)
        self.assertEqual(job.stages["voice"].status, StageStatus.COMPLETED)
        self.assertEqual(job.status, JobStatus.COMPLETED_WITH_WARNINGS)
        report = self.report()
        self.assertTrue(any("translation:" in w and "quality warning" in w for w in report["summary"]["warnings"]))
        self.assertEqual(report["summary"]["stage_counts"]["warning"], 1)

    def test_alignment_issue_warning(self):
        self.translation.alignment_issue = True
        job = self.orchestrator().run(self.input_dir, "lesson")
        self.assertEqual(job.stages["translation"].status, StageStatus.WARNING)
        self.assertEqual(job.status, JobStatus.COMPLETED_WITH_WARNINGS)
        self.assertEqual(len(job.stages["translation"].metrics["alignment_issues"]), 1)

    def test_empty_input_directory_fails_input_stage(self):
        empty = self.root / "inputs" / "empty"
        empty.mkdir(parents=True)
        job = self.orchestrator().run(empty, "lesson")
        self.assertEqual(job.status, JobStatus.FAILED)
        self.assertEqual(job.stages["input"].status, StageStatus.FAILED)
        self.assertEqual(job.stages["input"].error.code, "INPUT_EMPTY")
        self.assertEqual(list(job.stages), ["input"])
        self.assertEqual(self.translation.calls, [])
        self.assertEqual(self.report()["status"], "failed")

    def test_missing_input_directory_fails_input_stage(self):
        job = self.orchestrator().run(self.root / "does-not-exist", "lesson")
        self.assertEqual(job.status, JobStatus.FAILED)
        self.assertEqual(job.stages["input"].error.code, "INPUT_DIR_NOT_FOUND")

    def test_unexpected_adapter_crash_is_isolated_and_recoverable(self):
        self.translation.mode = "crash"
        job = self.orchestrator().run(self.input_dir, "lesson")
        tr = job.stages["translation"]
        self.assertEqual(tr.status, StageStatus.FAILED)
        self.assertEqual(tr.error.code, "UNEXPECTED_STAGE_ERROR")
        self.assertEqual(tr.error.error_type, "RuntimeError")
        self.assertIn("fake adapter crash", tr.error.message)
        self.assertEqual(job.stages["voice"].status, StageStatus.SKIPPED)
        self.assertEqual(job.status, JobStatus.FAILED)

        self.translation.mode = "ok"
        resumed = self.orchestrator().run(self.input_dir, "lesson")
        self.assertEqual(resumed.job_id, job.job_id)
        self.assertEqual(resumed.status, JobStatus.COMPLETED)
        self.assertEqual(resumed.stages["translation"].attempts, 2)


class VoiceStageTests(WorkflowTestCase):
    def test_partial_tts_failure_marks_voice_failed_and_job_partial(self):
        self.tts.fail_indices = {2}
        job = self.orchestrator().run(self.input_dir, "lesson")
        voice = job.stages["voice"]
        self.assertEqual(voice.status, StageStatus.FAILED)
        self.assertEqual(voice.error.code, "TTS_INCOMPLETE")
        self.assertEqual(voice.metrics["sections_requested"], 3)
        self.assertEqual(voice.metrics["sections_completed"], 2)
        self.assertEqual(voice.metrics["missing_sections"], [2])
        self.assertFalse(voice.metrics["final_audio_complete"])
        self.assertIsNone(voice.metrics["final_audio"])
        self.assertTrue((self.layout.segments_dir / "lesson_Dub_0001.wav").is_file())
        self.assertFalse((self.layout.segments_dir / "lesson_Dub_0002.wav").exists())
        self.assertTrue((self.layout.segments_dir / "lesson_Dub_0003.wav").is_file())
        self.assertFalse(self.layout.final_voiceover.exists())
        self.assertEqual(job.status, JobStatus.PARTIAL)
        report = self.report()
        self.assertEqual([s["srt_index"] for s in report["artifacts"]["segments"]], [1, 3])
        self.assertIsNone(report["artifacts"]["final_voiceover"])
        self.assertEqual(report["voice"]["missing_sections"], [2])
        self.assertFalse(report["voice"]["final_audio_complete"])

        # resume: translation reused, voice re-runs, missing section filled, final merged
        self.tts.fail_indices = set()
        second = self.orchestrator().run(self.input_dir, "lesson")
        self.assertEqual(len(self.translation.calls), 1)
        self.assertEqual(len(self.tts.calls), 2)
        self.assertIn("reused from previous run", second.stages["translation"].note)
        self.assertEqual(second.stages["voice"].status, StageStatus.COMPLETED)
        self.assertEqual(second.status, JobStatus.COMPLETED)
        self.assertTrue(layout_file(self.layout, "lesson_Dub_0002.wav").is_file())
        self.assertTrue(self.layout.final_voiceover.is_file())

    def test_merge_error_marks_voice_warning(self):
        self.tts.merge_error = True
        job = self.orchestrator().run(self.input_dir, "lesson")
        voice = job.stages["voice"]
        self.assertEqual(voice.status, StageStatus.WARNING)
        self.assertIn("merge failed", voice.note)
        self.assertEqual(voice.metrics["sections_completed"], 3)
        self.assertFalse(voice.metrics["final_audio_complete"])
        self.assertIn("fake ffmpeg failure", voice.metrics["merge_error"])
        self.assertEqual(job.status, JobStatus.COMPLETED_WITH_WARNINGS)
        report = self.report()
        self.assertIsNone(report["artifacts"]["final_voiceover"])
        self.assertEqual(len(report["artifacts"]["segments"]), 3)
        self.assertTrue(any("final voiceover merge failed" in w for w in report["summary"]["warnings"]))

    def test_resume_does_not_reuse_voice_when_final_voiceover_is_missing(self):
        self.orchestrator().run(self.input_dir, "lesson")
        self.assertEqual(len(self.tts.calls), 1)
        self.layout.final_voiceover.unlink()
        job = self.orchestrator().run(self.input_dir, "lesson")
        self.assertEqual(job.status, JobStatus.COMPLETED)
        self.assertEqual(len(self.tts.calls), 2)
        self.assertEqual(job.stages["translation"].attempts, 1)
        self.assertIn("reused from previous run", job.stages["translation"].note)
        self.assertTrue(self.layout.final_voiceover.is_file())


def layout_file(layout, name: str) -> Path:
    return layout.segments_dir / name


class ResumeAndForceTests(WorkflowTestCase):
    def test_resume_reuses_all_completed_stages(self):
        orch = self.orchestrator()
        first = orch.run(self.input_dir, "lesson")
        self.assertEqual(first.status, JobStatus.COMPLETED)
        self.assertEqual(len(self.translation.calls), 1)
        self.assertEqual(len(self.tts.calls), 1)

        second = orch.run(self.input_dir, "lesson")
        self.assertEqual(second.job_id, first.job_id)
        self.assertEqual(second.status, JobStatus.COMPLETED)
        self.assertEqual(len(self.translation.calls), 1)
        self.assertEqual(len(self.tts.calls), 1)
        self.assertEqual(second.stages["input"].attempts, 2)  # input is always re-discovered
        self.assertEqual(second.stages["translation"].attempts, 1)
        self.assertEqual(second.stages["voice"].attempts, 1)
        self.assertIn("reused from previous run", second.stages["translation"].note)
        self.assertIn("reused from previous run", second.stages["voice"].note)
        self.assertTrue(self.layout.final_voiceover.is_file())
        self.assertEqual(self.report()["status"], "completed")

    def test_deleting_translated_srt_reruns_translation_but_not_voice(self):
        orch = self.orchestrator()
        orch.run(self.input_dir, "lesson")
        self.layout.translated_srt.unlink()
        job = orch.run(self.input_dir, "lesson")
        self.assertEqual(job.status, JobStatus.COMPLETED)
        self.assertEqual(len(self.translation.calls), 2)
        self.assertEqual(len(self.tts.calls), 1)
        self.assertIn("reused from previous run", job.stages["voice"].note)
        self.assertTrue(self.layout.translated_srt.is_file())

    def test_force_clears_course_outputs_and_starts_a_new_job(self):
        orch = self.orchestrator()
        first = orch.run(self.input_dir, "lesson")
        stale = write_text(self.layout.root / "stale.txt", "old")
        second = orch.run(self.input_dir, "lesson", force=True)

        self.assertNotEqual(second.job_id, first.job_id)
        self.assertEqual(second.status, JobStatus.COMPLETED)
        self.assertFalse(stale.exists())
        self.assertEqual(len(self.translation.calls), 2)
        self.assertEqual(len(self.tts.calls), 2)
        self.assertTrue(self.translation.calls[-1]["force"])
        self.assertFalse(self.translation.calls[-1]["reuse_existing"])
        self.assertTrue(self.tts.calls[-1]["force"])
        self.assertEqual(second.stages["translation"].attempts, 1)
        self.assertEqual(second.stages["voice"].attempts, 1)
        self.assertTrue(self.layout.final_voiceover.is_file())

    def test_resume_false_also_starts_clean(self):
        orch = self.orchestrator()
        first = orch.run(self.input_dir, "lesson")
        second = orch.run(self.input_dir, "lesson", resume=False)
        self.assertNotEqual(second.job_id, first.job_id)
        self.assertEqual(len(self.translation.calls), 2)
        self.assertTrue(self.translation.calls[-1]["force"])

    def test_changed_input_reruns_translation_and_voice_with_force(self):
        orch = self.orchestrator()
        first = orch.run(self.input_dir, "lesson")
        self.assertEqual(len(parse_srt_file(self.layout.translated_srt)), 3)

        make_srt(self.srt_path, UPDATED_SRT_TEXTS)
        second = orch.run(self.input_dir, "lesson")
        self.assertEqual(second.job_id, first.job_id)
        self.assertEqual(second.status, JobStatus.COMPLETED)
        self.assertEqual(len(self.translation.calls), 2)
        self.assertTrue(self.translation.calls[-1]["force"])
        self.assertEqual(len(parse_srt_file(self.layout.translated_srt)), 4)
        self.assertEqual(len(self.tts.calls), 2)
        self.assertTrue(self.tts.calls[-1]["force"])
        self.assertEqual([s.index for s in self.tts.calls[-1]["sections"]], [1, 2, 3, 4])
        self.assertEqual(self.layout.original_srt.read_bytes(), self.srt_path.read_bytes())
        self.assertEqual(
            sorted(p.name for p in self.layout.segments_dir.glob("lesson_Dub_*.wav")),
            [f"lesson_Dub_{i:04d}.wav" for i in (1, 2, 3, 4)],
        )
        report = self.report()
        self.assertEqual(report["translation"]["total_cues"], 4)
        self.assertEqual(report["voice"]["sections_completed"], 4)

    def test_corrupt_job_json_raises_and_force_recovers(self):
        orch = self.orchestrator()
        orch.run(self.input_dir, "lesson")
        self.layout.job_file.write_text("{not valid json", encoding="utf-8")
        with self.assertRaises(StatePersistenceError) as ctx:
            orch.run(self.input_dir, "lesson")
        self.assertEqual(ctx.exception.code, "JOB_STATE_CORRUPT")
        recovered = orch.run(self.input_dir, "lesson", force=True)
        self.assertEqual(recovered.status, JobStatus.COMPLETED)


class StageToggleTests(WorkflowTestCase):
    def test_voice_disabled_is_skipped(self):
        settings = make_settings(self.root, voice=False)
        job = Orchestrator(settings, adapters=AdapterSet(self.translation, self.tts, self.ocr), job_manager=self.job_manager).run(
            self.input_dir, "lesson"
        )
        self.assertEqual(job.stages["voice"].status, StageStatus.SKIPPED)
        self.assertTrue(job.stages["voice"].optional)
        self.assertIn("voice stage disabled", job.stages["voice"].note)
        self.assertEqual(job.status, JobStatus.COMPLETED)
        self.assertEqual(self.tts.calls, [])
        self.assertFalse(self.layout.final_voiceover.exists())
        report = self.report()
        self.assertIsNone(report["voice"])
        self.assertIsNone(report["artifacts"]["final_voiceover"])

    def test_translation_disabled_skips_translation_and_voice(self):
        settings = make_settings(self.root, translation=False)
        job = Orchestrator(settings, adapters=AdapterSet(self.translation, self.tts, self.ocr), job_manager=self.job_manager).run(
            self.input_dir, "lesson"
        )
        self.assertEqual(job.stages["translation"].status, StageStatus.SKIPPED)
        self.assertIn("translation stage disabled", job.stages["translation"].note)
        self.assertEqual(job.stages["voice"].status, StageStatus.SKIPPED)
        self.assertIn("translation stage was not run", job.stages["voice"].note)
        self.assertEqual(self.translation.calls, [])
        self.assertEqual(self.tts.calls, [])
        self.assertEqual(job.status, JobStatus.COMPLETED)

    def test_ocr_disabled_with_images_is_skipped(self):
        (self.input_dir / "page.png").write_bytes(b"\x89PNG")
        settings = make_settings(self.root, ocr=False)
        job = Orchestrator(settings, adapters=AdapterSet(self.translation, self.tts, self.ocr), job_manager=self.job_manager).run(
            self.input_dir, "lesson"
        )
        self.assertEqual(job.stages["ocr"].status, StageStatus.SKIPPED)
        self.assertIn("OCR stage disabled", job.stages["ocr"].note)
        self.assertEqual(self.ocr.calls, [])
        self.assertEqual(job.status, JobStatus.COMPLETED)
        self.assertIsNone(self.report()["ocr"])

    def test_skipping_stage_with_previous_artifacts_mentions_them(self):
        orch = self.orchestrator()
        orch.run(self.input_dir, "lesson")
        settings = make_settings(self.root, voice=False)
        orch2 = Orchestrator(settings, adapters=AdapterSet(self.translation, self.tts, self.ocr), job_manager=self.job_manager)
        job = orch2.run(self.input_dir, "lesson")
        self.assertEqual(job.stages["voice"].status, StageStatus.SKIPPED)
        self.assertIn("Artifacts from the previous run remain on disk", job.stages["voice"].note)
        self.assertTrue(self.layout.final_voiceover.is_file())
        report = self.report()
        self.assertIsNone(report["artifacts"]["final_voiceover"])


class OrchestratorQueryTests(WorkflowTestCase):
    def test_list_courses(self):
        orch = self.orchestrator()
        self.assertEqual(orch.list_courses(), [])
        job = orch.run(self.input_dir, "lesson")
        entries = orch.list_courses()
        self.assertEqual(len(entries), 1)
        self.assertEqual(entries[0]["course"], "lesson")
        self.assertEqual(entries[0]["job_id"], job.job_id)
        self.assertEqual(entries[0]["status"], "completed")
        self.assertEqual(entries[0]["output_dir"], str(self.layout.root))

    def test_report_falls_back_to_building_when_report_file_missing(self):
        orch = self.orchestrator()
        job = orch.run(self.input_dir, "lesson")
        self.layout.report_file.unlink()
        report = orch.report("lesson")
        self.assertEqual(report["job_id"], job.job_id)
        self.assertEqual(report["status"], "completed")
        self.assertEqual(report["audio_timing"]["synchronized_with_video"], False)


if __name__ == "__main__":
    unittest.main()
