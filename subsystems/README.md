# Subsystems

Source copies of the three independent projects integrated by the AI Media Localization
Engine. They are kept as independent projects: the engine calls their public Python
interfaces through adapters in `engine/adapters/` and redirects every output to its own
course folders. **No subsystem source file was edited when vendoring.**

| Directory | Upstream project | Upstream remote (if any) | Entry point used by the engine |
|---|---|---|---|
| `translation/` | `str to dub` — SRT → Persian translation | `https://github.com/amin13m/srt-to-dub.git` | `config`, `modules.srt_reader.SRTReader`, `modules.chunker.Chunker`, `modules.file_manager.FileManager`, `modules.translation_service.TranslationService` |
| `tts/` | `tts_py` — Persian voice-over | `https://github.com/amin13m/TTS_py.git` | `main.py` pipeline through `src.utils.config.Config`, `src.models.voice.Voice`, `src.core.*`, `src.engine.EngineFactory`, `src.quality.QualityManager`, `src.audio.Merger` |
| `ocr/` | `image_tagging` — multilingual OCR | none in the development workspace | `main.main() -> int` with the top-level `config` module as parameter surface |

Verified interfaces, side effects, error handling and quirks are documented in
[docs/API_CONTRACTS.md](../docs/API_CONTRACTS.md).

## What is included and what is excluded

Only text source, configuration templates and requirement files are published:

| Subsystem | Committed | Deliberately excluded (gitignored / not copied) |
|---|---|---|
| `translation/` | `config.py`, `main.py`, `modules/*.py`, `prompts/glossary.json`, `requirements.txt`, upstream `README.md`, `.gitignore` | `.env` (contained an API key), `.venv/`, `input/`, `output/`, `debug/`, `model_cache.json`, `__pycache__/` |
| `tts/` | `main.py`, `src/**/*.py`, `config/{config.yaml,dictionary.json,voices.yaml}`, `requirements/*.txt`, `run.bat`, upstream `README.md`, `.gitignore` | virtual environments (`f5env`, `env_xtts`, `indextts_env`), vendored `coqui-ai-TTS/`, model weights (`models/`), reference voice audio (`voices/`), runtime folders (`input/`, `output/`, `temp/`, `checkpoint/`, `logs/`, `failed/`), environment freeze dumps, `__pycache__/` |
| `ocr/` | `main.py`, `config.py`, `engines/*.py`, upstream developer scripts in `test/` | `.venv/`, model assets (`models/`), input images (`input/`), generated OCR outputs/debug images (`output/`), `__pycache__/` |

Each subsystem also has its own `.gitignore` for local runs inside that directory. The
README files of `translation/` and `tts/` are the original upstream READMEs; `ocr/README.md`
is a short note added for this repository because the upstream OCR project had no README.

## Running the subsystems

Real runs need the stage-specific Python environments, model files, reference voices and
external tools (Ollama, ffmpeg, OCR model assets), which are not committed. See
[docs/DEVELOPMENT.md §4](../docs/DEVELOPMENT.md#4-subsystem-environments-and-assets) and
[docs/KNOWN_LIMITATIONS.md](../docs/KNOWN_LIMITATIONS.md).

## Licensing note

The repository's root [MIT LICENSE](../LICENSE) covers the orchestration engine, tests,
scripts and documentation authored for this project. These subsystem directories are source
copies of the owner's upstream projects (`amin13m/srt-to-dub`, `amin13m/TTS_py`, and the
local `image_tagging` project); no separate license file existed in the source checkouts
when they were vendored, so no additional license terms are asserted for them here.
