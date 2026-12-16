# Recovery note

On 2026-12-16 this folder had disappeared from the working tree. It had never been committed. It was rebuilt the same day from the Claude Code session logs that wrote and read it.

## Sources

| File | Source | Confidence |
|---|---|---|
| `FILE_LEVEL_ROADMAP.md` | Replay of the audit session's writes and edits. Lines 35–87 were replaced with a later read made after the review corrections | High for lines 1–87. Lines 88+ may be the pre-correction text |
| `REMINDER_FEASIBILITY.md` | A full read made after the review corrections (10:37 UTC) | High |
| `PHASE_1_CORRECTIONS.md` | A full read (10:07 UTC). Another tool wrote this file; no Claude session did | High |
| Every other file | Replay of the audit session's writes and edits (all applied cleanly; duplicate log records skipped) | High for the audit text. Later edits by other tools, if any, are lost |

## Known stale lines

`PHASE_1_CORRECTIONS.md` §2 says the two Downloads-folder test failures were not proven to be test-isolation defects. The recovered text still says they were in `PHASE_1_FINAL_REPORT.md` ("Test discipline"), and it frames R15 the same way in `FILE_LEVEL_ROADMAP.md`, `TEST_STRATEGY.md` and `CAPABILITY_MATRIX.md`.

`PHASE_1_CORRECTIONS.md` takes precedence over all of these lines.
