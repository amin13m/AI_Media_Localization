# Testing

How the test suite is organised, how to run it, how coverage and real-workflow
verification are measured, and what is *not* verified.

- [1. Quick commands](#1-quick-commands)
- [2. Test organisation](#2-test-organisation)
- [3. Test doubles and real code](#3-test-doubles-and-real-code)
- [4. Running specific modules and real-project tests](#4-running-specific-modules-and-real-project-tests)
- [5. Coverage methodology](#5-coverage-methodology)
- [6. Current baseline](#6-current-baseline)
- [7. Real-workflow verification](#7-real-workflow-verification)
- [8. Verification limitations](#8-verification-limitations)
- [9. Adding tests](#9-adding-tests)

---

## 1. Quick commands

The suite uses only the Python standard library (`unittest`) plus `PyYAML` for the engine
configuration tests; 95 tests need nothing else. The 19 real-subsystem tests need optional
light packages and skip cleanly when absent: `pysrt` + `requests` (translation module test)
and `ffmpeg` on `PATH` + importable `torch` (TTS light-module tests; no model is loaded).
`pytest` is not required and is not installed in the reference environment.

```powershell
# from the repository root
python -X utf8 -m unittest discover -s tests -v
```

On Windows `-X utf8` keeps Persian test strings and report output readable independent of
the console code page. The suite mutes the engine logger with a `NullHandler`
(`tests/helpers.py`) and creates all temporary inputs/outputs in `tempfile.TemporaryDirectory`.

Optional helper scripts (all standard library only):

```powershell
python -X utf8 scripts/collect_metrics.py     # source/documentation metrics
python -X utf8 scripts/measure_coverage.py    # approximate line coverage (slower)
python -X utf8 scripts/check_repo.py          # repository hygiene checks
python -X utf8 scripts/check_repo.py --links  # also validate relative Markdown links
```

---

## 2. Test organisation

| File | Tests | Level | What it covers |
|---|---:|---|---|
| `tests/test_utils_config.py` | 20 | Unit | Dependency-free SRT parser/writer and `validate_translated_srt`; atomic file helpers, hashing, `sanitize_name`, `safe_rmtree`; settings loading, defaults, env overrides, unknown-key/type rejection, project-path validation, secret-free snapshots |
| `tests/test_input_discovery.py` | 5 | Unit | Input classification (subtitles, images, unsupported subtitles, videos, references), manifest warnings, files-only fingerprint, missing input errors |
| `tests/test_translation_adapter.py` | 16 | Unit + one real-project integration test | Chunking/reassembly, cue/timestamp preservation, chunk reuse/force, retries and fallback, alignment and total failure, intermediate validation, error mapping; Ollama preflight against a local `http.server`; real `SRTReader`/`Chunker`/`FileManager` with a fake network service |
| `tests/test_tts_adapter.py` | 17 | Integration with real light project modules | Real `tts_py` `Config`, `Voice`, `Normalizer`, `Checkpoint`, `Dubber`, `JsonQueue`, `Merger`, `Chunker`, `convert_audio` (from `subsystems/tts`) with only the model classes overridden; real WAV files and real ffmpeg merge; segment naming, failure capture, merge warnings, reuse/force |
| `tests/test_ocr_adapter.py` | 12 | Unit + real-project preflight | Contract-faithful fake `main`/`config` seam (parsing, restoration of globals/root logger, reuse marker, cleaning, error mapping); dependency preflight against `subsystems/ocr` |
| `tests/test_workflows.py` | 31 | Integration (fake stage adapters) | Complete orchestration through `MediaLocalizationWorkflow` and `Orchestrator`: status rules, fallback exclusion from voice, partial/total failures, OCR isolation, crashes, resume/force/fingerprint invalidation, corrupt state, stage toggles, report rebuild |
| `tests/test_cli.py` | 13 | Integration / CLI | `run`, `status`, `report`, `list`, JSON output, exit codes `0/1/2`, flag overrides, resume then `--force`, configuration and project-path errors, shipped config |

Sum: **70 unit-style tests** (utilities, config, discovery, adapters with fakes or light
modules) and **44 workflow/CLI integration tests** = **114 tests**. This classification is
by test class/intent, not by an automated marker.

`tests/helpers.py` holds the shared fakes:

- `FakeTranslationAdapter`, `FakeTtsAdapter`, `FakeOcrAdapter` (injected through
  `AdapterSet`) with call counters and scripted results/errors;
- `make_light_tts_overrides()` — overrides only `EngineFactory`, `QualityManager` and
  `SectionProcessor` while keeping the real light project classes;
- `write_wave` / `wave_duration` for real WAV fixtures, `make_srt` for SRT fixtures, and
  settings/path factories.

---

## 3. Test doubles and real code

The tests deliberately avoid loading models, calling Ollama, or touching the network:

| Subsystem | Real code exercised in tests | Replaced / faked |
|---|---|---|
| Translation (`subsystems/translation`) | `config`, `SRTReader`, `Chunker`, `FileManager`, `TranslationService` in `RealTranslationProjectModulesTests` (with a fake service that writes chunk files) | Network `Translator`; most adapter tests inject a complete `modules=` bundle |
| TTS (`subsystems/tts`) | `Config`, `Voice`, `Normalizer`, `Checkpoint`, `Dubber`, `JsonQueue`, `Merger`, `Chunker`, `convert_audio`, plus real `ffmpeg` merge and WAV output | `EngineFactory`, `QualityManager`, `SectionProcessor` (sine-wave engine and stdlib `wave` duration probe) |
| OCR (`subsystems/ocr`) | Dependency preflight against the real `subsystems/ocr` directory (`main.py`, `config.py`, `engines/`) | `main` and `config` modules through the `modules=` seam in all extraction tests; no OCR model or native dependency is loaded |

Guards in `tests/helpers.py` compute subsystem directories from the repository
(`subsystems/translation`, `subsystems/tts`, `subsystems/ocr`) and fall back to sibling
checkouts when the engine directory is used outside this repository. `HAVE_STR_TO_DUB`
requires `pysrt` and `requests`; `HAVE_LIGHT_TTS` requires `ffmpeg` and an importable
`torch` (the wrapped TTS package imports torch at import time; a CPU wheel suffices and no
model is loaded); the OCR preflight test runs whenever `cv2`/`paddleocr` are absent. When a
guard is false the corresponding tests are **skipped** (reported as `skipped` in the unittest
summary) rather than silently passing. In the reference environment and in CI none were
skipped.

No test downloads models, installs packages, or writes into `subsystems/`: assertions in
the adapter suites check that no files are left in the subsystem directories, and all
schema/config/path inputs are temporary.

---

## 4. Running specific modules and real-project tests

```powershell
# one module
python -X utf8 -m unittest tests.test_translation_adapter -v
python -X utf8 -m unittest tests.test_tts_adapter -v
python -X utf8 -m unittest tests.test_ocr_adapter -v
python -X utf8 -m unittest tests.test_workflows -v
python -X utf8 -m unittest tests.test_cli -v

# a single test
python -X utf8 -m unittest tests.test_workflows.ResumeAndForceTests -v
```

The real-project tests are the ones marked with the guards above. To execute the real
translation-module test, run the suite with an interpreter that has `pysrt` and `requests`.
To execute the TTS real-light-modules tests, run with an interpreter that has `PyYAML`,
`ffmpeg` on `PATH` and an importable `torch` (the base interpreter in the reference
environment satisfied all three; a CPU-only torch wheel suffices and the TTS model stack is
not needed because the model classes are overridden). The CI workflow installs `PyYAML`,
`pysrt`, `requests`, a CPU-only `torch` wheel and `ffmpeg` so all 114 tests execute on
Ubuntu as well. The OCR preflight test expects the OCR native dependencies to be **missing**
in the test interpreter; if `cv2` and `paddleocr` are installed it skips itself (it only
asserts the missing-dependency path).

Real model execution is not part of `unittest`; it is documented as operator recipes in
[WORKFLOW.md §8](WORKFLOW.md#8-recipes-real-runs) and its recorded results are in
[TEST_REPORT.md §5](TEST_REPORT.md#5-real-execution-tests).

---

## 5. Coverage methodology

`coverage.py` is not installed in the reference environment and was not added. Instead,
`scripts/measure_coverage.py` measures **approximate line coverage** with the standard
library:

1. Collect the executable line numbers of every code object compiled from `engine/**/*.py`
   and `main.py` via `co_lines()`.
2. Run the full `unittest` suite in-process under `trace.Trace(count=True, trace=False)`,
   ignoring the standard library and site-packages directories.
3. Intersect recorded executed lines with the executable lines per file.

```powershell
python -X utf8 scripts/measure_coverage.py          # Markdown summary
python -X utf8 scripts/measure_coverage.py --json   # machine-readable report
```

Current result (recorded in [TEST_REPORT.md §7](TEST_REPORT.md#7-coverage-measurement)):
**2,357 / 3,794 executable lines = 62.1 %** line coverage; 114 tests run, 0 failures,
0 errors, 0 skipped, 31.4 s under tracing.

Known biases of this method (state them whenever quoting the number):

- It is **line coverage, not branch coverage**; no branch or condition coverage is claimed.
- Package `__init__.py` files and some dataclass field definitions in `schemas.py` count as
  executable lines although `trace` records no executed line for them, lowering the total.
- Executed lines are recorded for the main process only; the CLI tests invoke the CLI
  in-process, so no subprocess blind spot applies to the suite, but real external tools
  (ffmpeg, Ollama, models) are not part of the coverage denominator.
- Tests skipped in another environment would reduce real coverage; the baseline above is
  from the reference environment where none were skipped.

---

## 6. Current baseline

Last verified in the published repository layout on 2026-12-31:

| Command | Result |
|---|---|
| `python -X utf8 -m unittest discover -s tests -v` (Windows, Python 3.11.6) | **Ran 114 tests — OK** (0 failures, 0 errors, 0 skipped; 14.6–15.6 s across runs) |
| GitHub Actions `.github/workflows/tests.yml` (Ubuntu, Python 3.11.18, commit `9434047`) | `check_repo.py --links` OK; **Ran 114 tests in 6.443s — OK** (0 failures, 0 errors, 0 skipped) — run `52988221352` |
| `python -X utf8 scripts/measure_coverage.py` | 114 tests OK under trace; **62.1 %** approximate line coverage (Windows) |
| `python -X utf8 scripts/collect_metrics.py` | source and documentation metrics (see [PROJECT_METRICS.md](PROJECT_METRICS.md)) |
| `python -X utf8 scripts/check_repo.py --links` | repository hygiene and relative-link checks |

The real-run evidence (translation, voice, OCR dependency failure) is summarised in
[TEST_REPORT.md](TEST_REPORT.md#1-summary).

---

## 7. Real-workflow verification

| Workflow | Status | Evidence |
|---|---|---|
| Translation with real project + real Ollama model | **Verified** (2-cue smoke input, exit 0, translated Persian SRT with unchanged cue indices and timestamps, chunk accepted after the project's internal retry) | [TEST_REPORT.md §5.1](TEST_REPORT.md#51-translation-str-to-dub--ollama-qwen2514b) |
| Voice with real project + XTTS + Whisper + ffmpeg | **Verified end-to-end** (2/2 segments, exact sequential merge duration, job `completed_with_warnings` with 8 surfaced quality warnings) | [TEST_REPORT.md §5.2](TEST_REPORT.md#52-voice-tts_py--xtts--whisper--ffmpeg-via-the-separate-tts-interpreter-reusing-the-translation-checkpoint) |
| OCR with real project | **Not verified for a successful extraction** in the reference environment; dependency-failure path verified and seam/contract tests pass | [TEST_REPORT.md §5.3](TEST_REPORT.md#53-ocr-attempt-with-the-reference-interpreter-image_tagging) |
| Interpreter-mismatch negative path | **Verified** (`TRANSLATION_DEPENDENCY_MISSING`, voice skipped) | [TEST_REPORT.md §5.4](TEST_REPORT.md#54-negative-path-check-running-translation-under-the-tts-interpreter) |
| Unit/integration paths not requiring models | **Verified by the 114-test suite** on Windows and in GitHub Actions on Ubuntu | §2–§3 above, §6 baseline |

The verified boundary matters: the published repository can be tested fully without models
(114 tests), but the real runs in `TEST_REPORT.md` were executed in the development
environment with models and interpreters that are not part of the repository.

---

## 8. Verification limitations

- **OCR real execution is unavailable here.** `cv2` and `paddleocr` are not installed in the
  reference interpreter, and the OCR model assets are gitignored. The OCR adapter's
  successful-extraction path is verified only against a fake seam that mirrors the
  documented `image_tagging` output schema. Do not describe the OCR subsystem as "executed
  successfully" based on this repository.
- **No pytest, coverage.py, ruff, mypy or pre-commit** is installed; no lint, type-check or
  formatting gate is claimed. Syntax validity is exercised by importing/compiling the
  modules in tests.
- **Models are mocked in the automated suite.** Real TTS model loading, Ollama generation
  and Whisper quality scoring are not covered by `unittest`.
- **Real runs were not repeated inside the git repository clone.** They were executed with
  the same source code and adapters; the published layout relocates the subsystem copies
  under `subsystems/` and updates defaults, which is covered by the 114 tests run there.
- **The end-to-end pipeline needs multiple interpreters** in the reference environment
  (`pysrt` for translation, TTS stack for voice, neither combined with both in one
  environment); this is an environment limitation, not a tested single-command full run.
- **No audio quality or synchronization verification**: `final_voiceover.wav` is checked
  for file existence, WAV readability and exact duration sum of the sequential segments;
  no claim is made about alignment with subtitle timings or video.
- **No performance benchmarking** of translation/TTS/OCR latency beyond the single
  wall-clock measurements in `TEST_REPORT.md` (one 2-cue input on a specific machine;
  not a benchmark).
- **Linux vs Windows:** the automated suite and repository/link checks pass on both Windows
  and Ubuntu (GitHub Actions, Python 3.11.18). Real model runs (Ollama translation, XTTS
  voice, OCR) were performed only on Windows, and macOS was not tested at all.
- Skipped real-project tests in environments without the light dependencies (`pysrt` +
  `requests`; `ffmpeg` + importable `torch`) will reduce the executed count; check the
  `skipped` count in the unittest summary before comparing results. The first CI run on
  commit `93de904` failed for exactly this reason (torch was not installed); the workflow
  now installs the light dependencies.

---

## 9. Adding tests

1. Use `unittest.TestCase`; no third-party test libraries.
2. Put temporary files under `tempfile.TemporaryDirectory` and never write inside
   `subsystems/`.
3. Prefer the adapter seams (`modules=` for translation/OCR, `module_overrides=` for TTS)
   or the `AdapterSet` fakes for workflow tests instead of loading real models.
4. When changing a status rule, error mapping, fingerprint ingredient or report field,
   update the matching test in `tests/test_workflows.py`, the adapter suite, and the
   relevant document ([WORKFLOW.md](WORKFLOW.md), [ARCHITECTURE.md](ARCHITECTURE.md),
   [API_CONTRACTS.md](API_CONTRACTS.md)).
5. Re-run the full suite and, if code changed materially, `scripts/measure_coverage.py` and
   `scripts/collect_metrics.py`; update the recorded numbers in `TESTING.md` and
   [PROJECT_METRICS.md](PROJECT_METRICS.md).
