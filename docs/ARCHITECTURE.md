# Architecture

This document describes how the **AI Media Localization Engine** integrates the three
subsystem projects — `subsystems/translation` (upstream `str to dub`), `subsystems/tts`
(upstream `tts_py`) and `subsystems/ocr` (upstream `image_tagging`) — into one checkpointed,
resumable orchestration pipeline without modifying their source code.

Related documents: [API_CONTRACTS.md](API_CONTRACTS.md) (verified interfaces, schemas and
error codes) · [WORKFLOW.md](WORKFLOW.md) (operator guide) · [DEVELOPMENT.md](DEVELOPMENT.md)
(developer guide) · [TESTING.md](TESTING.md) and [TEST_REPORT.md](TEST_REPORT.md) (tests and
real-execution evidence) · [PROJECT_METRICS.md](PROJECT_METRICS.md) (quantitative assessment) ·
[KNOWN_LIMITATIONS.md](KNOWN_LIMITATIONS.md) · [../README.md](../README.md).

---

## 1. Goals and constraints

| Goal | How it is met |
|---|---|
| Reuse the three projects as-is | Adapters call the projects' **real** functions/classes in-process; the vendored copies under `subsystems/` are byte-identical to the upstream sources (only repository metadata such as `.gitignore`/README notes differ) and no project source file is edited. Every output is redirected to engine-owned folders. |
| Keep the projects independent | Each adapter loads its project inside `project_import_context(...)`: cached modules under the project's top-level names (`config`, `modules`, `engines`, `main`, `src`) are evicted, the project directory is put first on `sys.path`, the cwd is switched to it during the call, and everything is restored afterwards (process-wide lock). |
| Inspect before implementing | The API contracts in [API_CONTRACTS.md](API_CONTRACTS.md) were derived from the projects' source code and verified by tests against the real code and by real executions. |
| Typed, modular, OOP | Dataclass schemas in `engine/models/schemas.py`, typed adapter interfaces in `engine/adapters/base.py`, one workflow class per stage. |
| Centralized logging and error handling | `engine/core/logging_utils.py` (`amle` logger tree, console + rotating-free file handler + per-job handler), `engine/core/exceptions.py` (`EngineError` hierarchy with stable codes), stage errors persisted as `ErrorInfo` in `job.json`. |
| Configurable paths and stages | `configs/engine.yaml` + environment variables (`engine/config/settings.py`), CLI overrides. |
| Checkpoint / resume at stage and job level | `StageRunner` + fingerprints + artifact validation; `JobRecord`/`StageRecord` statuses persisted atomically in `outputs/<course>/metadata/job.json`. |
| Retries | Per-chunk retries around `TranslationService.translate_chunk` (`max_chunk_attempts`; the project itself retries `MAX_RETRY=3` times per chunk), per-image failure isolation in OCR, per-section failure reporting in TTS (the project itself retries chunks via `quality.max_retry`). |
| Intermediate output validation | Chunk line-count/empty-line validation, translated SRT structural round-trip check, TTS section presence + JSON reload check + WAV readability, OCR JSON schema validation, artifact checks before any stage reuse. |
| Honest reporting | `processing_report.json` states `audio_timing.synchronized_with_video = false` and lists the limitations in every report. |

Non-goals: installing dependencies, downloading models, modifying the source projects,
video processing, audio/video synchronization, translation or TTS quality guarantees.

---

## 2. Architectural principles, layers and dependency rules

### 2.1 Architectural principles

1. **Wrap, do not rewrite.** The three subsystem projects live unmodified under
   `subsystems/translation` (upstream `str to dub`), `subsystems/tts` (upstream `tts_py`) and
   `subsystems/ocr` (upstream `image_tagging`). The engine calls their real Python interfaces
   through adapters; it never edits their source and never writes into their directories.
2. **One place per concern.** `CourseLayout` owns every output path, `MediaLocalizationWorkflow`
   owns stage order and status rules, `StageRunner` owns reuse/force/error capture, `Orchestrator`
   owns job lifecycle, and `reporting.py` owns the report. No module re-implements another's rule.
3. **Explicit typed contracts.** Stages exchange dataclass results (`TranslationResult`,
   `TtsResult`, `OcrImageResult`, `InputManifest`) and persisted JSON; workflows depend on the
   abstract `Base*Adapter` classes, never on project modules.
4. **Checkpoint, then verify.** A stage is reused only when its status is `completed`/`warning`,
   its fingerprint matches, *and* its on-disk artifacts pass a stage-specific validation.
5. **Fail loudly, isolate only what is independent.** Errors carry stable codes and are persisted;
   OCR isolates per image, translation isolates per chunk (fallback cues), TTS reports missing
   sections. Independent stages keep running and the job status distinguishes `partial` from
   `failed`.
6. **Honest reporting by construction.** Every report embeds `audio_timing` with
   `synchronized_with_video: false` and the limitations list; the engine never labels sequential
   concatenation as synchronization.
