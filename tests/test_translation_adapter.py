"""Tests for the translation adapter (``str to dub``).

Most tests inject a lightweight fake module bundle with the same contract as
the project; one integration test uses the project's *real* light modules
(``config``, ``modules.srt_reader``, ``modules.chunker``, ``modules.file_manager``)
with only the Ollama-calling ``TranslationService`` replaced.
"""
from __future__ import annotations

import http.server
import json
import re
import socket
import tempfile
import threading
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

from tests.helpers import HAVE_STR_TO_DUB, STR_TO_DUB_DIR, make_srt, write_text

from engine.adapters.project_loader import project_import_context
from engine.adapters.translation_adapter import TranslationAdapter
from engine.core.exceptions import (
    AdapterDependencyError,
    TranslationBackendError,
    TranslationInputError,
)
from engine.models.schemas import ChunkStatus
from engine.utils.files import sha256_file, write_json_atomic
from engine.utils.srt import parse_srt_file


def make_fake_modules(state: dict) -> SimpleNamespace:
    """Fake project modules mirroring the verified ``str to dub`` contract."""

    class FakeConfig:
        MODEL = "fake-model:7b"
        OLLAMA_URL = "http://127.0.0.1:9/api/chat"
        MAX_RETRY = 3
        WORD_DIFFERENCE = 40
        TEMPERATURE = 0.2
        TOP_P = 0.9
        CHUNK_LINES = 10  # unused by the project, kept to verify the snapshot only

    class SRTReader:
        @staticmethod
        def read(path):
            cues = parse_srt_file(path)
            return [" ".join(c.text.split()) for c in cues if c.text.strip()]

    class Chunker:
        @staticmethod
        def split(lines, size=20):
            return [list(lines[i:i + size]) for i in range(0, len(lines), size)] or [[]]

    class FileManager:
        @staticmethod
        def save_text(path, text):
            Path(path).parent.mkdir(parents=True, exist_ok=True)
            Path(path).write_text(text, encoding="utf-8")

        @staticmethod
        def load_text(path):
            return Path(path).read_text(encoding="utf-8")

    class TranslationService:
        def __init__(self):
            state["service_instances"] = state.get("service_instances", 0) + 1

        def translate_chunk(self, chunk, output_file):
            output_file = Path(output_file)
            number = int(re.search(r"chunk_(\d+)_fa", output_file.name).group(1))
            state["calls"].append({"number": number, "chunk": list(chunk)})

            fail_plan = state.get("fail_plan", {})
            if number in fail_plan:
                remaining = fail_plan[number]
                if remaining != "always" and remaining > 0:
                    fail_plan[number] = remaining - 1
                    return False
                if remaining == "always":
                    return False

            if number in state.get("misalign_chunks", set()):
                lines = list(chunk)[:-1] or ["only one line"]
            else:
                lines = [f"ترجمه‌ی {i + 1}: {line}" for i, line in enumerate(chunk)]
            FileManager.save_text(output_file, "\n".join(lines))

            if number in state.get("warning_chunks", set()):
                report_dir = output_file.parent.parent / "reports"
                report_dir.mkdir(parents=True, exist_ok=True)
                with open(report_dir / "quality_report.log", "a", encoding="utf-8") as handle:
                    handle.write("=" * 70 + "\n")
                    handle.write(f"Chunk      : {output_file.stem}\n")
                    handle.write("Status     : WARNING\n")
                    handle.write("Retry      : 3\n")
                    handle.write("Reason     : Word difference >40.0%\n\n")
                    handle.write("Last Translation\n")
                    handle.write("-" * 70 + "\n")
                    handle.write("\n".join(lines))
                    handle.write("\n\n")
            return True

    return SimpleNamespace(
        config=FakeConfig,
        SRTReader=SRTReader,
        Chunker=Chunker,
        Translator=object,
        TranslationService=TranslationService,
        FileManager=FileManager,
    )


