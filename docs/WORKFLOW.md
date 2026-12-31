# Workflow & Operator Guide

How to run, resume, inspect and troubleshoot the **AI Media Localization Engine**.
Design details are in [ARCHITECTURE.md](ARCHITECTURE.md); verified subsystem interfaces are
in [API_CONTRACTS.md](API_CONTRACTS.md); setup and extension notes are in
[DEVELOPMENT.md](DEVELOPMENT.md).

- [1. Pipeline at a glance](#1-pipeline-at-a-glance)
- [2. Inputs](#2-inputs)
- [3. CLI reference](#3-cli-reference)
- [4. Configuration reference](#4-configuration-reference)
- [5. Stage behaviour and status rules](#5-stage-behaviour-and-status-rules)
- [6. Resume, force and checkpoints](#6-resume-force-and-checkpoints)
- [7. Outputs and reports](#7-outputs-and-reports)
- [8. Recipes (real runs)](#8-recipes-real-runs)
- [9. Failure recovery](#9-failure-recovery)
- [10. Limitations](#10-limitations)

---

## 1. Pipeline at a glance

```
outputs/<course>/                 input directory
├── subtitles/original.srt  ◀──  [ input ]   discover/classify inputs; copy primary .srt
│                                   │
│                                   ├──▶ [ ocr ] (optional, images only)
│                                   │        image_tagging in-process per image
│                                   │        → ocr/images/<image>/*, ocr/extracted_text.json
│                                   ▼
├── subtitles/translated_fa.srt ◀ [ translation ]  "str to dub" in-process + Ollama
│   work/translation/…              chunked, retried, reassembled onto original cues
│                                   ▼
├── audio/segments/<course>_Dub_<cue:04>.<fmt>   [ voice ]  tts_py in-process
├── audio/final_voiceover.wav                      per-cue TTS sections (no fallback cues)
└── metadata/{job.json, processing_report.json}
```

Stage order is fixed: **input → ocr → translation → voice → finalize**. OCR is independent
of the subtitle pipeline; voice consumes the translation result. The input stage always
runs; the others can be toggled and are checkpointed.

---

## 2. Inputs

`--input DIR` (or `paths.default_input_dir` used by the API when `--input` is omitted at
the library level) is scanned recursively. Files are classified by extension:

| Kind | Extensions | Treated as |
|---|---|---|
| Subtitle | `.srt` | processable. The first by relative path (case-insensitive sort) is the **primary subtitle**; copied to `subtitles/original.srt`. More than one `.srt` produces a warning (only the first is processed). |
| Image | `.png .jpg .jpeg .bmp .tif .tiff .webp` | processable by the optional OCR stage (sorted by relative path). |
| Unsupported subtitle | `.ssa .vtt .ass .sub .sbv` | ignored with a warning. |
| Video | `.mp4 .mkv .mov .avi .webm .wmv .flv .m4v .mpg/.mpeg .ts .m2ts` | ignored with a warning; **no video processing or synchronization exists**. |
| Reference | `.pdf .txt .md .docx .html .htm .json .csv .rtf` and audio `.mp3 .wav .m4a .flac .ogg .opus .aac` | recorded in the manifest only (traceability). |

The input stage fails with `INPUT_EMPTY` when there is **no `.srt` and no image** (even if
reference files exist). `INPUT_DIR_NOT_FOUND` / `INPUT_NOT_A_DIRECTORY` are reported the
same way. On success the stage is `completed`, or `warning` if the manifest recorded
warnings. The manifest's file-hash fingerprint is stored on the stage; input metrics
(summary) are kept in `job.json`.

---

## 3. CLI reference

```
python -X utf8 main.py run    --input DIR [--course NAME] [--config FILE] [--log-level LEVEL]
                              [--force | --no-resume]
                              [--ocr | --no-ocr] [--translation | --no-translation] [--voice | --no-voice]
                              [--tts-engine {f5,xtts,mana,vits_fa}] [--tts-voice NAME] [--json]
python -X utf8 main.py status --course NAME [--config FILE] [--log-level LEVEL] [--json]
python -X utf8 main.py report --course NAME [--config FILE] [--log-level LEVEL] [--save PATH]
python -X utf8 main.py list   [--config FILE] [--log-level LEVEL] [--json]
```

| Option | Meaning |
|---|---|
| `--input DIR` | Required for `run`. Directory with `.srt` and/or images. |
| `--course NAME` | Course folder name under `outputs/`. Default: sanitized input directory name. |
| `--config FILE` | Engine YAML (default `configs/engine.yaml` if present, else built-in defaults). |
| `--log-level` | `DEBUG/INFO/WARNING/ERROR/CRITICAL`, overrides `logging.level`. |
| `--force`, `--no-resume` | Delete the engine-owned `outputs/<course>/` folder and start a new job (`--force` has the same meaning as `--no-resume` in the CLI). |
| `--ocr/--no-ocr` | Override `stages.ocr`. |
| `--translation/--no-translation` | Override `stages.translation`. |
| `--voice/--no-voice` | Override `stages.voice`. |
| `--tts-engine` | Override `tts.engine_override` (`f5`, `xtts`, `mana`, `vits_fa`). |
| `--tts-voice` | Override `tts.voice` (key from `tts_py/config/voices.yaml`). |
| `--json` | Print the raw `JobRecord` / list as JSON. |

**`run` exit codes**

| Code | Meaning |
|---|---|
| `0` | Job `completed` or `completed_with_warnings`. |
| `1` | Job `failed`, or configuration/invocation error (`CONFIG_*`, missing project dir, etc.). |
| `2` | Job `partial`: at least one stage failed **and** usable output exists (e.g. some cues translated / some images OCR'd / some segments voiced). |
| `130` | Interrupted (`Ctrl+C`); state is persisted and the job finalized; re-run the same command to resume. |

`status` prints job id, status, input/output dirs, notes and one line per stage (status,
duration, attempts, counts, fingerprint, error/warning summary). `report` prints
`processing_report.json` (rebuilding it from `job.json` if absent) and optionally saves it.
`list` prints stored courses. `status`/`report` for an unknown course exit `1` with
`JOB_NOT_FOUND`.

On Windows use `python -X utf8` (or `PYTHONUTF8=1`); `main.py` also reconfigures its
stdout/stderr to UTF-8 with replacement for Persian text.

Logs: console (if `logging.console: true`) + `logs/engine.log` (rotating, 5 MB × 3) +
`logs/job_<job_id>.log` (DEBUG for the duration of one job).

---

## 4. Configuration reference

`configs/engine.yaml` (relative paths resolve against the engine root; project paths
against the engine root too, unless absolute):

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
  chunk_lines: null          # null → project default 20; int ≥ 1 → Chunker.split(lines, n)
  max_chunk_attempts: 2      # engine-level attempts when translate_chunk() returns False
  preflight: true            # GET /api/tags + model presence check before translating
tts:
  config_file: config/config.yaml   # relative to the TTS project dir
  voice: null                # null → voices.yaml default (male1); else voice key
  engine_override: null      # null → tts.engine from tts_py config; f5|xtts|mana|vits_fa
  merge_final: true          # concatenate segments → audio/final_voiceover.wav (needs ffmpeg)
ocr:
  rotations: null            # null → image_tagging ROTATIONS ([0,90,180,270]); subset allowed
  reuse_existing_crops: null # null → image_tagging REUSE_EXISTING_DEBUG_CROPS (true)
logging:
  level: INFO
  console: true
```

- `AMLE_CONFIG` names the YAML if `--config` and `AMLE_CONFIG` are both absent.
- Unknown keys anywhere → `CONFIG_UNKNOWN_KEY` (typos never silently change behaviour).
  Wrong types/sections → `CONFIG_VALUE_ERROR` / `CONFIG_ROOT_TYPE` / `CONFIG_SECTION_TYPE`.
- Missing YAML → `CONFIG_NOT_FOUND`; invalid YAML → `CONFIG_PARSE_ERROR`.
- Missing PyYAML → `CONFIG_DEPENDENCY_MISSING`.
- Project directories of **enabled** stages must exist (`CONFIG_VALUE_ERROR` lists the
  missing ones); validation for `run` happens before any job state is touched.
- When `paths.*` are omitted (e.g. a minimal custom YAML), defaults resolve to
  `subsystems/{translation,tts,ocr}` inside the repository and fall back to sibling
  `str to dub` / `tts_py` / `image_tagging` checkouts when those subsystem directories are
  not present.
- The resolved settings (no secrets) are stored in `job.settings_snapshot` and in the report.

---

## 5. Stage behaviour and status rules

Stage statuses: `pending`, `running`, `completed`, `warning`, `failed`, `skipped`.
A stage is set to `running` and persisted before it executes, then to one terminal state.

### 5.1 Input

- Fails (`failed`, job stops): `INPUT_DIR_NOT_FOUND`, `INPUT_NOT_A_DIRECTORY`,
  `INPUT_EMPTY`, or unexpected error (`INPUT_UNEXPECTED`). No later stage record is created.
- `warning` if the manifest warnings list is non-empty (multiple subtitles, unsupported
  subtitle files, ignored videos, reference-only inputs).
- `completed` otherwise.

### 5.2 OCR (optional)

- `skipped` when `stages.ocr` is false (`OCR stage disabled in configuration (stages.ocr = false)`)
  or no images (`no image files were found in the input directory`).
- For each image (sorted by relative path): per-image folder
  `ocr/images/<sanitized relative path without extension, '/' → '__'>` (deduplicated with
  `_2`, `_3`); adapter `extract(image, dir, reuse_existing=not force, force=force)`.
  Adapter errors are caught **per image** and recorded as a failed `OcrImageResult`; the
  loop continues.
- The aggregate `ocr/extracted_text.json` is **always written after the loop**, even when
  some/all images failed.
- Status: `failed` if at least one image failed (`OCR_INCOMPLETE`, details list failed
  images/errors); `warning` if a succeeded image produced 0 non-empty fields (`image
  '<stem>': no text field was recognized`); else `completed`.

### 5.3 Translation

- `skipped` when `stages.translation` is false (`translation stage disabled in configuration
  (stages.translation = false)`) or the input has no `.srt` (`no .srt subtitle file was
  found in the input directory`). Skipped translation → the voice stage skips too.
- Runs adapter `translate_srt(original.srt, work/translation, subtitles/translated_fa.srt,
  reuse_existing=not force, force=force)`. When `force` is true the workflow removes
  `translated_fa.srt`, `work/translation/result.json`, and the adapter removes
  `chunks/chunk_*.txt`, `translated/chunk_*_fa.txt`, `reports/quality_report.log`. Any
  adapter exception → stage `failed` with that error code (e.g. `TRANSLATION_DEPENDENCY_MISSING`,
  `TRANSLATION_BACKEND_UNREACHABLE`, `TRANSLATION_MODEL_MISSING`, `SRT_READER_MISMATCH`).
- `work/translation/result.json` = full `TranslationResult`.
- Status:
  - `failed` + `TRANSLATION_NO_OUTPUT` when `translated_cues == 0` (e.g. every chunk failed
    → all fallback);
  - `failed` + `TRANSLATION_INCOMPLETE` when at least one chunk failed but some cues were
    translated (failed cues stay in the source language, are listed in
    `fallback_cue_indices`, and are excluded from voice generation);
  - `warning` when there are warnings (chunk saved with quality warning after retries),
    fallback cues (e.g. chunk line-count mismatch), or alignment issues;
  - `completed` otherwise.

### 5.4 Voice (optional)

- `skipped` when:
  - `stages.voice` is false (`voice stage disabled in configuration (stages.voice = false)`);
  - translation was skipped (`the translation stage was not run in this job, so no
    translated subtitle is available for voice generation`);
  - translation is `pending`/`running` (`the translation stage did not finish, ...`);
  - `subtitles/translated_fa.srt` is missing (`translated subtitle is not available
    (translated_fa.srt); the voice stage requires a translation output`);
  - translation failed with `translated_cues == 0` (`translation produced no usable cues,
    so there is nothing to voice`);
  - after building sections: none eligible (`no translated cues are eligible for voice
    generation (all cues are empty or fallback)`).
- A translation stage that **failed with partial output** does run the voice stage (for the
  translated cues), and the job ends `partial`.
- `build_sections`: parses `translated_fa.srt` with the engine parser; skips cues with empty
  text and cues whose index is in the translation stage's `fallback_cue_indices`; raises
  `TTS_DUPLICATE_CUE_INDEX` (voice `failed`) if two translated cues share an index.
  Each `TtsSection(index=cue.index, start=seconds, end=seconds, text=normalized whitespace)`.
- Runs adapter `synthesize(episode_id=course, work/tts/input/<course>.json, sections,
  audio/segments, force=force, merge_final, audio/final_voiceover.wav)`; full `TtsResult`
  written to `work/tts/result.json`.
- Status:
  - `failed` + `TTS_INCOMPLETE` if any requested section has no audio (`missing_sections`)
    or `result.errors` is non-empty. The final WAV is not merged (removed).
  - `warning` if the merge failed (all segments exist; `note = "all TTS segments were
    generated, but the final voice-over merge failed"`) or the TTS project emitted quality
    warnings (e.g. `Using last audio`, `Quality rejected`); warnings are copied to the stage.
  - `completed` otherwise.

### 5.5 Job status

```
any stage failed or still pending/running?
    ├─ yes → has substantive output? → partial : failed
    └─ no  → any stage warning?      → completed_with_warnings : completed
```

"Substantive output" means one of: translation not skipped, `translated_cues > 0` and
`translated_fa.srt` exists; OCR not skipped, `succeeded > 0` and `extracted_text.json`
exists; voice not skipped with at least one completed segment file on disk.

Example: input ok, translation `failed` (partial cues), voice `completed` →
job `partial`, exit code `2`. Input ok, translation `failed` with 0 translated cues (voice
skipped) → no substantive output → job `failed`, exit code `1`. Input ok, OCR `failed`
(dependency missing) while translation completed → OCR failure + translated SRT →
job `partial` unless the OCR stage was disabled (`--no-ocr`).

`KeyboardInterrupt` → running stage marked `failed` with `INTERRUPTED`, job finalized with
report, exception re-raised, CLI catch returns `130`. Any other unexpected exception inside
a stage body is captured as `UNEXPECTED_STAGE_ERROR` (traceback in `job.json`) and later
independent stages still run.

---

## 6. Resume, force and checkpoints

`metadata/job.json` is saved atomically after every job/stage transition.

**Default (`run` without `--force`/`--no-resume`) — resume:**

A stage is **reused** (not executed) when all of the following hold:

1. the previous record status is `completed` or `warning`;
2. its stored fingerprint equals the fingerprint computed from the current inputs/settings;
3. its `reuse_check` passes on disk:
   - OCR: `ocr/extracted_text.json` exists, image count matches, `failed == 0`, every image
     `completed`, every referenced `result_json` exists;
   - translation: `translated_fa.srt` exists, non-empty and parses to ≥ 1 cue;
   - voice: `work/tts/result.json` exists, episode id and section index order match, every
     segment is completed with an existing audio file, and (when `merge_final`) the final
     WAV exists and there is no merge error.
4. the stage is not disabled by configuration/CLI for this run.

A reused stage keeps its previous status, artifacts, metrics and warnings and gets
`note = "reused from previous run (job checkpoint, fingerprint <12 hex>)"`; `attempts` is
not incremented. The input stage always re-runs (cheap), and refreshes `original.srt` only
if the source hash differs.

**When not reusable, the stage executes:**

- **Fingerprint unchanged and previous attempt failed/was missing:** `stage_force=False` →
  the adapter is called with `reuse_existing=True, force=False`, so valid internal
  artifacts are reused (accepted translated chunks, existing TTS segment files via the
  project checkpoint, existing OCR per-image results whose `ocr_engine_meta.json` matches
  the image hash). This makes re-running an interrupted/failed job cheap.
- **Fingerprint changed** (input, translated SRT, settings, voice/engine, or a hashed
  project config file changed): the workflow is called with `stage_force=True` → stale
  engine-owned artifacts of that stage are removed before running (`translated_fa.srt`,
  `work/translation/*`, `final_voiceover.wav`, `segments/<course>_Dub_*`,
  `work/tts/result.json`; OCR removes the aggregate JSON and re-runs each image fresh).
  `--force` clears the whole course folder anyway, so everything runs fresh.

Fingerprint ingredients: see
[ARCHITECTURE.md §8](ARCHITECTURE.md#8-checkpoint-fingerprints-and-resume).
Note that project source code / model weights are **not** hashed — use `--force` after
changing project code or models. A corrupted `job.json` → `JOB_STATE_CORRUPT`; recover
with `--force` (clears the course folder).

**Disabling a stage on a resumed course:** a stage disabled via `--no-voice` etc. becomes
`skipped`; if a previous run had produced artifacts for it, the skip note mentions that
those artifacts remain on disk but are not part of this run (use `--force` to clear them).

**Two interpreters (translation vs TTS):** the engine runs the stage adapters in its own
interpreter, so a stage's dependencies must exist where `main.py` runs. If translation and
voice need different environments (as in this workspace: main Python has `pysrt`/`requests`;
`tts_py\f5env` has torch/TTS/whisper but no `pysrt`), run the course first with the
translation interpreter (e.g. `--no-ocr --no-voice`), then repeat the command with the TTS
interpreter: the completed translation stage is reused by fingerprint and only voice runs.
Do not pass `--no-voice`/`--no-translation` on the second run in a way that disables the
stage you want.

---

## 7. Outputs and reports

```
outputs/<course>/
├── ocr/
│   ├── extracted_text.json
│   └── images/<image>/{ocr_results.json, ocr_results.txt, main.log, ocr_engine_meta.json, debug/…}
├── subtitles/{original.srt, translated_fa.srt}
├── audio/
│   ├── segments/<course>_Dub_<cue:04>.<fmt>
│   └── final_voiceover.wav
├── metadata/{job.json, processing_report.json}
└── work/
    ├── translation/{chunks/chunk_###.txt, translated/chunk_###_fa.txt, reports/, result.json}
    │                  (reports/quality_report.log appears only when a chunk is saved with a warning)
    └── tts/{input/<course>.json, temp/, checkpoint/<course>.json, result.json}
```

- `final_voiceover.wav` is a sequential concatenation of the per-cue segments in cue order
  (via `tts_py`'s `Merger` + ffmpeg: 24 kHz mono 16-bit PCM WAV). It is **not** aligned to
  the subtitle timestamps or to any video. `processing_report.json` always contains
  `"audio_timing": {"synchronized_with_video": false, "synchronized_with_subtitle_timestamps": false, ...}`.
- Cue ↔ segment mapping: SRT cue index `N` → TTS section `index = N` → file
  `<course>_Dub_<N:04>.<fmt>`; each entry in `report.voice.segments[]` carries `index`,
  `srt_index`, `start`, `end`, `text`, `audio_file`, `status`, `duration_sec`, `error`.
  Fallback cues have no audio file.
- `report.translation` contains cue/chunk counts, `fallback_cue_indices`, chunk table,
  project config snapshot; `report.voice` contains engine/voice/format, requested vs
  completed sections, `missing_sections`, `merge_error`, segments; `report.ocr` contains
  images with fields; `report.artifacts` lists existing output paths only; `report.summary`
  aggregates stage counts, warnings and errors; `report.limitations` repeats the limitation
  list.
- `status --course` prints the same information compactly; `report --course --save file.json`
  saves the report.

---

## 8. Recipes (real runs)

All commands assume the repository root as the working directory and `python` = the
interpreter that runs the engine (it needs `PyYAML` and, for the enabled stages, that
stage's dependencies). Generated outputs, logs and model assets are not committed; the
real runs described below were executed during development and are recorded in
[TEST_REPORT.md](TEST_REPORT.md).

### 8.1 Translation only (Ollama must be running)

```powershell
# Start Ollama once per boot (install the model named in subsystems/translation/config.py).
# Set OLLAMA_MODELS first if your model store is not the default location.
ollama serve

python -X utf8 main.py run --course my_course --input "examples\smoke_translation" --no-ocr --no-voice
python -X utf8 main.py status --course my_course
```

Result of the verified smoke run (`examples/smoke_translation/episode.srt`, 2 cues): exit 0,
translation `completed`, both cues translated in ~41 s. The chunk was accepted on retry 2 of
the project's 3 (`quality_report.log` empty).

### 8.2 Translation then real XTTS voice with a separate TTS interpreter

```powershell
# step 1 was 8.1 with --course real_smoke_translation
subsystems\tts\f5env\Scripts\python.exe -X utf8 main.py run `
    --course real_smoke_translation --input "examples\smoke_translation" --no-ocr --tts-engine xtts
```

Verified (with the TTS environment located outside the repository in the reference
workspace): translation stage reused from checkpoint (fingerprint `3149c2bde70f…`), voice
ran real XTTS (`subsystems/tts/models/xtts_v2` locally) + Whisper `small` quality checks in
~100 s, 2/2 segments (`real_smoke_translation_Dub_0001.wav` 4.96 s, `_0002.wav` 6.83 s),
`final_voiceover.wav` merged. Job `completed_with_warnings`, exit 0; the 8 warnings are
`tts_py`'s Whisper similarity rejections (51–75 % < 85) after which it reuses the last audio.
No file in the TTS subsystem was created or modified.

### 8.3 OCR stage

```powershell
# Requires an interpreter with cv2, paddleocr, numpy and the OCR model assets under
# subsystems/ocr/models (PP-OCRv6 + bundled Tesseract); see DEVELOPMENT.md.
python -X utf8 main.py run --course my_ocr --input "path\to\images" --no-translation --no-voice
```

Verified negative path in the base interpreter (no `cv2`/`paddleocr`): per-image
`[OCR_DEPENDENCY_MISSING] missing Python modules: cv2, paddleocr`, stage `OCR_INCOMPLETE`,
job `failed`, exit 1, report written. In the reference workspace the OCR project's
virtual environment existed but did not have `PyYAML`; running the engine with an
interpreter that has both the OCR stack and `PyYAML` (e.g. by adding the repository root to
`PYTHONPATH`) is the intended way to use the real OCR stack — nothing is installed by the
engine.

### 8.4 Full default pipeline

```powershell
python -X utf8 main.py run --course my_course --input "path\to\course_input"
# OCR only runs if images exist; translation only if a .srt exists; voice needs translation.
```

Use `--no-ocr` for subtitle-only inputs to avoid the OCR stage being skipped silently
(skipped is not an error, but `--no-ocr` makes the intent explicit and records the reason).

### 8.5 Querying

```powershell
python -X utf8 main.py list
python -X utf8 main.py status --course my_course
python -X utf8 main.py report --course my_course --save my_course_report.json
```

---

## 9. Failure recovery

| Symptom | Where to look | Action |
|---|---|---|
| `CONFIG_*` before the job starts | stderr/console | fix YAML/env/`--config`; unknown keys are named in the message |
| `TRANSLATION_DEPENDENCY_MISSING` listing `pysrt`/`requests` | `metadata/job.json` → `stages.translation.error` | run with an interpreter that has the project's dependencies |
| `TRANSLATION_BACKEND_UNREACHABLE` / `TRANSLATION_MODEL_MISSING` | same | start Ollama (`ollama serve`, set `OLLAMA_MODELS` if the models live elsewhere); check `subsystems/translation/config.py` `MODEL`/`OLLAMA_URL`; the engine never pulls models |
| Some cues failed translation | `translation.fallback_cue_indices`, `work/translation/reports/quality_report.log`, `logs/job_*.log` | fix the backend, re-run the same command: valid chunks are reused, failed chunks retried. Fallback cues have no audio; the job is `partial` |
| `TTS_DEPENDENCY_MISSING` | `stages.voice.error` | run with the TTS interpreter (e.g. `subsystems\tts\f5env\Scripts\python.exe` if you created the environment there) as in 8.2 |
| `TTS_VOICE_NOT_FOUND` | error details | use a key from `subsystems/tts/config/voices.yaml` (`male1`, `male2`, `female1`, `female2`) |
| `TTS_INCOMPLETE` with `missing_sections` | `voice.missing_sections`, each segment's `error`, `logs/job_*.log` (`Section N failed: ...`) | re-run; completed sections are kept in `work/tts/checkpoint/<course>.json` and skipped, only missing sections are synthesized |
| `TTS_CONFIG_NOT_FOUND` / `TTS_CONFIG_INVALID` | error details | check `tts.config_file` relative to `subsystems/tts` and the YAML content |
| Voice `warning` / `completed_with_warnings` | `voice.segments`, report `voice` + `summary.warnings` | informational: the TTS project's own quality fallback (e.g. Whisper check) occurred |
| `OCR_DEPENDENCY_MISSING` / `OCR_ASSETS_MISSING` | `ocr/extracted_text.json` + report | use the OCR environment / verify `subsystems/ocr/models`; or disable with `--no-ocr` |
| `OCR_INCOMPLETE` | `ocr/extracted_text.json` `errors`, per-image `main.log` | succeeded images are kept; re-run retries failed images only |
| `JOB_STATE_CORRUPT` | `metadata/job.json` | re-run with `--force` (deletes the engine-owned course folder) |
| Job interrupted (`130`) or machine crash | `job.json` statuses | re-run the identical command; finished stages are reused |
| Stale output after editing project code/models | — | re-run with `--force` (fingerprints do not hash project source or weights) |

Logs: every job gets `logs/job_<job_id>.log`; the shared `logs/engine.log` keeps recent
history. Stage errors (`ErrorInfo.code`, `message`, `details`, truncated `traceback`) are
persisted in `metadata/job.json`.

---

## 10. Limitations

The same list is embedded in every `processing_report.json` (`limitations`) and expanded in
[KNOWN_LIMITATIONS.md](KNOWN_LIMITATIONS.md):

- `audio/final_voiceover.wav` is a sequential concatenation of the per-cue TTS segments; it
  is **not** synchronized with video or aligned to subtitle timestamps (no time-stretching,
  padding to cue durations, loudness normalization, background music or muxing).
- Video files are detected and ignored; no video decoding/muxing is implemented.
- Supported inputs are `.srt` subtitles and images. OCR text is not fed into translation or
  voice generation; OCR is an optional independent stage.
- Translation reliability/quality depends on the `str to dub` project and the Ollama model;
  the engine only adds chunk retries, structural validation and fallback tracking.
- Voice generation uses one TTS section per non-empty, non-fallback translated cue, so it is
  slower than synthesizing one long text but preserves the 1:1 cue ↔ audio file mapping;
  TTS quality checks/fallbacks are those of `tts_py` and are surfaced as warnings.
- XTTS v2 in `tts_py` forces `language="en"` for Persian text (no official Persian support);
  Whisper quality checks on Persian may therefore reject chunks and fall back to the last
  audio, as observed in the real run.
- Cues that fail translation remain in the source language in `translated_fa.srt` (flagged as
  fallback) and are excluded from voice generation.
- Resume fingerprints cover inputs, settings and the wrapped projects' config files, not
  project source code or model weights; use `--force` after changing those.
- The engine installs or downloads nothing (no Python packages, models, voices, ffmpeg) and
  does not modify the three wrapped projects.
