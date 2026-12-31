# Test Report — Evidence Log

Evidence recorded for the **AI Media Localization Engine** v1.0.0. Automated tests are
re-run in the published repository layout (see [TESTING.md](TESTING.md) for how to run them
and the current baseline); the real-execution evidence below was collected on 2026-12-31 in
the development environment described in §2, where the real models, model files and
interpreter environments already existed. Nothing was installed or downloaded.

- [1. Summary](#1-summary)
- [2. Environment](#2-environment)
- [3. Automated test suite](#3-automated-test-suite)
- [4. Requirement → test mapping](#4-requirement--test-mapping)
- [5. Real execution tests](#5-real-execution-tests)
- [6. Integrity checks](#6-integrity-checks)
- [7. Coverage measurement](#7-coverage-measurement)
- [8. Limitations](#8-limitations)
- [9. Retained smoke artefacts and cleanup](#9-retained-smoke-artefacts-and-cleanup)

---

## 1. Summary

| Check | Result |
|---|---|
| Automated tests (Windows, published layout, `python -X utf8 -m unittest discover -s tests -v`) | **114 tests, OK** - 0 failures, 0 errors, 0 skipped (14.6-15.6 s across runs) |
| Automated tests in CI (GitHub Actions, Ubuntu, Python 3.11.18, commit `9434047`) | **114 tests, OK** - 0 failures, 0 errors, 0 skipped in 6.443 s; `check_repo.py --links` OK; run [52988221352](https://github.com/amin13m/AI_Media_Localization/actions/runs/52988221352) |
| Estimated line coverage (stdlib `trace`, `engine/**/*.py` + `main.py`) | **62.1 %** (2,357 / 3,794 executable lines) — estimate, not branch coverage, see §7 |
| Translation stage with real `str to dub` + Ollama `qwen2.5:14b` | **Completed** (2/2 cues translated to Persian, ~41 s) |
| Voice stage with real `tts_py` + XTTS + Whisper + ffmpeg in a separate TTS interpreter | **Ran end-to-end** (2/2 segments, `final_voiceover.wav` merged, ~98 s); stage `warning` because `tts_py`'s own Whisper check rejected every chunk (8 warnings) |
| OCR stage with real `image_tagging` | **Not runnable in the reference interpreter** (`cv2`, `paddleocr` not installed) — failed fast and cleanly with `OCR_DEPENDENCY_MISSING`; nothing was installed or downloaded. A successful real OCR run is **not** claimed. |
| Upstream projects modified | **None** (verified: no non-`__pycache__` file inside the upstream checkouts modified during the work) |
| Engine installed packages / downloaded models | **None** |

---

## 2. Environment

| Item | Value |
|---|---|
| OS / shell | Windows, PowerShell |
| CI environment (automated suite and repo checks only) | GitHub Actions `ubuntu-latest`, Python 3.11.18, PyYAML, `pysrt`, `requests`, CPU-only `torch` wheel, `ffmpeg`; no real models, no OCR stack |
| Main interpreter | Python 3.11.6, PyYAML 6.0.3; had `pysrt`, `requests`, `torch`, `edge-tts`; **no** pytest, cv2, paddleocr, coverage.py, ruff, mypy |
| TTS interpreter | A separate virtual environment (`f5env`, located outside the repository in the reference workspace) with torch, TTS (coqui), torchcodec, whisper, rapidfuzz, soundfile, PyYAML, requests; **no** `pysrt` |
| ffmpeg | 8.1.2-full_build, on `PATH` |
| Ollama | Local server started only for the real translation run with `OLLAMA_MODELS` pointing at a custom model store; models present: `qwen2.5:14b`, `qwen2.5-coder:7b`, `qwen2.5-coder:14b`, `gemma4:latest`; stopped after testing |
| GPU | NVIDIA RTX 3060 6 GB |
| Test runner | stdlib `unittest` (`pytest` is not installed and was not installed) |
| Subsystem sources | The engine ran against the subsystem directories; in the published repository those sources live unmodified under `subsystems/translation`, `subsystems/tts`, `subsystems/ocr` |

Environment restrictions relevant to reproducibility:

- Real translation needs an interpreter with the translation project's light dependencies
  (`pysrt`, `requests`), a running Ollama server and the configured model (`qwen2.5:14b`).
- Real voice needs an interpreter with the TTS stack (`torch`, `torchaudio` + `torchcodec`,
  `TTS`, `rapidfuzz`, `soundfile`, `openai-whisper`, ...), `ffmpeg` on `PATH`, the model
  files referenced by `subsystems/tts/config/config.yaml`, and a reference voice audio file
  under `subsystems/tts/voices/` (not committed). That interpreter also needs `PyYAML`
  because it runs the engine.
- Real OCR needs `cv2`, `paddleocr` (with PaddlePaddle), `numpy` and the model assets under
  `subsystems/ocr/models/` (PP-OCRv6 det/rec/textline_ori + bundled Tesseract `fas`), none
  of which are committed.
- In the reference workspace no single interpreter had both `pysrt` and the TTS stack with
  `PyYAML`; the course was therefore processed in two invocations with checkpoint reuse.

---

## 3. Automated test suite

Command:

```powershell
python -X utf8 -m unittest discover -s tests -v
```

Result in the published repository layout on Windows: `Ran 114 tests in 14.626s` - `OK`
(2026-12-31; other full runs in the same layout took 14.7-15.6 s, the later ones including
the `torch` check in `HAVE_LIGHT_TTS`). Per-module breakdown measured earlier in the same
layout by running each module separately:

| Test module | Tests | Time | Scope |
|---|---|---|---|
| `tests/test_utils_config.py` | 20 | 0.058 s | `SrtTests` (8): parse/format round-trip, BOM/CP1256, missing index/position data, explicit errors, `validate_translated_srt`, UTC ms conversion. `FilesTests` (5): atomic JSON/text writes, atomic failure wrapping without partial file, hashes, `sanitize_name`, `safe_rmtree` refuses paths outside root. `SettingsTests` (7): shipped `configs/engine.yaml`, relative-path resolution, unknown-key/bad-value rejection, missing explicit config, env overrides, `validate_project_paths`, JSON-serialisable snapshot. |
| `tests/test_input_discovery.py` | 5 | 0.048 s | Assets/references/ignored classification, fingerprint depends only on supported file content, multiple `.srt` warning + first chosen, empty manifest, missing/non-directory input errors. |
| `tests/test_translation_adapter.py` | 16 | 3.770 s | `TranslationAdapterTests` (11): cue/timestamp preservation + intermediates, valid chunk reuse, `force` regeneration, quality-warning detection from `quality_report.log`, failed chunk retries + fallback, total failure → no SRT, misaligned chunk → fallback + alignment issue, empty/missing SRT, `SRTReader` count mismatch, missing project dir, missing dependency mapping. `TranslationPreflightTests` (4): `/api/tags` reachable + model present, implicit `:latest` tag, missing model, unreachable backend (local HTTP test server). `RealTranslationProjectModulesTests` (1, guarded by project presence): real `subsystems/translation` `SRTReader`, `Chunker`, `FileManager`, `TranslationService` with a fake network `Translator` — verifies the real project modules and chunk/quality-report protocol without Ollama. |
| `tests/test_tts_adapter.py` | 17 | 5.934 s | Uses the **real light `tts_py` classes** (`Config`, `Voice`, `Normalizer`, `Checkpoint`, `Dubber`, `JsonQueue`, `Merger`, `Chunker`, `convert_audio`) from `subsystems/tts` with only `EngineFactory`, `QualityManager`, `SectionProcessor` overridden (no model loading); generates real WAVs and merges with real ffmpeg. Covers: one segment per section + final merge, `engine_override`, voice selection from `voices.yaml`, project `Chunker` inside real `SectionProcessor`, failed-section capture from `Dubber` logger + no merge, merge failure = warning not missing segments, quality warnings surfaced, aborted processing → structured error + engine unload, reuse & `force`, stale segment removal, stale final WAV removal on merge failure, `merge_final=False`, argument validation before setup, unknown voice, missing config, missing project, missing dependency. |
| `tests/test_ocr_adapter.py` | 12 | 0.149 s | Seam-based fake `main`/`config`: output parsing + restoration of `config` attributes and root logger, optional overrides, reuse marker keyed by image hash / regeneration on force or change, output dir cleaned on fresh run, non-zero exit → `OCR_PROJECT_FAILED` with log tail, missing result JSON, invalid payload schema, missing image input, invalid seam, missing project dir, project without expected files; plus `OcrRealProjectPreflightTests` against `subsystems/ocr`: dependency check only reports missing modules and installs/downloads nothing. |
| `tests/test_workflows.py` | 31 | 2.523 s | End-to-end with fake stage adapters injected through `AdapterSet`: `FullPipelineTests` (3), `OcrStageTests` (5), `TranslationStageTests` (8), `VoiceStageTests` (3), `ResumeAndForceTests` (6), `StageToggleTests` (4), `OrchestratorQueryTests` (2). Covers full pipeline, status rules for every stage, fallback cues excluded from voice, partial/total failures, OCR isolation and warning, warnings vs completed, alignment issues, empty/missing input, unexpected adapter crash isolated and recoverable, merge error warning, resume reuse, deleting `translated_fa.srt` reruns only translation, `--force`/`resume=False` clear outputs and create a new job, changed input invalidates fingerprints with force cleanup, corrupt `job.json` → error and `--force` recovery, stage toggles/skip notes, `list_courses`, report rebuild fallback. OCR ordering uses relative-path case-insensitive sort. |
| `tests/test_cli.py` | 13 | 0.747 s | `run`/`status`/`report`/`list` happy path, `--json` + default course name from input dir, exit `2` partial, exit `1` failed (backend unreachable), exit `0` warnings, stage flags overriding config, resume then `--force`, missing course error, missing config error, missing project paths reported before running, parser accepts the documented example command, empty `list`; plus `DefaultConfigCliTests`: shipped config accepted by parser and loader. |

Total: 20 + 5 + 16 + 17 + 12 + 31 + 13 = **114 tests**, none skipped in the reference
environment (the real-project translation test, the TTS real-light-modules tests and the OCR
preflight test all executed). Test classification: 70 unit-style tests (utilities,
configuration, input discovery, adapters with fakes or light real modules) and 44
workflow/CLI integration tests (end-to-end through `Orchestrator`/CLI with fake stage
adapters). The 19 tests noted above exercise real subsystem code from `subsystems/`; none of
the 114 tests loads a TTS model, calls Ollama, or needs network access (preflight uses a
local `http.server`).

**Cross-platform check (GitHub Actions, `ubuntu-latest`, Python 3.11.18).** The first CI
run on commit `93de904` passed the repository/link checks but failed in the TTS real-light
tests because the workflow installed only `PyYAML` and `ffmpeg`: the wrapped TTS package
imports `torch` at import time, and the translation real-module test needs `pysrt` +
`requests`. The workflow (`.github/workflows/tests.yml`) now installs `pysrt`, `requests` and
a CPU-only `torch` wheel; `HAVE_LIGHT_TTS` also requires an importable `torch` so the tests
skip cleanly when it is absent. Re-run on commit `9434047` (run
[52988221352](https://github.com/amin13m/AI_Media_Localization/actions/runs/52988221352)):
`check_repo: OK` (164 candidate files, 41 required files, 59 ignore expectations, 266
Markdown links) and `Ran 114 tests in 6.443s` - `OK`, 0 failures, 0 errors, 0 skipped.
This verifies the automated suite and repository checks on Linux; it does not exercise real
models, OCR, or a real voice/translation run on Linux.

---

## 4. Requirement → test mapping

| Requirement | Where implemented | Where verified (automated) | Real check |
|---|---|---|---|
| Inspect projects, wrap real programmatic interfaces, keep originals independent | `engine/adapters/*`, `project_loader.py`, `subsystems/*` | adapter suites incl. `RealTranslationProjectModulesTests`, TTS real-light-modules suite, OCR real preflight | runs 5.1–5.3; upstream modification check §6 |
| OCR optional, per-image outputs + validated JSON | `ocr_adapter.py`, `ocr_extraction.py` | `test_ocr_adapter.py` (12), `OcrStageTests` (5) | run 5.3 (dependency failure path only) |
| SRT → Persian translation with cue preservation | `translation_adapter.py`, `subtitle_translation.py`, `utils/srt.py` | `test_translation_adapter.py` (16), `TranslationStageTests` (8), `SrtTests` (8) | run 5.1 |
| TTS voice-over per cue, `<episode>_Dub_<cue:04>.<fmt>` mapping, merge | `tts_adapter.py`, `voice_generation.py` | `test_tts_adapter.py` (17), `VoiceStageTests` (3) | run 5.2 |
| Output layout `outputs/<course>/{ocr,subtitles,audio,metadata,work}` | `pipeline_context.py` (`CourseLayout`), workflows | `test_workflows.py` (paths asserted across tests), `test_cli.py` | runs 5.1–5.3 artefacts inspected |
| Typed data structures | `engine/models/schemas.py` | used and round-tripped throughout; `SettingsTests`, `test_workflows.py` | `job.json` / `processing_report.json` |
| Centralized logging | `engine/core/logging_utils.py` | `test_cli.py`, `test_workflows.py` | `logs/job_*.log` produced for each real run |
| Centralized error handling + stable codes | `engine/core/exceptions.py`, stage runner | adapter error-mapping tests, `test_workflows.py` (`UNEXPECTED_STAGE_ERROR`, `INTERRUPTED` paths), `test_cli.py` | runs 5.3, 5.4 |
| Configurable paths and stages | `engine/config/settings.py`, `configs/engine.yaml`, CLI flags | `SettingsTests` (7), `StageToggleTests` (4), `test_stage_flags_override_config` | env override check |
| Checkpoint / resume at stage and job level | `job_manager.py`, `stage_runner.py`, workflows | `ResumeAndForceTests` (6), resume tests in OCR/translation/voice suites, `test_resume_then_force_via_flags` | run 5.2 reused the completed translation stage |
| Retries | translation adapter chunk retries; project-internal retries; adaptive strictness | `test_failed_chunk_retries_then_falls_back_to_source_cues`, TTS real-light-modules tests | run 5.1 (project accepted on retry 2/3) |
| Intermediate output validation | chunk line count, translated SRT round-trip, WAV header/duration, OCR JSON schema, reuse checks | adapter suites, `test_validate_translated_srt`, `test_invalid_payload_schema_raises_output_error`, `test_corrupt_job_json_raises_and_force_recovers` | runs 5.1–5.2 |
| No synchronization claim | `reporting.py` `audio_timing`, `LIMITATIONS`, docstrings, docs | report assertions in workflow tests | report of run 5.2 inspected (`false` / `false`) |
| Architecture layer boundaries | module layout, `ARCHITECTURE.md` §2 | AST import inspection (manual QA; results in `ARCHITECTURE.md` §2.3) | — |
| Tests (unit + integration, mocked models) | `tests/` | §3 | — |
| Documentation | `README.md`, `docs/*.md` | — | — |
| No installs / downloads / environment changes | engine has no install logic; adapters only `find_spec` / HTTP `GET /api/tags` | `test_real_project_dependency_check_does_not_install_or_download_anything` | interpreter unchanged; OCR reported missing modules instead of installing |
| Quantitative metrics reproducible | `scripts/collect_metrics.py`, `scripts/measure_coverage.py` | executed to produce [PROJECT_METRICS.md](PROJECT_METRICS.md) and §7 | — |

---

## 5. Real execution tests

Only components whose dependencies/models already existed in the reference environment were
used. No package, model or voice was downloaded; no upstream project file was edited. The
smoke input (`examples/smoke_translation/episode.srt`, 2 cues, 00:00:00,500–00:00:03,000 and
00:00:03,500–00:00:06,000) is committed as an example; generated outputs and logs from these
runs are gitignored and not part of the published repository.

### 5.1 Translation (`str to dub` + Ollama `qwen2.5:14b`)

Ollama was started once for the test (`ollama serve`, with `OLLAMA_MODELS` pointing at the
local model store) and stopped afterwards.

```powershell
python -X utf8 main.py run --course real_smoke_translation --input "examples\smoke_translation" --no-ocr --no-voice
```

Result: exit code `0`, ~41.5 s wall, job `completed`.

| Stage | Status | Duration | Details |
|---|---|---|---|
| input | completed | 0.003 s | 1 `.srt` discovered and copied to `subtitles/original.srt` |
| ocr | skipped | — | `OCR stage disabled in configuration (stages.ocr = false)` |
| translation | **completed** | 41.242 s | 1 chunk of 2 cues, accepted on the project's retry 2 of 3 (`Retry 1/3` → rejected → `Retry 2/3` → accepted); `warning_chunks=0`, `failed_chunks=0`, `fallback_cue_indices=[]` |
| voice | skipped | — | `voice stage disabled in configuration (stages.voice = false)` |

Artifacts inspected:

- `subtitles/original.srt` → `subtitles/translated_fa.srt` (indices and timestamps unchanged):

  | # | Timestamp | Original | Translated |
  |---|---|---|---|
  | 1 | 00:00:00,500 → 00:00:03,000 | Hello and welcome to this lesson. | سلام و خوش آمدید به این درس. |
  | 2 | 00:00:03,500 → 00:00:06,000 | Today we will learn something new. | امروز چیز جدیدی را خواهیم یادگرفت. |

- `work/translation/chunks/chunk_001.txt`, `work/translation/translated/chunk_001_fa.txt`,
  `work/translation/reports/` (empty `quality_report.log` created because no quality warning),
  `work/translation/result.json` (`backend: "ollama:qwen2.5:14b"`, chunk 1 `completed`,
  `attempts: 1`, duration 40.48 s), and a per-job log under `logs/`.

### 5.2 Voice (`tts_py` + XTTS + Whisper + ffmpeg) via the separate TTS interpreter, reusing the translation checkpoint

```powershell
<tts-interpreter>\python.exe -X utf8 main.py run `
    --course real_smoke_translation --input "examples\smoke_translation" --no-ocr --tts-engine xtts
```

Result: exit code `0`, ~100.1 s wall, job **`completed_with_warnings`**.

| Stage | Status | Duration | Details |
|---|---|---|---|
| input | completed | ~0 s | re-ran (always runs); `original.srt` unchanged |
| ocr | skipped | — | `OCR stage disabled in configuration (stages.ocr = false)` |
| translation | completed (reused) | 0 s | `note: "reused from previous run (job checkpoint, fingerprint 3149c2bde70f)"`; no Ollama call was needed |
| voice | **warning** | 97.721 s | engine `xtts`, voice `male1`, format `wav`, 2/2 sections completed, 0 missing, `final_audio_complete=true`, no merge error; 8 warnings recorded |

Voice details:

- `work/tts/input/real_smoke_translation.json` written with sections
  `index 1` (`سلام و خوش آمدید به این درس.`, 0.5–3.0 s) and `index 2`
  (`امروز چیز جدیدی را خواهیم یادگرفت.`, 3.5–6.0 s) — SRT cue indices preserved.
- Segments generated by the real `tts_py` `Dubber` / `SectionProcessor` and converted by the
  project:
  - `audio/segments/real_smoke_translation_Dub_0001.wav` — 24 kHz mono 16-bit PCM,
    119,040 frames = 4.960 s, 238,158 bytes
  - `audio/segments/real_smoke_translation_Dub_0002.wav` — 24 kHz mono 16-bit PCM,
    163,840 frames = 6.827 s, 327,758 bytes
- `audio/final_voiceover.wav` — 24 kHz mono 16-bit PCM, 282,880 frames = 11.787 s
  (119,040 + 163,840 = exact sum of the two segment durations), 565,838 bytes: the
  sequential ffmpeg concat of the two segments in cue order; **not** time-aligned to the
  6.0 s subtitle timeline.
- `work/tts/checkpoint/real_smoke_translation.json`, `work/tts/temp/…` intermediate chunk
  WAVs and `work/tts/result.json` were present.
- Warnings: `tts_py`'s Whisper (`small`, `fa`) similarity check rejected every chunk
  (observed scores 51–75 % vs `min_similarity: 85`), after which the project's own fallback
  reused the last generated audio (`Using last audio`). The engine surfaced these as 8
  `voice:` warnings in `job.json` / `processing_report.json` instead of hiding them.
- `processing_report.json` contained `audio_timing.synchronized_with_video = false` and
  `synchronized_with_subtitle_timestamps = false`, 8 limitations, `artifacts.segments[]`
  with both segment paths, and `voice.segments[]` with the cue mapping.
- Integrity: no file was created or modified inside the upstream `tts_py` checkout (all
  redirected paths were absolute engine paths; timestamps of `input`, `output`, `temp`,
  `checkpoint`, `logs`, `config` checked).

### 5.3 OCR attempt with the reference interpreter (`image_tagging`)

```powershell
python -X utf8 main.py run --course real_smoke_ocr --input "inputs\smoke_ocr" --no-translation --no-voice
```

Result: exit code `1`, job `failed`, under a second.

| Stage | Status | Details |
|---|---|---|
| input | completed | 1 image `page.png` discovered |
| ocr | **failed** (`OCR_INCOMPLETE`) | 1 image failed in 0.006 s: `[OCR_DEPENDENCY_MISSING] OCR project cannot run in this interpreter: missing Python modules: cv2, paddleocr (...)` |
| translation | skipped | `translation stage disabled in configuration (stages.translation = false)` |
| voice | skipped | `voice stage disabled in configuration (stages.voice = false)` |

The aggregate `ocr/extracted_text.json` was still written (`total_images: 1, succeeded: 0,
failed: 1`, with the per-image error), `metadata/job.json` and `processing_report.json`
contained the stage error, and no dependency was installed. The OCR project's own virtual
environment existed in the reference workspace, but it did not have the engine's `PyYAML`
dependency, so a successful real OCR image run is **not** claimed; the OCR success path is
verified by the contract-faithful seam tests and the project's dependency preflight only.

### 5.4 Negative-path check: running translation under the TTS interpreter

Running the full command under the TTS interpreter (`--course real_smoke_xtts --input
"examples\smoke_translation" --no-ocr --tts-engine xtts`, before the two-step workflow was
used) returned exit code `1`, job `failed`: `translation` failed in 0.01 s with
`TRANSLATION_DEPENDENCY_MISSING` (`pysrt` absent in the TTS interpreter), and `voice` was
skipped with `translated subtitle is not available (translated_fa.srt); the voice stage
requires a translation output`. This confirms the error mapping and the voice skip rule on
a real interpreter mismatch.

---

## 6. Integrity checks

- Upstream checkout modification check (files modified during the work, excluding
  `__pycache__`):

  | Upstream project | Files modified |
  |---|---|
  | `str to dub` | 0 |
  | `tts_py` | 0 |
  | `image_tagging` | 0 |

- Source files copied into `subsystems/` were copied byte-for-byte with `shutil.copy2`; no
  source file was edited. The only new/modified files inside `subsystems/` are repository
  hygiene files: nested `.gitignore` files, and a short `subsystems/ocr/README.md` /
  `subsystems/README.md` note (the two other subsystems keep their original READMEs).
- Engine outputs of the real runs were confined to the engine-owned `outputs/` and `logs/`
  directories; both are gitignored and absent from the published repository.
- The Ollama server started for the real translation run was stopped after testing.
- Python packages installed during the work: **none** (tests use stdlib `unittest` +
  PyYAML, which was already present).
- Secrets: the upstream `str to dub/.env` (which is not read by any current project code)
  was **not** copied into the repository; no API keys, tokens or credentials were found in
  the copied source files by the secret scan (`scripts/check_repo.py`).

---

## 7. Coverage measurement

`coverage.py` is not installed in the reference environment and was not installed. Line
coverage was estimated with the standard library `trace` module
(`scripts/measure_coverage.py`):

```
python -X utf8 scripts/measure_coverage.py
tests: 114 run, 0 failures, 0 errors, 0 skipped, 31.42 s under trace
line coverage (engine/**/*.py and main.py): 2357/3794 executable lines = 62.1%
```

| File | Executable | Executed | Coverage |
|---|---:|---:|---:|
| `main.py` | 183 | 145 | 79.2% |
| `engine/adapters/ocr_adapter.py` | 290 | 187 | 64.5% |
| `engine/adapters/project_loader.py` | 45 | 22 | 48.9% |
| `engine/adapters/translation_adapter.py` | 348 | 274 | 78.7% |
| `engine/adapters/tts_adapter.py` | 411 | 297 | 72.3% |
| `engine/adapters/base.py` | 26 | 0 | 0.0% (abstract methods only) |
| `engine/config/settings.py` | 285 | 172 | 60.4% |
| `engine/core/exceptions.py` | 81 | 21 | 25.9% |
| `engine/core/job_manager.py` | 68 | 45 | 66.2% |
| `engine/core/logging_utils.py` | 72 | 39 | 54.2% |
| `engine/core/orchestrator.py` | 104 | 52 | 50.0% |
| `engine/core/pipeline_context.py` | 96 | 23 | 24.0% |
| `engine/core/reporting.py` | 169 | 154 | 91.1% |
| `engine/models/schemas.py` | 460 | 98 | 21.3% |
| `engine/utils/files.py` | 72 | 49 | 68.1% |
| `engine/utils/srt.py` | 119 | 90 | 75.6% |
| `engine/workflows/input_discovery.py` | 95 | 73 | 76.8% |
| `engine/workflows/media_localization.py` | 252 | 157 | 62.3% |
| `engine/workflows/ocr_extraction.py` | 169 | 130 | 76.9% |
| `engine/workflows/stage_runner.py` | 117 | 86 | 73.5% |
| `engine/workflows/subtitle_translation.py` | 134 | 98 | 73.1% |
| `engine/workflows/voice_generation.py` | 183 | 145 | 79.2% |

**Methodology and limits.** Denominator = executable lines from each compiled code object
(`co_lines()`); numerator = lines executed while the 114-test suite ran under
`trace.Trace(count=True)`. Package `__init__.py` files had no executed lines recorded
(0/1–4 lines each) because imports happened before tracing/trace-does-not-record them; this
lowers the total slightly. Dataclass field/default lines in `schemas.py` are counted as
executable by `co_lines()` but many are only class-body definitions, which explains its low
figure. The figure is **line coverage, not branch coverage**, and is reported as an
estimate; the exact per-run values can be reproduced with the script, and skipped tests in
other environments will lower real coverage.

---

## 8. Limitations

The full, current limitation list lives in [KNOWN_LIMITATIONS.md](KNOWN_LIMITATIONS.md) and
is embedded in every `processing_report.json`. The limitations most relevant to this
evidence log:

1. OCR success was **not** verified with a real image in the reference environment; only
   the dependency-failure path and the seam/contract tests were executed.
2. `final_voiceover.wav` is sequential concatenation, not video or subtitle synchronization.
3. The real XTTS run produced audio under `tts_py`'s own quality fallback (`language="en"`
   workaround for Persian, Whisper rejecting every chunk and reusing the last audio); the
   engine reports this as warnings, it does not fix the TTS quality.
4. Translation and voice needed different interpreters in the reference environment, so the
   end-to-end run used two invocations with checkpoint reuse instead of one command.
5. Coverage is an estimate measured with stdlib `trace`; no branch coverage, mutation
   testing, or static type checking was performed (no tools installed).
6. Real runs were not repeated in the published layout after vendoring or in CI; the
   automated suite was re-run there (114 OK on Windows and on Ubuntu) and the real-run
   evidence refers to the same source code with paths redirected to the engine's own folders.
7. Real model stages (Ollama translation, XTTS voice, OCR) and the coverage measurement were
   only run on Windows; Linux coverage/real runs and macOS were not tested.

---

## 9. Retained smoke artefacts and cleanup

Generated outputs, logs, inputs and media are **not committed** (see `.gitignore`). The
reference workspace kept them locally for inspection:

| Path | Content |
|---|---|
| `outputs/real_smoke_translation/` | completed translation + XTTS voice run, `metadata/{job.json,processing_report.json}`, subtitles, segments, final WAV, work files |
| `outputs/real_smoke_ocr/` | OCR dependency-failure evidence (`ocr/extracted_text.json`, report) |
| `outputs/real_smoke_xtts/` | negative-path evidence (translation missing `pysrt` under the TTS interpreter) |
| `logs/` | `engine.log`, `job_real_smoke_*.log` |
| `inputs/smoke_translation/`, `inputs/smoke_ocr/` | smoke inputs used during development (the SRT is published as `examples/smoke_translation/episode.srt`) |

To reproduce on a machine that has Ollama, the model, the TTS environment and the model
files: follow [WORKFLOW.md §8](WORKFLOW.md#8-recipes-real-runs). A clean checkout needs no
cleanup; `outputs/`, `logs/`, `inputs/` are recreated on demand by the engine.
