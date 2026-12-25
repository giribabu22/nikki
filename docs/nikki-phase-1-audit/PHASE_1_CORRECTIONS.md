# Phase 1 Review Corrections

**Date:** 2026-12-16  
**Scope:** Documentation corrections only.  
**Application code changed:** No.  
**Dependencies installed:** No.  
**Phase 2 started:** No.

This document records the three requested corrections applied after review of the Phase 1 audit.

## 1. Reminder time policy — corrected

- A date-only request such as “tomorrow” or “next Friday” must ask the user for an exact clock time.
- The reminder text and resolved date must remain in a pending clarification thread.
- Approximate dayparts such as “tomorrow morning” may produce a suggested time, but Nikki must wait for explicit confirmation before persisting the reminder.
- No default time may be silently saved.
- Acceptance tests now assert that no reminder row exists before the user confirms a time.

## 2. Test evidence — clarified, not overstated

- The audit executed 1,015 tests across 49 selected test files: 1,013 passed and 2 failed.
- The repository inventory lists 385 test files. The complete suite and `tests/test_every_intent.py` were not run.
- The two failures correlate with the real Downloads folder, but the original audit did not prove they are exclusively test-isolation defects.
- The corrected validation instruction is to inject a temporary Downloads directory and rerun both tests with empty and controlled populated fixtures. Only then classify the root cause.
- No claim that the full test suite is green is permitted until the full suite actually passes.

## 3. Security priority — elevated to mandatory release gate

- R13a (allowlisted child-process environments, `env:` commands requiring approval, and secret-value redaction) remains P0.
- Shell/MCP execution must not be exposed to ordinary users, and Nikki must not be shipped as a production build with S1/S2 open.
- R13a requires regression tests proving secrets are absent from child environments and sanitized output.
- This is a release gate, not merely a low-priority cleanup. The reminder vertical slice can be developed in a controlled environment, but production/user rollout is blocked until the security gate passes.

## Final Phase 1 status

The audit documents have been corrected for consistency. This does not mean the underlying application defects have been fixed or that the full test suite has been run. Phase 1 remains an audit and planning deliverable. Phase 2 has not started and requires explicit user approval.
