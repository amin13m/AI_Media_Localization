# Repository Maintenance Instructions

## Never commit

- Secrets: `.env`, `.env.*` (except `.env.example`), API keys, tokens, private keys,
  credentials, local config overrides (`configs/*.local.yaml`).
- Generated/runtime: `outputs/`, `logs/`, `inputs/`, `*.log`, `*_report.json`, TTS/OCR
  outputs, checkpoints, temp files.
- Media and models: audio/video, images, model weights (`*.pth`, `*.pt`, `*.ckpt`,
  `*.safetensors`, `*.onnx`, ...), reference voices, model caches.
- Environments and vendored dependencies: `.venv/`, `venv/`, `f5env/`, `env_xtts/`,
  `indextts_env/`, `coqui-ai-TTS/`.
- Agent runtime state: databases, chat histories, browser profiles, caches.
- Personal data or machine-specific paths in tracked files (docs should use placeholders
  or repository-relative paths).

**Do commit** reusable agent instructions and prompts: `AGENTS.md`, `.agents/`, `.github/`
(including `.github/copilot-instructions.md` and `.github/workflows/`). Do not add broad
ignore rules that hide these directories.

## Gitignore rules

- Root `.gitignore` covers Python, AI/ML weights, audio/video, OCR images, runtime state,
  secrets, dev tools/OS files and the subsystem runtime folders.
- Nested `.gitignore` files in `subsystems/translation`, `subsystems/tts` and
  `subsystems/ocr` protect local runs inside those directories.
- Notable intentional negation: `examples/**/*.srt` is tracked while other `*.srt` files are
  ignored. Images, audio and video are ignored globally because none are tracked.
- Validate ignore behavior after editing rules:

```powershell
git check-ignore -v outputs/x/metadata/job.json
git check-ignore -v .env subsystems/translation/.env
git check-ignore -v subsystems/tts/models/xtts_v2/model.pth
git check-ignore -v subsystems/tts/voices/male1.wav
git check-ignore -v .agents/README.md          # must NOT be ignored
git check-ignore -v examples/smoke_translation/episode.srt  # must NOT be ignored
python -X utf8 scripts/check_repo.py --links
```

## Vendored subsystems

- Keep all files under `subsystems/` byte-identical to their upstream sources, except
  repository metadata notes (`.gitignore`, `subsystems/README.md`, `subsystems/ocr/README.md`).
- Do not copy upstream `.env`, sample inputs/outputs, environments, models or audio.
- Do not upload the upstream `str to dub/.env` (it contains an API key) or any
  personal image datasets from `image_tagging/input/`.

## Commit and push hygiene

- Inspect `git status`, `git diff --check`, `git diff --stat` and the staged diff before
  committing.
- Use accurate commit messages and let git record real timestamps; never fabricate or
  rewrite commit dates or overwrite remote history.
- Never force-push to `main`; stage only intended files; report push failures accurately
  without exposing credentials.
- After documentation/config changes, re-run the test suite and
  `python -X utf8 scripts/check_repo.py --links`.

## Repository metadata

- Remote: `https://github.com/amin13m/AI_Media_Localization.git` (branch `main`).
- GitHub description: *"A modular Python-based AI media localization engine integrating
  subtitle translation, text-to-speech generation, and OCR through reusable adapters,
  checkpoint-aware workflows, and automated testing."*
- Topics should describe implemented functionality only (e.g. `python`, `media-localization`,
  `subtitle-translation`, `text-to-speech`, `ocr`, `pipeline-engineering`,
  `modular-architecture`, `automation`, `speech-processing`, `llm`). Do not add topics for
  unimplemented features (e.g. no video-sync or dubbing-sync claims).
