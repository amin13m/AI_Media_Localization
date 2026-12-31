# Prompt: diagnose a failing job/stage

Use this template when a run fails, is partial, or produces warnings.

```text
You are debugging a course run of the AI Media Localization Engine. Read AGENTS.md,
docs/WORKFLOW.md §5 (status rules) and §9 (failure recovery), and docs/API_CONTRACTS.md §6
(error codes) first.

Symptoms:
- Course: <course name>
- Command: <exact command and interpreter>
- Exit code / status: <observed>
- Observed errors/warnings: <paste or summarise>

Steps:
1. Inspect outputs/<course>/metadata/job.json (stage statuses, error code/message/details,
   warnings, notes, metrics) and logs/job_<job_id>.log + logs/engine.log. Never guess —
   quote the actual error code and message.
2. Classify: configuration error (CONFIG_*), missing dependency (CONFIG/TRANSLATION/TTS/OCR
   *_DEPENDENCY_MISSING), missing assets (OCR_ASSETS_MISSING / TTS_CONFIG_*), backend issue
   (TRANSLATION_BACKEND_UNREACHABLE / TRANSLATION_MODEL_MISSING), partial stage failure,
   corrupt state (JOB_STATE_CORRUPT), or unexpected error (UNEXPECTED_STAGE_ERROR).
3. If it is a code defect, add a failing test first (stdlib unittest, fakes/seams, no
   network or models), fix the smallest correct place, and re-run the full suite:
   python -X utf8 -m unittest discover -s tests -v
4. If it is environmental, do not install packages, download models or edit subsystem
   sources. Report the exact missing dependency/assets/model and the recommended user action.
5. If a stage can be resumed, explain whether rerunning the same command reuses valid
   artifacts or whether --force is needed (see docs/WORKFLOW.md §6). Do not run --force
   without stating that it deletes outputs/<course>/.

Deliverable: root cause with evidence, changes made (if any), exact commands run and their
real results, and any remaining limitations.
```
