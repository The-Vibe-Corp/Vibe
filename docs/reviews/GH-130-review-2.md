## Focused Round-2 Re-Review — GH-130

### Summary

I re-reviewed the round-1 Medium fix in `bin/vibe` (`_seed_previous_details`, `_merge_model_details`, `models_refresh`) together with the new regression test in `tests/unit/test_settings.py` and the updated delivery record.

### Finding counts by severity

**0 Critical, 0 High, 0 Medium** — no remaining blocking findings.

### Focused re-check of the round-1 blocker and its correction

1. **Preservation requirement satisfied without violating "discard on success".** With a working harness and failed models.dev step, `models_refresh()` now seeds live IDs lacking fresh details from the previous cache via `_seed_previous_details` (`bin/vibe:3978-4025`) and passes the seeded IDs into `_merge_model_details` (`bin/vibe:4027-4063`), which reapplies enrichment and recomputes completeness. With a fully successful refresh, all live IDs have fresh details, so `seeded` is empty and fresh models.dev data still wins (old cache is not consulted for winning values). A total harness failure still returns before any write (`bin/vibe:4133-4140`). Removed models are not carried: seeding iterates only over the fresh live list, and the merge writes only live IDs.
2. **Completion / `hinweis` recomputation after seeding is correct.** `_merge_model_details` recomputes the `complete` flag (name + anbieter + known price) and resets `hinweis` or sets the generic incomplete hint after seeding/merging (`bin/vibe:4053-4061`).
3. **New test meaningful and unweakened; removal covered.** `test_models_dev_failure_preserves_previously_retrieved_details_for_live_models` (`tests/unit/test_settings.py:1531-1588`) failed before the fix on the lost `kontext` value (`'250.000 Token' != None`) and passes after. It asserts field-level equality of live models between the first save and the partial-failure refresh, and asserts that a disappeared model (`acme/gamma`) is absent from the new cache (`models` and `info`) — so the "no reintroduction of removed models" requirement is regression-tested.

### Delivery record / manifest consistency

- `docs/features/GH-130.md` documents the round-1 finding, the correction, and post-correction validation (9/9 contract tests, 99/99 unit, 13/13 browser, manifest/quick/package OK, full re-run).
- `docs/import-manifest.json` hash/size for `bin/vibe` refreshed; `python3 scripts/check-import-manifest.py` → `OK: 71 Dateien …`, exit 0.
- Full run after manifest change: exit 7 (2,827 tests, 64/79 modules, 15 failed) with only pre-existing signatures flagged; consistent with the control run at `7c7997d`.

### Verification limits

- No independent re-run was possible in this session (shell tool unavailable); the supplied post-correction check output was accepted as given and cross-checked against the code.

Verdict: PASS