7. **No implicit installs or downloads.** Preflight checks report missing Python modules, model
   assets, Ollama reachability or a missing model; nothing is installed, pulled or modified.

### 2.2 Layer boundaries

The package layout is organised in layers. Lower layers never import higher ones. The one
intentional exception is `engine/core/orchestrator.py`: it is the application composition root
(it wires settings, concrete adapters and workflows) and therefore sits *above* the workflow
layer even though it lives in the `core` package.

| Layer | Modules | Responsibility | Allowed to import |
|---|---|---|---|
| L0 ? Data & utilities | `engine/models/schemas.py`, `engine/core/logging_utils.py`, `engine/utils/{srt,files}.py`, `engine/core/exceptions.py` | Typed records/enums, logging setup, SRT parser/writer, atomic file helpers, error hierarchy | stdlib, `models.schemas` (`utils` and `exceptions` may import each other's low-level types) |
| L1 ? Configuration | `engine/config/settings.py` | YAML + env loading, validation, path resolution, secret-free snapshot | L0 |
| L2 ? Adapter interfaces & infrastructure | `engine/adapters/{base,project_loader}.py`, `engine/core/pipeline_context.py` | Abstract adapter contracts, isolated project import context, `CourseLayout`, `AdapterSet`, `PipelineContext` | L0, L1, `adapters.base` |
| L3 ? Concrete adapters | `engine/adapters/{translation,tts,ocr}_adapter.py` | Wrap the three subsystems' real interfaces and normalise results/errors | L0?L2 |
| L4 ? Workflow & persistence | `engine/core/{job_manager,reporting}.py`, `engine/workflows/*.py` | Input discovery, stage reuse/fingerprint rules, four stage workflows, job persistence, report building | L0?L3 interfaces; workflows never import concrete adapter classes |
| L5 ? Composition root | `engine/core/orchestrator.py` | Create/resume jobs, build default adapters, expose `run/status/report/list` | all engine layers |
| L6 ? Presentation | `main.py` | Argument parsing, logging setup, human/JSON output, exit codes | config, orchestrator, core exceptions |

### 2.3 Dependency relationships

Internal dependencies are acyclic at module level (verified by AST import inspection):

```
models.schemas ??? core.exceptions ??? utils.{files,srt} ??? adapters.{translation,tts,ocr}
      ?                  ?                    ?                      ?
      ?                  ?                    ?                      ?
      ??? config.settings ??? core.pipeline_context ??? core.{job_manager,reporting}
      ?                                                          ?
      ??? adapters.base ??? workflows.{input_discovery,stage_runner,subtitle_translation,
                                         voice_generation,ocr_extraction,media_localization}
                                                                 ?
                                                    core.orchestrator ??? main.py
```

Key dependency facts verified from the source:

- No module under `engine/adapters/` imports `engine.workflows`, `engine.config` or
  `engine.core.orchestrator`; `project_loader.py` has no internal engine imports at all.
- No stage workflow imports a concrete adapter (`TranslationAdapter`, `TtsAdapter`,
  `OcrAdapter`); they only see `PipelineContext.adapters` typed as the abstract base classes.
- Only `engine/core/orchestrator.py` imports the three concrete adapters, and only `main.py`
  imports the orchestrator.
- `engine/utils/files.py` imports `engine.core.exceptions`, so exceptions are treated as part of
  the L0 substrate despite living in `core`.

**External dependency map (runtime):**

| Component | Requirement | Checked by the engine? |
|---|---|---|
| Engine runtime | Python 3.11+, `PyYAML>=6.0` (only non-stdlib package) | YAML import error ? `CONFIG_DEPENDENCY_MISSING` |
| `subsystems/translation` (`str to dub`) | `pysrt`, `requests` in the interpreter running the engine; Ollama server reachable at `config.OLLAMA_URL` with `config.MODEL` installed | `TRANSLATION_DEPENDENCY_MISSING`, `TRANSLATION_BACKEND_UNREACHABLE`, `TRANSLATION_MODEL_MISSING` |
| `subsystems/tts` (`tts_py`) | `torch`, `torchaudio` + `torchcodec`, `TTS`, `rapidfuzz`, `soundfile`, `openai-whisper`, `numpy`, `requests`; `ffmpeg` on `PATH`; model files in `tts_py/config/config.yaml` | `TTS_DEPENDENCY_MISSING`, `TTS_CONFIG_*`; merge failure is reported without crashing the stage |
| `subsystems/ocr` (`image_tagging`) | `cv2`, `paddleocr` (with PaddlePaddle), `numpy`; PP-OCRv6 + bundled Tesseract assets under `subsystems/ocr/models/` | `OCR_DEPENDENCY_MISSING`, `OCR_ASSETS_MISSING` |

---

## 3. System context

```
                         ┌──────────────────────────────┐
   CLI (main.py) ───────▶│  Orchestrator                │
   Python API ──────────▶│  run / status / report / list│
                         └──────────────┬───────────────┘
                                        │ creates PipelineContext
                                        │ (settings, CourseLayout, JobRecord, AdapterSet)
                                        ▼
                         ┌──────────────────────────────┐
                         │  MediaLocalizationWorkflow   │
                         └───┬───────┬───────┬───────┬──┘
                             │       │       │       │
                    input    │  ocr  │ transl│ voice │  finalize
                             ▼       ▼       ▼       ▼
                  Input discovery  OcrExtraction  SubtitleTranslation  VoiceGeneration
                  (manifest,       Workflow       Workflow             Workflow
                   fingerprint)        │              │                   │
                                       ▼              ▼                   ▼
                                  OcrAdapter   TranslationAdapter     TtsAdapter
                                       │              │                   │
                                       ▼              ▼                   ▼
                               image_tagging     str to dub            tts_py
                               (in-process)      (Ollama HTTP)         (in-process, ffmpeg)
```

`Orchestrator.default_adapters()` builds the three real adapters from `EngineSettings`.
Tests substitute fake adapters through `Orchestrator(settings, adapters=AdapterSet(...))`.

---

## 4. Module map

| Module | Responsibility |
|---|---|
| `main.py` | Argument parsing, settings load + project path validation, logging setup, human/JSON output, exit codes `0/1/2/130`. |
| `engine/config/settings.py` | `EngineSettings.load/from_mapping`, env overrides, strict unknown-key rejection, `validate_project_paths()`, secret-free `snapshot()`. |
| `engine/models/schemas.py` | `JobStatus`, `StageStatus`, `ChunkStatus`, `AssetKind`, `ErrorInfo`, `InputManifest`, `SubtitleCue`, `ChunkResult`, `TranslationResult`, `TtsSection`, `TtsSectionResult`, `TtsResult`, `OcrFieldSummary`, `OcrImageResult`, `OcrResult`, `StageRecord`, `JobRecord`; `to_json` (UTF-8, `ensure_ascii=False`). |
| `engine/core/exceptions.py` | `EngineError` (+ `ConfigurationError`, `InputValidationError`, `StatePersistenceError`, `JobNotFoundError`, `CheckpointError`, `AdapterError` → `Translation*`, `Tts*`, `Ocr*`). `to_error_info()` produces persisted `ErrorInfo` with truncated traceback. |
| `engine/core/logging_utils.py` | `setup_logging(logs_dir, level, console)` configures the `amle` logger (rotating `engine.log` at 5 MB × 3, optional console); `get_logger(name)`; `JobLogHandler` appends all `amle` records to `logs/job_<job_id>.log` while a job runs. Adapters log under `amle.adapters.*`, workflows under `amle.workflows.*`. |
| `engine/core/pipeline_context.py` | `CourseLayout.for_course(outputs_dir, course)` (all paths of `outputs/<course>/`), `AdapterSet`, `PipelineContext`. |
| `engine/core/job_manager.py` | `sanitize_name` + `new_job_id(course)` (`<course>-<UTC timestamp>-<4 hex>`), `create_job`, `load` (corrupt JSON → `StatePersistenceError` / `JOB_STATE_CORRUPT`), atomic `save`, `clear_course` (`safe_rmtree` restricted to the outputs root). |
| `engine/core/reporting.py` | `build_processing_report(job, layout)` and the `LIMITATIONS` list embedded in every report. |
| `engine/core/orchestrator.py` | Job creation vs resume, course clearing on force, `JobLogHandler` scope, `status/report/list_courses`. |
| `engine/adapters/project_loader.py` | `project_import_context(project_dir, top_level_names, change_cwd=True)`; `import_from_project(...)`. |
| `engine/adapters/translation_adapter.py` | Drives `str to dub`: preflight `/api/tags`, `SRTReader.read`, `Chunker.split`, per-chunk `TranslationService.translate_chunk` with engine-level retries and chunk reuse, quality-report parsing, translated SRT reassembly from original cue identities. |
| `engine/adapters/tts_adapter.py` | Drives `tts_py`: loads project `Config`, redirects project folders to engine-owned absolute paths, creates engine/voice/quality/processor/checkpoint/dubber/queue via the project classes, recovers per-section errors and quality warnings through `_CapturingLogger`, builds an honest per-section result from files on disk, merges via `Merger.merge`. |
| `engine/adapters/ocr_adapter.py` | Drives `image_tagging`: dependency/file/asset preflight, isolated import of `config`+`main`, temporary attribute overrides on the imported `config` module, root-logger snapshot/restore, validated parsing of `ocr_results.json`, per-image `ocr_engine_meta.json` reuse marker. |
| `engine/workflows/input_discovery.py` | `discover_inputs` → `InputManifest` (subtitles, images, references, ignored files, warnings, files fingerprint); `manifest_summary`. |
| `engine/workflows/stage_runner.py` | Reuse decision, `stage_force`, RUNNING/terminal transitions, `EngineError`/unexpected-exception capture, `skip()`, `interrupted_error()`. |
| `engine/workflows/subtitle_translation.py` | Translation stage: plan, fingerprint, reuse check, adapter call, metrics, status rules. |
| `engine/workflows/voice_generation.py` | Voice stage: plan, SRT → `TtsSection`s (excluding fallback cues), fingerprint, reuse check, adapter call, metrics, status rules. |
| `engine/workflows/ocr_extraction.py` | OCR stage: plan, fingerprint, reuse check, per-image loop with error isolation, `ocr/extracted_text.json` aggregation, status rules. |
| `engine/workflows/media_localization.py` | Stage order (`input → ocr → translation → voice`), skip handling, interrupt/crash handling, job-status computation, finalisation (report). |
| `engine/utils/srt.py` | Dependency-free SRT parser/writer (`SubtitleCue(index,start_ms,end_ms,text)`), `validate_translated_srt` (cue count, indices, timestamps, non-empty text), `SrtFormatError`. |
| `engine/utils/files.py` | `sha256_file/sha256_json`, `write_text_atomic` / `write_json_atomic` (`os.replace`), `read_json`, `sanitize_name`, `copy_file`, `safe_rmtree` (refuses paths outside/equal to root). |

Layering rule: `utils` → `models`/`core.exceptions` → `config` → `adapters` → `workflows` →
`core.orchestrator` → `main.py`. Workflows only talk to the abstract `Base*Adapter`
interfaces, never to project modules directly.

---

## 5. Adapter integration strategy

All three projects are used **in-process** (no subprocess for the Python pipeline; ffmpeg is
invoked by `tts_py` itself via `subprocess`). Why: each project exposes usable Python
classes/functions, in-process calls give structured results and let the engine capture
exceptions/logs; the isolation problems (top-level `config` name collisions, cwd-relative
paths, global logging) are solved explicitly.

### 5.1 `project_import_context`

Process-global state (`sys.path`, `sys.modules`, cwd) is mutated under a lock:

1. remove cached modules whose name equals/startswith any of the project's top-level names;
2. insert the project directory at `sys.path[0]`;
3. `os.chdir(project_dir)` (the projects expect their own directory as cwd: `config/config.yaml`,
   `voices/...`, `config/dictionary.json`, `output/...`);
4. on exit: restore cwd, `sys.path`, and remove all modules that were imported from inside
   the project (and restore evicted ones that are still importable).

The engine's own modules are imported before entering the context, so they are unaffected. The context is re-entrant per call and guarded by a process-wide lock.

### 5.2 Per-project integration notes

| Project | Real interface used | Isolation / redirection measures | Result reported |
|---|---|---|---|
| `str to dub` (`subsystems/translation`) | `config` constants, `SRTReader.read`, `Chunker.split`, `FileManager.save_text/load_text`, `TranslationService().translate_chunk` | All files are written by the adapter itself under `outputs/<course>/work/translation/{chunks,translated,reports}`; `FileManager.create_episode_structure` (which writes to `output/<episode>` relative to cwd) is never called. No project file is modified. | `TranslationResult`; translated SRT is assembled by the engine from original cue indices/timestamps. |
| `tts_py` (`subsystems/tts`) | `Config.load`, `Voice.from_dict`, `Normalizer`, `QualityManager`, `SectionProcessor`, `Checkpoint`, `Dubber`, `JsonQueue`, `Merger`, `convert_audio` (indirectly), `EngineFactory` | `Config.load` reads the project's YAML/dictionary without writing. The loaded config dict is patched in memory: `project.temp_folder / output_folder / checkpoint_folder / input_folder` become absolute engine paths (`work/tts/temp`, `audio/segments`, `work/tts/checkpoint`, `work/tts/input`). `SectionProcessor` computes `Path.cwd() / temp_folder`, which stays absolute. `engine_override` patches `tts.engine` in memory. `Config.load`'s stdout prints remain (harmless). | `TtsResult`: per-section status derived from actual output files, missing sections, errors recovered from `Dubber`'s `logger.exception("Section N failed: ...")`, quality warnings recovered from project warnings, merge state. |
| `image_tagging` (`subsystems/ocr`) | `main.main() -> int` with the top-level `config` module as its parameter surface | `config.INPUT_IMAGE`, `OUTPUT_DIR`, `DEBUG_DIR`, `OUTPUT_JSON`, `OUTPUT_TEXT`, `LOG_FILE` (+ optional `ROTATIONS`, `REUSE_EXISTING_DEBUG_CROPS`) are monkey-patched on the imported module for the duration of the call and restored in `finally` (including deleting attributes that did not exist). The root logger handlers/level, which the project's `setup_logging()` clears, are saved and restored. The engine-owned per-image folder is cleaned before a fresh run. | `OcrImageResult` parsed from the validated `ocr_results.json` schema; the raw JSON payload is kept in `payload`. |

Heavy project dependencies are imported **lazily inside the context**:
`ModuleNotFoundError` is mapped to `AdapterDependencyError` /
`TtsDependencyError` / `OcrDependencyError` (`*_DEPENDENCY_MISSING`) before any partial work
happens, and for OCR the preflight also checks project files and model assets
(`OCR_ASSETS_MISSING`). Translation preflight checks Ollama reachability
(`TRANSLATION_BACKEND_UNREACHABLE`) and that the configured model is installed
(`TRANSLATION_MODEL_MISSING`); it never pulls a model.

### 5.3 Test seams

Each adapter has a single, explicit seam used by the tests; production code never passes it:

| Adapter | Seam | What tests replace |
|---|---|---|
| `TranslationAdapter(..., modules=<SimpleNamespace>)` | attributes `config`, `SRTReader`, `Chunker`, `TranslationService`, `FileManager` (the project's `Translator` is not touched) | All project + network code (unit tests); real-project import test guarded by `HAVE_STR_TO_DUB` (runs against `subsystems/translation`). |
| `TtsAdapter(..., module_overrides={"Name": cls})` | replaces selected classes of `_TTS_EXPORTS` (`EngineFactory`, `QualityManager`, `SectionProcessor`, ...) | Model stack / Whisper (`EngineFactory`, `QualityManager`, `SectionProcessor`); the real `Config`, `Voice`, `Normalizer`, `Checkpoint`, `Dubber`, `JsonQueue`, `Merger`, `Chunker`, `convert_audio` remain in use (skipped when `subsystems/tts` or ffmpeg is missing). |
| `OcrAdapter(..., modules=SimpleNamespace(main=..., config=...))` | the two project modules | The entire project (unit tests); the real-project preflight test runs when `subsystems/ocr` exists. |

The workflow and CLI tests use `tests/helpers.py` fakes (`FakeTranslationAdapter`,
`FakeTtsAdapter`, `FakeOcrAdapter`) injected through `AdapterSet`.

---

## 6. Data flow and inter-stage contracts

```
InputManifest ──▶ InputManifest ──▶ TranslationResult ──▶ TtsResult
   (input)            (ocr)              (translation)         (voice)
       │                 │                      │                   │
       ▼                 ▼                      ▼                   ▼
 original.srt     ocr/extracted_text.json  translated_fa.srt  audio/segments/*, final_voiceover.wav
                                        work/translation/result.json   work/tts/result.json
```

| Producer → consumer | Contract |
|---|---|
| `input` → all later stages | `InputManifest` (fingerprint, classified assets). `subtitles/original.srt` is a byte copy of the first `.srt` (sorted by relative path, case-insensitive). |
| `input` → `ocr` | `manifest.images` (sorted by relative path). Per image, the per-image folder name is `sanitize_name(relative path without extension, with '/' → '__')`, de-duplicated with a numeric suffix. |
| `translation` → `voice` | `subtitles/translated_fa.srt` (same cues/timestamps as the source, fallback cues carry the source text) + `TranslationResult` in `work/translation/result.json`, whose `fallback_cue_indices` and `fallback_cue_texts` tell the voice stage which cues to exclude. |
| `voice` → outputs | `work/tts/input/<course>.json` (`{"episode_id", "sections":[{"index","text","start","end"}]}`) → `TtsAdapter.synthesize(episode_id=course, ...)` → `audio/segments/<course>_Dub_<cue:04>.<fmt>` (naming defined by `tts_py`'s `Dubber.expected_output`/`SectionProcessor`) → `final_voiceover.wav`. |
| `ocr` → outputs | per-image raw outputs under `ocr/images/<image>/` and the aggregate `ocr/extracted_text.json` (`total_images`, `succeeded`, `failed`, `images[]` with `stem`, `status`, `fields`, `error`, paths, `image_sha256`, `rotations`). OCR output is **not** consumed by translation/voice. |
| any stage → metadata | `JobRecord` stages (`status`, timestamps, `attempts`, `fingerprint`, `error`, `warnings`, `artifacts`, `metrics`, `note`) → `metadata/job.json`; `build_processing_report` → `metadata/processing_report.json`. |

**Cue identity index.** `SubtitleCue.index` is the 1-based cue number as written in the SRT
(the engine's parser rewrites nothing). The translation adapter maps project output lines
back to source cues 1:1 by position within each chunk and preserves cue index, start and end
timestamps verbatim. The voice stage turns each *translated* cue into a `TtsSection` with
`index == cue.index`; `tts_py` produces `<episode>_Dub_<index:04>.<fmt>`. Therefore
`<course>_Dub_<cue>.wav` ↔ SRT cue `<cue>` is an explicit, checkable mapping recorded in
`voice.segments[]` (`index`, `srt_index`, `start`, `end`, `text`, `audio_file`,
`duration_sec`, `status`). Fallback cues are excluded from TTS, so they have no audio file.

**Empty cues.** Cues with empty text are kept in the SRT unchanged by translation, ignored
by the translation line mapping (the project's `SRTReader` drops them) and ignored by the
voice stage (`build_sections` requires non-empty text).

---

## 7. State model and persistence

### 7.1 Records (`engine/models/schemas.py`)

`JobRecord`: `job_id`, `course_name`, `schema_version`, `engine_version`, `created_at`,
`updated_at`, `started_at`, `finished_at`, `status`, `input_dir`, `output_dir`,
`settings_snapshot`, `stages{input,ocr,translation,voice}`, `notes`.

`StageRecord`: `name`, `optional`, `status`, `started_at`, `finished_at`, `duration_sec`,
`attempts`, `fingerprint`, `error` (`ErrorInfo`: `error_type`, `code`, `message`, `stage`,
`timestamp`, `retryable`, `details`, `traceback`), `warnings[]`, `artifacts[]`, `metrics{}`,
`note`.

Status enums:

- `StageStatus`: `pending`, `running`, `completed`, `warning`, `failed`, `skipped`.
- `JobStatus`: `pending`, `running`, `completed`, `completed_with_warnings`, `partial`, `failed`.
- `ChunkStatus` (translation): `completed`, `saved_with_warning`, `failed`, `reused`.

### 7.2 Persistence

`JobManager.save` writes `metadata/job.json` atomically (`job.json.tmp` + `os.replace`) after
every transition: job running, stage running, stage finished/failed/skipped, job finished.
UTF-8, `ensure_ascii=False` (Persian text stays readable). A corrupt `job.json` raises
`StatePersistenceError` (`JOB_STATE_CORRUPT`) and is only recoverable with `--force`.

Only the engine-owned course directory is ever deleted (`JobManager.clear_course` →
`safe_rmtree(layout.root, root=settings.outputs_dir)`).

### 7.3 Stage lifecycle

```
pending ──▶ running ──▶ completed | warning | failed
              ▲                                   │
              └──────── retried on next run ◀─────┘ (failed)      skipped (intentional)
```

- `StageRunner.run` sets RUNNING and increments `attempts`, persists, executes the stage
  body, then persists the terminal state.
- `StageRunner.skip` records `skipped` with a human-readable `note` explaining why.
- `KeyboardInterrupt` inside a stage body propagates: the workflow marks the running stage
  `failed` with an `INTERRUPTED` error, finalizes the job (so the report exists) and re-raises;
  the CLI returns `130`.
- Any other uncaught exception inside a stage body becomes `UNEXPECTED_STAGE_ERROR` with a
  truncated traceback (max 8000 chars) and does **not** abort later independent stages.
- An uncaught exception outside a stage body is recorded as `UNEXPECTED_ORCHESTRATOR_ERROR`
  on the running stage, the job is finalized if possible, and the error propagates.

---

## 8. Checkpoint, fingerprints and resume

`StageRunner.run` computes:

```
fingerprint_changed = stored_fingerprint is not None and current_fingerprint is not None
                      and stored_fingerprint != current_fingerprint
reusable = can_reuse (resume and not force)
           and not fingerprint_changed
           and stored status in {completed, warning}
           and stored fingerprint == current fingerprint
           and reuse_check(record)
```

- **Reusable** → the stage is not executed; `record.note` becomes
  `reused from previous run (job checkpoint, fingerprint <12 hex>)`.
- **Not reusable** → the stage executes with `stage_force = fingerprint_changed` (plus the
  workflow ORs `ctx.force`, which implies the course was cleared anyway). A failed stage
  with an unchanged fingerprint runs with `stage_force=False`, so adapters reuse valid
  internal artifacts (translated chunks, existing TTS segment files, per-image OCR results).

Fingerprint ingredients (SHA-256 of a JSON object, first characters shown in notes):

| Stage | Fingerprint includes | `reuse_check` validates |
|---|---|---|
| `input` | always re-run; stores the manifest file-hash fingerprint | — |
| `ocr` | stage name, `ENGINE_VERSION`, project dir, rotations, reuse_existing_crops, `[[relative_path, sha256(image)] for images]` | `ocr/extracted_text.json` exists, schema version matches, `total_images` equals the number of images, no failed image, every succeeded image's `result_json` exists |
| `translation` | stage name, `ENGINE_VERSION`, project dir, `sha256(subtitles/original.srt)`, `chunk_lines`, `max_chunk_attempts`, `preflight`, `sha256(subsystems/translation/config.py)` | `subtitles/translated_fa.srt` exists and is non-empty |
| `voice` | stage name, `ENGINE_VERSION`, TTS project dir, `sha256(translated_fa.srt)`, `[[section.index, sha256(section.text)] for sections]`, `voice`, `engine_override`, `merge_final`, `config_file`, `sha256(tts config file)`, `sha256(voices.yaml)`, `sha256(dictionary.json)` | `work/tts/result.json` exists; for every completed section the audio file exists and is non-empty; if `merge_final` is true, `audio/final_voiceover.wav` exists and is non-empty |

Consequences:

- Deleting `translated_fa.srt` invalidates translation. The voice fingerprint is computed
  *after* translation, from the regenerated SRT: if the regenerated file is byte-identical,
  the voice fingerprint is unchanged and the voice stage is reused; if its content differs,
  the voice stage re-runs with `stage_force=True`.
- Deleting `final_voiceover.wav` or a segment file makes the voice `reuse_check` fail → only
  the voice stage re-runs.
- Changing the input SRT changes `original.srt` → translation fingerprint changes →
  translation re-runs with `stage_force=True` (chunks cleared); the new translated SRT
  changes the voice fingerprint → voice re-runs with `stage_force=True` (stale segments for
  removed cues are deleted).
- `--force` / `--no-resume`: the whole `outputs/<course>/` folder is removed and a new
  `JobRecord` (new `job_id`) is created, so every stage runs fresh with `force=True`.
- The `input` stage always runs and refreshes `subtitles/original.srt` if the input's
  primary subtitle changed.

---

## 9. Failure isolation and error taxonomy

- **Input stage failure** (`INPUT_DIR_NOT_FOUND`, `INPUT_NOT_A_DIRECTORY`, `INPUT_EMPTY`)
  stops the pipeline: later stages are not even created; the job is `failed`.
- **OCR failure** is isolated per image; other images and stages continue. Any failed image
  → OCR stage `failed` (`OCR_INCOMPLETE`) while the aggregate JSON is still written.
- **Translation failure** of a chunk produces fallback cues; the stage is `failed` if any
  chunk failed or no cue was translated, and voice still runs on the translated cues.
- **Voice failure** of a section leaves the final voiceover unmerged and the stage `failed`.
- **Any engine error** is represented by `EngineError(code, message, details, retryable,
  stage, cause)` and persisted as `ErrorInfo`; `traceback` is included for diagnostics.

Error code families (see [API_CONTRACTS.md](API_CONTRACTS.md#6-error-code-catalogue) for the
complete catalogue):

| Prefix | Source | Examples |
|---|---|---|
| `CONFIG_*`, `ENGINE_ERROR` | settings / base | `CONFIG_NOT_FOUND`, `CONFIG_UNKNOWN_KEY`, `CONFIG_VALUE_ERROR` |
| `INPUT_*`, `SRT_*` | discovery / parser | `INPUT_EMPTY`, `INPUT_DIR_NOT_FOUND`, `SRT_UNREADABLE`, `SRT_EMPTY` |
| `JOB_*`, `FILE_*`, `CHECKPOINT_*` | persistence | `JOB_NOT_FOUND`, `JOB_STATE_CORRUPT`, `FILE_WRITE_FAILED` |
| `TRANSLATION_*`, `TRANSLATED_SRT_*` | translation adapter | `TRANSLATION_DEPENDENCY_MISSING`, `TRANSLATION_BACKEND_UNREACHABLE`, `TRANSLATION_MODEL_MISSING`, `TRANSLATION_INCOMPLETE`, `TRANSLATION_NO_OUTPUT` |
| `TTS_*` | TTS adapter / voice stage | `TTS_DEPENDENCY_MISSING`, `TTS_CONFIG_INVALID`, `TTS_VOICE_NOT_FOUND`, `TTS_SETUP_FAILED`, `TTS_EXECUTION_FAILED`, `TTS_INCOMPLETE` |
| `OCR_*` | OCR adapter / OCR stage | `OCR_DEPENDENCY_MISSING`, `OCR_ASSETS_MISSING`, `OCR_PROJECT_FAILED`, `OCR_OUTPUT_INVALID`, `OCR_INCOMPLETE` |
| `UNEXPECTED_*`, `INTERRUPTED` | stage runner / workflow | `UNEXPECTED_STAGE_ERROR`, `UNEXPECTED_ORCHESTRATOR_ERROR`, `INTERRUPTED` |

---

## 10. Reporting

`metadata/processing_report.json` is rebuilt at finalisation from the persisted job +
on-disk artifacts (`engine/core/reporting.py`):

| Key | Content |
|---|---|
| `schema_version`, `engine_version`, `generated_at`, `course`, `job_id`, `status`, `input_dir`, `output_dir`, `started_at`, `finished_at` | identification |
| `summary` | `stage_counts{completed,warning,failed,skipped,pending,running}`, `warnings_total`, `errors_total`, `warnings[]` (stage-prefixed), `errors[]` (stage-prefixed), `notes{stage: note}` |
| `artifacts` | `original_subtitle`, `translated_subtitle`, `ocr_extracted_text`, `ocr_images[]`, `final_voiceover`, `segments[]` (from the voice metrics, with paths), `metadata_job`, `metadata_report` |
| `ocr` | `applicable` + `total_images`, `succeeded`, `failed`, `rotations`, `images[]` (or `null` when the stage was never run) |
| `translation` | `applicable`, paths, `backend`, `chunk_size`, cue counts, chunk counts (`completed_chunks`, `warning_chunks`, `failed_chunks`, `reused_chunks`), `fallback_cue_indices`, `alignment_issues`, `project_config` snapshot, `chunks[]` |
| `voice` | `applicable`, `episode_id`, `engine`, `voice`, `audio_format`, `sections_requested/completed`, `missing_sections`, `merge_final_requested`, `final_audio_complete`, `final_audio`, `merge_error`, `speech_duration_sec`, `segment_mapping` (explains the index rule), `segments[]` |
| `audio_timing` | `synchronized_with_video: false`, `synchronized_with_subtitle_timestamps: false`, `description` |
| `stages` | each stage record as a dict |
| `limitations` | the `LIMITATIONS` list (also listed in [TEST_REPORT.md](TEST_REPORT.md#8-limitations)) |
| `settings_snapshot` | resolved non-secret engine settings |

The report never claims synchronization, and `voice.applicable`/`ocr.applicable` are `false`
when those stages were skipped or not reached.

---

## 11. Extensibility

- **Swap an implementation:** implement `BaseTranslationAdapter` / `BaseTtsAdapter` /
  `BaseOcrAdapter` and pass `AdapterSet(...)` to `Orchestrator`. Workflows depend only on
  the abstract methods (`translate_srt`, `synthesize`, `extract`).
- **Add a translation engine:** subclass or replace `TranslationAdapter._load_project_modules`
  / `_preflight_backend`; the stage workflow only consumes `TranslationResult`.
- **Add a stage:** add a `STAGE_*` constant, a workflow class with `plan/fingerprint/
  reuse_check/run` (or call `StageRunner` directly), a `_run_<stage>` method in
  `MediaLocalizationWorkflow`, and include it in `artifacts`/`summary` reporting. Stages
  run in a fixed order; independent stages (like OCR) simply keep going after another fails.
- **New outputs:** `CourseLayout` is the single place that knows the folder layout.

## 12. Key design decisions and trade-offs

| Decision | Rationale | Trade-off |
|---|---|---|
| In-process adapters with import isolation instead of subprocesses | Structured results, in-process exception/log capture, no CLI scraping, works with the projects' real classes | The engine interpreter must have the stage's dependencies; the isolated import context is serialized by a lock and re-imports project modules per call (~seconds for `tts_py`). Heavy/isolated environments (e.g. `f5env`) are handled by running the engine with that interpreter and resuming the course. |
| Per-cue TTS sections rather than one merged text | Preserves the explicit cue ↔ segment mapping (`<course>_Dub_<cue:04>.wav`) and lets failed cues be isolated | Slower than one long synthesis; model start-up cost paid once per stage call, not per cue. |
| Engine-level translated SRT reassembly | `str to dub` only writes per-chunk text files | The engine owns cue alignment; misaligned chunks are detected and fall back to source text instead of corrupting cues. |
| Fallback cues excluded from TTS | Avoids voicing untranslated source text and misattributes audio | A partially failed translation yields a `partial` job whose voice-over covers only translated cues. |
| Voice requires the translation stage output | The voice stage voices Persian text produced by translation; running TTS on the original-language SRT is not the pipeline's purpose | A TTS-only run needs an already translated course (resume) rather than `--no-translation`. |
| Voice stage runs when translation failed partially | Partial translated SRT is usable and flagged | The job is `partial` (not completed) even though audio exists. |
| Fingerprints include config-file hashes and settings | Changing the model, voice or project config deterministically invalidates stale outputs | Project code/model changes are not fingerprinted; documented `--force` guidance. |
| Stage statuses persisted after every transition | Interrupted runs are resumable and inspectable | More frequent small atomic writes to `job.json`. |

---

## 13. Verification

- Automated: 114 `unittest` tests (utilities/config, input discovery, three adapter suites,
  end-to-end workflows with fake adapters, CLI) — see [TEST_REPORT.md](TEST_REPORT.md).
- Real executions in this workspace (no downloads/installs): translation with Ollama
  `qwen2.5:14b`, voice with the TTS environment (`f5env`, outside the repo) + XTTS, OCR dependency-failure fast path — see
  [TEST_REPORT.md](TEST_REPORT.md#5-real-execution-tests).
- Upstream project checkouts (`str to dub`, `tts_py`, `image_tagging`): verified that no
  non-cache file inside them was modified during development or real runs; the copies under
  `subsystems/` were created from those sources without editing any source file.
- Layer boundaries: the import directions listed in ?2.3 were checked with an AST import
  inspection over `engine/**/*.py` (no workflow ? concrete adapter imports, no adapter ?
  workflow imports).
