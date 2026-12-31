# AGENTS.md — Project Instructions

Project-wide guidance for AI coding agents and developers working in this repository.
Specific instructions live in [`.agents/instructions/`](.agents/instructions/) with reusable
prompt templates in [`.agents/prompts/`](.agents/prompts/).

## Project in one paragraph

**AI Media Localization Engine** is a modular Python orchestration engine that integrates
three independent subsystem projects — subtitle translation (`subsystems/translation`,
upstream `str to dub`), Persian text-to-speech (`subsystems/tts`, upstream `tts_py`) and
OCR (`subsystems/ocr`, upstream `image_tagging`) — through adapters into a checkpointed,
resumable pipeline. Stages: `input → ocr (optional) → translation → voice`. Outputs go to
`outputs/<course>/`; the engine requires only `PyYAML` (plus stage dependencies in the
interpreter that runs it).

## Hard rules

1. **Inspect before changing.** Read the actual source and tests; do not infer behaviour
   from file names or existing docs. If docs disagree with code, verify against code and
   tests and fix the doc (or the code, if intended).
2. **Never fabricate.** No invented metrics, test results, timings, coverage, feature
   claims or historical commit dates. Only report commands you actually ran and their real
   output.
3. **Do not modify the subsystem sources** under `subsystems/` unless the task is explicitly
   a subsystem change. Their functionality and independent structure must be preserved.
   Engine features belong in `engine/` via the adapter interfaces.
4. **Audio is not synchronized.** `audio/final_voiceover.wav` is a sequential concatenation
   of per-cue TTS segments. Never describe it as synchronized with video or subtitle
   timestamps; keep `audio_timing.synchronized_with_video = false`.
5. **Do not claim verification you do not have.** OCR success with real images, real
   `f5`/`mana`/`vits_fa` TTS runs, real model stages on Linux/macOS and single-interpreter
   full pipeline runs are unverified (see `docs/KNOWN_LIMITATIONS.md`). The 114-test suite
   and repository checks pass on Windows and on Ubuntu in GitHub Actions.
6. **No runtime installs/downloads.** The engine checks dependencies and reports stable
   error codes; it never runs `pip`, pulls models or writes into the subsystem directories.
7. **Never commit secrets or generated artefacts.** No `.env`, keys, tokens, model weights,
   audio/video, images, virtual environments, logs, `outputs/`, `inputs/` or runtime state.
   Agent runtime data (transcripts, caches, credentials) must never be committed; reusable
   agent instructions/prompts belong in `AGENTS.md`, `.agents/`, `.github/`.
8. **Do not rewrite working code unnecessarily.** Keep changes focused, typed and
   consistent with surrounding patterns. Preserve existing useful docs and configuration.

## Commands

```powershell
# tests (stdlib unittest; PyYAML for 95 tests; real-subsystem tests also use
# pysrt+requests and ffmpeg+torch when available and skip cleanly otherwise)
python -X utf8 -m unittest discover -s tests -v

# metrics, approximate coverage, repo hygiene (+ Markdown link check)
python -X utf8 scripts/collect_metrics.py
python -X utf8 scripts/measure_coverage.py
python -X utf8 scripts/check_repo.py --links

# CLI
python -X utf8 main.py run --course smoke --input "examples\smoke_translation" --no-ocr --no-voice
python -X utf8 main.py status --course smoke
python -X utf8 main.py report --course smoke
python -X utf8 main.py list
```

On Windows always use `python -X utf8` so Persian strings are read/written as UTF-8.
Do not install `pytest`, `coverage.py`, linters or models just to run checks; use the
standard-library scripts above.

## Where things live

| Area | Location |
|---|---|
| CLI | `main.py` |
| Engine package | `engine/{models,config,core,adapters,workflows,utils}/` |
| Wrapper adapters | `engine/adapters/{translation,tts,ocr}_adapter.py`, `project_loader.py` |
| Stage logic / status / resume | `engine/workflows/` |
| Job persistence / report | `engine/core/{job_manager,reporting,orchestrator}.py` |
| Default configuration | `configs/engine.yaml` |
| Tests (114) | `tests/` (helpers + 7 modules) |
| Subsystem sources | `subsystems/{translation,tts,ocr}/` |
| Docs | `README.md`, `docs/` (start with `ARCHITECTURE.md`, `WORKFLOW.md`, `DEVELOPMENT.md`) |
| Agent tooling | `AGENTS.md`, `.agents/`, `.github/` |
| Scripts | `scripts/` |

## What to update with a change

| Change | Also update |
|---|---|
| Status rules, skip notes, resume/fingerprint behaviour | `tests/test_workflows.py`, `docs/WORKFLOW.md` §5–§6, `docs/ARCHITECTURE.md` §7–§8 |
| Adapter interface or error code | adapter suite, `docs/API_CONTRACTS.md` §6, `engine/core/exceptions.py` |
| Config field / validation | `configs/engine.yaml`, `SettingsTests`, `docs/WORKFLOW.md` §4 |
| Subsystem interface findings | `docs/API_CONTRACTS.md`, adapter + test |
| Engine source/docs (material change) | re-run tests; refresh `scripts/collect_metrics.py` / `measure_coverage.py` and `docs/PROJECT_METRICS.md` / `docs/TESTING.md` numbers |
| New limitation | `LIMITATIONS` in `engine/core/reporting.py` and `docs/KNOWN_LIMITATIONS.md` |

## More specific instructions

- [Architecture rules](.agents/instructions/architecture.md)
- [Testing rules](.agents/instructions/testing.md)
- [Documentation rules](.agents/instructions/documentation.md)
- [Repository maintenance](.agents/instructions/repository-maintenance.md)

Prompt templates for common tasks: [`.agents/prompts/`](.agents/prompts/).