class _FakeProjectMixin:
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.root = Path(self._tmp.name)
        self.project_dir = self.root / "fake_translation_project"
        self.project_dir.mkdir()
        (self.project_dir / "config.py").write_text("# fake config\n", encoding="utf-8")
        (self.project_dir / "modules").mkdir()
        self.source = make_srt(self.root / "input" / "lesson.srt", ["Hello world", "Second line", "Third line", "Fourth line"])
        self.work_dir = self.root / "outputs" / "course" / "work" / "translation"
        self.translated = self.root / "outputs" / "course" / "subtitles" / "translated_fa.srt"
        self.state = {"calls": []}
        self.modules = make_fake_modules(self.state)

    def tearDown(self):
        self._tmp.cleanup()

    def adapter(self, **kwargs) -> TranslationAdapter:
        kwargs.setdefault("preflight", False)
        kwargs.setdefault("modules", self.modules)
        return TranslationAdapter(self.project_dir, **kwargs)


class TranslationAdapterTests(_FakeProjectMixin, unittest.TestCase):
    def test_successful_translation_preserves_cues_and_writes_intermediates(self):
        adapter = self.adapter(chunk_lines=2)
        result = adapter.translate_srt(self.source, self.work_dir, self.translated)

        self.assertEqual(result.total_cues, 4)
        self.assertEqual(result.translatable_cues, 4)
        self.assertEqual(result.translated_cues, 4)
        self.assertEqual(result.chunk_size, 2)
        self.assertEqual(len(result.chunks), 2)
        self.assertTrue(all(c.status == ChunkStatus.COMPLETED for c in result.chunks))
        self.assertEqual(result.fallback_cue_indices, [])
        self.assertEqual(result.errors, [])
        self.assertEqual(result.warnings, [])
        self.assertEqual(result.translated_srt, str(self.translated))
        self.assertEqual(result.backend, "ollama:fake-model:7b")
        self.assertEqual(result.config_snapshot["MODEL"], "fake-model:7b")
        self.assertEqual(result.config_snapshot["CHUNK_LINES"], 10)
        self.assertGreaterEqual(result.duration_sec, 0.0)

        # intermediate files
        for rel in (
            "chunks/chunk_001.txt",
            "chunks/chunk_002.txt",
            "translated/chunk_001_fa.txt",
            "translated/chunk_002_fa.txt",
        ):
            self.assertTrue((self.work_dir / rel).is_file(), rel)
        self.assertEqual(self.state["service_instances"], 1)

        # translated SRT keeps indices and timestamps and has Persian text
        src_cues = parse_srt_file(self.source)
        out_cues = parse_srt_file(self.translated)
        self.assertEqual([(c.index, c.start_ms, c.end_ms) for c in src_cues], [(c.index, c.start_ms, c.end_ms) for c in out_cues])
        for i, cue in enumerate(out_cues, start=1):
            position_in_chunk = (i - 1) % 2 + 1
            self.assertEqual(cue.text, f"ترجمه‌ی {position_in_chunk}: " + src_cues[i - 1].text)

        self.assertEqual([c["number"] for c in self.state["calls"]], [1, 2])
        self.assertEqual(self.state["calls"][0]["chunk"], ["Hello world", "Second line"])
        self.assertEqual([c.source_cue_indices for c in result.chunks], [[1, 2], [3, 4]])

    def test_existing_valid_chunk_files_are_reused_without_calling_service(self):
        adapter = self.adapter(chunk_lines=2)
        adapter.translate_srt(self.source, self.work_dir, self.translated)
        self.assertEqual(len(self.state["calls"]), 2)
        first_chunk0_line2 = parse_srt_file(self.translated)[1].text
        chunk1_before = sha256_file(self.work_dir / "translated" / "chunk_001_fa.txt")

        # A warning recorded for chunk 2 in the project report log is picked up
        # when the chunk is reused.
        report_dir = self.work_dir / "reports"
        report_dir.mkdir(parents=True, exist_ok=True)
        with open(report_dir / "quality_report.log", "a", encoding="utf-8") as handle:
            handle.write("=" * 70 + "\nChunk      : chunk_002_fa\nStatus     : WARNING\nReason     : Length ratio\n\n")

        second = adapter.translate_srt(self.source, self.work_dir, self.translated, reuse_existing=True)
        self.assertEqual(len(self.state["calls"]), 2, "service must not be called for valid reused chunks")
        self.assertEqual(sha256_file(self.work_dir / "translated" / "chunk_001_fa.txt"), chunk1_before)
        self.assertEqual([c.status for c in second.chunks], [ChunkStatus.REUSED, ChunkStatus.SAVED_WITH_WARNING])
        self.assertEqual([c.reused for c in second.chunks], [True, True])
        self.assertEqual(second.chunks[1].warning_reason, "Length ratio")
        self.assertIn("chunk 2: saved with quality warning after max retries (Length ratio)", second.warnings)
        self.assertEqual(second.translated_cues, 4)
        self.assertEqual(parse_srt_file(self.translated)[1].text, first_chunk0_line2)

    def test_force_ignores_existing_chunks_and_regenerates(self):
        adapter = self.adapter(chunk_lines=2)
        adapter.translate_srt(self.source, self.work_dir, self.translated)
        self.assertEqual(len(self.state["calls"]), 2)
        result = adapter.translate_srt(self.source, self.work_dir, self.translated, force=True)
        self.assertEqual(len(self.state["calls"]), 4)
        self.assertTrue(all(c.status == ChunkStatus.COMPLETED and not c.reused for c in result.chunks))

    def test_chunk_saved_with_quality_warning_is_reported(self):
        self.state["warning_chunks"] = {1}
        result = self.adapter(chunk_lines=2).translate_srt(self.source, self.work_dir, self.translated)
        self.assertEqual(result.chunks[0].status, ChunkStatus.SAVED_WITH_WARNING)
        self.assertEqual(result.chunks[0].warning_reason, "Word difference >40.0%")
        self.assertIn("chunk 1: saved with quality warning after max retries (Word difference >40.0%)", result.warnings)
        self.assertEqual(result.translated_cues, 4)

    def test_failed_chunk_retries_then_falls_back_to_source_cues(self):
        self.state["fail_plan"] = {1: 1}  # first attempt fails, second succeeds after engine retry
        result = self.adapter(chunk_lines=2, max_chunk_attempts=2).translate_srt(self.source, self.work_dir, self.translated)
        self.assertEqual(result.chunks[0].status, ChunkStatus.COMPLETED)
        self.assertEqual(result.chunks[0].attempts, 2)
        self.assertEqual(result.translated_cues, 4)

        # now fail permanently for chunk 1
        (self.work_dir / "translated" / "chunk_001_fa.txt").unlink()
        self.state["fail_plan"] = {1: "always"}
        result = self.adapter(chunk_lines=2, max_chunk_attempts=2).translate_srt(self.source, self.work_dir, self.translated)
        self.assertEqual(result.chunks[0].status, ChunkStatus.FAILED)
        self.assertEqual(result.chunks[0].attempts, 2)
        self.assertTrue(result.chunks[0].error.startswith("translate_chunk returned False"))
        self.assertIn("model=fake-model:7b", result.chunks[0].error)
        self.assertEqual(result.chunks[1].status, ChunkStatus.REUSED)
        self.assertEqual(result.translated_cues, 2)
        self.assertEqual(result.fallback_cue_indices, [1, 2])
        self.assertEqual(sorted(result.fallback_cue_texts), ["1", "2"])
        self.assertEqual(len(result.errors), 1)
        self.assertTrue(any("remain in the source language" in w for w in result.warnings))
        out = parse_srt_file(self.translated)
        self.assertEqual([c.text for c in out[:2]], ["Hello world", "Second line"])
        self.assertTrue(all("ترجمه" in c.text for c in out[2:]))

    def test_total_failure_writes_no_translated_srt(self):
        self.state["fail_plan"] = {1: "always", 2: "always"}
        result = self.adapter(chunk_lines=2, max_chunk_attempts=1).translate_srt(self.source, self.work_dir, self.translated)
        self.assertEqual(result.translated_cues, 0)
        self.assertIsNone(result.translated_srt)
        self.assertFalse(self.translated.exists())
        self.assertEqual(result.fallback_cue_indices, [1, 2, 3, 4])
        self.assertEqual(len(result.failed_chunks), 2)
        self.assertIn("no cues were translated; translated SRT was not written", result.errors)

    def test_misaligned_chunk_keeps_cues_as_fallback_with_alignment_issue(self):
        # chunk 1 = cues 1..3 (3 lines), chunk 2 = cue 4 (1 line). Only chunk 1
        # returns a wrong number of translated lines (2 instead of 3).
        self.state["misalign_chunks"] = {1}
        result = self.adapter(chunk_lines=3).translate_srt(self.source, self.work_dir, self.translated)
        self.assertEqual([c.status for c in result.chunks], [ChunkStatus.COMPLETED, ChunkStatus.COMPLETED])
        self.assertEqual(len(result.alignment_issues), 1)
        self.assertIn("chunk 1: expected 3 translated line(s), got 2", result.alignment_issues[0])
        self.assertIn("cue(s) kept in original language and marked as fallback", result.alignment_issues[0])
        self.assertEqual(result.translated_cues, 1)
        self.assertEqual(result.fallback_cue_indices, [1, 2, 3])
        out = parse_srt_file(self.translated)
        self.assertEqual([c.text for c in out[:3]], ["Hello world", "Second line", "Third line"])
        self.assertIn("ترجمه‌ی 1: Fourth line", out[3].text)

    def test_empty_or_missing_source_srt(self):
        with self.assertRaises(TranslationInputError) as ctx:
            self.adapter().translate_srt(self.root / "missing.srt", self.work_dir, self.translated)
        self.assertEqual(ctx.exception.code, "SRT_NOT_FOUND")

        empty = write_text(self.root / "empty.srt", "")
        with self.assertRaises(TranslationInputError) as ctx:
            self.adapter().translate_srt(empty, self.work_dir, self.translated)
        self.assertEqual(ctx.exception.code, "SRT_EMPTY")

    def test_srt_reader_count_mismatch_is_detected(self):
        self.modules.SRTReader = SimpleNamespace(read=lambda path: ["only one"])
        with self.assertRaises(TranslationInputError) as ctx:
            self.adapter().translate_srt(self.source, self.work_dir, self.translated)
        self.assertEqual(ctx.exception.code, "SRT_READER_MISMATCH")

    def test_missing_project_directory(self):
        adapter = TranslationAdapter(self.root / "nope", preflight=False)
        with self.assertRaises(Exception) as ctx:
            adapter.translate_srt(self.source, self.work_dir, self.translated)
        self.assertEqual(getattr(ctx.exception, "code", None), "TRANSLATION_PROJECT_NOT_FOUND")

    def test_missing_python_dependency_maps_to_adapter_dependency_error(self):
        adapter = TranslationAdapter(self.project_dir, preflight=False)
        with mock.patch(
            "engine.adapters.translation_adapter.importlib.import_module",
            side_effect=ModuleNotFoundError("No module named 'pysrt'", name="pysrt"),
        ):
            with self.assertRaises(AdapterDependencyError) as ctx:
                adapter.translate_srt(self.source, self.work_dir, self.translated)
        self.assertEqual(ctx.exception.code, "TRANSLATION_DEPENDENCY_MISSING")
        self.assertEqual(ctx.exception.details["missing_module"], "pysrt")


