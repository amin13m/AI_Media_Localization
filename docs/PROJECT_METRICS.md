# Project Metrics

Quantitative assessment of the **AI Media Localization Engine** repository: source
size and structure, test suite, coverage, integration surface and documentation. Every
number on this page is produced by a script in `scripts/` or by a command recorded with
its output; nothing is estimated by hand.

- [1. Assessment scope and dates](#1-assessment-scope-and-dates)
- [2. Environment and reproducibility](#2-environment-and-reproducibility)
- [3. Counting rules and exclusions](#3-counting-rules-and-exclusions)
- [4. Codebase summary](#4-codebase-summary)
- [5. Engine and CLI breakdown](#5-engine-and-cli-breakdown)
- [6. Test suite breakdown](#6-test-suite-breakdown)
- [7. Integration surface and architecture counts](#7-integration-surface-and-architecture-counts)
- [8. Documentation metrics](#8-documentation-metrics)
- [9. Test, coverage and verification snapshot](#9-test-coverage-and-verification-snapshot)
- [10. Reading the numbers](#10-reading-the-numbers)
- [11. Limitations of these metrics](#11-limitations-of-these-metrics)
- [12. Reproducing the numbers](#12-reproducing-the-numbers)

---

## 1. Assessment scope and dates

| Item | Value |
|---|---|
| Project | AI Media Localization Engine v1.0.0 |
| Repository | `https://github.com/amin13m/AI_Media_Localization` |
| **Assessment reference date** | **2026-07-14** (the date recorded by `scripts/collect_metrics.py` as `assessment_reference_date`) |
| Metric collection date | 2026-12-31 (when the commands below were run in the published repository layout) |
| Repository state measured | Published working tree including `README.md`, this document, docs, tests, scripts, vendored subsystems and agent tooling |
| Author | Amin Mohseni (`amin13m`) |

The dates are kept distinct: 2026-07-14 is the reference date for the assessment, while
the collection date is when the numbers were actually produced. Git commit timestamps are
whatever git recorded when the commits were created; no history was backdated or
fabricated.

## 2. Environment and reproducibility

| Item | Value |
|---|---|
| OS / shell | Windows, PowerShell |
| Interpreter | Python 3.11.6 (invoked as `python -X utf8` in the reference environment; any Python 3.10+ with PyYAML should behave the same, but only this version was run) |
| Engine runtime dependency | `PyYAML 6.0.3` (`requirements.txt`: `PyYAML>=6.0`) |
| Other relevant tools | `ffmpeg 8.1.2` on `PATH` (used by 17 real-light TTS adapter tests and by the real voice stage); `pysrt`, `requests`, `torch`, `edge-tts` present in the main interpreter |
| Tools **not** installed / not used | `pytest`, `coverage.py`, `ruff`, `mypy`, `pre-commit`, `gh`; no packages were installed to produce these metrics |
| Real-model environment (for §9) | Ollama + `qwen2.5:14b`, a separate TTS virtual environment (XTTS v2, Whisper `small`, torch/TTS stack), RTX 3060 6 GB |
| CI environment (automated suite + repository checks only) | GitHub Actions `ubuntu-latest`, Python 3.11.18, PyYAML, `pysrt`, `requests`, CPU-only `torch` wheel, `ffmpeg`; no real models or OCR stack |

All metric scripts use the Python standard library only (`ast`, `tokenize`, `trace`,
`http.server`, `unittest`), so the numbers can be reproduced without installing anything
beyond the engine's single dependency.

## 3. Counting rules and exclusions

`scripts/collect_metrics.py` walks explicit repository-relative roots
(`engine/`, `main.py`, `tests/`, `subsystems/`, `scripts/`) and skips generated, runtime
and asset directories even if they exist locally: `outputs/`, `logs/`, `inputs/`,
virtual environments (`.venv/`, `venv/`, `f5env/`, `env_xtts/`, `indextts_env/`),
`coqui-ai-TTS/`, model/asset folders (`subsystems/tts/models/`, `subsystems/ocr/models/`,
`subsystems/tts/voices/`, runtime `input`/`output`/`temp`/`checkpoint`/`logs`/`failed`/
`debug` folders), and all caches (`__pycache__/`, `.pytest_cache/`, etc.). Directory rules
are matched relative to the repository root so a **source** package named `models`
(`subsystems/tts/src/models/`) is counted, while the model-weight directory
`subsystems/tts/models/` is not.

| Metric | Definition |
|---|---|
| `files` | Python source files measured in the category |
| `physical_lines` | Every line in the file, including blanks, comments and docstrings |
| `source_lines` | Non-blank lines whose stripped form does not start with `#` (docstrings count as source) |
| `logical_lines` | `tokenize.NEWLINE` tokens: a statement spread over several physical lines counts once, and each simple statement on a `;`-separated line counts once |
| `classes` | `ast.ClassDef` nodes at all nesting levels |
| `functions` | `ast.FunctionDef` + `ast.AsyncFunctionDef`; lambdas are not counted |
| `methods` | Functions defined directly in a class body (`other_functions = functions − methods`, including nested functions) |
| `packages` | Directories under the root that contain `__init__.py` (the directory itself counts as a package, including the root package of `engine/`) |
| `modules` | Python files excluding `__init__.py` package markers |
| Markdown files | `README.md`, `AGENTS.md`, `docs/*.md`, `examples/*.md`, `subsystems/README.md`, `subsystems/*/README.md`, `.agents/**/*.md`, `scripts/*.md`; counted in physical lines |

Not measured: cyclomatic/cognitive complexity, Halstead metrics, duplication, type
annotation coverage, documentation link counts, commit counts, runtime memory,
throughput. Vendored subsystem code is reported separately and never mixed into the
first-party engine totals.

## 4. Codebase summary

Collected with `python -X utf8 scripts/collect_metrics.py` (2026-12-31):

| Category | Files | Physical | Source | Logical | Classes | Functions (methods) | Packages | Modules |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| Engine (`engine/`) | 28 | 4,941 | 4,268 | 2,615 | 63 | 185 (143) | 7 | 21 |
| CLI (`main.py`) | 1 | 236 | 202 | 173 | 0 | 11 (0) | 0 | 1 |
| **Engine + CLI** | **29** | **5,177** | **4,470** | **2,788** | **63** | **196 (143)** | **7** | **22** |
| Tests (`tests/`) | 9 | 3,013 | 2,584 | 2,090 | 38 | 181 (166) | 1 | 8 |
| Vendored subsystems (`subsystems/`) | 78 | 13,694 | 7,759 | 3,599 | 53 | 243 (164) | 8 | 70 |
| Tooling scripts (`scripts/`) | 3 | 927 | 792 | 503 | 1 | 32 (1) | 0 | 3 |
| **All Python** | **119** | **22,811** | **15,605** | **8,980** | **155** | **652 (474)** | **16** | **103** |

Reading the summary:

- **First-party runtime code (engine + CLI)** is 29 files with
  5,177 physical lines (4,470
  source, 2,788 logical), 63 classes
  and 196 functions (143 methods) in
  7 packages. The engine package proper (`engine/`) accounts for
  4,268 source lines; `main.py` adds 202.
- **Tests** (`tests/`) are 9 files with 2,584 source lines
  (3,013 physical), 38 classes and
  181 functions (166 methods). The test source-to-runtime
  source ratio is about 0.58 : 1, and the test count (114) is larger than the number of
  runtime functions (196 includes 143 methods), reflecting many small focused tests.
- **Vendored subsystems** (`subsystems/`, upstream projects preserved) are
  78 files with 7,759 source lines
  (13,694 physical, of which 5,412 are blank
  lines, about 39.5 %). They are about 1.74× the first-party runtime source size, so
  "total repository Python" is dominated by wrapped upstream code; the first-party
  codebase is engine + CLI + tests + scripts.
- **Tooling scripts** (`scripts/`) are 3 standard-library-only files with
  792 source lines (927 physical).

## 5. Engine and CLI breakdown

Per-file values from the same script run; module grouping follows the package layout.

| File | Physical | Source | Logical | Classes | Functions (methods) |
|---|---:|---:|---:|---:|---:|
| `main.py` | 236 | 202 | 173 | 0 | 11 (0) |
| `engine/__init__.py` | 4 | 3 | 3 | 0 | 0 (0) |
| `engine/adapters/__init__.py` | 4 | 3 | 3 | 0 | 0 (0) |
| `engine/adapters/base.py` | 71 | 58 | 21 | 3 | 3 (3) |
| `engine/adapters/ocr_adapter.py` | 414 | 375 | 197 | 1 | 8 (7) |
| `engine/adapters/project_loader.py` | 74 | 62 | 44 | 0 | 3 (0) |
| `engine/adapters/translation_adapter.py` | 480 | 426 | 264 | 1 | 7 (7) |
| `engine/adapters/tts_adapter.py` | 572 | 503 | 277 | 2 | 15 (13) |
| `engine/config/__init__.py` | 3 | 2 | 2 | 0 | 0 (0) |
| `engine/config/settings.py` | 367 | 323 | 218 | 5 | 10 (5) |
| `engine/core/__init__.py` | 0 | 0 | 0 | 0 | 0 (0) |
| `engine/core/exceptions.py` | 147 | 92 | 67 | 20 | 3 (3) |
| `engine/core/job_manager.py` | 88 | 71 | 57 | 1 | 9 (8) |
| `engine/core/logging_utils.py` | 104 | 83 | 66 | 1 | 6 (3) |
| `engine/core/orchestrator.py` | 136 | 120 | 66 | 1 | 6 (6) |
| `engine/core/pipeline_context.py` | 141 | 106 | 95 | 3 | 21 (21) |
| `engine/core/reporting.py` | 235 | 217 | 76 | 0 | 4 (0) |
| `engine/models/__init__.py` | 0 | 0 | 0 | 0 | 0 (0) |
| `engine/models/schemas.py` | 591 | 480 | 323 | 19 | 34 (31) |
| `engine/utils/__init__.py` | 0 | 0 | 0 | 0 | 0 (0) |
| `engine/utils/files.py` | 97 | 76 | 70 | 0 | 9 (0) |
| `engine/utils/srt.py` | 175 | 146 | 111 | 1 | 8 (0) |
| `engine/workflows/__init__.py` | 0 | 0 | 0 | 0 | 0 (0) |
| `engine/workflows/input_discovery.py` | 132 | 116 | 60 | 0 | 2 (0) |
| `engine/workflows/media_localization.py` | 314 | 289 | 203 | 1 | 13 (13) |
| `engine/workflows/ocr_extraction.py` | 211 | 192 | 117 | 1 | 7 (7) |
| `engine/workflows/stage_runner.py` | 167 | 147 | 91 | 1 | 4 (3) |
| `engine/workflows/subtitle_translation.py` | 176 | 159 | 65 | 1 | 5 (5) |
| `engine/workflows/voice_generation.py` | 238 | 219 | 119 | 1 | 8 (8) |
| **Engine (`engine/`) total** | **4,941** | **4,268** | **2,615** | **63** | **185 (143)** |
| **Engine + CLI total** | **5,177** | **4,470** | **2,788** | **63** | **196 (143)** |

Largest engine modules by physical lines: `engine/models/schemas.py` (591),
`engine/adapters/tts_adapter.py` (572), `engine/adapters/translation_adapter.py` (480),
`engine/adapters/ocr_adapter.py` (414), `engine/config/settings.py` (367) and
`engine/workflows/media_localization.py` (314). The three concrete adapters together are
1,466 physical lines (28 % of engine + CLI), consistent with the design choice to keep
integration complexity inside adapters and a generic workflow core (`stage_runner.py`,
four stage workflows, orchestration and reporting) around them.

By layer (defined in [ARCHITECTURE.md §2](ARCHITECTURE.md#2-architectural-principles-layers-and-dependency-rules)):

| Layer | Files | Physical lines | Share of engine + CLI physical lines |
|---|---:|---:|---:|
| L0 data and utilities (`models/schemas.py`, `core/exceptions.py`, `core/logging_utils.py`, `utils/files.py`, `utils/srt.py`) | 5 | 1,114 | 21.5 % |
| L1 configuration (`config/settings.py`, `config/__init__.py`) | 2 | 370 | 7.1 % |
| L2 adapter interfaces and infrastructure (`adapters/base.py`, `adapters/project_loader.py`, `core/pipeline_context.py`) | 3 | 286 | 5.5 % |
| L3 concrete adapters (`adapters/{translation,tts,ocr}_adapter.py`) | 3 | 1,466 | 28.3 % |
| L4 workflow and persistence (`core/job_manager.py`, `core/reporting.py`, `workflows/*.py` excluding `__init__.py`) | 8 | 1,561 | 30.2 % |
| L5 composition root (`core/orchestrator.py`) | 1 | 136 | 2.6 % |
| L6 presentation (`main.py`) | 1 | 236 | 4.6 % |
| Remaining package markers (`engine`, `adapters`, `core`, `models`, `utils`, `workflows` `__init__.py`) | 6 | 8 | 0.2 % |

(Layer line counts are sums of the per-file table above; the 29 files sum to 5,177
physical lines. Percentages are rounded and may not add up to exactly 100 %.)

## 6. Test suite breakdown

| File | Physical | Source | Logical | Classes | Functions (methods) | Test cases (`unittest`) |
|---|---:|---:|---:|---:|---:|---:|
| `tests/__init__.py` | 1 | 1 | 1 | 0 | 0 (0) | — |
| `tests/helpers.py` | 573 | 508 | 317 | 7 | 26 (17) | — (fakes, factories, guards) |
| `tests/test_utils_config.py` | 279 | 245 | 177 | 3 | 20 (20) | 20 |
| `tests/test_input_discovery.py` | 90 | 77 | 75 | 1 | 6 (6) | 5 |
| `tests/test_translation_adapter.py` | 424 | 355 | 321 | 11 | 30 (29) | 16 |
| `tests/test_tts_adapter.py` | 366 | 295 | 253 | 4 | 26 (25) | 17 |
| `tests/test_ocr_adapter.py` | 309 | 270 | 209 | 2 | 16 (14) | 12 |
| `tests/test_workflows.py` | 683 | 585 | 538 | 8 | 39 (38) | 31 |
| `tests/test_cli.py` | 288 | 248 | 199 | 2 | 18 (17) | 13 |
| **Total** | **3,013** | **2,584** | **2,090** | **38** | **181 (166)** | **114** |

Test cases by level (classification by test class/intent, not an automated marker):

| Level | Modules | Test cases |
|---|---|---:|
| Unit-style (utilities, config, input discovery, adapters with fakes or light real modules) | `test_utils_config`, `test_input_discovery`, `test_translation_adapter`, `test_tts_adapter`, `test_ocr_adapter` | 70 |
| Workflow/CLI integration (through `MediaLocalizationWorkflow`, `Orchestrator`, CLI, with fake stage adapters) | `test_workflows`, `test_cli` | 44 |
| **Total** | 7 test modules (+ `helpers.py`) | **114** |

Of the 114 tests, 19 exercise real subsystem code from `subsystems/` through documented
seams (1 real translation module test, 17 TTS real-light-module tests with real ffmpeg,
1 OCR dependency preflight test); the remaining 95 use fakes, a fake-seam contract double
or a local HTTP test server. No test loads a TTS/Whisper/OCR model or calls Ollama. See
[TESTING.md](TESTING.md) and [TEST_REPORT.md](TEST_REPORT.md) for the per-test mapping.

## 7. Integration surface and architecture counts

| Item | Count | Detail |
|---|---:|---|
| Subsystem projects integrated | 3 | `subsystems/translation` (`str to dub`), `subsystems/tts` (`tts_py`), `subsystems/ocr` (`image_tagging`) |
| Concrete adapter classes | 3 | `TranslationAdapter`, `TtsAdapter`, `OcrAdapter` (detected by `collect_metrics.py` from `engine/adapters/*_adapter.py`) |
| Abstract adapter base classes | 3 | `BaseTranslationAdapter`, `BaseTtsAdapter`, `BaseOcrAdapter` in `engine/adapters/base.py` |
| Stage constants | 4 | `STAGE_INPUT`, `STAGE_OCR`, `STAGE_TRANSLATION`, `STAGE_VOICE` (declared in `engine/models/schemas.py`) |
| Stage statuses | 6 | `pending`, `running`, `completed`, `warning`, `failed`, `skipped` (`StageStatus` in `schemas.py`) |
| Job statuses | 6 | `pending`, `running`, `completed`, `completed_with_warnings`, `partial`, `failed` (`JobStatus` in `schemas.py`) |
| Stage workflow and runner classes | 5 | `MediaLocalizationWorkflow`, `OcrExtractionWorkflow`, `SubtitleTranslationWorkflow`, `VoiceGenerationWorkflow`, `StageRunner`; input discovery is function-based in `engine/workflows/input_discovery.py` |
| Engine exception classes | 20 | Base `EngineError` plus 19 subclasses in `engine/core/exceptions.py` |
| Engine packages / modules | 7 / 21 | `engine` + 6 subpackages; 21 non-`__init__` modules |
| Engine runtime third-party dependencies | 1 | `PyYAML>=6.0` (declared in `requirements.txt` and `pyproject.toml`) |
| Subsystem packages / modules | 8 / 70 | Vendored upstream code (counted excluding model/output directories) |
| Automated tests | 114 | 70 unit-style + 44 integration; 0 skipped in the reference environment |
| Markdown files measured | 23 | 7,325 lines (see §8) |

## 8. Documentation metrics

Physical line counts of Markdown files selected by `collect_metrics.py`:

| Documentation group | Files | Lines |
|---|---:|---:|
| Root docs (`README.md`, `AGENTS.md`) | 2 | 1,173 |
| `docs/*.md` (this directory) | 8 | 3,061 |
| Vendored subsystem READMEs (`subsystems/README.md` + one per subsystem) | 4 | 2,684 |
| Agent docs (`.agents/**/*.md`) | 8 | 369 |
| Examples (`examples/*.md`) | 1 | 38 |
| Scripts (`scripts/*.md`) | 0 | 0 |
| **Total measured Markdown** | **23** | **7,325** |

Additional documentation-like tracked files **not** included in the Markdown metrics
because of where they live: `.github/copilot-instructions.md`,
`.github/workflows/tests.yml` (with its inline comments), `.env.example`, `LICENSE` and
the root YAML/TOML/requirements configuration files. The subsystem READMEs are upstream
documents preserved verbatim and account for most of the measured documentation lines
(2,684 lines in 4 files), which inflates any naive "docs lines" total; first-party
documentation is `README.md`, `AGENTS.md`, `docs/*.md`, `.agents/**/*.md` and
`examples/*.md`.

## 9. Test, coverage and verification snapshot

| Check | Result | Source of truth |
|---|---|---|
| `python -X utf8 -m unittest discover -s tests -v` (Windows, Python 3.11.6) | **Ran 114 tests — OK**; 0 failures, 0 errors, 0 skipped; 14.6–15.6 s across runs (14.626 s in the final pre-CI QA run; 15.585 s after the `torch` guard was added) | [TEST_REPORT.md §3](TEST_REPORT.md#3-automated-test-suite), [TESTING.md §6](TESTING.md#6-current-baseline) |
| GitHub Actions `.github/workflows/tests.yml` (Ubuntu, Python 3.11.18, commit `9434047`) | `check_repo.py --links` OK; **Ran 114 tests in 6.443s — OK**, 0 failures, 0 errors, 0 skipped — run `52988221352` | [TEST_REPORT.md §3](TEST_REPORT.md#3-automated-test-suite) |
| `python -X utf8 scripts/measure_coverage.py` (Windows) | 114 tests run, 0 failures/errors/skipped, 31.42 s under trace; **2,357 / 3,794 executable lines = 62.1 %** approximate line coverage (`engine/**/*.py` + `main.py`) | [TEST_REPORT.md §7](TEST_REPORT.md#7-coverage-measurement) |
| Real translation run (2-cue smoke SRT, real `str to dub` + Ollama `qwen2.5:14b`) | Completed, exit 0, ~41 s, 2/2 cues translated to Persian, cue indices/timestamps preserved | [TEST_REPORT.md §5.1](TEST_REPORT.md#51-translation-str-to-dub--ollama-qwen2514b) |
| Real voice run (real `tts_py` + XTTS + Whisper + ffmpeg, reusing the translation checkpoint) | Ran end-to-end, exit 0, job `completed_with_warnings`; 2/2 segments (4.960 s, 6.827 s), sequential `final_voiceover.wav` 11.787 s (exact sum), 8 upstream quality warnings surfaced | [TEST_REPORT.md §5.2](TEST_REPORT.md#52-voice-tts_py--xtts--whisper--ffmpeg-via-the-separate-tts-interpreter-reusing-the-translation-checkpoint) |
| OCR real run | **Not verified for success**; dependency-failure path verified (`OCR_DEPENDENCY_MISSING`, exit 1, report written) | [TEST_REPORT.md §5.3](TEST_REPORT.md#53-ocr-attempt-with-the-reference-interpreter-image_tagging) |
| Repository hygiene and links | `python -X utf8 scripts/check_repo.py --links` — OK locally on Windows and in the Ubuntu CI run (`164` candidate files, `41` required files, `59` ignore expectations, `266` Markdown links at that commit) | `scripts/check_repo.py`, CI run `52988221352` |

Per-file coverage: `engine/core/reporting.py` 91.1 %, `main.py` 79.2 %,
`engine/workflows/voice_generation.py` 79.2 %, `engine/adapters/translation_adapter.py`
78.7 %, `engine/workflows/ocr_extraction.py` 76.9 %, `engine/workflows/input_discovery.py`
76.8 %, `engine/utils/srt.py` 75.6 %, `engine/workflows/stage_runner.py` 73.5 %,
`engine/workflows/subtitle_translation.py` 73.1 %, `engine/adapters/tts_adapter.py`
72.3 %, `engine/utils/files.py` 68.1 %, `engine/core/job_manager.py` 66.2 %,
`engine/adapters/ocr_adapter.py` 64.5 %, `engine/workflows/media_localization.py` 62.3 %,
`engine/config/settings.py` 60.4 %, `engine/core/logging_utils.py` 54.2 %,
`engine/core/orchestrator.py` 50.0 %, `engine/adapters/project_loader.py` 48.9 %,
`engine/core/exceptions.py` 25.9 %, `engine/core/pipeline_context.py` 24.0 %,
`engine/models/schemas.py` 21.3 %, `engine/adapters/base.py` 0.0 % (abstract methods
only). Coverage is **line coverage only**, measured with stdlib `trace` (not
`coverage.py`) in 31.42 s under tracing; see the methodology and caveats in
[TESTING.md §5](TESTING.md#5-coverage-methodology).

## 10. Reading the numbers

- **First-party size is modest and adapter-heavy.** Engine + CLI is 5,177
  physical lines / 4,470 source lines, of which the three
  adapters are 1,466 physical lines (28.3 %). The generic orchestration core (config,
  schemas, context, stage runner, workflows, reporting, orchestrator, CLI) is the
  remainder.
- **The vendored subsystems dominate raw repository totals.** 78 files /
  7,759 source lines belong to upstream projects and are not
  authored as part of this engine; comparisons should use engine + CLI (+ tests) as the
  first-party codebase. The blank-line share in vendored code is 39.5 %, well above the
  engine's (about 11.8 % of physical lines in engine + CLI are blank).
- **Tests are comparable in size to the runtime.** Test source (2,584 lines, 9 files including
  `helpers.py`) is about 58 % of runtime source (4,470 lines) and runs 114 test cases. The
  workflow suite is the largest single test module (683 physical lines, 31 tests).
- **Documentation is extensive and deliberately separated by audience.** Operator
  (`WORKFLOW.md`), architecture (`ARCHITECTURE.md`), contracts (`API_CONTRACTS.md`),
  testing (`TESTING.md`, `TEST_REPORT.md`), development (`DEVELOPMENT.md`), limitations
  (`KNOWN_LIMITATIONS.md`) and metrics (this file), plus the root README. Recorded
  documentation line counts include upstream subsystem READMEs; see §8 for the
  breakdown.
- **Real verification is narrow and stated as such.** 2-cue translation and voice runs
  succeeded with real models on Windows; OCR real success, other TTS engines, real model
  runs on Linux/macOS and single-command full-pipeline runs are not verified. The automated
  suite and repo checks pass on Windows and on Ubuntu in GitHub Actions. Metrics in §9 are
  single runs on one machine, not benchmarks.

## 11. Limitations of these metrics

1. **Static counts only.** Files, lines, classes and functions say nothing about
   correctness, readability, complexity or maintainability; no cyclomatic-complexity,
   duplication, dependency-graph depth or type-annotation metrics were computed.
2. **Coverage is an estimate.** `scripts/measure_coverage.py` uses stdlib `trace`
   (line coverage, main process only, `co_lines()` denominator). It counts package
   `__init__.py` lines and dataclass field definitions that are never recorded as
   executed, lowering the percentage, and it does not measure branches. Subprocesses
   (real `ffmpeg`, Ollama, models) are outside the denominator.
3. **Counts depend on the exclusion rules in §3.** Vendored subsystem totals include
   upstream README-adjacent developer scripts under `subsystems/ocr/test/` and exclude
   model/output directories. Local, gitignored artefacts (if present in a working tree)
   are skipped by path rules, not by git state.
4. **Documentation lines measure volume, not quality or freshness.** Upstream READMEs
   are preserved as-is; `.github/` files are not counted by the docs metric.
5. **Test classification is manual.** The 70/44 split is by test class and intent, not an
   enforced marker; the "19 real-subsystem tests" count depends on the environment (the
   translation test skips without `pysrt`/`requests`, TTS light tests skip without `ffmpeg`
   and an importable `torch`, the OCR preflight test skips when OCR dependencies are
   present). In the Windows reference environment and in the Ubuntu CI run none were
   skipped.
6. **Real-run timings are anecdotal.** One 2-cue input on one Windows machine
   (RTX 3060 6 GB, Python 3.11.6); they are not performance benchmarks and do not
   generalise to other inputs, models or hardware. The Ubuntu CI run of the same 114 tests
   took 6.443 s on a GitHub-hosted runner; that is a CI timing, not a benchmark.
7. **Date distinction.** The assessment reference date is 2026-07-14; metric collection
   happened on 2026-12-31 and the real-run evidence in `TEST_REPORT.md` was collected on
   2026-12-31 as well (the CI verification of the test suite also ran on 2026-12-31). If
   the repository is modified later, these numbers are historical.

## 12. Reproducing the numbers

From the repository root (Windows PowerShell; on other shells use `python -X utf8` the
same way):

```powershell
# Source and documentation metrics (Markdown table, or --json for machine-readable)
python -X utf8 scripts/collect_metrics.py
python -X utf8 scripts/collect_metrics.py --json

# Approximate line coverage (runs the full suite under trace.Trace, slower)
python -X utf8 scripts/measure_coverage.py
python -X utf8 scripts/measure_coverage.py --json

# Repository hygiene: required files, secrets, forbidden assets, ignore rules, links
python -X utf8 scripts/check_repo.py --links

# Test suite
python -X utf8 -m unittest discover -s tests -v
```

If code or docs change materially, re-run these commands and update the affected tables
in this file, [TESTING.md](TESTING.md), [TEST_REPORT.md](TEST_REPORT.md) and the metrics
summary in [README.md](../README.md).
