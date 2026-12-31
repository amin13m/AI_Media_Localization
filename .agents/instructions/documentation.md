# Documentation Instructions

## Structure

| Document | Role |
|---|---|
| `README.md` | Entry point: overview, architecture diagram, quick start, usage, verification summary, metrics summary, limitations, links |
| `docs/ARCHITECTURE.md` | Principles, layers, dependency rules, module map, adapters, data flow, state, resume, errors, reporting, extensibility, trade-offs |
| `docs/API_CONTRACTS.md` | Verified interfaces of the three subsystems, adapter interfaces, JSON artefacts, error-code catalogue, quirks |
| `docs/WORKFLOW.md` | Operator guide: inputs, CLI, configuration reference, stage/status rules, resume, outputs, recipes, recovery |
| `docs/DEVELOPMENT.md` | Setup, subsystem environments, where to read, extension recipes, tooling, release checklist |
| `docs/TESTING.md` | Test organisation, commands, doubles vs real code, coverage methodology, verification limits |
| `docs/TEST_REPORT.md` | Historical evidence log of tests and real executions (with dates and environment) |
| `docs/PROJECT_METRICS.md` | Quantitative source/docs/architecture/test assessment, methodology, environment |
| `docs/KNOWN_LIMITATIONS.md` | Full limitation catalogue (media/sync, pipeline, subsystem, assets, environment, verification gaps) |

Do not duplicate long explanations across documents; link to the canonical section with a
relative link, including the GitHub heading anchor when pointing at a specific section.

## Honesty rules

- Every number must come from a command actually run in this repository; state the
  collection date, environment and methodology (see `scripts/collect_metrics.py` and
  `scripts/measure_coverage.py`).
- Distinguish clearly: **verified with real models/tools**, **verified by unit/integration
  tests with fakes**, **not verified**. Never write that OCR succeeded with a real image,
  that synchronization exists, or that all three subsystems ran end-to-end together unless
  new evidence proves it.
- Quote timings with their conditions (one 2-cue run, specific hardware) and label them as
  single measurements, not benchmarks.
- Mention missing/untested things in `docs/KNOWN_LIMITATIONS.md` as well as the relevant
  section.

## Style and checks

- GitHub-flavored Markdown, English, concise technical prose, tables for structured facts.
- Mermaid diagrams must reflect real components only; quote node labels containing spaces
  or punctuation. Do not draw imaginary services or boxes.
- Use relative links between repository docs; heading anchors follow GitHub slug rules
  (lowercase, punctuation removed, spaces → `-`).
- Run `python -X utf8 scripts/check_repo.py --links` after editing links or headings.
- When code changes behaviour, update docs in the same change; when docs and code disagree,
  inspect the code first and correct the docs.
