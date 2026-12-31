# API Contracts

This document records the **actual, verified** interfaces of the three wrapped projects
(`subsystems/translation`, `subsystems/tts`, `subsystems/ocr`; upstream names `str to dub`,
`tts_py`, `image_tagging`) and the
engine-side contracts (adapter interfaces, JSON artefacts, error codes) built on top of them.
Everything below was read from the projects' source code and exercised either by the
automated tests or by the real runs described in [TEST_REPORT.md](TEST_REPORT.md). Where a
project's behaviour is surprising (unused settings, hard-coded language mapping, global
logging reset), it is called out explicitly so the engine never relies on an invented
interface.

Contents: [1. Engine adapter interfaces](#1-engine-adapter-interfaces) ·
[2. `str to dub`](#2-str-to-dub--srt--persian-translation) ·
[3. `tts_py`](#3-tts_py--persian-voice-over) ·
[4. `image_tagging`](#4-image_tagging--multilingual-ocr) ·
[5. Engine JSON artefacts](#5-engine-json-artefacts) ·
[6. Error code catalogue](#6-error-code-catalogue) ·
[7. Diagnostics: known project quirks](#7-diagnostics-known-project-quirks)

---

## 1. Engine adapter interfaces

Defined in `engine/adapters/base.py`; workflows depend only on these three methods.

```python
class BaseTranslationAdapter:
    def translate_srt(self, source_srt: Path, work_dir: Path, translated_srt_path: Path,
                      *, reuse_existing: bool = True, force: bool = False) -> TranslationResult: ...

class BaseTtsAdapter:
    def synthesize(self, episode_id: str, tts_input_path: Path, sections: Sequence[TtsSection],
                   audio_dir: Path, *, force: bool = False, merge_final: bool = True,
                   final_audio_path: Path | None = None) -> TtsResult: ...

class BaseOcrAdapter:
    def extract(self, image_path: Path, output_dir: Path, *,
                reuse_existing: bool = True, force: bool = False) -> OcrImageResult: ...
```

Shared rules for all adapters:

- Inputs/outputs are absolute paths inside `outputs/<course>/`; adapters never write into the
  wrapped project directories.
- Errors are subclasses of `AdapterError` (`engine/core/exceptions.py`) carrying a stable
  `code`, a message, `details`, `retryable` and `stage`.
- `force=True` means *discard this stage's engine-owned stale artefacts and recompute from
  scratch*. `reuse_existing=False` (or `force=False` with `reuse_existing=True`) controls
  internal checkpoint reuse (chunks, segments, per-image outputs).
- Importing project code happens in `project_import_context(project_dir, top_level_names)`
  (`engine/adapters/project_loader.py`), which under a process-wide lock evicts cached modules
  named `top_level_names` (or starting with `<name>.`), prepends `project_dir` to `sys.path`,
  `chdir`s into it, and on exit restores `sys.path`, cwd and imported modules.

### 1.1 `TranslationAdapter`

```python
TranslationAdapter(project_dir, *, chunk_lines=None, max_chunk_attempts=2,
                   preflight=True, modules=None, logger=None)
```

| Step | Behaviour | Failure code |
|---|---|---|
| Load modules | imports `config`, `modules.srt_reader.SRTReader`, `modules.chunker.Chunker`, `modules.file_manager.FileManager`, `modules.translation_service.TranslationService` from the project | `TRANSLATION_PROJECT_NOT_FOUND`, `TRANSLATION_DEPENDENCY_MISSING`, `TRANSLATION_UNEXPECTED` |
| Preflight (`preflight=True`) | `GET <scheme>://<host>/api/tags` derived from `config.OLLAMA_URL` (built-in `urllib`, no `requests` in the engine); requires `config.MODEL` to be listed (`name` or `name:tag`) | `TRANSLATION_BACKEND_UNREACHABLE`, `TRANSLATION_MODEL_MISSING` |
| Parse source | engine's own `parse_srt_file` (index/start/end/text verbatim); empty → `SRT_EMPTY` | `SRT_NOT_FOUND`, `SRT_EMPTY` |
| Read lines | `SRTReader.read(str(source_srt))`; non-empty cues must equal project lines | `SRT_READER_MISMATCH` |
| Chunk | `Chunker.split(lines)` when `chunk_lines is None`, else `Chunker.split(lines, chunk_lines)`; chunk files `work/translation/chunks/chunk_###.txt` written via `FileManager.save_text` | `TRANSLATION_UNEXPECTED` |
| Chunk reuse | if `reuse_existing and not force` and `translated/chunk_###_fa.txt` exists with exactly `line_count` non-empty lines: reuse (`ChunkStatus.REUSED`, or `SAVED_WITH_WARNING` if `reports/quality_report.log` has a WARNING entry for that chunk stem) | — |
| Translate | `TranslationService().translate_chunk(chunk_list, translated_file)`; if it returns `False` or writes no file, retry up to `max_chunk_attempts` (deleting the target file before each attempt); a new `quality_report.log` entry after the attempt marks `SAVED_WITH_WARNING` with the parsed reason | after all attempts: `ChunkStatus.FAILED` with error text |
| Validate alignment | translated lines must number exactly `line_count` and all be non-empty; otherwise the whole chunk is marked as fallback and `alignment_issues` + `warnings` are appended | — |
| Reassemble | `subtitles/translated_fa.srt` written by the engine with the **original cue index and timestamps**; translated text replaces cue text; fallback cues keep source text; empty source cues stay as-is | `TRANSLATED_SRT_INVALID` if round-trip validation fails |
| Result | `TranslationResult` with `fallback_cue_indices`, `fallback_cue_texts` (`{str(index): text}`), chunk list, `config_snapshot`, `backend`, `duration_sec`; also saved to `work/translation/result.json` by the workflow | `TRANSLATION_NO_OUTPUT` (workflow) if no cue was translated |

Project `config` snapshot keys recorded: `MODEL`, `OLLAMA_URL`, `MAX_RETRY`, `WORD_DIFFERENCE`,
`TEMPERATURE`, `TOP_P`, `CHUNK_LINES`. The adapter validates translated files itself; it never
imports the project's `main.py` (which would call `FileManager.create_episode_structure` and
write to the project's relative `output/` folder).

`modules=` test seam: `SimpleNamespace(config=..., SRTReader=..., Chunker=...,
TranslationService=..., FileManager=...)` replaces all project/network code.

---

## 2. `str to dub` — SRT → Persian translation

Location: `subsystems/translation` (upstream `str to dub`). Verified from `config.py`, `main.py`,
`modules/{srt_reader,chunker,file_manager,translation_service,translator,quality_checker,
normalizer,line_processor,prompt_builder,security_dictionary}.py`.

### 2.1 Layout

```
config.py                 constants (below)
main.py                   process_episode(srt_file: Path), main(); writes output/<name>/...
modules/
  srt_reader.py           SRTReader.read(path) -> list[str]            (pysrt)
  chunker.py              Chunker.split(lines, size=20) -> list[list[str]]  (static)
  file_manager.py         FileManager.save_text / load_text / create_episode_structure
  translation_service.py  TranslationService.translate_chunk(chunk, output_file) -> bool
  translator.py           Translator.translate(prompt: str) -> str   (requests → Ollama)
  prompt_builder.py       build_prompt(chunk), build_retry_prompt(chunk, prev, reason)
  normalizer.py           Normalizer.normalize(text) -> str
  quality_checker.py      QualityChecker.check(chunk, translated) -> (ok: bool, reason: str)
  line_processor.py       LineProcessor.remove_labels(text) -> str
  security_dictionary.py  glossary term protection (used by prompt builder/normalizer)
prompts/glossary.json, model_cache.json
input/                    sample SRT(s); output/ is the project's own run output
```

### 2.2 `config.py` (module-level constants)

| Constant | Value | Used by |
|---|---|---|
| `BASE_DIR` | `Path(__file__).resolve().parent` | `INPUT_DIR`, `OUTPUT_DIR` |
| `INPUT_DIR` / `OUTPUT_DIR` | `BASE_DIR/"input"` / `BASE_DIR/"output"` | `main.py` only |
| `CHUNK_LINES` | `10` | **defined but never referenced** anywhere in the project; `main.py` calls `Chunker.split(lines)` whose default `size=20` is the effective chunk size. The engine's `translation.chunk_lines: null` mirrors `main.py`; set an integer to override. |
| `MAX_RETRY` | `3` | `TranslationService.translate_chunk` |
| `MODEL` | `"qwen2.5:14b"` | `Translator` request body |
| `OLLAMA_URL` | `"http://localhost:11434/api/chat"` | `Translator.translate` |
| `WORD_DIFFERENCE` | `0.40` | `QualityChecker` |
| `TEMPERATURE` / `TOP_P` | `0.2` / `0.9` | `Translator` options |
| `LOG_LEVEL` | `"INFO"` | project logger |

### 2.3 Functions and classes

| Symbol | Signature | Contract |
|---|---|---|
| `SRTReader.read` | `@staticmethod read(path) -> list[str]` | `pysrt.open(path)`; for each subtitle `text.replace("\n", " ").strip()`; **empty texts are dropped**. Raises on missing/invalid files (`pysrt` errors). |
| `Chunker.split` | `@staticmethod split(lines, size=20) -> list[list[str]]` | Consecutive fixed-size slices of `lines`. |
| `FileManager.save_text` | `@staticmethod save_text(path, text)` | `open(path, "w", encoding="utf8").write(text)`. |
| `FileManager.load_text` | `@staticmethod load_text(path) -> str` | `open(path, encoding="utf8").read()`. |
| `FileManager.create_episode_structure` | `@staticmethod create_episode_structure(name)` | Creates `output/<name>/{chunks,translated,reports,audio,logs}` **relative to cwd**; not used by the engine. |
| `Translator.translate` | `translate(self, prompt: str) -> str` | `requests.post(config.OLLAMA_URL, json={model, messages, stream: False, options:{temperature, top_p}}, timeout=600)`; returns `response.json()["message"]["content"]`; raises on HTTP/connection/format errors. |
| `TranslationService.translate_chunk` | `translate_chunk(self, chunk, output_file) -> bool` | Up to `MAX_RETRY` attempts: build prompt (retry prompt carries previous translation + reason), call `Translator.translate` (exception → prints `Translator Error : ...` and returns **`False` immediately**, no internal retry of transport errors), `Normalizer.normalize`, `QualityChecker.check`; on `ok`: `LineProcessor.remove_labels`, `FileManager.save_text(output_file, clean)`, return `True`. After `MAX_RETRY` failed quality checks: save the last cleaned translation anyway, append a WARNING entry to `<output_file.parent.parent>/reports/quality_report.log` (chunk stem, `Status : WARNING`, `Retry`, `Reason`, `Last Translation`), return `True`. |
| `QualityChecker.check` | `check(chunk, translated) -> (bool, str)` | Heuristics on labels / line count / word difference (`WORD_DIFFERENCE`). A successful return means "line count matches chunk", not "translation is good". |

### 2.4 Side effects and constraints

- stdout prints (`Retry n/3`, `Translation Accepted`, `Saved with warning.`); not captured as
  errors.
- Writes the chunk output file passed by the caller and `reports/quality_report.log` relative
  to `output_file.parent.parent`. The engine passes `work/translation/translated/chunk_###_fa.txt`
  so the report lands in `work/translation/reports/quality_report.log`.
- Requires `pysrt` and `requests` in the running interpreter, plus a reachable Ollama server
  with the model. If `pysrt` is absent the engine raises `TRANSLATION_DEPENDENCY_MISSING`
  before any work.
- Prompt/glossary files are resolved inside the project cwd (`project_import_context`).

### 2.5 Engine mapping summary

| Project artefact/behaviour | Engine location / handling |
|---|---|
| `SRTReader.read` lines | mapped 1:1 to non-empty engine cues; count mismatch → `SRT_READER_MISMATCH` |
| `Chunker.split` chunks | `chunk_###.txt` in `work/translation/chunks/`, `chunk_###_fa.txt` in `work/translation/translated/` |
| `quality_report.log` | `work/translation/reports/quality_report.log`; parsed per chunk (`_warning_reason_for_chunk` / `_read_new_warning`) for `warning_reason` |
| `translate_chunk` `False` | retried at engine level (`max_chunk_attempts`), then `ChunkStatus.FAILED` → source cues become fallback |
| `True` without file | treated as failure (`"translate_chunk returned True but no output file was written"`) |
| per-chunk text files only | engine assembles `subtitles/translated_fa.srt` from original cue identities |

---

## 3. `tts_py` — Persian voice-over

Location: `subsystems/tts` (upstream `tts_py`). Verified from `main.py`, `config/config.yaml`,
`config/voices.yaml`, `config/dictionary.json`, `src/utils/config.py`, `src/core/{queue,
checkpoint,chunker,section_processor,dubber}.py`, `src/engine/{engine_factory,base_engine,
xtts_engine,f5_engine,mana_engine,vits_fa_engine}.py`, `src/audio/{merger,converter,
normalizer,audio_info}.py`, `src/quality/{quality_manager,duration_checker,similarity}.py`,
`src/utils/{logger,whisper_checker}.py`, `src/models/voice.py`.

### 3.1 Layout

```
main.py                       load_voice(config) -> Voice; main()  (wiring only)
config/config.yaml            project/tts/whisper/chunk/quality/audio settings
config/voices.yaml            default: male1; voices: {male1, male2, female1, female2}
config/dictionary.json        24 normalization entries
input/*.json                  sample episode queue files (Ep1.json, Ep2.json)
src/
  utils/config.py             Config (dict-like over config.yaml)
  utils/logger.py             create_logger(log_dir='logs', name='tts')
  utils/whisper_checker.py    Whisper-based similarity check
  models/voice.py             Voice.from_dict(data) / voice.validate()
  engine/engine_factory.py    EngineFactory.create(config) -> engine
  engine/*_engine.py          BaseEngine subclasses: load(), set_voice(Voice),
                              generate(text, output_file, speed=None), unload(), name
  audio/normalizer.py         Normalizer("config/dictionary.json").normalize(text)
  audio/merger.py             Merger.merge(files, output, ffmpeg="ffmpeg")
  audio/converter.py          Converter.wav_to_wav / wav_to_mp3; convert_audio(wav, output, audio_format, bitrate)
  core/queue.py               JsonQueue(input_folder).get_files(), load_episode(file)
  core/checkpoint.py          Checkpoint(folder).load/save/mark_done/mark_failed
  core/chunker.py             Chunker(max_words=80).split(text)
  core/quality_manager.py → src/quality/quality_manager.py  QualityManager(minimum_similarity, config).check(text, audio_file, duration)
  core/section_processor.py   SectionProcessor(engine, normalizer, quality, config_data, logger)
  core/dubber.py              Dubber(processor, checkpoint, logger, output_folder, audio_format).process_episode(episode)
models/                       model files referenced by config.yaml (xtts_v2, persian_vits, ...)
voices/                       reference voices for engines that need them
```

### 3.2 `config/config.yaml` (as shipped)

```yaml
project: { input_folder: input, output_folder: output, temp_folder: temp, checkpoint_folder: checkpoint }
tts:
  engine: mana                 # f5 | xtts | mana | vits_fa
  device: cuda
  sample_rate: 24000
  speed: 1.0
  language: fa
  models:
    vits_fa: { model_path: models/persian_vits/model.pth, config_path: models/persian_vits/config.json }
    f5:      { model: F5TTS_v1_Base }
    xtts:    { model_path: models/xtts_v2 }
    mana:    { model_path: models/persian_vits }
whisper: { enabled: true, model: small, language: fa, device: cuda }
chunk:   { max_words: 80 }
quality: { max_retry: 3, min_similarity: 85 }
audio:   { format: wav, bitrate: 192k }
```

`voices.yaml`: `default: male1`, `voices: {male1, male2, female1, female2}` (each with the
fields expected by `Voice.validate()` / engine `prepare_voice`).

### 3.3 Components

| Symbol | Signature | Contract |
|---|---|---|
| `Config` | `load(path="config/config.yaml")`; dict-like `__getitem__`; `config.data`; `active_voice()` | Reads the YAML (and lazily `voices.yaml`, `dictionary.json`). **Prints `CONFIG LOADED` and the dict keys to stdout** on load. `.data` is a plain nested dict; paths inside are relative to the project dir unless replaced. |
| `JsonQueue` | `__init__(input_folder)`; `get_files() -> list[Path]`; `load_episode(file) -> Episode` | Scans `input_folder` for `*.json`; episode schema `{"episode_id": str, "sections": [{"index": int, "text": str, "start": number, "end": number}]}`; sections sorted by `index`. |
| `Voice` | `Voice.from_dict(data)`; `validate()` | Model of a voice entry (name, language, reference audio fields, ...). |
| `EngineFactory` | `create(config) -> BaseEngine` | Instantiates the engine named by `config["tts"]["engine"]` (`f5`, `xtts`, `mana`, `vits_fa`) or `engine_override`; heavy model imports happen here. |
| `BaseEngine` | `load()`, `unload()`, `set_voice(voice)`, `prepare_voice(voice)`, `generate(text, output_file, speed=None) -> path` | `XTTSEngine` maps voice language `fa` → `en` because XTTS v2 has no Persian language code; model dir `models/xtts_v2`. |
| `Normalizer` | `Normalizer("config/dictionary.json")`; `normalize(text) -> str` | Applies dictionary/character normalizations. |
| `QualityManager` | `QualityManager(minimum_similarity=85, config=config.data)`; `check(text, audio_file, duration)` | Runs duration checks and Whisper transcription similarity when `whisper.enabled`. Returns accept/reject (see project code for the exact tuple/dict shape). |
| `SectionProcessor` | `SectionProcessor(engine, normalizer, quality, config_data, logger)` | Per section: normalize → `Chunker(max_words).split` (splits only at sentence punctuation once `max_words` is reached) → for each chunk `engine.generate(text, temp/<episode>_<section>_<chunk>.wav)` → `quality.check`; retries up to `quality.max_retry`, then logs a warning such as `Using last audio` and accepts the last audio. Temp dir resolved as `Path.cwd() / config["project"]["temp_folder"]`. |
| `Checkpoint` | `Checkpoint(folder)`; `file(episode)`; `load(episode)`; `save(episode, data)`; `mark_done(episode, section, output=None)`; `mark_failed(episode, section, reason)` | JSON checkpoint at `<folder>/<episode>.json`. |
| `Dubber` | `Dubber(processor, checkpoint, logger, output_folder="output", audio_format="mp3")`; `expected_output(episode_id, section_index)`; `process_episode(episode)` | For each section not already done in the checkpoint: call processor, convert via `convert_audio(wav, output, audio_format, bitrate)`, mark checkpoint done. On per-section exception logs `"Section N failed: <reason>"` via `logger.exception` and marks failed. Output name `f"{episode_id}_Dub_{section_index:04}.{audio_format}"` inside `output_folder`. Skips sections whose checkpoint entry is done and whose output file exists; if checkpoint says done but output is missing it logs `"Checkpoint exists but output missing"`. |
| `Merger` | `@staticmethod merge(files, output, ffmpeg="ffmpeg") -> output` | Writes an ffmpeg concat list and runs ffmpeg to produce a single WAV: 24000 Hz, mono, `pcm_s16le`. Raises on missing files / ffmpeg failure. |

`main()` wiring order (mirrored by `TtsAdapter`): `Config().load("config/config.yaml")` →
`EngineFactory.create(config)` → `engine.load()` → `load_voice(config)` → `engine.set_voice(voice)`
→ `Normalizer("config/dictionary.json")` → `QualityManager(minimum_similarity=config["quality"]["min_similarity"], config=config.data)`
→ `SectionProcessor(engine, normalizer, quality, config.data, logger)` →
`Checkpoint(config["project"]["checkpoint_folder"])` →
`Dubber(processor, checkpoint, logger, output_folder=config["project"]["output_folder"], audio_format=config["audio"]["format"])`
→ `JsonQueue(config["project"]["input_folder"])` → for each input file `queue.load_episode(file)`
→ `dubber.process_episode(episode)`; `finally: engine.unload()`.

### 3.4 Engine adapter mapping (`TtsAdapter`)

```python
TtsAdapter(project_dir, *, config_file="config/config.yaml", voice=None,
           engine_override=None, ffmpeg=None, module_overrides=None, logger=None)
```

- **In-memory redirection only:** after `Config.load(config_file)`, the adapter overwrites
  `config.data["project"]`:
  `input_folder = work/tts/input`, `output_folder = audio/segments`,
  `checkpoint_folder = work/tts/checkpoint`, `temp_folder = work/tts/temp` (all absolute).
  `engine_override` sets `config.data["tts"]["engine"]`. No config file in `tts_py` is edited.
  `SectionProcessor`'s `Path.cwd() / temp_folder` yields the absolute path unchanged.
- **Voice selection:** `config["voice"]` when given (must exist in `voices.yaml` → else
  `TTS_VOICE_NOT_FOUND` / `TTS_VOICE_INVALID`) otherwise `config.active_voice()` (the YAML
  default, `male1`).
- **Input JSON:** the adapter itself writes `work/tts/input/<episode_id>.json` with
  `{"episode_id": ..., "sections": [{"index", "text", "start", "end"}]}` and then reads it
  back through `JsonQueue.load_episode`, verifying the loaded sections match the requested
  ones (`TTS_INPUT_MISMATCH` otherwise; invalid sections → `TTS_INVALID_SECTIONS`;
  empty → `TTS_NO_SECTIONS`).
- **Result:** after `Dubber.process_episode`, each requested section is checked on disk
  (`<episode_id>_Dub_<index:04>.<audio_format>`). A section is `completed` only if the file
  exists and is non-empty; WAV duration is read from the RIFF header (`_wav_duration`).
  Missing sections go to `missing_sections`.
- **Error recovery:** `_CapturingLogger` forwards to the engine logger and records messages.
  `Section N failed: ...` (`logger.exception`) becomes that section's `error` / an entry in
  `TtsResult.errors`; messages containing `Using last audio`, `Quality rejected`,
  `Chunk generation error`, `Checkpoint exists but output missing` become
  `TtsResult.warnings` (deduplicated, capped at 20).
- **Merge:** when `merge_final=True` and no section is missing, `Merger.merge(completed_files,
  final_audio_path)` produces `audio/final_voiceover.wav`; a merge failure becomes
  `merge_error` (and the stage ends `WARNING`). With missing sections the final file is
  removed and `final_audio_complete=False`.
- **Force:** deletes expected segment files, every `<episode>_Dub_*` file in the audio dir,
  the checkpoint file `<checkpoint>/<episode>.json`, leftover temp files, and the final WAV.
- **Exceptions mapped:** missing project → `TTS_PROJECT_NOT_FOUND`; missing modules →
  `TTS_DEPENDENCY_MISSING`; missing/invalid YAML or voice config → `TTS_CONFIG_NOT_FOUND` /
  `TTS_CONFIG_INVALID`; setup problems → `TTS_SETUP_FAILED`; runtime failure →
  `TTS_EXECUTION_FAILED`; merge → `TTS_MERGE_FAILED`; anything unexpected → `TTS_UNEXPECTED`.
- **Test seam:** `module_overrides={"EngineFactory": Fake, "QualityManager": Fake,
  "SectionProcessor": Fake}` replaces entries of `_TTS_EXPORTS` (keys: `Config`, `EngineFactory`,
  `Voice`, `Normalizer`, `QualityManager`, `SectionProcessor`, `Checkpoint`, `Dubber`,
  `JsonQueue`, `Merger`). The real light classes are used in tests where available.

---

## 4. `image_tagging` — multilingual OCR

Location: `subsystems/ocr` (upstream `image_tagging`). Verified from `config.py`, `main.py`,
`engines/{ppocr_engine,tesseract_engine}.py`.

### 4.1 Layout and entry points

```
config.py          module-level globals (paths, models, rotations, engine options)
main.py            imports cv2, config, PPOCREngine, TesseractEngine at import time
engines/
  ppocr_engine.py      PPOCREngine: initialize(), recognize(image, field_id, rotation),
                       detect_and_save_crops(image_path, debug_dir)
  tesseract_engine.py  TesseractEngine: recognize(image, field_id, rotation)
test/              project's own test scripts
models/            ppocrv6_det, ppocrv6_rec, ppocrv6_textline_ori, tesseract_fa/
input/, output/    project's own defaults
```

`main.py` sets `FLAGS_use_onednn=0` at import, then imports `cv2`. Functions:
`setup_logging() -> None`, `log/log_error/log_timing/print_header`, `rotate_image(image, angle)`,
`discover_existing_crops() -> list[dict]`, `process_fields(fields, ppocr, tesseract)`,
`write_outputs(results)`, **`main() -> int`** (0 on success; non-zero when an error is caught
or no fields are processed — inspect the log for the reason).

### 4.2 `config.py` globals (the project's only parameter surface)

| Name | Default | Engine use |
|---|---|---|
| `BASE_DIR`, `MODEL_DIR`, `ENGINES_DIR` | derived from project location | untouched |
| `INPUT_IMAGE` | `BASE_DIR/"input"/"test.jpg"` | overridden per image |
| `OUTPUT_DIR` | `BASE_DIR/"output"` | overridden to `ocr/images/<image>/` |
| `DEBUG_DIR` | `OUTPUT_DIR/"ocr_orientation_debug"` | overridden to `<output_dir>/debug` |
| `OUTPUT_JSON` | `OUTPUT_DIR/"ocr_results.json"` | overridden to `<output_dir>/ocr_results.json` |
| `OUTPUT_TEXT` | `OUTPUT_DIR/"ocr_results.txt"` | overridden to `<output_dir>/ocr_results.txt` |
| `LOG_FILE` | `OUTPUT_DIR/"main.log"` | overridden to `<output_dir>/main.log` |
| `ROTATIONS` | `[0, 90, 180, 270]` | optionally overridden (`ocr.rotations`) |
| `REUSE_EXISTING_DEBUG_CROPS` | `True` | optionally overridden (`ocr.reuse_existing_crops`) |
| `PPOCR_DET_DIR/REC_DIR/TEXTLINE_ORI_DIR`, `TESSERACT_DIR/EXE/TESSDATA_DIR` | under `models/` | preflight asset checks (`OCR_ASSETS_MISSING`) |
| `ENGLISH_LANGUAGE_LABEL`, `PERSIAN_LANGUAGE_LABEL` | `"eng"`, `"fas"` | untouched |
| `PPOCR_USE_TEXTLINE_ORIENTATION` (`True`), `PPOCR_USE_DOC_ORIENTATION` (`False`), `PPOCR_USE_DOC_UNWARPING` (`False`), `PPOCR_ENABLE_MKLDNN` (`False`) | — | untouched |
| `TESSERACT_OEM` (`1`), `TESSERACT_PSM` (`7`), `TESSERACT_TIMEOUT_SECONDS` (`20`) | — | untouched |
| `MIN_CONFIDENCE` (`0.0`), `CROP_PADDING` (`20`), `DEBUG_CROP_GLOB` (`"region_*"`), `SAVE_DEBUG_CROPS` (`True`), `SAVE_ROTATION_IMAGES` (`True`) | — | untouched |
| `SUPPORTED_IMAGE_EXTENSIONS` | `.png .jpg .jpeg .bmp .tif .tiff .webp` | mirrored in engine discovery |
| `LOG_LEVEL` | `"INFO"` | untouched |

### 4.3 `main.main()` contract

- Reads the globals above at call time; for each crop and each rotation, runs PP-OCRv6
  (English) and Tesseract (Persian), keeps the best result per field.
- `setup_logging()` **clears the root logger's handlers** and installs its own
  `ElapsedFormatter` stdout handler plus a file handler at `config.LOG_FILE`; it creates
  `config.OUTPUT_DIR`. Re-importing/re-running requires root-logger restoration (done by
  `OcrAdapter`).
- Writes `OUTPUT_JSON`, `OUTPUT_TEXT`, `LOG_FILE`, debug crops/rotation images under
  `DEBUG_DIR`; returns an `int` return code.
- Reuses saved crops from `DEBUG_DIR` matching `region_*` when
  `REUSE_EXISTING_DEBUG_CROPS` is true, skipping text-region detection.

`ocr_results.json` schema (verified):

```json
{
  "generated_at": "<iso>",
  "input_image": "<path>",
  "english_engine": "PP-OCRv6",
  "persian_engine": "Tesseract",
  "rotations": [0, 90, 180, 270],
  "fields": [
    {
      "field_id": "field_1",
      "bbox": [[x, y], ...],
      "source": "detected | existing_crop | ...",
      "attempts": 8,
      "best_result": {
        "text": "...", "score": 0.97, "language": "fas", "engine": "Tesseract",
        "rotation": 0, "error": null
      }
    }
  ]
}
```

`ocr_results.txt` lines: `[<field_id>] language=<lang> engine=<engine> rotation=<deg> score=<float:.4f> text=<text>`.

### 4.4 Engine adapter mapping (`OcrAdapter`)

```python
OcrAdapter(project_dir, *, rotations=None, reuse_existing_crops=None,
           preflight=True, modules=None, logger=None)
```

| Step | Behaviour | Failure code |
|---|---|---|
| Project present | `project_dir` exists and contains `main.py`, `config.py`, `engines/ppocr_engine.py`, `engines/tesseract_engine.py` | `OCR_PROJECT_NOT_FOUND`, `OCR_PROJECT_INVALID` |
| Dependencies (`preflight`) | `importlib.util.find_spec` for `cv2`, `paddleocr`, `numpy` | `OCR_DEPENDENCY_MISSING` (lists missing modules) |
| Assets (`preflight`) | model dirs/files referenced by `config`: PP-OCRv6 det/rec/textline_ori, `TESSERACT_EXE`, `TESSDATA_DIR` | `OCR_ASSETS_MISSING` |
| Isolated import | `project_import_context(project_dir, ("config", "engines", "main"))`; import `main` (which imports `config`, `engines`, `cv2` …) | `OCR_DEPENDENCY_MISSING`, `OCR_UNEXPECTED` |
| Invoke | save existing attrs of `config` for `INPUT_IMAGE/OUTPUT_DIR/DEBUG_DIR/OUTPUT_JSON/OUTPUT_TEXT/LOG_FILE` (+ optional `ROTATIONS`, `REUSE_EXISTING_DEBUG_CROPS`), snapshot root logger handlers/level, create fresh per-image output dir (cleaned when not reusing), call `main.main()`, restore everything in `finally` | `OCR_EXECUTION_FAILED` if rc != 0 |
| Parse | `ocr_results.json` must exist and follow the schema above | `OCR_OUTPUT_MISSING`, `OCR_OUTPUT_INVALID` |
| Reuse marker | writes `<output_dir>/ocr_engine_meta.json` containing `image_sha256`, `input_image` and the output paths; `extract(reuse_existing=True, force=False)` returns the existing parsed result when the marker, hash, input path and `ocr_results.json` all match (stale results are never reused) | — |
| Result | `OcrImageResult` (`status` `completed`/`failed`, `fields: [OcrFieldSummary]`, `payload`, `image_sha256`, `rotations`, `duration_sec`); failures are returned as failed results (workflow isolates per image) while setup/dependency errors raise | see above |

`modules=SimpleNamespace(main=<module with main()>, config=<module>)` bypasses project
import/preflight (the test seam).

---

## 5. Engine JSON artefacts

All JSON is UTF-8 with `ensure_ascii=False`, written atomically (`*.tmp` + `os.replace`).

### 5.1 `work/tts/input/<course>.json` (episode queue schema expected by `tts_py`)

```json
{
  "episode_id": "<course>",
  "sections": [
    {"index": 1, "text": "<translated Persian text>", "start": 0.0, "end": 2.5}
  ]
}
```

`start`/`end` are seconds (from SRT milliseconds / 1000). `index` is the SRT cue index. Only
non-empty translated cues that are **not** fallback cues are included.

### 5.2 `ocr/extracted_text.json`

```json
{
  "generated_at": "<iso>", "course": "<course>",
  "total_images": 1, "succeeded": 1, "failed": 0,
  "images": [
    {
      "image": "page.png", "stem": "page", "status": "completed",
      "output_dir": "outputs/<course>/ocr/images/page",
      "result_json": ".../ocr_results.json", "result_text": ".../ocr_results.txt",
      "log_file": ".../main.log", "debug_dir": ".../debug",
      "image_sha256": "<hex>", "generated_at": "<iso>", "rotations": [0, 90, 180, 270],
      "fields": [
        {"field_id": "field_1", "text": "...", "score": 0.97, "language": "fas",
         "engine": "Tesseract", "rotation": 0, "error": null,
         "bbox": [[...]], "source": "...", "attempts": 8}
      ],
      "error": null, "duration_sec": 12.3
    }
  ],
  "duration_sec": 12.4, "warnings": [], "errors": []
}
```

(The aggregate omits the raw `payload`; the full project JSON stays in each image's
`ocr_results.json`.)

### 5.3 `metadata/job.json`

Serialised `JobRecord`: `job_id`, `course_name`, `schema_version`, `engine_version`,
`created_at`, `updated_at`, `started_at`, `finished_at`, `status` (`pending|running|completed|
completed_with_warnings|partial|failed`), `input_dir`, `output_dir`, `settings_snapshot`,
`notes[]`, `stages` (`input`, `ocr`, `translation`, `voice`), each a `StageRecord`:
`name`, `optional`, `status` (`pending|running|completed|warning|failed|skipped`),
`started_at`, `finished_at`, `duration_sec`, `attempts`, `fingerprint`, `error` (`ErrorInfo`),
`warnings[]`, `artifacts[]`, `metrics{}`, `note`.

Key stage metrics:

| Stage | Metrics keys |
|---|---|
| `input` | (manifest summary in `report.input` / job metrics as built by the workflow) |
| `ocr` | `total_images`, `succeeded`, `failed` |
| `translation` | `source_srt`, `translated_srt`, `backend`, `chunk_size`, `total_cues`, `translatable_cues`, `translated_cues`, `total_chunks`, `completed_chunks`, `warning_chunks`, `failed_chunks`, `reused_chunks`, `fallback_cue_indices`, `fallback_cue_texts`, `alignment_issues`, `chunk_errors`, `project_config`, `result_file`, `duration_sec`, `chunks[]` |
| `voice` | `episode_id`, `engine`, `voice`, `audio_format`, `tts_input_json`, `tts_checkpoint_file`, `sections_requested`, `sections_completed`, `missing_sections`, `final_audio`, `final_audio_complete`, `merge_final_requested`, `merge_error`, `total_speech_duration_sec`, `result_file`, `segments[]` |

### 5.4 `metadata/processing_report.json`

Keys: `schema_version`, `engine_version`, `generated_at`, `course`, `job_id`, `status`,
`input_dir`, `output_dir`, `started_at`, `finished_at`, `summary` (`stage_counts`,
`warnings_total`, `errors_total`, `warnings[]`, `errors[]`, `notes{}`), `artifacts`,
`ocr`, `translation`, `voice`, `audio_timing`, `stages`, `limitations`,
`settings_snapshot`.

- `report.ocr` is `null` when the OCR stage was skipped or never reached; otherwise it has
  `applicable`, `total_images`, `succeeded`, `failed`, `rotations`, `images[]`.
- `report.translation` and `report.voice` carry `applicable` plus the fields listed in the
  stage metrics table above (names match, except that the report exposes the voice stage
  metric `total_speech_duration_sec` as `speech_duration_sec`, and adds
  `voice.segment_mapping` explaining the cue-index rule). `segments[]` entries: `index`,
  `srt_index`, `start`, `end`, `text`, `audio_file`, `status`, `duration_sec`, `error`
  (report `artifacts.segments[]` omits `error`).
- `audio_timing.synchronized_with_video` and `synchronized_with_subtitle_timestamps` are
  always `false`, with a `description` explaining that segments are concatenated in
  subtitle order and timestamps are metadata only.

---

## 6. Error code catalogue

`EngineError(code, message, details={}, retryable=False, stage=None, cause=None)`;
`to_error_info()` persists `error_type`, `code`, `message`, `stage`, `timestamp`,
`retryable`, `details`, `traceback` (truncated to 8000 characters).

This is the exact set of code literals passed to `EngineError` in the engine modules (except
class default codes listed below), extracted from the source:

| Module | Codes |
|---|---|
| `engine/config/settings.py` | `CONFIG_DEPENDENCY_MISSING` (PyYAML absent), `CONFIG_NOT_FOUND`, `CONFIG_PARSE_ERROR`, `CONFIG_ROOT_TYPE`, `CONFIG_SECTION_TYPE`, `CONFIG_UNKNOWN_KEY`, `CONFIG_VALUE_ERROR` |
| `engine/utils/files.py` | `FILE_WRITE_FAILED` |
| `engine/core/job_manager.py` | `JOB_NOT_FOUND`, `JOB_STATE_CORRUPT` |
| `engine/workflows/input_discovery.py` | `INPUT_DIR_NOT_FOUND`, `INPUT_NOT_A_DIRECTORY` |
| `engine/workflows/media_localization.py` | `INPUT_EMPTY`, `INPUT_UNEXPECTED`, `UNEXPECTED_ORCHESTRATOR_ERROR` |
| `engine/workflows/stage_runner.py` | `INTERRUPTED`, `UNEXPECTED_STAGE_ERROR` |
| `engine/workflows/subtitle_translation.py` | `ORIGINAL_SUBTITLE_MISSING`, `TRANSLATION_INCOMPLETE`, `TRANSLATION_NO_OUTPUT` |
| `engine/workflows/voice_generation.py` | `TTS_DUPLICATE_CUE_INDEX`, `TTS_INCOMPLETE` |
| `engine/workflows/ocr_extraction.py` | `OCR_INCOMPLETE` |
| `engine/adapters/translation_adapter.py` | `SRT_EMPTY`, `SRT_NOT_FOUND`, `SRT_READER_MISMATCH`, `TRANSLATED_SRT_INVALID`, `TRANSLATION_BACKEND_UNREACHABLE`, `TRANSLATION_DEPENDENCY_MISSING`, `TRANSLATION_MODEL_MISSING`, `TRANSLATION_PROJECT_NOT_FOUND`, `TRANSLATION_UNEXPECTED` |
| `engine/adapters/tts_adapter.py` | `TTS_CONFIG_INVALID`, `TTS_CONFIG_NOT_FOUND`, `TTS_DEPENDENCY_MISSING`, `TTS_EXECUTION_FAILED`, `TTS_INPUT_MISMATCH`, `TTS_INVALID_ARGUMENT`, `TTS_INVALID_SECTIONS`, `TTS_NO_SECTIONS`, `TTS_PROJECT_NOT_FOUND`, `TTS_SETUP_FAILED`, `TTS_UNEXPECTED`, `TTS_VOICE_INVALID`, `TTS_VOICE_NOT_FOUND` |
| `engine/adapters/ocr_adapter.py` | `OCR_ASSETS_MISSING`, `OCR_DEPENDENCY_MISSING`, `OCR_INPUT_NOT_FOUND`, `OCR_OUTPUT_INVALID`, `OCR_OUTPUT_MISSING`, `OCR_PROJECT_FAILED` (project `main()` returned non-zero), `OCR_PROJECT_INVALID`, `OCR_PROJECT_NOT_FOUND`, `OCR_TEST_SEAM_INVALID`, `OCR_UNEXPECTED` |

Class default codes (`engine/core/exceptions.py`, used when no explicit `code=` is given):
`ENGINE_ERROR` (`EngineError`), `CONFIGURATION_ERROR`, `INPUT_VALIDATION_ERROR`,
`JOB_NOT_FOUND`, `STATE_PERSISTENCE_ERROR`, `CHECKPOINT_ERROR`, `ADAPTER_ERROR`,
`ADAPTER_DEPENDENCY_MISSING`, `TRANSLATION_ERROR`, `TRANSLATION_BACKEND`,
`TRANSLATION_INPUT`, `TRANSLATION_OUTPUT`, `TTS_ERROR`, `TTS_DEPENDENCY_MISSING`,
`TTS_CONFIG`, `TTS_MERGE`, `OCR_ERROR`, `OCR_DEPENDENCY_MISSING`, `OCR_EXECUTION`,
`OCR_OUTPUT`.

Meaning of the main codes:

| Code | Raised when |
|---|---|
| `INPUT_DIR_NOT_FOUND`, `INPUT_NOT_A_DIRECTORY`, `INPUT_EMPTY` | input discovery / input stage (no `.srt` and no image) |
| `JOB_NOT_FOUND` | `status`/`report` for a course with no `job.json` |
| `JOB_STATE_CORRUPT` | `job.json` unreadable/invalid (recover with `--force`) |
| `SRT_NOT_FOUND`, `SRT_EMPTY` | source SRT missing / contains no cues |
| `SRT_READER_MISMATCH` | `str to dub` reader and engine parser disagree on non-empty cue count |
| `TRANSLATED_SRT_INVALID` | translated SRT fails structural round-trip validation |
| `TRANSLATION_PROJECT_NOT_FOUND`, `TRANSLATION_DEPENDENCY_MISSING` | `str to dub` files missing / `pysrt` or `requests` missing in the running interpreter |
| `TRANSLATION_BACKEND_UNREACHABLE`, `TRANSLATION_MODEL_MISSING` | Ollama `/api/tags` unreachable / model not installed |
| `ORIGINAL_SUBTITLE_MISSING` | translation workflow: `subtitles/original.srt` missing |
| `TRANSLATION_INCOMPLETE`, `TRANSLATION_NO_OUTPUT` | any chunk failed or fallback cues exist / zero cues translated |
| `TTS_PROJECT_NOT_FOUND`, `TTS_DEPENDENCY_MISSING`, `TTS_CONFIG_NOT_FOUND`, `TTS_CONFIG_INVALID`, `TTS_VOICE_NOT_FOUND`, `TTS_VOICE_INVALID`, `TTS_SETUP_FAILED`, `TTS_INVALID_ARGUMENT`, `TTS_INVALID_SECTIONS`, `TTS_NO_SECTIONS`, `TTS_INPUT_MISMATCH`, `TTS_EXECUTION_FAILED`, `TTS_UNEXPECTED` | `TtsAdapter` setup/validation/runtime failures (merge failures are returned in `TtsResult.merge_error` → stage `warning`, with default code `TTS_MERGE` reserved) |
| `TTS_INCOMPLETE`, `TTS_DUPLICATE_CUE_INDEX` | voice stage: requested sections without audio / duplicate section indices from translation metadata |
| `OCR_PROJECT_NOT_FOUND`, `OCR_PROJECT_INVALID`, `OCR_DEPENDENCY_MISSING`, `OCR_ASSETS_MISSING`, `OCR_INPUT_NOT_FOUND`, `OCR_PROJECT_FAILED`, `OCR_OUTPUT_MISSING`, `OCR_OUTPUT_INVALID`, `OCR_UNEXPECTED` | `OcrAdapter` preflight/execution/parsing failures (`OCR_EXECUTION_FAILED` default class code for unexpected project execution errors) |
| `OCR_INCOMPLETE` | OCR stage: at least one image failed |
| `UNEXPECTED_STAGE_ERROR`, `UNEXPECTED_ORCHESTRATOR_ERROR` | uncaught non-`EngineError` exceptions inside a stage / outside stages (traceback persisted) |
| `INTERRUPTED` | `KeyboardInterrupt`; job finalized, CLI exit code `130` |

---

## 7. Diagnostics: known project quirks

| Project | Quirk | Consequence in the engine |
|---|---|---|
| `str to dub` | `config.CHUNK_LINES = 10` is unused; `Chunker.split` default is 20 | default `chunk_lines: null` uses 20; the value is snapshotted as read |
| `str to dub` | `translate_chunk` returns `False` without retrying on network errors; returns `True` after saving a rejected translation with a `quality_report.log` entry | engine retries `False` (`max_chunk_attempts`) and treats a new log entry as `saved_with_warning` |
| `str to dub` | `SRTReader` drops empty cues; `main.py` writes to project-relative `output/` | engine uses its own parser for cue identity, never calls `main()` |
| `tts_py` | `Config.load` prints `CONFIG LOADED ...` to stdout | harmless; left as-is |
| `tts_py` | `XTTSEngine` forces `language="en"` for `fa` voices (XTTS v2 has no Persian) | real XTTS run produced audio; Whisper `fa` check rejected all chunks (similarity 51–75% < 85) and `tts_py` used its "last audio" fallback, surfaced as 8 engine warnings |
| `tts_py` | `Dubber` reports per-section failures only via `logger.exception`; quality issues only via `logger.warning` | `_CapturingLogger` recovers both |
| `tts_py` | `SectionProcessor` resolves `temp_folder` against cwd; output paths are relative to project | adapter patches config paths to absolute engine paths and runs with cwd = project dir |
| `tts_py` | default engine in `config.yaml` is `mana` (models/persian_vits) | pass `--tts-engine xtts` or edit engine YAML to switch; models are never downloaded |
| `tts_py` | heavy imports (torch, TTS, whisper) only needed inside engine/quality/section classes | `module_overrides` allows tests of all wiring without loading models |
| `image_tagging` | `main.py` imports `cv2` at module import; `setup_logging()` clears root logger handlers; all inputs/outputs come from module-level `config` globals; relative `debug` crop reuse doesn't know which image the crops belong to | adapter preflights `cv2`/`paddleocr`/`numpy`, monkey-patches `config` attrs per image and restores them, snapshots/restores root handlers, wipes/uses a per-image output dir and records `image_sha256` in `ocr_engine_meta.json` |
| `image_tagging` | no CLI args, no per-call function parameters | adapter calls `main.main()` in-process inside `project_import_context` |
