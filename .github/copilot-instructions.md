# GitHub Copilot Instructions

Follow [`AGENTS.md`](../AGENTS.md) and the detailed rules in
[`.agents/instructions/`](../.agents/instructions/). Key points:

- **Inspect real source before changing anything**; never infer behaviour from names or
  docs alone. Do not fabricate metrics, tests, timings or feature claims.
- **Do not edit `subsystems/`** (vendored upstream projects) unless explicitly requested;
  engine changes go through adapters in `engine/`.
- **Architecture:** layered engine (`models/config/core/adapters/workflows/utils`), workflows
  depend on abstract `Base*Adapter` classes only, `engine/core/orchestrator.py` is the
  composition root, `main.py` is the CLI. Keep paths in `CourseLayout`, stage rules in
  `MediaLocalizationWorkflow`, reuse/force logic in `StageRunner`.
- **Never claim audio/video synchronization.** `final_voiceover.wav` is a sequential
  concatenation of per-cue segments; reports keep `audio_timing.synchronized_with_video = false`.
- **No runtime installs/downloads**, no writes into subsystem directories.
- **Tests:** stdlib `unittest` only; run `python -X utf8 -m unittest discover -s tests -v`.
  Use seams/fakes (`modules=`, `module_overrides=`, `AdapterSet`) instead of models or
  network. On Windows use `python -X utf8`.
- **Docs and metrics:** update affected docs with code changes; refresh recorded numbers
  with `scripts/collect_metrics.py` and `scripts/measure_coverage.py` (coverage is an
  estimate, line coverage only); validate links with `scripts/check_repo.py --links`.
- **Never commit** secrets, `.env`, outputs, logs, models, media, environments, caches or
  runtime agent state. Preserve `AGENTS.md`, `.agents/`, `.github/`.
- **Honest reporting:** distinguish verified real runs, tests with fakes, and unverified
  areas (real OCR success, real `f5`/`mana`/`vits_fa` TTS, real model runs on Linux/macOS,
  macOS runs at all); see `docs/KNOWN_LIMITATIONS.md`. The automated suite and repo checks
  pass on Windows and on Ubuntu in GitHub Actions.
