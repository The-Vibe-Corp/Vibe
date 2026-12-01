# Independent Read-Only Review — GH-155 (round 1)

## Summary

I performed a read-only review of the complete working-tree change set for ticket
GH-155 (`Problem mit alternativem Provider in Opencode`) in
`<worktree>` (branch
`feature/m0p/gh-155`, base `a0f50d6` "GH-145: Clean up unit test cases (#147)").

**Change set inspected (via `git status --short` + `git diff`, plus reading the
untracked `docs/features/GH-155.md`):**
- `bin/vibe_sandbox.py` (modified) — merge logic fix.
- `tests/unit/test_sandbox.py` (modified) — two new regression tests + `write_db` helper.
- `docs/features/GH-155.md` (new, untracked).
- `docs/features/AP1.md`, `docs/features/current/security-sandbox.md` (modified).
- `docs/import-manifest.json` (modified), `docs/trilium-index.md` (modified).

**Overall assessment:** The production fix itself is sound — the early-return
defect was removed, missing host auth rows are merged via `INSERT OR IGNORE` into
the existing sandbox DB inside a transaction, existing sandbox rows win
(`OR IGNORE` on the `credential` PK), only `AUTH_TABLES` are written, the source
is opened with `mode=ro&immutable=1`, and schema drift is handled via the shared
column set (with value reordering by source column position). The new-DB path is
unchanged.

## Acceptance criteria

| # | Criterion | Status | Location / evidence |
|---|---|---|---|
| 1 | Provider-independent fix; provider configured in opencode must not influence Vibe | PASS | `bin/vibe_sandbox.py:446-476, 479-570` (generic over all host auth rows/providers); tests use neutral provider id `other-provider` (`tests/unit/test_sandbox.py:1280-1284`); no test invokes openrouter/real model. |
| 2 | Missing host credentials merged into existing sandbox DB | PASS | Removed early return (old ~515-520, now gone); `_apply_auth_rows` now merges. Red run failed before fix; green focused run `SandboxCredentialsTest` = 8 tests OK. |
| 3 | Existing sandbox rows not overwritten (incl. no-overwrite semantics) | PASS | `INSERT OR IGNORE` keeps existing sandbox row; merge regression test asserts `("opencode-go", "sandbox-token")` preserved (`tests/unit/test_sandbox.py:1294-1302`). AK2 byte-identical check green. |
| 4 | Sessions / kv / messages untouched | PASS | Assertions in AK1/AK3 and new merge test (`tests/unit/test_sandbox.py:1259-1276, 1303-1314`). |
| 5 | Transaction / rollback on failure | PASS (implementation) / NOT VERIFIED (evidence) | `bin/vibe_sandbox.py:538-545` retains `BEGIN`/`commit`/`rollback`; no test forces a mid-merge failure to prove rollback. Coverage gap, pre-existing in kind. |
| 6 | New-DB path unchanged | PASS | Diff shows new-DB branch (`bin/vibe_sandbox.py:548-565`) untouched. |
| 7 | Docs match code (AP1 / sandbox / GH-155 record) | PARTIAL | AP1 + security-sandbox text updated correctly; module docstring stale (finding 1); GH-155 delivery record partly inaccurate (finding 2). |

## Findings

### Required fix (Should fix / Medium — blocks PASS)

1. **Stale module docstring contradicts the fixed behavior — `bin/vibe_sandbox.py:27-29`**
   - The change removed the "early return when the sandbox DB already has credential
     rows / only fill when `credential` is empty" contract, but the module docstring
     (lines ~22-31) was **not** part of the diff and still reads:
     "Hat die Sandbox-DB schon Zugangsdaten, bleibt sie unberührt; ist ``credential``
     leer, werden nur die Zugangszeilen nachgezogen."
   - Consequence: documented behavior diverges from implementation; future
     maintainers/agents could re-introduce the early return; doc-contract surfaces
     are inconsistent.
   - Recommended correction: update the docstring bullet to state that on every start
     missing host auth rows are merged via `INSERT OR IGNORE` while existing sandbox
     rows keep their values.
   - Severity: **Medium** (meaningful defect in the changed surface; unfixed).

### Minor findings (should be corrected)

2. **Inaccurate red-run evidence for schema-drift branch — `docs/features/GH-155.md:51-53`**
   - Claim: "the pre-fix implementation raises `table credential has no column named source_only` and the merge is swallowed, so the host row never arrives."
   - Analysis: with the pre-fix code, the drift-test fixture gives the target DB an
     existing `credential` row, so the pre-fix early return fired and `_apply_auth_rows`
     was never reached — no SQLite error would have been raised and nothing was
     "swallowed". The red failure would have been the plain assertion failure.
   - Consequence: delivery-record verification evidence is technically wrong and could
     mislead subsequent red/green investigations.
   - Recommended correction: correct the note (early return short-circuited the merge).

3. **Minor doc wording inconsistency — `docs/features/AP1.md:103-108`**
   - "Sitzungs- und Nachrichtentabellen bleiben in der Kopie leer" is strictly true for
     newly created DBs; for existing DBs sessions are preserved (AK2/AK3). The
     Upgrade section clarifies this, so impact is low, but the Security section wording
     is now contextually inconsistent.

### Suggestions / minor improvements (optional)

4. **Missing idempotence regression test** — merge run twice should not duplicate rows.
   Current coverage relies on PK + `INSERT OR IGNORE`; no dedicated second-run test.
5. **`INSERT OR IGNORE` swallows non-PK constraint violations** (e.g. NOT NULL) silently;
   acceptable for this design, but worth noting.

## Non-issues / verified positives

- Merge semantics: no overwrite (existing sandbox values win), no duplicates (PK +
  `OR IGNORE`), transaction with rollback retained for existing-DB path
  (`bin/vibe_sandbox.py:538-545`), source opened read-only
  (`bin/vibe_sandbox.py:499-501` `file:...?mode=ro&immutable=1`).
- Change set scope: exactly the ticket-related files; no scope creep detected.
- No real-provider/openrouter tests added (ticket requirement honored; neutral ids used).
- Manifest entry added for GH-155 with updated `bytes`/`sha256` for `bin/vibe_sandbox.py`
  (`docs/import-manifest.json` ~1968-1970).

## Verification limits

- I did not rerun the suite; I relied on the supplied check outputs (red, green focused
  `SandboxCredentialsTest`, `verify.sh quick` / `package` / `full` all exit 0 with
  baseline-accepted failures only).
- Shell tool access was intermittently denied during the review; therefore the local
  `sha256sum` re-check and a fresh focused test run were not performed by me.

## Finding counts by severity

- Critical: 0
- High: 0
- Medium / Should fix: 1 (module docstring staleness — unfixed)
- Minor: 2 (red-run evidence inaccuracy; AP1 wording)
- Suggestions: 2 (idempotence test; OR IGNORE nuance)

## Verdict

Required fixes remain in the delivered change set (module docstring must be aligned
with the new merge behavior; red-run evidence in the delivery record should be
corrected). Because a Medium-severity unfixed finding remains, the change set does
not pass this independent review as delivered.

Verdict: CHANGES REQUIRED
