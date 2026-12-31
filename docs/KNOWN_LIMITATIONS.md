# Known Limitations

This document lists what the **AI Media Localization Engine** does **not** do, what is
verified only partially, and which environment restrictions apply. Statements here are
based on the implementation and the evidence in [TEST_REPORT.md](TEST_REPORT.md); anything
not listed as verified should be treated as unverified.

- [1. Media, audio and synchronization](#1-media-audio-and-synchronization)
- [2. Pipeline behaviour](#2-pipeline-behaviour)
- [3. Subsystem-specific limitations](#3-subsystem-specific-limitations)
- [4. Assets, models and voices not included](#4-assets-models-and-voices-not-included)
- [5. Environment and dependency restrictions](#5-environment-and-dependency-restrictions)
- [6. Checkpoint and configuration caveats](#6-checkpoint-and-configuration-caveats)
- [7. Verification gaps](#7-verification-gaps)
- [8. Performance and scalability](#8-performance-and-scalability)
- [9. Security and operational notes](#9-security-and-operational-notes)
- [10. Non-goals](#10-non-goals)

---

## 1. Media, audio and synchronization

| Limitation | Detail |
|---|---|
| **No video synchronization** | `audio/final_voiceover.wav` is a sequential concatenation of per-cue TTS segments in subtitle order. It is **not** aligned to subtitle timestamps or to any video. No time-stretching, padding/trimming to cue durations, lip-sync or muxing exists. Every `processing_report.json` states `audio_timing.synchronized_with_video: false` and `synchronized_with_subtitle_timestamps: false`. |
| **Sequential concatenation is not synchronization** | The final WAV's duration is the sum of the per-cue segment durations (verified in the real XTTS run: 4.960 s + 6.827 s = 11.787 s for a 6.0 s subtitle timeline). |
| **No video processing** | Video extensions (`.mp4`, `.mkv`, `.mov`, ...) are detected and ignored with a warning. No decoding, frame extraction, transcoding, subtitle muxing or rendering is implemented. |
| **No audio post-processing** | No loudness normalization, denoising, background music handling, ducking, resampling beyond what `tts_py` does for its own segments, or format conversion beyond the TTS project's output/merge. |
| **Supported media inputs are narrow** | Only `.srt` subtitles and images (`.png .jpg .jpeg .bmp .tif .tiff .webp`) are processed. Other subtitle formats (`.vtt`, `.ass`, `.ssa`, ...) are ignored with a warning. Reference documents/audio are recorded in the manifest only. |

## 2. Pipeline behaviour

- **OCR is an independent optional stage.** Its extracted text is written to
  `ocr/extracted_text.json` and per-image outputs, but it is **not** fed into subtitle
  translation or voice generation, and OCR output cannot be converted into a course SRT by
  the engine.
- **Only the first `.srt` is processed.** Multiple `.srt` files produce a warning; the
  first by case-insensitive relative-path sort becomes `subtitles/original.srt`.
- **Voice requires the translation stage output.** The voice stage voices
  `subtitles/translated_fa.srt` produced by the translation stage in the same job or reused
  from a checkpoint. Running TTS on an original-language SRT is not supported; use a
  previously translated course and resume.
- **Fallback cues get no audio.** Cues in failed or misaligned translation chunks stay in
  the source language in `translated_fa.srt` (flagged in metadata) and are excluded from
  TTS. A partially failed translation yields a `partial` job whose voice-over covers only
  translated cues.
- **Per-cue TTS is slower.** One TTS section is synthesized per non-empty, non-fallback
  translated cue. This preserves the explicit cue ↔ segment mapping
  (`<course>_Dub_<cue:04>.<fmt>`) but is slower than synthesizing one merged text.
- **Empty cues are skipped.** Cues with empty text are preserved in the SRT but produce no
  TTS section.
- **Input stage always re-runs.** It is cheap (discovery + copy), but it means `attempts`
  for `input` increases on every resume.
- **Warnings can change the job status.** TTS quality warnings from `tts_py` (for example
  Whisper similarity rejections) make the voice stage `warning` and the job
  `completed_with_warnings`; the engine reports the project's behaviour rather than hiding
  it or claiming clean output.
- **A corrupt `job.json` requires `--force`.** `JOB_STATE_CORRUPT` is not auto-repaired;
  `--force`/`--no-resume` deletes the engine-owned `outputs/<course>/` folder and starts a
  new job.
- **Disabling a stage on a resumed course leaves old artefacts on disk.** They are noted in
  the skip note and excluded from the run; use `--force` to clear them.

## 3. Subsystem-specific limitations

### Translation (`subsystems/translation`, upstream `str to dub`)

- The project's configured model is Ollama `qwen2.5:14b` at `http://localhost:11434/api/chat`
  (`config.py`). The engine performs a preflight (`GET /api/tags` + model presence check)
  but never pulls a model; a missing model or unreachable server fails the stage with
  `TRANSLATION_MODEL_MISSING` / `TRANSLATION_BACKEND_UNREACHABLE`.
- `config.CHUNK_LINES = 10` is unused by the project; the effective default chunk size is the
  project `Chunker` default of 20 lines (`translation.chunk_lines: null` mirrors that).
- `TranslationService.translate_chunk` returns `False` on transport failure and returns
  `True` after saving a quality-rejected translation with an entry in
  `reports/quality_report.log`; the engine treats the latter as a warning, not a failed
  chunk.
- Translation quality is judged only by the project's heuristics (label, line count, word
  difference). The engine adds structural validation and fallback tracking; it cannot
  guarantee semantic or linguistic quality.
- The project writes its outputs relative to cwd; the engine avoids that by never calling
  `FileManager.create_episode_structure` and by redirecting work paths itself.
- The upstream `.env` file (containing an unused `OPENROUTER_API_KEY`) is not copied into
  this repository; no code in the copied subsystem reads it.

### Voice (`subsystems/tts`, upstream `tts_py`)

- The TTS project requires a real Python environment with `torch`, `torchaudio` +
  `torchcodec`, `TTS`, `rapidfuzz`, `soundfile`, `openai-whisper`, `numpy`, `requests` and
  `ffmpeg` on `PATH`. None of these is installed by the engine.
- `tts_py`'s XTTS engine maps the Persian voice to `language="en"` because XTTS v2 has no
  official Persian support. In the real run, the project's Whisper `small` similarity check
  (`fa`, threshold 85) rejected every chunk (scores 51–75 %) and reused the last audio. This
  is upstream behaviour surfaced as engine warnings.
- The other engines (`f5`, `mana`, `vits_fa`) are selectable (`--tts-engine`, config
  `tts.engine_override`) and covered by the adapter's config/override tests, but only the
  XTTS path was executed with real model files in the reference environment. `f5`, `mana`
  and `vits_fa` real model runs are **not verified** here.
- `Config.load()` prints to stdout (config load messages); the engine leaves that output
  in place (harmless for CLI use, noisy in embedded use).
- Voice reference audio is not committed. `config/voices.yaml` lists `male1`, `male2`,
  `female1`, `female2` pointing at `voices/<name>.wav`; in the reference workspace only
  `male1.wav` existed locally, so other voices could not be used there.
- The TTS adapter relies on a separate environment (`f5env` in the reference workspace)
  which did not contain `pysrt`, so the full pipeline needed two invocations with
  checkpoint reuse.
- `tts_py`'s merge uses ffmpeg; if the final merge fails, the voice stage is marked
  `warning` (all segments exist) and the stale final WAV is removed. A merge failure is not
  a stage failure, but the final voice-over file is then absent.

### OCR (`subsystems/ocr`, upstream `image_tagging`)

- Requires `cv2`, `paddleocr` (with PaddlePaddle), `numpy` and the model assets under
  `subsystems/ocr/models/` (PP-OCRv6 det/rec/textline_ori and bundled Tesseract `fas`),
  none of which are committed.
- **A successful real OCR extraction was not executed in the reference environment**
  because those Python modules were missing. Only the dependency-failure path and the
  contract-faithful seam tests are verified.
- The project mutates its top-level `config` module and clears root logging handlers via
  `setup_logging()`; the adapter snapshots and restores both, guarded by an import lock.
- OCR runs both PP-OCRv6 (English) and Tesseract (Persian) for each crop at each configured
  rotation; it is comparatively slow and CPU/GPU heavy. Rotations can be restricted via
  `ocr.rotations` (subset of 0/90/180/270).
- The original project's `test/` scripts are preserved as developer scripts inside
  `subsystems/ocr/test/`; they are not part of the engine test suite and are not adapted to
  the repository layout (they may reference local inputs/models).

## 4. Assets, models and voices not included

The repository intentionally excludes (and `.gitignore` excludes) all large binary,
generated, proprietary or personal artefacts:

- TTS model weights (`subsystems/tts/models/`), including the XTTS v2 model directory;
- OCR model assets (`subsystems/ocr/models/`);
- virtual environments (`f5env`, `env_xtts`, `indextts_env`, `.venv`), including the
  vendored `coqui-ai-TTS` checkout from the upstream TTS workspace;
- reference voice files (`subsystems/tts/voices/`), sample inputs/outputs of the upstream
  projects, checkpoints and temporary media;
- generated engine outputs, logs and real-run audio (`outputs/`, `logs/`, `inputs/`);
- sample input images from the OCR project's `input/` directory (possibly personal data).

Out of the box, the **tests** need none of these (they use fake models and synthesized
audio). **Real** translation, voice and OCR runs need the user to supply the corresponding
models, voice files, model assets and Python environments as described in
[DEVELOPMENT.md](DEVELOPMENT.md#4-subsystem-environments-and-assets).

## 5. Environment and dependency restrictions

- **Engine runtime dependency:** `PyYAML>=6.0` only (everything else is standard library).
  The interpreter running `main.py` must also have the dependencies of each **enabled**
  stage, because adapters run in-process. There is no per-stage interpreter switching.
- **Real model runs verified on Windows only; macOS untested:** development, real model runs
  and coverage measurement were performed on Windows with Python 3.11.6. The 114-test suite
  and repository/link checks also pass on Linux (Ubuntu in GitHub Actions, Python 3.11.18;
  run `52988221352` on commit `9434047`). Real pipeline stages (Ollama, XTTS, OCR) were not
  run on Linux, and macOS was not tested at all. Some examples use PowerShell syntax.
- **Python version:** tested with Python 3.11.6. The code uses 3.10+ syntax (`X | None`,
  dataclass slots are not used). Older Python versions are unsupported.
- **No packaging/install verification:** the project runs from the repository root
  (`python -X utf8 main.py ...`). A `pyproject.toml` is provided for metadata/tooling, but
  `pip install` of the project was not performed or verified in the reference environment.
- **No automatic installs/downloads**: preflight checks only detect what is missing. The
  engine never runs `pip`, downloads models, fetches voices or installs ffmpeg.
- **Unsupported subtitle encodings?** The engine SRT parser handles UTF-8 (with BOM) and
  falls back to Windows-1256 for Persian; other legacy code pages are untested.

## 6. Checkpoint and configuration caveats

- **Fingerprints do not hash source code or model weights.** Resume reuse is keyed by
  input file hashes, engine settings and the wrapped projects' config files (see
  [ARCHITECTURE.md §8](ARCHITECTURE.md#8-checkpoint-fingerprints-and-resume)). After editing
  project code, models or voice files, use `--force`.
- **Only the derived config files are hashed** (`subsystems/translation/config.py`, the TTS
  config file, `voices.yaml`, `dictionary.json`); other config edits (e.g. engine YAML
  changes not represented in the stage fingerprint) may not invalidate an existing stage.
  Changing the engine YAML stage-relevant fields is reflected where listed in the
  fingerprint table; unrelated changes are not.
- **Unknown configuration keys are rejected** (`CONFIG_UNKNOWN_KEY`), so custom YAML must
  use only the documented schema.
- **Single-process import context lock:** adapters serialize access to the shared
  `sys.path`/`sys.modules`/cwd state with a process-wide lock. Running multiple engine
  processes against the same course directory concurrently is not supported and not
  guarded against.
- **Paths in `job.json` / reports are absolute** for the machine that ran the job; moving a
  course folder to another path or machine breaks reused artifacts and report paths.
- **Per-course resume only:** there is no global queue, scheduler, daemon or batch
  orchestrator; one CLI invocation processes one course synchronously.

## 7. Verification gaps

| Item | State |
|---|---|
| Real OCR success path | **Not executed** (missing `cv2`/`paddleocr` and model assets) |
| Real `f5`, `mana`, `vits_fa` TTS engines | **Not executed**; only adapter config/override tests |
| Single-command full pipeline with all stages in one interpreter | **Not executed** in the reference environment (interpreter split; OCR deps missing) |
| OCR text feeding translation | Not implemented |
| Video muxing/sync | Not implemented |
| Automated test suite on Linux | **Passed** in GitHub Actions (Ubuntu, Python 3.11.18, 114 tests, 0 skipped); real model stages not run on Linux |
| macOS test run | Not performed |
| `pip install` / packaging | Not performed |
| Lint/type checks (ruff, mypy, flake8) | Not configured or run (tools not installed) |
| Coverage | Estimated line coverage only (62.1 % via stdlib `trace`); no branch coverage |
| Load/performance/throughput benchmarking | Not performed; only single 2-cue wall-clock timings recorded |
| Real-run reproduction inside the published clone | Not repeated; real evidence comes from the development environment with the same source code |
| Git history authenticity | The repository's commit(s) were created on the actual commit date; no backdated history exists |

## 8. Performance and scalability

- Per-cue TTS synthesis with one model load per stage call is **not** optimized for long
  courses. A 2-cue smoke run took ~41 s for translation (mostly the Ollama model retry) and
  ~98 s for XTTS + Whisper quality checks; these are single measurements on an RTX 3060
  6 GB / Python 3.11 machine, **not benchmarks** and not comparable across setups.
- The engine loads project modules per adapter call inside the isolated import context;
  `tts_py` re-import and model loading happen once per stage invocation. Resuming a course
  re-runs the input stage and validates artifacts, but completed stages are not re-executed.
- OCR processes every image at every configured rotation and tries both PP-OCR and
  Tesseract for each crop; runtime grows quickly with image count and resolution.
- No parallelism: images are processed sequentially, chunks are translated sequentially,
  sections are synthesized sequentially by `tts_py`'s `Dubber`.
- Memory usage was not measured reliably (no profiler/memory tool was used); model memory
  depends on the selected TTS engine, Whisper model and GPU/CPU.

## 9. Security and operational notes

- **No secrets are committed.** `.env`, `.env.*` (except `.env.example`), keys, tokens and
  credentials are gitignored. The upstream translation `.env` was excluded during vendoring.
- **Third-party code is vendored as source for the pipeline**, not audited for security.
  `image_tagging`, `tts_py` and `str to dub` include network/process code (Ollama HTTP
  calls, ffmpeg subprocess execution, file I/O, model loading). Review the subsystem code
  before running it on untrusted inputs or with elevated privileges.
- **No sandboxing or resource limits.** OCR images and subtitle inputs are processed in
  memory; decompression bombs or huge media files are not specifically mitigated.
- **Local Ollama HTTP** is used without authentication (default endpoint
  `http://localhost:11434`). Do not expose it publicly; the engine sends subtitle chunks
  to that endpoint.
- **Paths in reports** include absolute filesystem paths, which could reveal user or
  directory names if reports or logs are shared. `outputs/` and `logs/` are gitignored.
- **`safe_rmtree`** restricts `--force` deletion to the course directory under the
  configured outputs root; configuration that points `outputs_dir` at sensitive locations
  should be avoided.

## 10. Non-goals

The project does not aim to provide: a GUI/web app; a hosted service or REST API; streaming
or real-time dubbing; subtitle editing/timing adjustment; multi-speaker diarization;
automatic voice cloning workflows; translation/TTS quality guarantees; or support for
formats beyond `.srt` subtitles and still images as processing inputs.
