# Review Report — GH-216 "Vibe corrupt Sandbox in shm" (Round 1)

## Change set reviewed

Worktree `/var/log/custom/vibe-dev/worktrees/vibe-GH-216-_67ujh0l`, branch `feature/korbat/gh-216`, HEAD = start commit `a35273b`; all changes are uncommitted working-tree edits. `git status --short` shows exactly the assigned set and nothing else:

- `bin/vibe_sandbox.py` (production fix)
- `tests/unit/test_sandbox.py` (added helper + regression test only; no existing assertion touched)
- `docs/import-manifest.json` (new change note + bytes/sha256 update for `bin/vibe_sandbox.py`)
- `docs/features/GH-216.md` (new, untracked)
- `docs/features/README.md`, `docs/features/current/security-sandbox.md` (doc updates)

`TICKET-GH-216.json` is not tracked and not staged. No scope creep.

## Satisfied criteria (grouped by shared evidence)

**Existing-DB branch can no longer corrupt opencode (root cause).** Verified in code: the existing-DB branch in `_seed_opencode_credentials` (`bin/vibe_sandbox.py:884-903`) no longer calls `_apply_auth_schema` and calls `_apply_auth_rows(dst, payload, tables=CREDENTIAL_TABLES)`; `_apply_auth_rows` (`:797-832`) skips every table not in the filter, so `migration` ledger rows are never written into an existing sandbox DB. Schema and ledger are left to opencode, matching the stated rationale (unguarded `ALTER TABLE ADD COLUMN`, plain `CREATE TABLE` migrations). The removed `_apply_auth_schema` call was the only schema mutation on the existing-DB path; grep confirms no other callers of the changed helpers exist (`AUTH_TABLES`/`_apply_auth_rows`/`_apply_auth_schema` used only in `_seed_opencode_credentials`, invoked once at `:1106`).

**New-DB path unchanged and self-consistent.** `_apply_auth_schema(dst, schema, set())` + unfiltered `_apply_auth_rows(dst, payload)` with `payload` built over `AUTH_TABLES` including the ledger (`:870, 905-920`) is byte-for-byte the pre-fix behavior; the atomic 0600 temp-file replace is untouched. Ledger and cloned schema come from the same read-only host snapshot, so no ledger row can reference a column the clone lacks.

**Regression risk AK1–AK6.** AK1/AK4/AK5 exercise the unchanged new-DB path; AK2 (byte-identical existing DB), AK3 (fill empty credential), the merge test, and the schema-drift test exercise the changed existing-DB path but rely only on the row-merge logic, which is unchanged apart from the new filter. No pre-existing test asserted schema creation in an existing DB, so nothing was invalidated, and the test diff contains only additions. AK6 (auth.json ro-bind) is untouched code.

**Regression test validity.** Statically confirmed from the diff: pre-fix, the existing-DB branch ran `_apply_auth_schema` (skips the already-present stale `session_inbox`) and then inserted host `migration` rows, so `20261201211559_inbox_wake_on_restart` would land in the stale target while `wake_on_restart` is absent — the new assertion at `tests/unit/test_sandbox.py:1800-1807` fails with the intended HTTP-500 message. Post-fix the row is skipped and the second assertion (`:1810-1818`) pins that the credential merge still works. The test exercises the real entry point (`bwrap_argv`) and does not over-specify implementation details. The supplied red run (tester, against the scratch baseline) is consistent with this analysis; I did not rerun it.

**Docs and manifest.** `docs/features/GH-216.md` is accurate (problem, fix, rationale, tests, verification, and an explicit "Limitation and recovery" section; the `--remove-state` recovery command and package-end cleanup it cites are real). The living doc `current/security-sandbox.md` was updated and no other living doc in `current/` describes the old mirroring behavior. The manifest change note matches the code change; `scripts/check-import-manifest.py:120-130` verifies both bytes and sha256 against the actual file, and the supplied `verify.sh package` exit 0 therefore supports the updated checksums (supplied evidence; I did not rerun).

## Evidence gaps

- All check results (focused 9-test run, `package`, `full` with `BASELINE-OK`/3047 tests/accepted modules, quick after docs) are supplied by tester/coder, not rerun by me. The `full` run's known nested-bwrap namespace failures in accepted modules are outside this change and the GH-216 case is reported green.
- Manifest byte/sha values were not independently recomputed (hashing commands outside my permitted command set); covered by the supplied package check described above.

## Optional suggestions (non-blocking)

1. **Test tightening** — `tests/unit/test_sandbox.py:1800-1807`: the discriminating assertion is a disjunction, so a hypothetical future implementation that destructively altered `session_inbox` to add the column would also pass, although the test comment claims the existing schema stays untouched. Suggest `assertNotIn(wake_migration, migrations)` (the implemented contract: no ledger writes into an existing DB) plus asserting the `session_inbox` column set is unchanged.
2. **README ordering** — `docs/features/README.md:152`: the list convention is lexicographic (e.g. F27 before F4); `GH-216.md` inserted between `F3.md` and `F7.md` breaks it. Move it after `F7.md`.
3. **GH-155.md pointer** — `docs/features/GH-155.md:33` still says "only `AUTH_TABLES` are written", which no longer holds for existing DBs. It is a historical delivery record, but a one-line pointer to GH-216 would prevent misreading.

Verdict: PASS
