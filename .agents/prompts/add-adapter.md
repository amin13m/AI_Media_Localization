# Prompt: add or replace a stage adapter

Use this template when asked to integrate a new implementation for an existing stage
(translation, voice or OCR) or to wrap an additional subsystem.

```text
You are working in the AI Media Localization Engine repository. Read AGENTS.md and
.agents/instructions/architecture.md first.

Goal: <describe the new adapter or replacement implementation, e.g. "add an OCR adapter
for <project>">.

Constraints:
- Inspect the target project's actual source code before writing anything. Document its
  real programmatic interface (classes/functions, inputs, outputs, config, exceptions,
  filesystem side effects, external processes, quirks) in docs/API_CONTRACTS.md. Do not
  infer behaviour from filenames or READMEs.
- Do not modify anything under subsystems/ unless explicitly told to; wrap the real
  interface in-process inside project_import_context, or use a subprocess only if no
  Python API exists (justify it).
- Implement the relevant abstract base class in engine/adapters/base.py, redirect all
  outputs into engine-owned course folders, snapshot/restore global state, and map failures
  to structured EngineError codes with stable codes and actionable details.
- Add a documented test seam (modules= / module_overrides=) and tests that use it; add at
  least one guarded test against real light project modules if feasible without models or
  network. Never load models or call the network in tests.
- Keep runtimes honest: never claim synchronization or success that is not verified.
- Update: configs/engine.yaml if options are added, engine/config/settings.py, tests,
  docs/API_CONTRACTS.md, docs/ARCHITECTURE.md, docs/WORKFLOW.md, docs/KNOWN_LIMITATIONS.md.
- Run: python -X utf8 -m unittest discover -s tests -v
       python -X utf8 scripts/check_repo.py --links
       python -X utf8 scripts/collect_metrics.py

Deliverables: code, tests, docs updates and a short report of what was verified with real
code vs fakes, with real command output (no invented results).
```
