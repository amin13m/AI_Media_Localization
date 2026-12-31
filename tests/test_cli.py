"""CLI tests for ``main.py`` (argument parsing, exit codes, queries)."""
from __future__ import annotations

import contextlib
import io
import json
import logging
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import yaml

from tests.helpers import (
    FakeOcrAdapter,
    FakeTranslationAdapter,
    FakeTtsAdapter,
    make_srt,
    write_text,
)

import main as cli
from engine.core.orchestrator import Orchestrator
from engine.core.pipeline_context import AdapterSet
from engine.utils.files import read_json


def _reset_engine_logging() -> None:
    logger = logging.getLogger("amle")
    for handler in list(logger.handlers):
        logger.removeHandler(handler)
        try:
            handler.close()
        except Exception:
            pass
    logger.addHandler(logging.NullHandler())
    logger.propagate = False


class CliTests(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.root = Path(self._tmp.name)
        self.input_dir = self.root / "input"
        self.input_dir.mkdir()
        self.srt_path = make_srt(self.input_dir / "episode.srt", ["Hello world", "Second line", "Third line"])
        projects = self.root / "projects"
        for name in ("translation", "tts", "ocr"):
            (projects / name).mkdir(parents=True)
        (projects / "tts" / "config").mkdir()
        (projects / "tts" / "config" / "config.yaml").write_text("project: {}\n", encoding="utf-8")
        (projects / "ocr" / "main.py").write_text("# dummy ocr entry point\n", encoding="utf-8")
        self.config_path = self.root / "engine_test.yaml"
        self.config = {
            "paths": {
                "outputs_dir": str(self.root / "outputs"),
                "logs_dir": str(self.root / "logs"),
                "translation_project": str(projects / "translation"),
                "tts_project": str(projects / "tts"),
                "ocr_project": str(projects / "ocr"),
            },
            "stages": {"ocr": True, "translation": True, "voice": True},
            "translation": {"preflight": False},
            "tts": {"config_file": "config/config.yaml"},
            "logging": {"level": "WARNING", "console": False},
        }
        self._write_config()
        self.translation = FakeTranslationAdapter()
        self.tts = FakeTtsAdapter()
        self.ocr = FakeOcrAdapter()

    def tearDown(self):
        _reset_engine_logging()
        self._tmp.cleanup()

    def _write_config(self, **overrides):
        cfg = json.loads(json.dumps(self.config))
        for section, values in overrides.items():
            cfg[section].update(values)
        self.config_path.write_text(yaml.safe_dump(cfg), encoding="utf-8")

    def run_cli(self, argv: list[str]) -> tuple[int, str, str]:
        out, err = io.StringIO(), io.StringIO()
        with mock.patch.object(
            Orchestrator,
            "default_adapters",
            lambda orch: AdapterSet(self.translation, self.tts, self.ocr),
            create=True,
        ):
            with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
                code = cli.main(argv)
        return code, out.getvalue(), err.getvalue()

    # ------------------------------------------------------------------ tests
    def test_run_success_status_list_report(self):
        code, out, err = self.run_cli(
            ["run", "--course", "ep1", "--input", str(self.input_dir), "--config", str(self.config_path)]
        )
        self.assertEqual(code, 0, err)
        self.assertIn("Status  : completed", out)
        self.assertIn("ep1", out)
        self.assertIn("translation", out)
        self.assertIn("voice", out)
        self.assertEqual(err, "")

        job_file = self.root / "outputs" / "ep1" / "metadata" / "job.json"
        report_file = self.root / "outputs" / "ep1" / "metadata" / "processing_report.json"
        self.assertTrue(job_file.is_file())
        self.assertTrue(report_file.is_file())
        self.assertEqual(read_json(job_file)["status"], "completed")

        code, out, err = self.run_cli(
            ["status", "--course", "ep1", "--config", str(self.config_path), "--json"]
        )
        self.assertEqual(code, 0, err)
        payload = json.loads(out)
        self.assertEqual(payload["course_name"], "ep1")
        self.assertEqual(payload["status"], "completed")

        code, out, err = self.run_cli(["status", "--course", "ep1", "--config", str(self.config_path)])
        self.assertEqual(code, 0, err)
        self.assertIn("Status  : completed", out)
        self.assertIn("segments=3/3", out)
        self.assertIn("final_audio=yes", out)
        self.assertIn("cues translated=3/3", out)
        self.assertIn("Report  :", out)

        code, out, err = self.run_cli(["list", "--config", str(self.config_path), "--json"])
        self.assertEqual(code, 0, err)
        entries = json.loads(out)
        self.assertEqual([e["course"] for e in entries], ["ep1"])
        self.assertEqual(entries[0]["status"], "completed")

        code, out, err = self.run_cli(["list", "--config", str(self.config_path)])
        self.assertEqual(code, 0, err)
        self.assertIn("ep1", out)
        self.assertIn("completed", out)

        saved = self.root / "report_copy.json"
        code, out, err = self.run_cli(
            ["report", "--course", "ep1", "--config", str(self.config_path), "--save", str(saved)]
        )
        self.assertEqual(code, 0, err)
        self.assertIn("Report written to", out)
        report = read_json(saved)
        self.assertEqual(report["status"], "completed")
        self.assertIs(report["audio_timing"]["synchronized_with_video"], False)

        code, out, err = self.run_cli(["report", "--course", "ep1", "--config", str(self.config_path)])
        self.assertEqual(code, 0, err)
        self.assertEqual(json.loads(out)["voice"]["sections_completed"], 3)

    def test_run_json_flag_and_default_course_name_from_input_dir(self):
        code, out, err = self.run_cli(
            ["run", "--input", str(self.input_dir), "--config", str(self.config_path), "--json"]
        )
        self.assertEqual(code, 0, err)
        payload = json.loads(out)
        self.assertEqual(payload["course_name"], "input")
        self.assertEqual(payload["status"], "completed")
        self.assertTrue((self.root / "outputs" / "input" / "audio" / "final_voiceover.wav").is_file())

    def test_exit_code_partial_when_translation_partially_fails(self):
        self.translation.fail_positions = {2}
        code, out, err = self.run_cli(
            ["run", "--course", "ep2", "--input", str(self.input_dir), "--config", str(self.config_path)]
        )
        self.assertEqual(code, cli.EXIT_PARTIAL)
        self.assertIn("Status  : partial", out)
        self.assertIn("TRANSLATION_INCOMPLETE", out)

    def test_exit_code_failed_when_translation_backend_unreachable(self):
        self.translation.mode = "raise"
        code, out, err = self.run_cli(
            ["run", "--course", "ep3", "--input", str(self.input_dir), "--config", str(self.config_path)]
        )
        self.assertEqual(code, cli.EXIT_FAILED)
        self.assertIn("Status  : failed", out)
        self.assertIn("TRANSLATION_BACKEND_UNREACHABLE", out)
        # failed stage + failed job -> job.json holds the structured error
        job = read_json(self.root / "outputs" / "ep3" / "metadata" / "job.json")
        self.assertEqual(job["status"], "failed")
        error = job["stages"]["translation"]["error"]
        self.assertEqual(error["code"], "TRANSLATION_BACKEND_UNREACHABLE")
        self.assertTrue(error["traceback"])

    def test_exit_code_ok_with_warnings(self):
        self.translation.warning = True
        code, out, err = self.run_cli(
            ["run", "--course", "ep4", "--input", str(self.input_dir), "--config", str(self.config_path)]
        )
        self.assertEqual(code, cli.EXIT_OK)
        self.assertIn("Status  : completed_with_warnings", out)
        self.assertIn("warning:", out)

    def test_stage_flags_override_config(self):
        code, out, err = self.run_cli(
            [
                "run", "--course", "ep5", "--input", str(self.input_dir),
                "--config", str(self.config_path), "--no-voice", "--no-translation", "--no-ocr",
            ]
        )
        self.assertEqual(code, 0, err)
        self.assertEqual(self.translation.calls, [])
        self.assertEqual(self.tts.calls, [])
        job = read_json(self.root / "outputs" / "ep5" / "metadata" / "job.json")
        self.assertEqual(job["stages"]["translation"]["status"], "skipped")
        self.assertEqual(job["stages"]["voice"]["status"], "skipped")
        self.assertEqual(job["stages"]["ocr"]["status"], "skipped")
        self.assertEqual(job["stages"]["input"]["status"], "completed")

    def test_resume_then_force_via_flags(self):
        argv = ["run", "--course", "ep6", "--input", str(self.input_dir), "--config", str(self.config_path)]
        self.assertEqual(self.run_cli(argv)[0], 0)
        self.assertEqual(len(self.translation.calls), 1)
        # resume: reused
        self.assertEqual(self.run_cli(argv)[0], 0)
        self.assertEqual(len(self.translation.calls), 1)
        # --force: clean re-run
        code, out, err = self.run_cli(argv + ["--force"])
        self.assertEqual(code, 0, err)
        self.assertEqual(len(self.translation.calls), 2)
        self.assertTrue(self.translation.calls[-1]["force"])
        # --no-resume behaves like --force
        code, out, err = self.run_cli(argv + ["--no-resume"])
        self.assertEqual(code, 0, err)
        self.assertEqual(len(self.translation.calls), 3)

    def test_missing_course_errors(self):
        code, out, err = self.run_cli(["status", "--course", "nope", "--config", str(self.config_path)])
        self.assertEqual(code, cli.EXIT_FAILED)
        self.assertIn("JOB_NOT_FOUND", err)

        code, out, err = self.run_cli(["report", "--course", "nope", "--config", str(self.config_path)])
        self.assertEqual(code, cli.EXIT_FAILED)
        self.assertIn("JOB_NOT_FOUND", err)

    def test_missing_config_file_errors(self):
        code, out, err = self.run_cli(
            ["run", "--course", "x", "--input", str(self.input_dir), "--config", str(self.root / "missing.yaml")]
        )
        self.assertEqual(code, cli.EXIT_FAILED)
        self.assertIn("CONFIG_NOT_FOUND", err)

    def test_missing_project_paths_are_reported_before_running(self):
        self._write_config(paths={"translation_project": str(self.root / "no_translation_project")})
        code, out, err = self.run_cli(
            ["run", "--course", "ep7", "--input", str(self.input_dir), "--config", str(self.config_path)]
        )
        self.assertEqual(code, cli.EXIT_FAILED)
        self.assertIn("Configuration error", err)
        self.assertIn("translation project directory not found", err)
        self.assertFalse((self.root / "outputs" / "ep7").exists())
        self.assertEqual(self.translation.calls, [])

    def test_parser_accepts_documented_example_command(self):
        parser = cli.build_parser()
        args = parser.parse_args(
            ["run", "--course", "episode1", "--input", r"examples\smoke_translation", "--no-ocr",
             "--tts-engine", "xtts", "--tts-voice", "male1", "--log-level", "DEBUG"]
        )
        self.assertEqual(args.command, "run")
        self.assertEqual(args.course, "episode1")
        self.assertFalse(args.ocr)
        self.assertEqual(args.tts_engine, "xtts")
        self.assertEqual(args.tts_voice, "male1")
        self.assertEqual(args.log_level, "DEBUG")

    def test_list_with_no_jobs(self):
        code, out, err = self.run_cli(["list", "--config", str(self.config_path)])
        self.assertEqual(code, 0, err)
        self.assertIn("No course jobs found", out)


class DefaultConfigCliTests(unittest.TestCase):
    def test_shipped_config_is_accepted_by_cli_parser_and_loader(self):
        parser = cli.build_parser()
        args = parser.parse_args(["list", "--config", str(cli.Path(__file__).resolve().parents[1] / "configs" / "engine.yaml")])
        settings = cli._load_settings(args)
        self.assertEqual(settings.validate_project_paths(translation=True, tts=True, ocr=True), [])
        self.assertEqual(settings.stages.ocr, True)
        self.assertEqual(settings.translation.preflight, True)
        self.assertEqual(settings.tts.merge_final, True)


if __name__ == "__main__":
    unittest.main()