class _TagsHandler(http.server.BaseHTTPRequestHandler):
    models_payload: dict = {"models": []}

    def do_GET(self):  # noqa: N802
        if self.path == "/api/tags":
            body = json.dumps(self.models_payload).encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
        else:
            self.send_response(404)
            self.end_headers()

    def log_message(self, *args):
        pass


class TranslationPreflightTests(_FakeProjectMixin, unittest.TestCase):
    def _serve(self, models: list[dict]):
        handler = type("Handler", (_TagsHandler,), {"models_payload": {"models": models}})
        server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), handler)
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        return f"http://127.0.0.1:{server.server_address[1]}/api/chat"

    def test_preflight_passes_when_model_installed(self):
        url = self._serve([{"name": "qwen2.5:14b", "model": "qwen2.5:14b"}, {"name": "fake-model:7b"}])
        self.modules.config.OLLAMA_URL = url
        result = self.adapter(preflight=True).translate_srt(self.source, self.work_dir, self.translated)
        self.assertEqual(result.translated_cues, 4)

    def test_preflight_accepts_implicit_latest_tag(self):
        url = self._serve([{"name": "fake-model:latest"}])
        self.modules.config.OLLAMA_URL = url
        self.modules.config.MODEL = "fake-model"
        result = self.adapter(preflight=True).translate_srt(self.source, self.work_dir, self.translated)
        self.assertEqual(result.translated_cues, 4)

    def test_preflight_reports_missing_model(self):
        url = self._serve([{"name": "other:latest"}])
        self.modules.config.OLLAMA_URL = url
        with self.assertRaises(TranslationBackendError) as ctx:
            self.adapter(preflight=True).translate_srt(self.source, self.work_dir, self.translated)
        self.assertEqual(ctx.exception.code, "TRANSLATION_MODEL_MISSING")
        self.assertEqual(ctx.exception.details["model"], "fake-model:7b")
        self.assertEqual(self.state["calls"], [])

    def test_preflight_reports_unreachable_backend(self):
        sock = socket.socket()
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
        sock.close()
        self.modules.config.OLLAMA_URL = f"http://127.0.0.1:{port}/api/chat"
        with self.assertRaises(TranslationBackendError) as ctx:
            self.adapter(preflight=True).translate_srt(self.source, self.work_dir, self.translated)
        self.assertEqual(ctx.exception.code, "TRANSLATION_BACKEND_UNREACHABLE")
        self.assertTrue(ctx.exception.retryable)


