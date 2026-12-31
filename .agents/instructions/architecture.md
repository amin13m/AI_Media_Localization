# Architecture Instructions

Read [docs/ARCHITECTURE.md](../../docs/ARCHITECTURE.md) §2 before changing engine structure.

## Invariants to preserve

1. **Layering.** `models.schemas` / `core.exceptions` / `utils` are the bottom layer;
   `config` and `adapters.base`/`project_loader` build on them; concrete adapters sit below
   the workflows; `core/orchestrator.py` is the composition root; `main.py` is the only
   module that imports the orchestrator for the CLI. Workflows must not import concrete
   adapter classes; adapters must not import workflows or config.
2. **One owner per concern.**
   - Paths: `CourseLayout` (`engine/core/pipeline_context.py`).
   - Stage order & job status: `MediaLocalizationWorkflow` + `_compute_job_status`.
   - Reuse/force/fingerprint transitions: `StageRunner`.
   - Report: `build_processing_report` in `engine/core/reporting.py`.
   - Lifecycle/clear/resume: `Orchestrator` + `JobManager`.
3. **Adapters wrap, never rewrite.** Call real subsystem interfaces in-process inside
   `project_import_context`; redirect every output path; restore `sys.path`, `sys.modules`,
   cwd, monkey-patched config attributes and root logging handlers. Do not call the
   subsystem CLIs (`main.py` of translation) or write into `subsystems/`.
4. **Errors are structured.** Raise `EngineError` subclasses with stable codes (see
   `engine/core/exceptions.py` and `docs/API_CONTRACTS.md` §6). Preserve the original
   exception as `cause`; stage errors are persisted as `ErrorInfo` by `StageRunner`.
5. **Persistence is atomic and scoped.** Only write inside the engine-owned course folder
   via `write_json_atomic` / `write_text_atomic`; only delete via `safe_rmtree` under the
   outputs root.
6. **Honesty invariants.** `reporting.py` keeps `audio_timing.synchronized_with_video: false`
   and `synchronized_with_subtitle_timestamps: false`; `LIMITATIONS` lists the real
   limitations. Never remove these or claim synchronization.
7. **No implicit side effects at import time** beyond defining constants/classes; runtime
   logging setup happens in `main.py` / `setup_logging`.

## Adapter seam rule

Tests pass `modules=` (translation, OCR) or `module_overrides=` (TTS) to replace heavy or
network code. Production code must never pass these seams; default loading must go through
the project directory.

## When changing an interface

- Update the abstract base class in `engine/adapters/base.py`.
- Update every concrete adapter and the fakes in `tests/helpers.py`.
- Update `docs/API_CONTRACTS.md` (engine adapter interface + error codes) and the affected
  sections of `docs/ARCHITECTURE.md` and `docs/WORKFLOW.md`.
- Verify the import-direction rules (see the AST check described in
  `docs/ARCHITECTURE.md` §2.3); do not introduce workflow → concrete-adapter imports.
