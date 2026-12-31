# Testing Instructions

Read [docs/TESTING.md](../../docs/TESTING.md) for the full methodology.

## Commands

```powershell
python -X utf8 -m unittest discover -s tests -v
python -X utf8 scripts/measure_coverage.py
```

No `pytest`, `coverage.py`, linters or model downloads. 95 tests require only `PyYAML`.
The real-subsystem tests need optional light packages and skip cleanly when absent:
`pysrt` + `requests` (translation module test) and `ffmpeg` on `PATH` + importable `torch`
(TTS real-light tests; no model is loaded). CI (`.github/workflows/tests.yml`) installs
`PyYAML`, `pysrt`, `requests`, a CPU-only `torch` wheel and `ffmpeg` so all 114 run on
Ubuntu.

## Rules

1. Use stdlib `unittest.TestCase`. Test files are named `tests/test_*.py`; shared fakes and
   helpers live in `tests/helpers.py`.
2. All temporary inputs/outputs go under `tempfile.TemporaryDirectory`; never write inside
   `subsystems/`, `outputs/` or `logs/`. Assertions in adapter tests check that subsystem
   directories are not written to.
3. Prefer seams over models:
   - translation: `TranslationAdapter(..., modules=SimpleNamespace(...))`;
   - TTS: `module_overrides` replacing `EngineFactory`, `QualityManager`,
     `SectionProcessor` while using the real light project modules;
   - OCR: `OcrAdapter(..., modules=SimpleNamespace(main=..., config=...))`;
   - workflows/CLI: `AdapterSet` with `FakeTranslationAdapter` / `FakeTtsAdapter` /
     `FakeOcrAdapter`.
4. No network in tests. Ollama preflight tests use a local `http.server` thread.
5. Guards: real-project tests are skipped via `HAVE_STR_TO_DUB` (needs `pysrt` +
   `requests`) / `HAVE_LIGHT_TTS` (needs `ffmpeg` and an importable `torch`); the OCR
   preflight test skips when `cv2`/`paddleocr` are installed. Report skipped tests
   honestly; never hide a skip. In the Windows reference environment and in CI all 114
   tests execute with 0 skipped.
6. Timing: do not assert exact wall-clock durations; avoid sleeps (the CLI interrupt test
   may patch state directly rather than sleeping).
7. Report every test result exactly as produced. If tests fail, fix the cause or report it;
   never claim "all passing" without a fresh run after the final change.

## What must be covered for common changes

| Change | Required tests |
|---|---|
| Stage status / skip / job status rule | `tests/test_workflows.py` (status + resume/force) |
| Adapter error mapping / new error code | matching adapter suite (`assertRaises` + code/details) |
| Fingerprint ingredient or reuse check | `ResumeAndForceTests` and adapter reuse tests |
| CLI option / exit code | `tests/test_cli.py` |
| Settings field / validation | `SettingsTests` in `tests/test_utils_config.py` |
| SRT parsing / validation | `SrtTests` in `tests/test_utils_config.py` |

## Coverage

`scripts/measure_coverage.py` gives approximate line coverage with the stdlib `trace`
module. Quote it as an estimate, with the line-coverage caveat (not branch coverage) and
the date/environment it was measured in. Update `docs/TESTING.md` and `docs/TEST_REPORT.md`
if the baseline changes.