@unittest.skipUnless(HAVE_STR_TO_DUB, "str to dub project or its light dependencies (pysrt, requests) not available")
class RealTranslationProjectModulesTests(unittest.TestCase):
    """Integration test using the project's real light modules."""

    def test_real_srt_reader_chunker_filemanager_with_fake_service(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            source = make_srt(
                root / "input.srt",
                ["First line", "Second line", "Third line", "Fourth line", "Fifth line"],
            )
            work_dir = root / "work"
            translated = root / "translated_fa.srt"

            calls = []

            with project_import_context(STR_TO_DUB_DIR, ("config", "modules")):
                import config as project_config
                from modules.chunker import Chunker
                from modules.file_manager import FileManager
                from modules.srt_reader import SRTReader

                class FakeService:
                    def translate_chunk(self, chunk, output_file):
                        calls.append(list(chunk))
                        lines = [f"ترجمه {i + 1}: {text}" for i, text in enumerate(chunk)]
                        FileManager.save_text(output_file, "\n".join(lines))
                        return True

                bundle = SimpleNamespace(
                    config=project_config,
                    SRTReader=SRTReader,
                    Chunker=Chunker,
                    Translator=object,
                    TranslationService=FakeService,
                    FileManager=FileManager,
                )
                adapter = TranslationAdapter(STR_TO_DUB_DIR, chunk_lines=2, preflight=False, modules=bundle)
                result = adapter.translate_srt(source, work_dir, translated)

            self.assertEqual(result.translated_cues, 5)
            self.assertEqual(result.total_cues, 5)
            self.assertEqual(result.chunk_size, 2)
            self.assertEqual([len(c) for c in calls], [2, 2, 1])
            self.assertEqual(result.config_snapshot["MODEL"], getattr(project_config, "MODEL"))
            self.assertEqual(result.backend, f"ollama:{project_config.MODEL}")
            out = parse_srt_file(translated)
            self.assertEqual([c.index for c in out], [1, 2, 3, 4, 5])
            self.assertTrue((work_dir / "chunks" / "chunk_003.txt").is_file())
            self.assertTrue((work_dir / "translated" / "chunk_003_fa.txt").is_file())
            # original project files untouched
            self.assertFalse((STR_TO_DUB_DIR / "translated_fa.srt").exists())


if __name__ == "__main__":
    unittest.main()
