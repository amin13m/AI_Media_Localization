# Development Guide

How to set up, inspect, test and extend the **AI Media Localization Engine**.

- [1. Repository layout](#1-repository-layout)
- [2. Engine environment setup](#2-engine-environment-setup)
- [3. First run and smoke check](#3-first-run-and-smoke-check)
- [4. Subsystem environments and assets](#4-subsystem-environments-and-assets)
- [5. Where to start reading](#5-where-to-start-reading)
- [6. Common development workflows](#6-common-development-workflows)
- [7. Extending the engine](#7-extending-the-engine)
- [8. Tooling scripts](#8-tooling-scripts)
- [9. Conventions and guardrails](#9-conventions-and-guardrails)
- [10. Release checklist](#10-release-checklist)

---

## 1. Repository layout

```text
AI_Media_Localization/
├── main.py                     # CLI entry point (run / status / report / list)
├── configs/engine.yaml         # default configuration
├── requirements.txt            # engine dependency: PyYAML
├── pyproject.toml              # project metadata / tool configuration
├── engine/                     # orchestration engine package
│   ├── models/schemas.py       # typed records, enums, JSON serialisation
│   ├── config/settings.py      # YAML + environment loading and validation
│   ├── core/                   # exceptions, logging, context, persistence, reporting, orchestrator
│   ├── adapters/               # base interfaces, import isolation, 3 subsystem adapters
│   ├── workflows/              # input discovery, stage runner, 4 stage workflows, top-level workflow
│   └── utils/                  # SRT parser/writer, atomic file helpers
├── subsystems/
│   ├── translation/            # upstream "str to dub" sources (unmodified)
│   ├── tts/                    # upstream "tts_py" sources (unmodified)
│   └── ocr/                    # upstream "image_tagging" sources (unmodified)
├── tests/                      # stdlib unittest suite (114 tests) + helpers
├── scripts/                    # metrics, coverage, repository checks
├── examples/                   # small example input (.srt)
├── docs/                       # documentation
├── .agents/                    # reusable agent instructions and prompt templates
├── .github/                    # Copilot instructions and CI workflow
├── AGENTS.md                   # project-wide agent/developer instructions
├── outputs/  logs/  inputs/    # runtime directories (gitignored, created on demand)
└── .gitignore, .env.example, LICENSE
```

The three subsystem directories are source copies of independent projects that were
originally developed as separate repositories. Keeping them under `subsystems/` makes the
pipeline self-contained; the engine's default paths
(`engine/config/settings.py`, `configs/engine.yaml`) point there. When the engine directory
is placed next to separate checkouts (`../str to dub`, `../tts_py`, `../image_tagging`),
those are used as fallback defaults. Environment variables (`AMLE_TRANSLATION_PROJECT`,
`AMLE_TTS_PROJECT`, `AMLE_OCR_PROJECT`) override either.

Do not edit files under `subsystems/` unless a change is explicitly intended for that
subsystem; the engine must work via adapters over their public interfaces. Subsystem
runtime folders, models, voices, environments and assets are gitignored and absent from a
fresh clone.

---

## 2. Engine environment setup

Requirements:

- Python 3.11 (tested with 3.11.6; 3.10+ syntax is used).
- `PyYAML>=6.0` — the engine's only third-party runtime dependency.
- For real stage runs: the stage-specific dependencies and external tools described in
  [§4](#4-subsystem-environments-and-assets). For the automated suite: `PyYAML` is enough
  for 95 tests; the 19 real-subsystem tests also run when `pysrt` + `requests` and
  `ffmpeg` + importable `torch` are present (no model loaded) and are skipped otherwise.

```powershell
# from the repository root (Windows PowerShell)
python -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -r requirements.txt
```

On Linux/macOS the commands are the same with `.venv/bin/activate`; the code uses
`pathlib` and `os.replace`. The automated suite and repository checks run on both Windows
and Linux (Ubuntu in GitHub Actions, Python 3.11); real model runs were only performed on
Windows and macOS is untested (see [KNOWN_LIMITATIONS.md](KNOWN_LIMITATIONS.md)).

Environment variables read by the engine (copy `.env.example` as a reference; the engine
does not load `.env` files itself, set them in your shell):

| Variable | Effect |
|---|---|
| `AMLE_CONFIG` | Config YAML path used when `--config` is not given |
| `AMLE_OUTPUTS_DIR` | Overrides `paths.outputs_dir` |
| `AMLE_LOGS_DIR` | Overrides `paths.logs_dir` |
| `AMLE_TRANSLATION_PROJECT` | Overrides `paths.translation_project` |
| `AMLE_TTS_PROJECT` | Overrides `paths.tts_project` |
| `AMLE_OCR_PROJECT` | Overrides `paths.ocr_project` |

Path overrides are resolved relative to the engine root unless absolute. Unknown keys in the
YAML are rejected (`CONFIG_UNKNOWN_KEY`); see [WORKFLOW.md §4](WORKFLOW.md#4-configuration-reference).

---

## 3. First run and smoke check

```powershell
# 1) Automated suite — PyYAML only; real-subsystem tests need extra light deps (see §2)
python -X utf8 -m unittest discover -s tests -v

# 2) Query commands work without any model
python -X utf8 main.py list
python -X utf8 main.py run --help

# 3) Translation smoke run (needs a running Ollama and the configured model)
ollama serve
python -X utf8 main.py run --course smoke --input "examples\smoke_translation" --no-ocr --no-voice
python -X utf8 main.py status --course smoke
python -X utf8 main.py report --course smoke --save smoke_report.json
```

Outputs appear under `outputs/smoke/` and logs under `logs/`; both directories are
gitignored. Use `--force` to discard a course and start over.

---

## 4. Subsystem environments and assets

Because adapters run **in-process**, the interpreter that runs `main.py` must have each
enabled stage's dependencies. The engine never installs packages, downloads models or
creates environments. Subsystem dependency hints live in their own requirement files:

| Stage | Interpreter needs | External tools / assets | Upstream requirement files |
|---|---|---|---|
| Translation | `pysrt`, `requests` | Ollama server with `qwen2.5:14b` (or change `MODEL` in `subsystems/translation/config.py`) | `subsystems/translation/requirements.txt` |
| Voice | `torch`, `torchaudio` + `torchcodec`, `TTS` (coqui-ai-TTS), `rapidfuzz`, `soundfile`, `openai-whisper`, `numpy`, `PyYAML`, `requests` | `ffmpeg` on `PATH`; model files in `subsystems/tts/models/` matching `subsystems/tts/config/config.yaml`; reference voice WAVs under `subsystems/tts/voices/` matching `voices.yaml` | `subsystems/tts/requirements/*.txt` |
| OCR | `opencv-python` (`cv2`), `paddleocr` (+ PaddlePaddle), `numpy`, `PyYAML` | PP-OCRv6 det/rec/textline_ori model dirs and bundled Tesseract `fas` under `subsystems/ocr/models/` (paths in `subsystems/ocr/config.py`) | no requirements file in `subsystems/ocr/`; use the upstream project's environment instructions |

Notes:

- `PyYAML` must be present in whichever interpreter runs the engine. If the TTS or OCR
  environment lacks it, either add it to that environment or run with the repository root on
  `PYTHONPATH` — nothing is installed by this project.
- If translation and voice need different environments, run the course in two invocations:
  first with the translation interpreter (`--no-ocr --no-voice`), then with the TTS
  interpreter (the completed translation stage is reused by fingerprint). See
  [WORKFLOW.md §8.2](WORKFLOW.md#82-translation-then-real-xtts-voice-with-a-separate-tts-interpreter).
- Model weights, reference voices, OCR assets and virtual environments are gitignored. The
  original upstream subsystem repositories remain the reference for their full setup
  instructions; their READMEs are preserved under `subsystems/translation/README.md` and
  `subsystems/tts/README.md`.
- The XTTS model is expected at `subsystems/tts/models/xtts_v2` (from `config.yaml`); its
  language workaround and Whisper quality behaviour are upstream limitations documented in
  [KNOWN_LIMITATIONS.md](KNOWN_LIMITATIONS.md).

---

## 5. Where to start reading

1. [`main.py`](../main.py) — CLI wiring and exit codes.
2. [`engine/config/settings.py`](../engine/config/settings.py) — configuration model.
3. [`engine/models/schemas.py`](../engine/models/schemas.py) — every persisted record/status.
4. [`engine/core/orchestrator.py`](../engine/core/orchestrator.py) — job lifecycle.
5. [`engine/workflows/media_localization.py`](../engine/workflows/media_localization.py) —
   stage order and job-status rules; [`stage_runner.py`](../engine/workflows/stage_runner.py)
   — resume/fingerprint/error handling.
6. [`engine/adapters/`](../engine/adapters/) — the three integration adapters.
7. [ARCHITECTURE.md](ARCHITECTURE.md) and [API_CONTRACTS.md](API_CONTRACTS.md) — design and
   verified subsystem interfaces.

---

## 6. Common development workflows

### Run tests

```powershell
python -X utf8 -m unittest discover -s tests -v
```

See [TESTING.md](TESTING.md) for module breakdown, coverage methodology and verification
limitations.

### Measure metrics and coverage

```powershell
python -X utf8 scripts/collect_metrics.py
python -X utf8 scripts/collect_metrics.py --json
python -X utf8 scripts/measure_coverage.py
python -X utf8 scripts/check_repo.py --links
```

If code or documentation changes materially, update the numbers in
[PROJECT_METRICS.md](PROJECT_METRICS.md) and the baseline sections of
[TESTING.md](TESTING.md) / [TEST_REPORT.md](TEST_REPORT.md).

### Debug a failed job

1. Read `outputs/<course>/metadata/job.json`: each stage has `status`, `error`
   (`code`, `message`, `details`, truncated `traceback`), `warnings`, `metrics`, `note`.
2. Read `logs/job_<job_id>.log` (DEBUG for that job) and `logs/engine.log`.
3. Inspect stage intermediates under `outputs/<course>/work/` (translation chunk files,
   TTS input JSON/checkpoint).
4. Fix the cause and re-run the same command; valid stages/artifacts are reused.
   [WORKFLOW.md §9](WORKFLOW.md#9-failure-recovery) lists symptoms and actions by error code.

### Inspect a subsystem interface before changing an adapter

Read the subsystem source, then update [API_CONTRACTS.md](API_CONTRACTS.md) and the matching
tests. Never infer behaviour from filenames or READMEs alone; the contracts were verified
directly from source and tests against real modules.

---

## 7. Extending the engine

### Replace or add a translation/TTS/OCR implementation

Subclass the relevant abstract adapter in `engine/adapters/base.py`
(`BaseTranslationAdapter.translate_srt`, `BaseTtsAdapter.synthesize`,
`BaseOcrAdapter.extract`). `AdapterSet` bundles the three adapters (all three are
required); start from `Orchestrator.default_adapters()` and replace the one you want to
customise, or build an `AdapterSet(translation=..., tts=..., ocr=...)` yourself:

```python
from pathlib import Path

from engine.config.settings import EngineSettings
from engine.core.orchestrator import Orchestrator

settings = EngineSettings.load()          # configs/engine.yaml + AMLE_* overrides
settings.stages.ocr = False               # stage toggles live in settings

orchestrator = Orchestrator(settings)
adapters = orchestrator.default_adapters()
adapters.translation = MyTranslationAdapter(...)   # any BaseTranslationAdapter
orchestrator = Orchestrator(settings, adapters=adapters)

job = orchestrator.run(Path("examples/smoke_translation"), "my_course")  # resume=True by default
print(job.status.value, job.job_id)
```

`Orchestrator.run(input_dir, course_name=None, *, resume=True, force=False)` creates or
resumes the job, runs `MediaLocalizationWorkflow` and returns the persisted `JobRecord`.
The CLI builds an `Orchestrator` with default adapters and applies `--ocr/--no-ocr`,
`--translation/--no-translation`, `--voice/--no-voice`, `--tts-engine` and `--tts-voice`
to `settings` before calling `run`.

### Add a pipeline stage

1. Add a `STAGE_*` constant in `engine/models/schemas.py` and include it in `STAGE_ORDER`.
2. Create `engine/workflows/<stage>.py` with a workflow class exposing `plan`, `fingerprint`,
   `reuse_check` and `run` following the existing stage workflows.
3. Call it from `MediaLocalizationWorkflow` at the appropriate position, add reporting
   sections in `engine/core/reporting.py`, and update `CourseLayout` in
   `engine/core/pipeline_context.py` if new directories are needed.
4. Update the job-status and resume tests in `tests/test_workflows.py` and docs.

### Change configuration

Add fields in `engine/config/settings.py` (`from_mapping` validation, `snapshot()`),
document them in `configs/engine.yaml` and [WORKFLOW.md §4](WORKFLOW.md#4-configuration-reference),
and add a `SettingsTests` case. Unknown keys are rejected by design, so update the allowed
key sets.

### Change a status rule, error code or fingerprint

Update the workflow/adapter, the tests that assert it, and the corresponding tables in
[WORKFLOW.md §5–§6](WORKFLOW.md#5-stage-behaviour-and-status-rules),
[ARCHITECTURE.md §8](ARCHITECTURE.md#8-checkpoint-fingerprints-and-resume) and
[API_CONTRACTS.md §6](API_CONTRACTS.md#6-error-code-catalogue).

---

## 8. Tooling scripts

| Script | Purpose | Dependencies |
|---|---|---|
| `scripts/collect_metrics.py` | Reproducible source/documentation metrics (files, physical/source/logical lines, classes, functions, packages, modules) using `ast` + `tokenize` | stdlib |
| `scripts/measure_coverage.py` | Approximate line coverage of `engine/` + `main.py` while running the unittest suite (`trace` + `co_lines`) | stdlib |
| `scripts/check_repo.py` | Repository hygiene: blocks secrets/large binaries/tracked runtime artifacts, verifies required files and gitignore behaviour, validates relative Markdown links with `--links` | stdlib |
| `.github/workflows/tests.yml` | CI on `ubuntu-latest` / Python 3.11: installs `PyYAML`, `pysrt`, `requests`, CPU-only `torch` and `ffmpeg`, runs `check_repo.py --links` and the full `unittest` suite | GitHub Actions |

Agent-specific instructions and reusable prompts live in [`.agents/`](../.agents/README.md)
and [`AGENTS.md`](../AGENTS.md); they are documentation/tooling only and do not run as part
of the engine.

---

## 9. Conventions and guardrails

- **Do not modify the original subsystem source** unless the task is explicitly a subsystem
  change; keep their functionality and independent history intact. Engine features belong in
  `engine/`.
- **No new runtime dependencies for the engine** without a strong reason; it currently
  requires only `PyYAML`. Tests must use stdlib `unittest`.
- **No installs/downloads at runtime.** Preflight checks must report missing dependencies
  with structured error codes; never install or pull anything.
- **Persist state atomically** (`write_json_atomic` / `write_text_atomic`) and only inside
  the engine-owned course directory. Deletion goes through `safe_rmtree` under the outputs
  root.
- **Never claim synchronization** or any feature that is not implemented and verified;
  update the `LIMITATIONS` list in `engine/core/reporting.py` when adding a real limitation.
- **Keep error codes stable**; add new `EngineError` subclasses/codes rather than reusing
  unrelated ones.
- **Never commit** generated media, models, environments, logs, outputs, secrets or
  machine-specific config. No images/audio/video are tracked; the only committed input is
  the text example SRT.
- **Windows/Persian text:** run with `python -X utf8`; write files with explicit
  `encoding="utf-8"`.

---

## 10. Release checklist

- [ ] `python -X utf8 -m unittest discover -s tests -v` → all tests OK (note skipped count).
- [ ] `python -X utf8 scripts/collect_metrics.py` and update [PROJECT_METRICS.md](PROJECT_METRICS.md)
      if source/docs changed.
- [ ] `python -X utf8 scripts/measure_coverage.py` if engine code changed; update
      [TESTING.md](TESTING.md) / [TEST_REPORT.md](TEST_REPORT.md) baselines.
- [ ] `python -X utf8 scripts/check_repo.py --links` passes.
- [ ] README/docs links and Mermaid diagrams render (GitHub-flavored Markdown).
- [ ] `git status` contains only intended source/docs/config changes; no outputs, logs,
      models, audio, environments, secrets or large binaries. Check `git diff --check`.
- [ ] Real-run claims match [TEST_REPORT.md](TEST_REPORT.md); do not upgrade "not verified"
      items without new evidence.
- [ ] Verify `subsystems/` source files are unchanged relative to their upstream copies
      (only `.gitignore`/README notes may differ).
- [ ] Commit with an accurate message (actual commit timestamp; no fabricated dates) and
      push normally to the remote.
