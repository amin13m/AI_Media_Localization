# Prompt: release / pre-push checklist

Use this template before committing and pushing changes.

```text
You are preparing a commit/push for the AI Media Localization Engine repository. Read
AGENTS.md and .agents/instructions/repository-maintenance.md first.

1. Run the full test suite and record the real summary line(s):
   python -X utf8 -m unittest discover -s tests -v

2. Run repository checks:
   python -X utf8 scripts/check_repo.py --links
   python -X utf8 scripts/collect_metrics.py
   (and scripts/measure_coverage.py if engine code changed)

3. If source or docs changed, update the recorded metrics/coverage/baselines in
   docs/PROJECT_METRICS.md, docs/TESTING.md and docs/TEST_REPORT.md as appropriate.
   Do not copy old numbers forward without re-running the commands.

4. Verify no forbidden files are staged:
   git status --short
   git diff --check
   git diff --stat
   Check for .env, keys/tokens, outputs/, logs/, inputs/, *.wav/*.mp3/*.mp4, images,
   models, environments, caches and large binaries. Confirm AGENTS.md, .agents/ and
   .github/ are NOT ignored and are staged as intended.

5. Confirm docs are honest: no synchronization claims, no unverified OCR/TTS-engine
   success claims, metrics have methodology/date/environment, links resolve.

6. Confirm subsystems/ source files were not modified (only .gitignore/README notes allowed).

7. Stage intended files, review the staged diff, commit with an accurate message and push
   normally to the configured remote (no force push, no fabricated dates). Report the actual
   commit hash and push result; if authentication fails, report the exact failure without
   exposing credentials.
```
