"""Command-line entry point for the AI Media Localization Engine.

Examples::

    python main.py run --course episode1 --input "examples/smoke_translation" --no-ocr
    python main.py run --course episode1 --input "examples/smoke_translation" --no-ocr --force
    python main.py status --course episode1
    python main.py report --course episode1
    python main.py list

Exit codes for ``run``:
    0  job completed or completed with warnings
    1  job failed (or configuration / invocation error)
    2  job partially completed (some stages failed, usable outputs exist)
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any, Sequence

from engine.config.settings import EngineSettings
from engine.core.exceptions import EngineError
from engine.core.logging_utils import setup_logging
from engine.core.orchestrator import Orchestrator
from engine.models.schemas import JobRecord, JobStatus, StageRecord, StageStatus, to_json
from engine.utils.files import write_text_atomic

EXIT_OK = 0
EXIT_FAILED = 1
EXIT_PARTIAL = 2


def _configure_console() -> None:
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8", errors="replace")  # type: ignore[union-attr]
        except Exception:
            pass


def _add_common(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("--config", default=None, help="Path to engine YAML config (default: configs/engine.yaml if present)")
    parser.add_argument("--log-level", default=None, choices=["DEBUG", "INFO", "WARNING", "ERROR", "CRITICAL"],
                        help="Override logging.level from config")


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="ai-media-localization",
        description="Orchestration engine for OCR, Persian subtitle translation and Persian TTS voice-over.",
    )
    sub = parser.add_subparsers(dest="command", required=True)

    run_p = sub.add_parser("run", help="Run (or resume) a course job")
    run_p.add_argument("--input", required=True, help="Input directory containing .srt subtitles and/or images")
    run_p.add_argument("--course", default=None, help="Course name (default: input directory name); used for outputs/<course>/")
    _add_common(run_p)
    run_p.add_argument("--force", action="store_true", help="Discard previous course outputs/checkpoint and start clean")
    run_p.add_argument("--no-resume", action="store_true", help="Same as --force: ignore previous job state")
    run_p.add_argument("--ocr", action=argparse.BooleanOptionalAction, default=None, help="Enable/disable the OCR stage (config default)")
    run_p.add_argument("--translation", action=argparse.BooleanOptionalAction, default=None, help="Enable/disable subtitle translation")
    run_p.add_argument("--voice", action=argparse.BooleanOptionalAction, default=None, help="Enable/disable voice generation")
    run_p.add_argument("--tts-engine", default=None, choices=["f5", "xtts", "mana", "vits_fa"], help="Override tts.engine from the TTS project's config")
    run_p.add_argument("--tts-voice", default=None, help="Voice name from the TTS project's config/voices.yaml (default: its default voice)")
    run_p.add_argument("--json", action="store_true", help="Print the job record as JSON")

    status_p = sub.add_parser("status", help="Show the persisted job state of a course")
    status_p.add_argument("--course", required=True)
    _add_common(status_p)
    status_p.add_argument("--json", action="store_true")

    report_p = sub.add_parser("report", help="Print the processing report of a course")
    report_p.add_argument("--course", required=True)
    _add_common(report_p)
    report_p.add_argument("--save", default=None, help="Also write the report JSON to this path")

    list_p = sub.add_parser("list", help="List courses with a stored job")
    _add_common(list_p)
    list_p.add_argument("--json", action="store_true")
    return parser


def _load_settings(args: argparse.Namespace) -> EngineSettings:
    settings = EngineSettings.load(args.config)
    if getattr(args, "log_level", None):
        settings.log_level = args.log_level
    if args.command == "run":
        if args.ocr is not None:
            settings.stages.ocr = bool(args.ocr)
        if args.translation is not None:
            settings.stages.translation = bool(args.translation)
        if args.voice is not None:
            settings.stages.voice = bool(args.voice)
        if args.tts_engine:
            settings.tts.engine_override = args.tts_engine
        if args.tts_voice:
            settings.tts.voice = args.tts_voice
    return settings


def _stage_brief(record: StageRecord) -> str:
    if record.status == StageStatus.SKIPPED:
        return record.note or ""
    parts: list[str] = []
    if record.error is not None:
        parts.append(f"[{record.error.code}] {record.error.message}")
    m = record.metrics or {}
    name = record.name
    if name == "input" and "counts" in m:
        c = m["counts"]
        parts.append(
            f"subtitles={c.get('subtitles', 0)} images={c.get('images', 0)} "
            f"references={c.get('references', 0)} ignored={c.get('ignored', 0)}"
        )
        if m.get("primary_subtitle"):
            parts.append(f"primary={m['primary_subtitle']}")
    elif name == "ocr" and m:
        parts.append(f"images={m.get('succeeded', 0)}/{m.get('total_images', 0)} succeeded")
    elif name == "translation" and m:
        parts.append(
            f"cues translated={m.get('translated_cues', 0)}/{m.get('translatable_cues', 0)} "
            f"chunks failed={m.get('failed_chunks', 0)} warning={m.get('warning_chunks', 0)} "
            f"reused={m.get('reused_chunks', 0)}"
        )
    elif name == "voice" and m:
        parts.append(
            f"segments={m.get('sections_completed', 0)}/{m.get('sections_requested', 0)} "
            f"final_audio={'yes' if m.get('final_audio_complete') else 'no'}"
        )
    if record.note and not parts:
        parts.append(record.note)
    if record.warnings:
        parts.append(f"warnings={len(record.warnings)}")
    return "; ".join(p for p in parts if p)


def _print_job_summary(job: JobRecord) -> None:
    print(f"Job     : {job.job_id}")
    print(f"Course  : {job.course_name}")
    print(f"Status  : {job.status.value}")
    print(f"Input   : {job.input_dir}")
    print(f"Output  : {job.output_dir}")
    print("Stages  :")
    for name, record in job.stages.items():
        duration = f"{record.duration_sec:6.2f}s" if record.duration_sec is not None else "      -"
        print(f"  {name:<12} {record.status.value:<9} {duration}  {_stage_brief(record)}")
        for warning in record.warnings:
            print(f"      warning: {warning}")
    report_file = Path(job.output_dir or ".") / "metadata" / "processing_report.json"
    print(f"Report  : {report_file}")


def _cmd_run(args: argparse.Namespace) -> int:
    settings = _load_settings(args)
    problems = settings.validate_project_paths(
        translation=settings.stages.translation,
        tts=settings.stages.voice,
        ocr=settings.stages.ocr,
    )
    if problems:
        for problem in problems:
            print(f"Configuration error: {problem}", file=sys.stderr)
        return EXIT_FAILED
    setup_logging(settings.logs_dir, level=settings.log_level, console=settings.console_log)
    orchestrator = Orchestrator(settings)
    force = bool(args.force or args.no_resume)
    job = orchestrator.run(args.input, args.course, resume=not force, force=force)
    if args.json:
        print(to_json(job))
    else:
        _print_job_summary(job)
    if job.status in (JobStatus.COMPLETED, JobStatus.COMPLETED_WITH_WARNINGS):
        return EXIT_OK
    if job.status == JobStatus.PARTIAL:
        return EXIT_PARTIAL
    return EXIT_FAILED


def _cmd_status(args: argparse.Namespace) -> int:
    settings = _load_settings(args)
    orchestrator = Orchestrator(settings)
    job = orchestrator.status(args.course)
    if args.json:
        print(to_json(job))
    else:
        _print_job_summary(job)
    return EXIT_OK


def _cmd_report(args: argparse.Namespace) -> int:
    settings = _load_settings(args)
    orchestrator = Orchestrator(settings)
    report = orchestrator.report(args.course)
    text = json.dumps(report, ensure_ascii=False, indent=2)
    if args.save:
        write_text_atomic(args.save, text + "\n")
        print(f"Report written to {Path(args.save).resolve()}")
    else:
        print(text)
    return EXIT_OK


def _cmd_list(args: argparse.Namespace) -> int:
    settings = _load_settings(args)
    orchestrator = Orchestrator(settings)
    entries = orchestrator.list_courses()
    if args.json:
        print(json.dumps(entries, ensure_ascii=False, indent=2))
    elif not entries:
        print("No course jobs found.")
    else:
        for entry in entries:
            print(f"{entry['course']:<24} {entry['status']:<24} {entry['job_id']}  {entry['output_dir']}")
    return EXIT_OK


def main(argv: Sequence[str] | None = None) -> int:
    _configure_console()
    parser = build_parser()
    args = parser.parse_args(argv)
    handlers = {"run": _cmd_run, "status": _cmd_status, "report": _cmd_report, "list": _cmd_list}
    try:
        return int(handlers[args.command](args))
    except EngineError as exc:
        print(f"Error: [{exc.code}] {exc.message}", file=sys.stderr)
        return EXIT_FAILED
    except KeyboardInterrupt:
        print("Interrupted. Job state was saved; re-run the same command to resume.", file=sys.stderr)
        return 130


if __name__ == "__main__":
    raise SystemExit(main())
