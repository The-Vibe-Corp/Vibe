# GH-210 Review — Remove legacy classic ui

Reviewed change set: working tree against start commit `a6118b3` on
`feature/m0p/gh-210`. Read-only review; no edits or commits.

## Summary

All eight reviewed acceptance criteria are satisfied. The change set removes
the legacy dashboard surface, its assets, references, tests, and living
documentation, and keeps the Nova application intact.

## Acceptance criteria

| # | Criterion | Status | Evidence |
|---|-----------|--------|----------|
| 1 | Complete change set established | PASS | `git status --short` and `git diff a6118b3 --stat` inspected. |
| 2 | `bin/web` contains only the 29 Nova files; no `classic.html`, `styles.css`, or `app*.js`; no `/classic` route, `classic_page`, or classic `STATIC_FILES` entries; `WEB_FILES` matches | PASS | Directory listing and the `bin/vibe-web.py` / `scripts/setup-vibe.py` diffs match. |
| 3 | No UI classic references remain in `bin/web`, `bin/*.py`, `scripts`, `tests`, or `docs/features/current` | PASS | `grep classic bin/web` has no matches; only the unrelated opencode MCP schema constant remains; living docs are clean. |
| 4 | No tests prove that something does not exist | PASS | No `/classic` 404 assertion or removed-file absence assertion remains; deleted cases were classic-targeted UI tests. |
| 5 | AGENTS.md view/save and `/api/agents` compatibility removal is safe | PASS | `agents_file_view` returns only `exists`, `text`, `digest`, `backups`; `agents_file_save(name, text, digest)`; raw `info` is gone and Nova uses `model_details`. |
| 6 | Only classic-targeted tests were deleted; Nova coverage remains | PASS | Nova browser suites and mixed-file Nova classes remain; no remaining module imports a deleted browser test or `app-*.js`. |
| 7 | Delivery record and living docs | PASS | `docs/features/GH-210.md` exists; `ui-shell.md`, `agents-models.md`, and `runs-output.md` are updated. |
| 8 | Manifest and baseline evidence | PASS | Current manifest `files` has no deleted paths (93 entries); `tests/verify-baseline.json` changes are limited to the two documented environment/baseline entries; no gate command or `min_tests` was weakened. |

## Minor notes (non-blocking)

- `bin/vibe_opencode.py` retains `LAYOUT_CLASSIC = "classic"`; this is the
  opencode MCP configuration schema, not the removed web UI.

Verdict: PASS
