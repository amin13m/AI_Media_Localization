# Agent Tooling

Reusable, tool-agnostic instructions and prompt templates for AI coding agents and
maintainers working on this repository. They are plain Markdown files with no runtime
credentials, caches, conversation data or machine-specific configuration.

These files are source-controlled so any agent or human can follow the same project rules.
No specific agent product is required or configured by these files. `.github/copilot-instructions.md`
provides a compatible entry point for GitHub Copilot; other tools can read `AGENTS.md`.

## Layout

```text
AGENTS.md                              # project-wide rules and commands (start here)
.agents/
├── README.md                          # this file
├── instructions/
│   ├── architecture.md                # layer boundaries, adapter rules, status/resume invariants
│   ├── testing.md                     # test strategy, fakes vs real modules, evidence rules
│   ├── documentation.md               # docs structure, honesty rules, link/anchor conventions
│   └── repository-maintenance.md      # gitignore, secrets, vendoring, commit/push hygiene
└── prompts/
    ├── add-adapter.md                 # add or replace a stage adapter
    ├── diagnose-stage-failure.md      # reproduce, inspect job.json/logs, fix, test
    └── release-checklist.md           # pre-commit / pre-push verification checklist
```

## Usage

- Point an agent at `AGENTS.md` first; it links to the specific instruction files.
- Copy a prompt template from `.agents/prompts/` into your agent conversation and fill in
  the angle-bracket placeholders.
- Keep instruction files short and factual. If you add automation scripts, place them under
  `scripts/` (safe, standard-library only) and document them in `docs/DEVELOPMENT.md`.

## What is *not* stored here

Never commit: API keys or tokens, local agent databases, chat transcripts, browser
profiles, caches, generated runtime state, `.env` files or machine-specific absolute paths.
Add ignore rules for tool runtime folders if you introduce one locally; do not ignore
`.agents/`, `.github/` or `AGENTS.md` themselves.
