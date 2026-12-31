# AI Media Localization Engine

**A modular Python orchestration engine that integrates subtitle translation, Persian
text-to-speech generation and OCR through reusable adapters, checkpoint-aware workflows
and automated testing.**

Built and verified by [Amin Mohseni](https://github.com/amin13m) · Version 1.0.0 · MIT
License · [Repository](https://github.com/amin13m/AI_Media_Localization)

---

## Contents

1. [Overview](#1-overview)
2. [Key Features](#2-key-features)
3. [Project Status](#3-project-status)
4. [Architecture](#4-architecture)
5. [Workflow and Pipeline](#5-workflow-and-pipeline)
6. [Repository Structure](#6-repository-structure)
7. [Subsystems](#7-subsystems)
8. [Requirements](#8-requirements)
9. [Installation and Setup](#9-installation-and-setup)
10. [Configuration](#10-configuration)
11. [Environment Variables](#11-environment-variables)
12. [Quick Start](#12-quick-start)
13. [CLI Reference](#13-cli-reference)
14. [Python API](#14-python-api)
15. [Inputs and Outputs](#15-inputs-and-outputs)
16. [Checkpoints, Resume and Force](#16-checkpoints-resume-and-force)
17. [Stage Behaviour and Status Model](#17-stage-behaviour-and-status-model)
18. [Error Handling and Logging](#18-error-handling-and-logging)
19. [Processing Report](#19-processing-report)
20. [Running the Subsystems and Multi-Interpreter Workflow](#20-running-the-subsystems-and-multi-interpreter-workflow)
21. [Testing](#21-testing)
22. [Coverage](#22-coverage)
23. [Real-World Verification](#23-real-world-verification)
24. [Project Metrics](#24-project-metrics)
25. [Documentation](#25-documentation)
26. [Agent Tooling](#26-agent-tooling)
27. [Security and Repository Hygiene](#27-security-and-repository-hygiene)
28. [Known Limitations](#28-known-limitations)
29. [Unverified Areas and Verification Boundaries](#29-unverified-areas-and-verification-boundaries)
30. [Roadmap](#30-roadmap)
31. [License and Contact](#31-license-and-contact)

---

## 1. Overview

The **AI Media Localization Engine** turns a directory of `.srt` subtitles and/or images
into a structured, resumable localization job:

1. **input** — discovers and classifies input files and copies the primary subtitle;
2. **ocr** *(optional)* — extracts English and Persian text from images with the bundled
   OCR subsystem;
3. **translation** — translates an English SRT into Persian while preserving cue
   indices and timestamps, using a local Ollama model through the translation subsystem;
4. **voice** — generates one Persian TTS audio segment per translated cue and merges
   them sequentially into a single voice-over WAV.

The engine itself contains **no models**. It wraps three independently developed subsystem
projects (`subsystems/translation` ← `str to dub`, `subsystems/tts` ← `tts_py`,
`subsystems/ocr` ← `image_tagging`) through adapters, calls their real Python interfaces
in-process, and redirects every output into an engine-owned course folder. Subsystem
source files are vendored byte-for-byte and are never modified by the engine at runtime.

The project is aimed at reproducible AI-engineering workflows: explicit typed contracts,
per-stage checkpoints with content fingerprints, artifact validation before reuse,
structured error codes, deterministic reporting, and a standard-library `unittest` suite.

> **Scope note:** `audio/final_voiceover.wav` is a **sequential concatenation** of the
> per-cue TTS segments. It is **not synchronized** with subtitle timestamps or with any
> video. The engine does not process video. See [Known Limitations](#28-known-limitations).

---

## 2. Key Features

| Feature | What it does |
|---|---|
| **Adapter-based integration** | `TranslationAdapter`, `TtsAdapter` and `OcrAdapter` wrap the subsystems' real programmatic interfaces in-process inside an isolated import context (`project_import_context`), redirect outputs and restore global state afterwards. |
| **Checkpointed, resumable pipeline** | Every stage has a fingerprint (input hashes, settings, upstream config files) and an on-disk artifact validation check. Completed stages are reused; changed inputs invalidate only what depends on them. |
| **Optional, independent stages** | OCR runs only when images exist and can be disabled; translation only when an SRT exists; voice requires a translated SRT. Stage toggles are available in config and as CLI flags. |
| **Failure isolation** | OCR isolates errors per image; translation isolates failed chunks with per-cue fallback tracking; TTS reports missing sections and merge failures separately. Independent stages keep running. |
| **Structured error taxonomy** | Stable `EngineError` codes (`CONFIG_*`, `INPUT_*`, `TRANSLATION_*`, `TTS_*`, `OCR_*`, `JOB_*`, `UNEXPECTED_STAGE_ERROR`, `INTERRUPTED`) are persisted in `job.json` and surfaced in the report and CLI exit codes. |
| **Course layout ownership** | `CourseLayout` is the single owner of every output path under `outputs/<course>/`; adapters and workflows never invent paths. |
| **Honest reporting** | `processing_report.json` embeds `audio_timing.synchronized_with_video: false`, `synchronized_with_subtitle_timestamps: false` and the limitation list by construction. |
| **Typed records** | Dataclass records and enums in `engine/models/schemas.py`, serialized atomically to JSON. |
| **Two entry points** | A CLI (`run`, `status`, `report`, `list`) and a Python API (`Orchestrator`, `AdapterSet` for injecting custom or fake adapters). |
| **Reproducible metrics and checks** | Standard-library scripts for source metrics, approximate line coverage and repository hygiene/link checks; 114 stdlib `unittest` tests; a GitHub Actions workflow. |
| **No implicit side effects** | Nothing is installed, downloaded, pulled or written into subsystem directories. Dependency and asset problems are reported, never auto-fixed. |

---

## 3. Project Status

**Version 1.0.0 — published and verified** (publication date 2026-12-31; the quantitative
assessment reference date recorded by the metrics tooling is 2026-07-14).

| Area | State | Evidence |
|---|---|---|
| Engine, CLI, adapters, workflows | Implemented and tested | 114 automated tests passing in this repository layout |
| Translation stage | Verified with the real subsystem and a real Ollama model (`qwen2.5:14b`, 2-cue smoke input) | [TEST_REPORT.md §5.1](docs/TEST_REPORT.md#51-translation-str-to-dub--ollama-qwen2514b) |
| Voice stage | Verified with the real subsystem (XTTS + Whisper + ffmpeg) in a separate TTS interpreter | [TEST_REPORT.md §5.2](docs/TEST_REPORT.md#52-voice-tts_py--xtts--whisper--ffmpeg-via-the-separate-tts-interpreter-reusing-the-translation-checkpoint) |
| OCR stage | Adapter, contract tests and dependency-failure path verified; **successful real OCR extraction is not verified** (missing `cv2`/`paddleocr` and model assets) | [TEST_REPORT.md §5.3](docs/TEST_REPORT.md#53-ocr-attempt-with-the-reference-interpreter-image_tagging) |
| Audio/video synchronization | **Not implemented** — sequential concatenation only | [KNOWN_LIMITATIONS.md §1](docs/KNOWN_LIMITATIONS.md#1-media-audio-and-synchronization) |
| Models, voices, OCR assets, environments | **Not included** in the repository | [KNOWN_LIMITATIONS.md §4](docs/KNOWN_LIMITATIONS.md#4-assets-models-and-voices-not-included) |
| Automated suite on Linux | **Passes in GitHub Actions** (Ubuntu, Python 3.11.18: 114 tests OK, 0 skipped, repository + link checks OK); real model runs verified on Windows only; macOS untested | [TESTING.md §6](docs/TESTING.md#6-current-baseline), [TESTING.md §8](docs/TESTING.md#8-verification-limitations) |

---

## 4. Architecture

The engine is a layered Python package. Lower layers never import higher ones; workflows
depend only on abstract adapter interfaces; `engine/core/orchestrator.py` is the
application composition root and `main.py` is the CLI.

```mermaid
flowchart TB
    CLI["main.py CLI<br/>run / status / report / list"] --> ORCH["Orchestrator + JobManager<br/>job lifecycle, resume/force"]
    CFG["configs/engine.yaml + AMLE_* env"] --> ORCH
    ORCH --> WF["MediaLocalizationWorkflow<br/>stage order, skip rules, job status"]
    WF --> IN["input_discovery"]
    WF --> OCRW["OcrExtractionWorkflow"]
    WF --> TRW["SubtitleTranslationWorkflow"]
    WF --> VW["VoiceGenerationWorkflow"]
    IN --> RUN["StageRunner<br/>reuse / fingerprint / force / error capture"]
    OCRW --> RUN
    TRW --> RUN
    VW --> RUN
    RUN --> CTX["PipelineContext + CourseLayout + AdapterSet"]
    CTX --> OA["OcrAdapter"]
    CTX --> TA["TranslationAdapter"]
    CTX --> VA["TtsAdapter"]
    OA --> SUBO["subsystems/ocr<br/>upstream image_tagging"]
    TA --> SUBT["subsystems/translation<br/>upstream str to dub"]
    VA --> SUBV["subsystems/tts<br/>upstream tts_py"]
    WF --> JM["JobManager<br/>outputs/course/metadata/job.json"]
    WF --> REP["reporting<br/>processing_report.json"]
```

**Layer summary** (full detail, dependency groups and import rules in
[ARCHITECTURE.md §2](docs/ARCHITECTURE.md#2-architectural-principles-layers-and-dependency-rules)):

| Layer | Modules | Responsibility |
|---|---|---|
| L0 Data and utilities | `engine/models/schemas.py`, `engine/core/{exceptions,logging_utils}.py`, `engine/utils/{srt,files}.py` | Typed records/enums, error hierarchy, logging setup, SRT parser/writer, atomic file helpers |
| L1 Configuration | `engine/config/settings.py` | YAML + environment loading, strict validation, path resolution, secret-free snapshot |
| L2 Adapter interfaces and infrastructure | `engine/adapters/{base,project_loader}.py`, `engine/core/pipeline_context.py` | Abstract adapter contracts, isolated project import context, `CourseLayout`, `AdapterSet`, `PipelineContext` |
| L3 Concrete adapters | `engine/adapters/{translation,tts,ocr}_adapter.py` | Wrap the real subsystem interfaces, normalize results, map errors |
| L4 Workflow and persistence | `engine/core/{job_manager,reporting}.py`, `engine/workflows/*.py` | Input discovery, stage reuse rules, four stage workflows, job persistence, report building |
| L5 Composition root | `engine/core/orchestrator.py` | Create/resume jobs, build default adapters, expose `run`/`status`/`report`/`list_courses` |
| L6 Presentation | `main.py` | Argument parsing, logging setup, human/JSON output, exit codes |

Verified dependency facts (AST import inspection over `engine/**/*.py`):

- Adapters never import workflows, configuration or the orchestrator; `project_loader.py`
  has no internal engine imports at all.
- Stage workflows never import concrete adapter classes; they only see
  `PipelineContext.adapters` typed as `BaseTranslationAdapter`, `BaseTtsAdapter`,
  `BaseOcrAdapter`.
- Only `engine/core/orchestrator.py` imports the three concrete adapters; only `main.py`
  imports the orchestrator.
- `engine/utils/files.py` imports `engine/core/exceptions.py`, so exceptions are treated
  as part of the L0 substrate despite living in `core`.

---

## 5. Workflow and Pipeline

```mermaid
flowchart TD
    A["Input directory: .srt subtitles and/or images"] --> B["input stage<br/>classify inputs, copy primary SRT to subtitles/original.srt"]
    B --> C{"Images present and OCR enabled?"}
    C -- "yes" --> D["ocr stage<br/>per-image extraction -> ocr/extracted_text.json"]
    C -- "no" --> E
    D --> E{"SRT present and translation enabled?"}
    E -- "yes" --> F["translation stage<br/>chunked SRT -> Persian -> subtitles/translated_fa.srt"]
    E -- "no" --> G
    F --> G{"Voice enabled and translated SRT available?"}
    G -- "yes" --> H["voice stage<br/>one TTS segment per translated cue -> audio/segments"]
    H --> I["tts_py Merger via ffmpeg<br/>sequential concat -> audio/final_voiceover.wav"]
    G -- "no" --> J
    I --> J["finalize<br/>metadata/job.json + metadata/processing_report.json"]
    J --> K["Exit code: 0 completed / warnings, 2 partial, 1 failed, 130 interrupted"]
```

Stage order is fixed: **input → ocr → translation → voice → finalize**. OCR is independent
of the subtitle pipeline; voice consumes the translation result. The input stage always
runs; the other stages are checkpointed and can be toggled.

| Stage | When it runs | When skipped | Primary outputs |
|---|---|---|---|
| `input` | Always | Never | `subtitles/original.srt` (when an SRT exists), input manifest in `job.json` metrics |
| `ocr` | `stages.ocr` is true and at least one image exists | Stage disabled, or no images | `ocr/images/<image>/…`, `ocr/extracted_text.json` (always written after the loop, even on failures) |
| `translation` | `stages.translation` is true and an SRT was discovered | Stage disabled, or no `.srt` | `subtitles/translated_fa.srt`, `work/translation/{chunks,translated,reports,result.json}` |
| `voice` | `stages.voice` is true and a translated SRT is available (including partial translation output) | Stage disabled, translation skipped/failed without usable cues, or no eligible cues | `audio/segments/<course>_Dub_<cue:04>.<fmt>`, `audio/final_voiceover.wav`, `work/tts/…` |

Detailed stage rules and skip notes: [WORKFLOW.md §5](docs/WORKFLOW.md#5-stage-behaviour-and-status-rules).
End-to-end data flow and inter-stage contracts: [ARCHITECTURE.md §6](docs/ARCHITECTURE.md#6-data-flow-and-inter-stage-contracts).

---

## 6. Repository Structure

```text
AI_Media_Localization/
├── main.py                       # CLI: run / status / report / list
├── configs/engine.yaml           # default configuration
├── requirements.txt              # engine dependency: PyYAML
├── pyproject.toml                # project metadata
├── engine/
│   ├── models/schemas.py         # typed records, enums, statuses, JSON helpers
│   ├── config/settings.py        # YAML + AMLE_* environment loading and validation
│   ├── core/
│   │   ├── exceptions.py         # EngineError hierarchy and stable codes
│   │   ├── logging_utils.py      # engine.log + per-job log handler
│   │   ├── pipeline_context.py   # CourseLayout, AdapterSet, PipelineContext
│   │   ├── job_manager.py        # atomic job.json persistence, course clearing
│   │   ├── reporting.py          # processing_report.json builder
│   │   └── orchestrator.py       # composition root
│   ├── adapters/
│   │   ├── base.py               # abstract adapter contracts
│   │   ├── project_loader.py     # isolated import context / dependency preflight
│   │   ├── translation_adapter.py
│   │   ├── tts_adapter.py
│   │   └── ocr_adapter.py
│   ├── workflows/
│   │   ├── input_discovery.py    # classification and manifest
│   │   ├── stage_runner.py       # fingerprint, reuse/force, error capture
│   │   ├── ocr_extraction.py
│   │   ├── subtitle_translation.py
│   │   ├── voice_generation.py
│   │   └── media_localization.py # stage order, skip rules, job status
│   └── utils/
│       ├── srt.py                # dependency-free SRT parser/writer/validator
│       └── files.py              # atomic writes, hashing, safe_rmtree
├── subsystems/                   # vendored upstream projects (source unmodified)
│   ├── translation/              # upstream "str to dub"
│   ├── tts/                      # upstream "tts_py"
│   └── ocr/                      # upstream "image_tagging"
├── tests/                        # stdlib unittest suite (114 tests) + helpers
├── scripts/                      # collect_metrics.py, measure_coverage.py, check_repo.py
├── examples/smoke_translation/   # two-cue example SRT (the only committed input)
├── docs/                         # architecture, contracts, workflow, testing, metrics, ...
├── AGENTS.md                     # project-wide agent/developer instructions
├── .agents/                      # reusable instructions and prompt templates
├── .github/                      # Copilot instructions + CI workflow
├── .env.example                  # documented environment overrides (no secrets)
├── .gitignore                    # excludes secrets, media, models, outputs, envs
└── LICENSE                       # MIT
```

Runtime directories (`outputs/`, `logs/`, `inputs/`) are created on demand and are
gitignored. See [DEVELOPMENT.md §1](docs/DEVELOPMENT.md#1-repository-layout) for the
annotated layout and the exclusions applied when the subsystems were vendored.

---

## 7. Subsystems

The three upstream projects are independent codebases with their own dependencies,
configuration and conventions. They are vendored under `subsystems/` unchanged and are
accessed only through the engine's adapters. Verified interfaces, quirks and side effects
are documented in [docs/API_CONTRACTS.md](docs/API_CONTRACTS.md).

| Directory | Upstream project | Role in the pipeline | Interface used by the adapter |
|---|---|---|---|
| `subsystems/translation` | `str to dub` — [upstream repo](https://github.com/amin13m/srt-to-dub) | Chunked SRT → Persian translation via local Ollama; cue/timestamp preservation, quality checks, fallback cues | `config`, `modules.srt_reader.SRTReader`, `modules.chunker.Chunker`, `modules.file_manager.FileManager`, `modules.translation_service.TranslationService` |
| `subsystems/tts` | `tts_py` — [upstream repo](https://github.com/amin13m/TTS_py) | Per-cue Persian voice-over, quality checks, audio conversion and final merge | `src.utils.config.Config`, `src.models.voice.Voice`, `src.core.*`, `src.engine.EngineFactory`, `src.quality.QualityManager`, `src.audio.Merger` |
| `subsystems/ocr` | `image_tagging` — local project, no upstream remote | Optional per-image OCR with PP-OCRv6 (English) and Tesseract (Persian) at configured rotations | `main.main() -> int` with the top-level `config` module as the parameter surface |

What is **not** committed from these projects: virtual environments, model weights
(`subsystems/tts/models`, `subsystems/ocr/models`), reference voice WAVs
(`subsystems/tts/voices`), the vendored `coqui-ai-TTS` checkout, sample inputs/outputs,
checkpoints, logs and the upstream translation `.env` (which contained an unused API key).
See [subsystems/README.md](subsystems/README.md) and
[subsystems/ocr/README.md](subsystems/ocr/README.md).

---

## 8. Requirements

| Requirement | Needed for | Notes |
|---|---|---|
| **Python 3.11** (tested with 3.11.6; 3.10+ syntax) | Everything | Runs the engine and tests |
| **PyYAML ≥ 6.0** | Engine configuration | The engine's only third-party runtime dependency (`requirements.txt`) |
| **ffmpeg** on `PATH` | Real voice stage and the TTS real-light-modules tests | TTS merge and conversion use `ffmpeg` |
| **Ollama + `qwen2.5:14b`** (default) | Real translation stage | Local server at `http://localhost:11434`; model name from `subsystems/translation/config.py`; never pulled by the engine |
| **`pysrt`, `requests`** | Real translation stage | In the interpreter that runs `main.py` |
| **TTS stack** (`torch`, `torchaudio` + `torchcodec`, `TTS`, `rapidfuzz`, `soundfile`, `openai-whisper`, `numpy`, `requests`, `PyYAML`) and XTTS v2 model files + a reference voice WAV | Real voice stage | In the interpreter that runs `main.py`; XTTS/Whisper add significant runtime and GPU/CPU needs |
| **OCR stack** (`cv2`, `paddleocr` + PaddlePaddle, `numpy`, `PyYAML`) and model assets under `subsystems/ocr/models/` | Real OCR stage | Not present in the reference environment; see [DEVELOPMENT.md §4](docs/DEVELOPMENT.md#4-subsystem-environments-and-assets) |

The **engine and the automated suite need only PyYAML** for the 95 tests that use fakes or
PyYAML alone. The 19 real-subsystem tests need optional light packages and **skip cleanly**
when they are absent: `pysrt` + `requests` (1 translation test), and `ffmpeg` on `PATH` plus
an importable `torch` (17 TTS light-module tests — a CPU wheel is enough; no model is
loaded). No models, GPU, network or Ollama are needed for any test. The CI workflow installs
`PyYAML`, `pysrt`, `requests`, a CPU-only `torch` wheel and `ffmpeg` so all 114 run there.

---

## 9. Installation and Setup

There is nothing to install for the engine beyond PyYAML. Run commands from the repository
root. On Windows use `python -X utf8` (or set `PYTHONUTF8=1`) so Persian text is handled
as UTF-8.

```powershell
git clone https://github.com/amin13m/AI_Media_Localization.git
cd AI_Media_Localization

# Optional virtual environment for the engine
python -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -r requirements.txt

# Verify: query commands need no model and no Ollama
python -X utf8 -m unittest discover -s tests -v
python -X utf8 main.py list
python -X utf8 main.py run --help
```

On Linux/macOS activate with `.venv/bin/activate` and run `python -X utf8 ...` the same
way. The suite is verified on Windows and on Linux (GitHub Actions, Ubuntu); real model
runs were performed on Windows only and macOS is untested (see
[Known Limitations](#28-known-limitations)).

For real stages, supply the corresponding environment, models and assets as described in
[DEVELOPMENT.md §4](docs/DEVELOPMENT.md#4-subsystem-environments-and-assets). The engine
deliberately does **not** install packages, download models, create environments or fetch
voices.

---

## 10. Configuration

Default configuration: [`configs/engine.yaml`](configs/engine.yaml). Relative paths resolve
against the repository root (the parent of `configs/`). Use `--config FILE` or
`AMLE_CONFIG` to select another YAML. Unknown keys are rejected (`CONFIG_UNKNOWN_KEY`).

```yaml
paths:
  outputs_dir: outputs                     # AMLE_OUTPUTS_DIR
  logs_dir: logs                           # AMLE_LOGS_DIR
  default_input_dir: inputs
  translation_project: "subsystems/translation"   # AMLE_TRANSLATION_PROJECT
  tts_project: "subsystems/tts"                   # AMLE_TTS_PROJECT
  ocr_project: "subsystems/ocr"                   # AMLE_OCR_PROJECT
stages:
  ocr: true
  translation: true
  voice: true
translation:
  chunk_lines: null          # null -> project default (20 lines); int >= 1 overrides
  max_chunk_attempts: 2      # engine-level attempts when translate_chunk() returns False
  preflight: true            # GET /api/tags + model presence check before translating
tts:
  config_file: config/config.yaml   # relative to the TTS project directory
  voice: null                # null -> voices.yaml default; else a voice key (male1, ...)
  engine_override: null      # null -> tts_py config; f5 | xtts | mana | vits_fa
  merge_final: true          # concatenate segments -> audio/final_voiceover.wav
ocr:
  rotations: null            # null -> image_tagging ROTATIONS ([0, 90, 180, 270])
  reuse_existing_crops: null # null -> image_tagging REUSE_EXISTING_DEBUG_CROPS
logging:
  level: INFO
  console: true
```

Full reference with validation rules: [WORKFLOW.md §4](docs/WORKFLOW.md#4-configuration-reference).

---

## 11. Environment Variables

Environment overrides are read by `EngineSettings.load()`; the engine does not load `.env`
files itself. [`.env.example`](.env.example) is a reference template — copy the values
into your shell or CI configuration.

| Variable | Effect |
|---|---|
| `AMLE_CONFIG` | Config YAML path used when `--config` is not passed |
| `AMLE_OUTPUTS_DIR` | Overrides `paths.outputs_dir` |
| `AMLE_LOGS_DIR` | Overrides `paths.logs_dir` |
| `AMLE_TRANSLATION_PROJECT` | Overrides `paths.translation_project` |
| `AMLE_TTS_PROJECT` | Overrides `paths.tts_project` |
| `AMLE_OCR_PROJECT` | Overrides `paths.ocr_project` |

External tools may also read their own variables (for example `OLLAMA_MODELS` if your
Ollama model store is not in the default location). No API keys are required by the engine
or by the active code paths of the wrapped subsystems; the translation subsystem talks to
a local Ollama server. Real `.env` files are gitignored.

---

## 12. Quick Start

**1. Query commands work immediately (no models needed):**

```powershell
python -X utf8 main.py list
python -X utf8 main.py run --help
```

**2. Run the automated test suite:**

```powershell
python -X utf8 -m unittest discover -s tests -v
# -> Ran 114 tests ... OK
```

**3. Translation smoke run** (needs an interpreter with `pysrt` and `requests`, and a
running Ollama server with the configured model):

```powershell
ollama serve   # once per boot; set OLLAMA_MODELS first if your model store is non-default

python -X utf8 main.py run --course smoke --input "examples\smoke_translation" --no-ocr --no-voice
python -X utf8 main.py status --course smoke
python -X utf8 main.py report --course smoke --save smoke_report.json
```

Outputs are written to `outputs/smoke/` (`subtitles/translated_fa.srt`, metadata, work
files) and logs to `logs/`; both are gitignored.

**4. Add voice** with an interpreter that has the TTS stack (and PyYAML) — the completed
translation stage is reused from the checkpoint:

```powershell
<tts-interpreter>\python.exe -X utf8 main.py run `
    --course smoke --input "examples\smoke_translation" --no-ocr --tts-engine xtts
```

**5. Run with OCR** using an interpreter that has `cv2`, `paddleocr`, `numpy` and the
model assets under `subsystems/ocr/models/`:

```powershell
python -X utf8 main.py run --course my_ocr --input "path\to\images" --no-translation --no-voice
```

If OCR dependencies or assets are missing, the stage fails cleanly with
`OCR_DEPENDENCY_MISSING` or `OCR_ASSETS_MISSING` and the report records why.

More recipes (force, toggles, resume, troubleshooting): [WORKFLOW.md §8–§9](docs/WORKFLOW.md#8-recipes-real-runs).

---

## 13. CLI Reference

```text
python -X utf8 main.py run    --input DIR [--course NAME] [--config FILE] [--log-level LEVEL]
                              [--force | --no-resume]
                              [--ocr | --no-ocr] [--translation | --no-translation] [--voice | --no-voice]
                              [--tts-engine {f5,xtts,mana,vits_fa}] [--tts-voice NAME] [--json]
python -X utf8 main.py status --course NAME [--config FILE] [--log-level LEVEL] [--json]
python -X utf8 main.py report --course NAME [--config FILE] [--log-level LEVEL] [--save PATH]
python -X utf8 main.py list   [--config FILE] [--log-level LEVEL] [--json]
```

| Command / option | Meaning |
|---|---|
| `run --input DIR` | Required. Directory containing `.srt` subtitles and/or images; scanned recursively |
| `--course NAME` | Course folder under `outputs/`. Default: sanitized input directory name |
| `--force`, `--no-resume` | Delete the engine-owned `outputs/<course>/` folder and start a new job |
| `--ocr/--no-ocr`, `--translation/--no-translation`, `--voice/--no-voice` | Override `stages.*` for this run |
| `--tts-engine`, `--tts-voice` | Override `tts.engine_override` and `tts.voice` |
| `--config FILE`, `--log-level LEVEL` | Engine YAML and logging level override |
| `--json` (`run`, `status`, `list`) | Print the raw `JobRecord`, job or course list as JSON |
| `status --course NAME` | Show job id, status, input/output dirs and per-stage status/duration/metrics/errors/warnings |
| `report --course NAME [--save PATH]` | Print `processing_report.json` (rebuilt from `job.json` if absent) and optionally save it |
| `list` | List stored courses with status and output directory |

**Exit codes for `run`:**

| Code | Meaning |
|---|---|
| `0` | Job `completed` or `completed_with_warnings` |
| `1` | Job `failed`, or a configuration/invocation error (`CONFIG_*`, missing project paths, `JOB_NOT_FOUND` for queries) |
| `2` | Job `partial`: at least one stage failed **and** usable output exists |
| `130` | Interrupted (`Ctrl+C`); state is persisted and the job finalized, re-run the same command to resume |

---

## 14. Python API

`Orchestrator` is the public entry point; stage toggles and options live on the
`EngineSettings` object. `AdapterSet` bundles the three adapters and can be replaced to
inject custom or fake implementations.

```python
from pathlib import Path

from engine.config.settings import EngineSettings
from engine.core.orchestrator import Orchestrator

# Load configs/engine.yaml (or AMLE_CONFIG) with AMLE_* overrides applied.
settings = EngineSettings.load()
settings.stages.ocr = False          # skip OCR for a subtitle-only course
settings.tts.engine_override = "xtts"
settings.tts.voice = "male1"

orchestrator = Orchestrator(settings)

# Create or resume a course job. course_name defaults to the input directory name.
job = orchestrator.run(Path("examples/smoke_translation"), "smoke_api")
print(job.job_id, job.status.value, job.output_dir)

# Query persisted state / report / courses
status = orchestrator.status("smoke_api")
report = orchestrator.report("smoke_api")          # dict, read or rebuilt from job.json
courses = orchestrator.list_courses()

# Force a clean rebuild (deletes outputs/smoke_api/ first)
# job = orchestrator.run(Path("examples/smoke_translation"), "smoke_api", force=True)
```

**Injecting a custom or fake adapter** (the pattern used by the workflow tests):

```python
from engine.core.orchestrator import Orchestrator

orchestrator = Orchestrator(settings)
adapters = orchestrator.default_adapters()      # TranslationAdapter, TtsAdapter, OcrAdapter
adapters.translation = MyTranslationAdapter(...)  # subclass of BaseTranslationAdapter
orchestrator = Orchestrator(settings, adapters=adapters)
job = orchestrator.run("examples/smoke_translation", "my_course")
```

Signatures:

- `Orchestrator(settings, *, adapters=None, job_manager=None, logger=None)`
- `Orchestrator.run(input_dir, course_name=None, *, resume=True, force=False) -> JobRecord`
- `Orchestrator.status(course_name) -> JobRecord`
- `Orchestrator.report(course_name) -> dict`
- `Orchestrator.list_courses() -> list[dict]`
- `Orchestrator.default_adapters() -> AdapterSet`

Adapter contracts (`BaseTranslationAdapter.translate_srt`, `BaseTtsAdapter.synthesize`,
`BaseOcrAdapter.extract`) and their parameters are documented in
[API_CONTRACTS.md §1](docs/API_CONTRACTS.md#1-engine-adapter-interfaces). `run()` executes
in-process, so the interpreter must have the dependencies of the enabled stages.

---

## 15. Inputs and Outputs

### Inputs

`--input DIR` is scanned recursively; files are classified by extension:

| Kind | Extensions | Treatment |
|---|---|---|
| Subtitle | `.srt` | Processable. The first by case-insensitive relative-path sort becomes the primary subtitle; multiple `.srt` files produce a warning |
| Image | `.png .jpg .jpeg .bmp .tif .tiff .webp` | Processable by the optional OCR stage |
| Unsupported subtitle | `.ssa .vtt .ass .sub .sbv` | Ignored with a warning |
| Video | `.mp4 .mkv .mov .avi .webm .wmv .flv .m4v .mpg .mpeg .ts .m2ts` | Ignored with a warning; no video processing or synchronization exists |
| Reference | `.pdf .txt .md .docx .html .htm .json .csv .rtf` and audio (`.mp3 .wav .m4a .flac .ogg .opus .aac`) | Recorded in the manifest for traceability only |

The input stage fails with `INPUT_EMPTY` when there is no `.srt` and no image, even if
reference files exist.

### Output layout

```text
outputs/<course>/
├── ocr/
│   ├── extracted_text.json
│   └── images/<image>/{ocr_results.json, ocr_results.txt, main.log, ocr_engine_meta.json, debug/...}
├── subtitles/{original.srt, translated_fa.srt}
├── audio/
│   ├── segments/<course>_Dub_<cue:04>.<fmt>
│   └── final_voiceover.wav
├── metadata/{job.json, processing_report.json}
└── work/
    ├── translation/{chunks/chunk_###.txt, translated/chunk_###_fa.txt, reports/, result.json}
    └── tts/{input/<course>.json, temp/, checkpoint/<course>.json, result.json}
```

- `translated_fa.srt` preserves the original cue indices and timestamps; failed or
  misaligned chunks fall back to the source-language cues (flagged in metadata and
  excluded from voice generation).
- `final_voiceover.wav` is a **sequential concatenation** of the per-cue segments in cue
  order, produced by `tts_py`'s `Merger` + ffmpeg (24 kHz mono 16-bit PCM by default in the
  verified run). It is **not** aligned to subtitle timestamps or to any video.
- `outputs/`, `logs/` and `inputs/` are gitignored and absent from the repository.

Per-file artifact details: [WORKFLOW.md §7](docs/WORKFLOW.md#7-outputs-and-reports).

---

## 16. Checkpoints, Resume and Force

`metadata/job.json` is saved atomically after every job and stage transition.

**Resume (default: `run` without `--force`/`--no-resume`).** A stage is reused without
executing when all of the following hold:

1. its previous status is `completed` or `warning`;
2. its stored fingerprint equals the fingerprint computed from current inputs/settings;
3. its on-disk artifacts pass a stage-specific validation (`reuse_check`);
4. the stage is enabled for this run.

Reused stages keep their previous artifacts, metrics and warnings and get
`note = "reused from previous run (job checkpoint, fingerprint <12 hex>)"`. The input
stage always re-runs (cheap) and refreshes `original.srt` only when the source hash differs.

**When a stage runs but the fingerprint is unchanged** (previous attempt failed or was
interrupted), the adapter is called with `reuse_existing=True, force=False`: valid internal
artifacts are reused (accepted translation chunks, existing TTS segments via the project's
checkpoint, existing OCR per-image results whose metadata matches the image hash).

**When the fingerprint changes** (input, translated SRT, stage settings, voice/engine, or a
hashed upstream config file), stale engine-owned artifacts of that stage are removed before
it runs. **`--force` / `--no-resume`** deletes the whole `outputs/<course>/` folder and
starts a new job.

Fingerprints hash inputs, settings and hashed upstream config files, **not** project
source code or model weights — use `--force` after changing those. Full ingredient table
and resume rules: [ARCHITECTURE.md §8](docs/ARCHITECTURE.md#8-checkpoint-fingerprints-and-resume)
and [WORKFLOW.md §6](docs/WORKFLOW.md#6-resume-force-and-checkpoints).

---

## 17. Stage Behaviour and Status Model

**Stage statuses:** `pending`, `running`, `completed`, `warning`, `failed`, `skipped`.
A stage is persisted as `running` before execution and then receives one terminal state.

| Stage | `completed` | `warning` | `failed` |
|---|---|---|---|
| `input` | Manifest built, no warnings | Manifest has warnings (multiple SRTs, ignored videos, unsupported subtitles, reference-only inputs) | `INPUT_DIR_NOT_FOUND`, `INPUT_NOT_A_DIRECTORY`, `INPUT_EMPTY`, `INPUT_UNEXPECTED`; later stages are not created |
| `ocr` | All images succeeded and at least one field was recognized | Some succeeded image produced zero fields | Any image failed (`OCR_INCOMPLETE`; aggregate JSON still written) |
| `translation` | All cues translated, no warnings/fallback/alignment issues | Quality warnings, fallback cues or alignment issues, with usable translation | `TRANSLATION_NO_OUTPUT` (0 translated cues) or `TRANSLATION_INCOMPLETE` (some chunks failed) |
| `voice` | All requested sections have audio; merge ok if requested; no warnings | Quality warnings surfaced from `tts_py`, or merge failed while all segments exist | `TTS_INCOMPLETE` (missing section audio or result errors); final WAV removed |

**Job status:**

```text
any stage failed or still pending/running?
    ├─ yes -> has substantive output? -> partial : failed
    └─ no  -> any stage warning?      -> completed_with_warnings : completed
```

"Substantive output" means one of: translation not skipped with `translated_cues > 0`
and `translated_fa.srt` on disk; OCR not skipped with `succeeded > 0` and
`extracted_text.json` on disk; or voice not skipped with at least one completed segment
file on disk. `KeyboardInterrupt` marks the running stage `failed` with `INTERRUPTED` and
returns exit code `130`; an unexpected exception inside a stage becomes
`UNEXPECTED_STAGE_ERROR` and later independent stages still run.

Complete rules and examples: [WORKFLOW.md §5](docs/WORKFLOW.md#5-stage-behaviour-and-status-rules);
state model and transition table: [ARCHITECTURE.md §7](docs/ARCHITECTURE.md#7-state-model-and-persistence).

---

## 18. Error Handling and Logging

**Errors** derive from `EngineError` with a stable `code`, a human-readable `message`,
optional `details` and the original exception as `cause`. Stage errors are persisted as
`ErrorInfo` (`code`, `message`, `details`, truncated traceback) in `job.json` and copied
into the report.

| Domain | Representative codes |
|---|---|
| Configuration | `CONFIG_NOT_FOUND`, `CONFIG_PARSE_ERROR`, `CONFIG_UNKNOWN_KEY`, `CONFIG_VALUE_ERROR`, `CONFIG_DEPENDENCY_MISSING`, `CONFIG_ROOT_TYPE`, `CONFIG_SECTION_TYPE` |
| Input | `INPUT_DIR_NOT_FOUND`, `INPUT_NOT_A_DIRECTORY`, `INPUT_EMPTY`, `INPUT_UNEXPECTED` |
| Translation | `TRANSLATION_DEPENDENCY_MISSING`, `TRANSLATION_BACKEND_UNREACHABLE`, `TRANSLATION_MODEL_MISSING`, `TRANSLATION_NO_OUTPUT`, `TRANSLATION_INCOMPLETE`, `TRANSLATION_PROJECT_ERROR`, `SRT_READER_MISMATCH` |
| Voice | `TTS_DEPENDENCY_MISSING`, `TTS_CONFIG_NOT_FOUND`, `TTS_CONFIG_INVALID`, `TTS_VOICE_NOT_FOUND`, `TTS_PROJECT_ERROR`, `TTS_INCOMPLETE`, `TTS_DUPLICATE_CUE_INDEX` |
| OCR | `OCR_DEPENDENCY_MISSING`, `OCR_ASSETS_MISSING`, `OCR_PROJECT_FAILED`, `OCR_OUTPUT_INVALID`, `OCR_INCOMPLETE` |
| Job / engine | `JOB_NOT_FOUND`, `JOB_STATE_CORRUPT`, `UNEXPECTED_STAGE_ERROR`, `INTERRUPTED` |

The full catalogue with meaning and recovery guidance is in
[API_CONTRACTS.md §6](docs/API_CONTRACTS.md#6-error-code-catalogue); symptom-to-action
recipes are in [WORKFLOW.md §9](docs/WORKFLOW.md#9-failure-recovery).

**Logging:** console output (when `logging.console: true`), a rotating `logs/engine.log`
(5 MB × 3), and a per-job DEBUG log `logs/job_<job_id>.log` written while a job runs.
`--log-level` overrides `logging.level`. Stage errors never dump untrusted data into logs;
tracebacks are truncated in persisted records.

---

## 19. Processing Report

`outputs/<course>/metadata/processing_report.json` is built by
`engine/core/reporting.py` from the persisted job and layout. It contains:

- job identity/status, course name, input and output directories, timestamps;
- a resolved settings snapshot (no secrets);
- per-stage sections: status, duration, attempts, fingerprint, notes, warnings, metrics
  and structured errors;
- `translation`: counts, chunk summary, fallback cue indices, output path;
- `voice`: engine/voice/format, section list with cue mapping, missing sections, final
  audio completeness and merge state;
- `ocr`: aggregate counts and per-image results including errors;
- `artifacts`: subtitle, segment, final audio and OCR artifact paths that exist;
- `audio_timing`: `synchronized_with_video: false`,
  `synchronized_with_subtitle_timestamps: false` and the timing method
  (sequential concatenation);
- `limitations`: the engine's limitation list, embedded verbatim in every report;
- `summary`: warnings and error summary.

Inspect it with `python -X utf8 main.py report --course NAME` or read the JSON directly.
If the report file is missing, `report` rebuilds it from `job.json`.

---

## 20. Running the Subsystems and Multi-Interpreter Workflow

Each adapter runs its subsystem **in-process**, so the interpreter running `main.py` must
have that stage's dependencies. In the reference environment translation and voice needed
different interpreters (the TTS environment did not include `pysrt`), so the course was
processed in two invocations with checkpoint reuse.

**Step 1 — translation with the translation interpreter:**

```powershell
python -X utf8 main.py run --course real_smoke --input "examples\smoke_translation" --no-ocr --no-voice
```

**Step 2 — voice with the TTS interpreter (and PyYAML available):**

```powershell
<tts-interpreter>\python.exe -X utf8 main.py run `
    --course real_smoke --input "examples\smoke_translation" --no-ocr --tts-engine xtts
```

The translation stage is reused from the checkpoint (fingerprint match + artifact
validation); only the voice stage executes. Do not pass `--no-voice` or
`--no-translation` on the step that needs that stage.

**OCR** requires `cv2`, `paddleocr`, `numpy`, PyYAML and the model assets under
`subsystems/ocr/models/`. Either use an interpreter that has both the OCR stack and PyYAML,
or put the repository root on `PYTHONPATH` when calling with the OCR environment's
interpreter.

**Standalone subsystems:** the subsystems remain independent projects with their own
entry points (`subsystems/translation/main.py`, `subsystems/tts/main.py`,
`subsystems/ocr/main.py`) and requirements files. Their original READMEs are preserved in
`subsystems/translation/README.md` and `subsystems/tts/README.md`; see
`subsystems/ocr/README.md` for the OCR project. Standalone use requires the same
gitignored models, voices, environments and assets and is outside the engine's test suite.
The engine does not call the subsystem CLIs; it uses their Python interfaces in-process.

**Environment and assets details:** [DEVELOPMENT.md §4](docs/DEVELOPMENT.md#4-subsystem-environments-and-assets).

---

## 21. Testing

The suite uses only the Python standard library (`unittest`) plus PyYAML; 95 tests use fakes
or PyYAML only. The 19 real-subsystem tests additionally need `pysrt` + `requests` (1
translation module test) and `ffmpeg` + importable `torch` (17 TTS light-module tests; no
model loaded), and skip cleanly when those are missing. `pytest` is not required.

```powershell
python -X utf8 -m unittest discover -s tests -v
```

**Current baseline:**

- Windows reference environment (2026-12-31): `Ran 114 tests` — **OK**, 0 failures, 0 errors,
  0 skipped (14.6–15.6 s across runs).
- GitHub Actions, Ubuntu, Python 3.11.18 (run for commit `9434047`, 2026-12-31):
  `Ran 114 tests in 6.443s` — **OK**, 0 failures, 0 errors, 0 skipped; `check_repo.py --links`
  passed as well.

| Test module | Tests | Kind | Focus |
|---|---:|---|---|
| `tests/test_utils_config.py` | 20 | Unit | SRT parser/writer/validator; atomic files, hashing, `safe_rmtree`; settings loading, validation, env overrides, snapshots |
| `tests/test_input_discovery.py` | 5 | Unit | Input classification, manifest warnings, files-only fingerprint, errors |
| `tests/test_translation_adapter.py` | 16 | Unit + 1 real-project | Chunking/reassembly, retries/fallback, reuse/force, error mapping; Ollama preflight against a local HTTP server; real `subsystems/translation` modules with a fake network service |
| `tests/test_tts_adapter.py` | 17 | Integration with real light modules | Real `tts_py` config/voice/normalizer/checkpoint/dubber/queue/merger/chunker/convert_audio from `subsystems/tts`, with model classes overridden; real WAV files and real ffmpeg merge |
| `tests/test_ocr_adapter.py` | 12 | Unit + real preflight | Contract-faithful fake `main`/`config` seam, state restoration, reuse markers, error mapping; dependency preflight against `subsystems/ocr` |
| `tests/test_workflows.py` | 31 | Integration (fake adapters) | Full orchestration, status rules, fallback exclusion from voice, failure isolation, resume/force/invalidation, corrupt state, stage toggles, report rebuild |
| `tests/test_cli.py` | 13 | Integration / CLI | Commands, JSON output, exit codes `0/1/2`, flag overrides, error paths, shipped config |

**70 unit-style tests + 44 workflow/CLI integration tests = 114.** 19 tests exercise real
subsystem code through documented seams; 95 use fakes or fakes plus real light modules.
No test loads a TTS/Whisper/OCR model, calls Ollama or uses external network access.
Tests write only under `tempfile.TemporaryDirectory`, never inside `subsystems/`,
`outputs/` or `logs/`.

More detail (test doubles vs real code, running individual modules, adding tests,
verification limits): [docs/TESTING.md](docs/TESTING.md). Recorded real-run evidence:
[docs/TEST_REPORT.md](docs/TEST_REPORT.md).

---

## 22. Coverage

`coverage.py` is not installed in the reference environment and was not added.
Approximate **line coverage** is measured with the standard library:

```powershell
python -X utf8 scripts/measure_coverage.py
```

Result (2026-12-31): the 114-test suite ran under `trace.Trace` with 0 failures, 0 errors,
0 skipped in 31.42 s; line coverage of `engine/**/*.py` + `main.py` was
**2,357 / 3,794 executable lines = 62.1 %**.

Higher-covered areas include `engine/core/reporting.py` (91.1 %),
`engine/workflows/voice_generation.py` (79.2 %), `main.py` (79.2 %),
`engine/adapters/translation_adapter.py` (78.7 %), `engine/workflows/ocr_extraction.py`
(76.9 %) and `engine/adapters/tts_adapter.py` (72.3 %). Lower areas include
`engine/models/schemas.py` (21.3 %, mostly dataclass field/default definitions),
`engine/core/pipeline_context.py` (24.0 %), `engine/core/exceptions.py` (25.9 %) and
`engine/adapters/base.py` (0 %, abstract methods only).

**Caveats:** this is a line-coverage estimate, not branch coverage; `co_lines()` counts
package `__init__.py` lines and many dataclass definitions that `trace` never records as
executed, which lowers the total; skipped tests elsewhere would lower real coverage. Full
per-file table and methodology: [TEST_REPORT.md §7](docs/TEST_REPORT.md#7-coverage-measurement)
and [TESTING.md §5](docs/TESTING.md#5-coverage-methodology).

---

## 23. Real-World Verification

The real runs below were executed during development against the same engine and
subsystem source code, with models, voices and interpreter environments that existed
locally. No package, model or voice was downloaded; no upstream project file was edited.
Full details, artifacts inspected and environment: [docs/TEST_REPORT.md](docs/TEST_REPORT.md).

| Verification | Result |
|---|---|
| Automated suite (Windows, this repository layout) | **114 tests OK** — 0 failures, 0 errors, 0 skipped |
| Automated suite on Linux (GitHub Actions, Ubuntu, Python 3.11.18, commit `9434047`) | **114 tests OK** — 0 failures, 0 errors, 0 skipped in 6.443 s; `check_repo.py --links` OK. Real model stages were not run on Linux |
| Translation with real `str to dub` + Ollama `qwen2.5:14b` | **Completed.** 2-cue smoke SRT translated to Persian in ~41 s; exit `0`; cue indices and timestamps unchanged; target SRT validated |
| Voice with real `tts_py` + XTTS + Whisper + ffmpeg | **Ran end-to-end.** 2/2 segments generated (4.960 s and 6.827 s), sequential merge to `final_voiceover.wav` (11.787 s, exact duration sum), exit `0`, job `completed_with_warnings` because of 8 upstream Whisper-similarity warnings (51–75 % < 85, after which `tts_py` reused the last audio) |
| OCR with real `image_tagging` | **Not verified for a successful extraction.** The reference interpreter lacked `cv2` and `paddleocr`; the run failed fast with `OCR_DEPENDENCY_MISSING`, exit `1`, report written. Nothing was installed |
| Interpreter-mismatch negative path | **Verified.** Running translation under the TTS interpreter without `pysrt` produced `TRANSLATION_DEPENDENCY_MISSING` and the voice stage was skipped with a clear note |
| Upstream modification check | **No non-cache file** inside the upstream checkouts was modified during development or the real runs |

What this means in practice: translation and voice are demonstrated end-to-end on a small
two-cue input; OCR is verified only at the adapter-contract and dependency-failure level.
See [Unverified Areas and Verification Boundaries](#29-unverified-areas-and-verification-boundaries).

---

## 24. Project Metrics

Collected with `python -X utf8 scripts/collect_metrics.py` on 2026-12-31 (Python 3.11.6,
Windows). **Assessment reference date: 2026-07-14.** Counting rules: *physical* = all
lines; *source* = non-blank, non-comment lines (docstrings count as source); *logical* =
`tokenize.NEWLINE` tokens; *methods* = functions defined directly in a class body;
*packages* = directories containing `__init__.py`; *modules* = `.py` files other than
`__init__.py`.

| Category | Files | Physical | Source | Logical | Classes | Functions (methods) | Packages | Modules |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| Engine (`engine/`) | 28 | 4,941 | 4,268 | 2,615 | 63 | 185 (143) | 7 | 21 |
| CLI (`main.py`) | 1 | 236 | 202 | 173 | 0 | 11 (0) | 0 | 1 |
| **Engine + CLI** | **29** | **5,177** | **4,470** | **2,788** | **63** | **196 (143)** | **7** | **22** |
| Tests (`tests/`) | 9 | 3,013 | 2,584 | 2,090 | 38 | 181 (166) | 1 | 8 |
| Vendored subsystems (`subsystems/`) | 78 | 13,694 | 7,759 | 3,599 | 53 | 243 (164) | 8 | 70 |
| Tooling scripts (`scripts/`) | 3 | 927 | 792 | 503 | 1 | 32 (1) | 0 | 3 |
| **All Python** | **119** | **22,811** | **15,605** | **8,980** | **155** | **652 (474)** | **16** | **103** |

Subsystem line counts include the upstream projects' preserved READMEs, developer
scripts in `subsystems/ocr/test/` and blank-line-heavy source files; they are vendored
code, not engine code. Engine + CLI is the first-party runtime codebase.

**Integration and architecture counts:** 3 concrete adapter classes
(`TranslationAdapter`, `TtsAdapter`, `OcrAdapter`), 4 stage constants
(`STAGE_INPUT`, `STAGE_OCR`, `STAGE_TRANSLATION`, `STAGE_VOICE`), 4 stage workflows plus the
top-level `MediaLocalizationWorkflow`, 114 automated tests (70 unit-style + 44
workflow/CLI integration), 62.1 % estimated line coverage, and 1 third-party engine
dependency (`PyYAML`; subsystem stage dependencies vary by stage).

**Documentation:** 23 Markdown files / 7,325 lines
measured by the metrics tool — root docs (`README.md`, `AGENTS.md`) 2
files / 1,173 lines; `docs/*.md` 8 files /
3,061 lines; vendored subsystem READMEs 4 files /
2,684 lines; agent docs `.agents/**/*.md` 8 files
/ 369 lines; examples 1 file / 38
lines. `.github/` files and `LICENSE` are not counted by the metrics script.

Environment and definitions: Windows, Python 3.11.6, PyYAML 6.0.3. Full methodology,
per-module observations, limitations and reproducibility notes:
[docs/PROJECT_METRICS.md](docs/PROJECT_METRICS.md).

---

## 25. Documentation

| Document | Contents |
|---|---|
| [README.md](README.md) | This entry point: overview, architecture and workflow diagrams, setup, usage, verification, metrics, limitations |
| [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) | Principles, layers and dependency rules, module map, adapter integration strategy, data flow, state model, checkpoints/fingerprints, failure isolation, reporting, extensibility, trade-offs |
| [docs/API_CONTRACTS.md](docs/API_CONTRACTS.md) | Verified interfaces, side effects and quirks of the three subsystems; engine adapter contracts; JSON artefact schemas; error-code catalogue |
| [docs/WORKFLOW.md](docs/WORKFLOW.md) | Operator guide: inputs, CLI, configuration reference, stage/status rules, resume/force, outputs, real-run recipes, failure recovery |
| [docs/DEVELOPMENT.md](docs/DEVELOPMENT.md) | Setup, subsystem environments/assets, reading order, extension recipes, tooling, conventions, release checklist |
| [docs/TESTING.md](docs/TESTING.md) | Test organisation, commands, test doubles vs real code, coverage methodology, baseline, verification limits, adding tests |
| [docs/TEST_REPORT.md](docs/TEST_REPORT.md) | Evidence log: environment, automated results, requirement-to-test mapping, real executions, integrity checks, coverage table |
| [docs/PROJECT_METRICS.md](docs/PROJECT_METRICS.md) | Quantitative source/documentation/architecture/test assessment, environment, methodology, limitations |
| [docs/KNOWN_LIMITATIONS.md](docs/KNOWN_LIMITATIONS.md) | Full limitation catalogue: media/sync, pipeline, subsystem-specific, assets, environment, checkpoints, verification gaps, performance, security, non-goals |
| [subsystems/README.md](subsystems/README.md) | Subsystem provenance, included vs excluded files, licensing notes |
| [examples/README.md](examples/README.md) | The example SRT and smoke-run commands |
| [AGENTS.md](AGENTS.md) and [.agents/README.md](.agents/README.md) | Agent/developer rules and reusable prompts |

---

## 26. Agent Tooling

This repository ships tool-agnostic instructions and prompt templates so AI coding agents
and maintainers follow the same rules. They are plain Markdown with no credentials,
caches, transcripts or machine-specific configuration.

| Path | Purpose |
|---|---|
| [`AGENTS.md`](AGENTS.md) | Project-wide hard rules, commands, map of what to update with each kind of change |
| [`.agents/README.md`](.agents/README.md) | Overview of the agent tooling layout and what must never be stored there |
| [`.agents/instructions/architecture.md`](.agents/instructions/architecture.md) | Layer boundaries, invariants, adapter seam rule, interface change checklist |
| [`.agents/instructions/testing.md`](.agents/instructions/testing.md) | Test strategy, seams, guards, honest reporting, coverage rules |
| [`.agents/instructions/documentation.md`](.agents/instructions/documentation.md) | Documentation structure, honesty rules, style and link checks |
| [`.agents/instructions/repository-maintenance.md`](.agents/instructions/repository-maintenance.md) | Secrets/media/runtime exclusions, gitignore validation, vendoring, commit/push hygiene |
| [`.agents/prompts/add-adapter.md`](.agents/prompts/add-adapter.md) | Prompt template for adding or replacing a stage adapter |
| [`.agents/prompts/diagnose-stage-failure.md`](.agents/prompts/diagnose-stage-failure.md) | Prompt template for diagnosing a failing job/stage from `job.json` and logs |
| [`.agents/prompts/release-checklist.md`](.agents/prompts/release-checklist.md) | Pre-commit / pre-push verification checklist prompt |
| [`.github/copilot-instructions.md`](.github/copilot-instructions.md) | GitHub Copilot entry point summarising the same rules |
| [`.github/workflows/tests.yml`](.github/workflows/tests.yml) | CI: repository checks + link check + unittest suite on Python 3.11 |

The existing runtime prompt assets of the translation subsystem (`subsystems/translation/prompts/`,
`modules/prompt_builder.py`) are subsystem source and are unrelated to the agent tooling.

---

## 27. Security and Repository Hygiene

- **No secrets are tracked.** `.env`, `.env.*` (except `.env.example`), keys, tokens,
  certificates and credential files are gitignored. The upstream translation `.env`
  (which contained an unused `OPENROUTER_API_KEY`) was **not** copied into this repository;
  no active code path in the copied subsystems reads it.
- **No generated artefacts or assets are tracked.** Audio, video, images, model weights
  (`*.pth`, `*.pt`, `*.ckpt`, `*.safetensors`, `*.onnx`, …), archives, databases, virtual
  environments, `coqui-ai-TTS/`, model caches, reference voices, OCR model assets, sample
  inputs/outputs, `outputs/`, `logs/`, `inputs/`, `*.log` and `*_report.json` are excluded
  by the root `.gitignore` and by nested `.gitignore` files in each subsystem.
- **Only committed input:** [`examples/smoke_translation/episode.srt`](examples/smoke_translation/episode.srt)
  (explicit negation `!examples/**/*.srt`).
- **Agent tooling is intentionally not ignored.** `AGENTS.md`, `.agents/`, `.github/` are
  tracked.
- **Directory rules are anchored where needed** so source packages such as
  `subsystems/tts/src/models/` are not mistaken for model weights.
- **Automated checks:** [`scripts/check_repo.py`](scripts/check_repo.py) scans the git
  candidate file set for required files, secret patterns, forbidden extensions, oversized
  files, runtime artifacts and machine-specific absolute paths; it verifies with
  `git check-ignore` that the ignore rules ignore what they must and do not ignore agent
  tooling, the example SRT, `.env.example` or the TTS `src/models` package; with `--links`
  it validates every relative Markdown link and heading anchor.

```powershell
python -X utf8 scripts/check_repo.py --links
```

- **Third-party code is vendored as source, not security-audited.** Review subsystem code
  before running it on untrusted inputs. Reports include absolute paths for the machine
  that ran the job; do not publish `outputs/` or `logs/` from private material.
- **Local Ollama HTTP** is used without authentication; do not expose it publicly.

Full notes: [KNOWN_LIMITATIONS.md §9](docs/KNOWN_LIMITATIONS.md#9-security-and-operational-notes) and
[repository-maintenance.md](.agents/instructions/repository-maintenance.md).

---

## 28. Known Limitations

The complete catalogue is in [docs/KNOWN_LIMITATIONS.md](docs/KNOWN_LIMITATIONS.md) and is
embedded in every `processing_report.json`. Highlights:

- **No video synchronization or video processing.** `final_voiceover.wav` is a sequential
  concatenation of per-cue segments in subtitle order; it is not padded, trimmed,
  time-stretched or aligned to subtitle timestamps or video. Video files are ignored with
  a warning.
- **OCR success is not verified with real images.** `cv2`, `paddleocr` and the OCR model
  assets were missing in the reference environment. The OCR adapter's successful-extraction
  path is covered only by contract-faithful fake-seam tests; the dependency-failure path
  and dependency preflight are verified.
- **Models, voices and assets are not included.** XTTS v2 weights, OCR model assets,
  reference voice WAVs and all virtual environments must be supplied locally;
  `subsystems/tts/voices/` is empty in a fresh clone.
- **OCR output is a side result.** Extracted text is written to `ocr/extracted_text.json`
  and per-image files; it is not fed into translation or converted to an SRT.
- **Voice requires translation output.** TTS voices `subtitles/translated_fa.srt`; fallback
  cues are excluded from voice generation. A partially failed translation yields a
  `partial` job whose voice-over covers only translated cues.
- **Only the first `.srt` is processed;** multiple SRTs produce a warning. Unsupported
  subtitle formats and videos are ignored with warnings.
- **Fingerprints do not hash source code, model weights or voice files.** Use `--force`
  after changing project code, models or reference audio. A corrupt `job.json` requires
  `--force`.
- **In-process adapters need one interpreter with the enabled stages' dependencies.**
  The reference environment needed two interpreters (translation vs voice) and used
  checkpoint reuse; there is no per-stage interpreter switching.
- **Only XTTS was executed with real models.** The `f5`, `mana` and `vits_fa` engines are
  selectable and covered by config/override tests, but real model runs were not verified.
  The real XTTS run surfaced 8 upstream Whisper-similarity warnings; the engine reports
  them rather than fixing TTS quality.
- **Real model runs verified on Windows only.** All real runs (translation, voice, OCR
  dependency-failure path) and coverage measurement were performed on Windows with Python
  3.11.6. The 114-test suite and repository/link checks also pass on Linux (GitHub Actions,
  Ubuntu, Python 3.11.18); real pipeline runs on Linux, macOS, and Windows/Linux differences
  in the real model stacks are untested.
- **No lint, type-check, branch-coverage or benchmark tooling.** None of `pytest`,
  `coverage.py`, `ruff`, `mypy` or pre-commit is installed or claimed. Coverage is a
  stdlib `trace` line-coverage estimate.
- **Single synchronous job per invocation.** No queue, daemon, scheduler, parallelism or
  concurrency guard across processes; one CLI invocation processes one course.

---

## 29. Unverified Areas and Verification Boundaries

To keep claims precise, the following are **not** verified by this repository and must not
be inferred from the test suite:

| Area | State | What exists instead |
|---|---|---|
| Successful OCR extraction from a real image | **Not verified** | Adapter tests with a contract-faithful fake seam; real dependency-failure path (`OCR_DEPENDENCY_MISSING`) and dependency preflight |
| Real `f5`, `mana`, `vits_fa` TTS engines | **Not verified** | Adapter config/override tests; only XTTS ran with real model files |
| Single-command full pipeline (OCR + translation + voice) in one interpreter | **Not run** in the reference environment | Component stages verified separately; automated full-pipeline tests use fake adapters |
| Real runs in a fresh clone of this repository | **Not repeated** | Automated suite re-run here (114 OK); real-run evidence comes from the same source code with outputs redirected to engine folders |
| Audio alignment with subtitle timings or video | **Not implemented** | Reports explicitly state `synchronized_with_video: false` |
| Linux/macOS test execution | Linux: **automated suite + checks pass** (GitHub Actions, Ubuntu, Python 3.11.18, 114 tests, 0 skipped, commit `9434047`). macOS: **not verified**. Real model stages on Linux: **not run** | `.github/workflows/tests.yml`; Ubuntu run `52988221352` |
| `pip install` / packaging of the project | **Not verified** | Runs from the repository root; `pyproject.toml` is metadata only (not tested for installation) |
| Lint, static typing, branch coverage, mutation testing | **Not performed** | Stdlib syntax/import checks via tests; approximate line coverage via `trace` |
| Performance, throughput, memory benchmarks | **Not performed** | Single 2-cue wall-clock observations labelled as measurements, not benchmarks |
| Concurrent jobs against the same course directory | **Not supported or guarded** | Import context lock is per process only |

---

## 30. Roadmap

These are **not implemented**; they are plausible next steps that follow the current
architecture. Nothing here is promised or scheduled.

- Add a real-asset CI/manual verification recipe for OCR (with `cv2`, `paddleocr` and
  model assets) and for the other TTS engines (`f5`, `mana`, `vits_fa`).
- Run the real pipeline stages (Ollama, XTTS, OCR) on Linux and verify macOS behaviour
  (the automated suite and checks already pass on Ubuntu in GitHub Actions).
- Add optional subtitle-timeline-aware audio assembly (padding/trimming/time-stretching)
  as an explicit, opt-in stage — and only then update `audio_timing` fields.
- Add a bounded concurrency guard or lock file for course directories and consider
  per-stage worker processes/interpreter configuration.
- Add an optional lint/type-check job once the toolchain is part of the development
  environment, without adding runtime dependencies to the engine.
- Add OCR-text-to-SRT conversion or other consumers of `ocr/extracted_text.json`.
- Add richer voice/asset preflight messages and an opt-in packaging/install check.

---

## 31. License and Contact

- **License:** [MIT](LICENSE) © 2026 Amin Mohseni. The license covers the orchestration
  engine, tests, scripts and documentation authored for this project. Vendored subsystem
  directories (`subsystems/translation`, `subsystems/tts`, `subsystems/ocr`) are source
  copies of the owner's upstream projects; no separate license file existed in those
  checkouts when they were vendored, so no additional license terms are asserted for them
  here (see [subsystems/README.md](subsystems/README.md)).
- **Author / maintainer:** Amin Mohseni — [@amin13m](https://github.com/amin13m)
- **Repository:** <https://github.com/amin13m/AI_Media_Localization>
- **Upstream subsystem repositories:**
  [srt-to-dub](https://github.com/amin13m/srt-to-dub) ·
  [TTS_py](https://github.com/amin13m/TTS_py)
- **Issues and questions:** open an issue on the repository. When reporting a problem,
  include the command and interpreter used, `outputs/<course>/metadata/job.json`
  (redact absolute paths if sensitive) and the relevant `logs/job_<job_id>.log` excerpt.

If you use this project in research or derivative work, attribution is appreciated.
