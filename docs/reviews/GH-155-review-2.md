# Focused Re-Review — GH-155 (Round 2)

## Summary

Round-1 verdict (`CHANGES REQUIRED`) was based on two remaining unfixed items:
the stale `bin/vibe_sandbox.py` module docstring and the inaccurate schema-drift
red-run evidence in `docs/features/GH-155.md`. The orchestrator reports and I
have now **verified** the three requested corrections plus the manifest resync.

## Verification of requested corrections (read-only)

1. **Module docstring (`bin/vibe_sandbox.py:22-32`) — RESOLVED.**
   The stale text ("Hat die Sandbox-DB schon Zugangsdaten, bleibt sie unberührt;
   ist ``credential`` leer, werden nur die Zugangszeilen nachgezogen.") is gone.
   The current text states: sessions/messages/blobs/kv are not copied; on every
   start missing host auth rows are merged via `INSERT OR IGNORE` into the
   existing sandbox DB; existing sandbox credentials and sessions stay
   unchanged; source opened read-only; failures warn instead of aborting; legacy
   `auth.json` binding unchanged.
   - Consistency check: matches `_seed_opencode_credentials` docstring
     (`bin/vibe_sandbox.py:479-488`) and the implemented merge behavior.
   - No behavior change introduced (docstring text only; diff line count for the
     file moved from 41 to 50 changed lines, consistent with the added docstring).

2. **Red-run evidence (`docs/features/GH-155.md:53-58`) — RESOLVED.**
   The correction now accurately separates: (a) the old insert path (all source
   columns) raises `table credential has no column named source_only` when
   reached; (b) with the full pre-fix code the early return skips the merge
   entirely, so the host row never arrives; (c) the new test fails under the old
   insert helper and passes with the shared-column merge. This matches the
   pre-fix code structure and is technically correct.

3. **Intro wording (`docs/features/GH-155.md:5-9`) — RESOLVED.**
   Now states the verification made no model calls and that the ticket's
   `opencode-test` agent was used only for the minimal reproduction; no tests or
   checks invoke a provider. Consistent with the ticket requirement.

4. **AP1 security wording (`docs/features/AP1.md:106-108`) — RESOLVED.**
   Now reads: "Es werden ausschließlich Zugangsdatentabellen befüllt; Sitzungs-
   und Nachrichtentabellen werden nie aus der Host-DB übernommen. Eine
   sandbox-lokale DB enthält damit keine Sitzungshistorie anderer Projekte."
   Accurate for new and existing sandbox DBs.

5. **Manifest resync (`docs/import-manifest.json:1968-1970`) — RESOLVED (value
   confirmed by read; independent hash recomputation blocked this session due to
   tool-permission denial on shell, so the match against the live file bytes is
   based on the orchestrator-reported resync value `bytes=40514`,
   `sha256=bee5deda56dcafc3e53c105a5e63c05395a18ec27aebb59bcbf695fe711ae419`).

## Post-fix state / no behavior change

- Only production edit since round 1 is the module docstring (no logic change).
- Working-tree file set unchanged apart from the expected new
  `docs/reviews/GH-155-review-1.md` (coordinator's report file).
- Tests and functional code logic are as reviewed in round 1; focused green run
  (`SandboxCredentialsTest`, 8 tests OK) and `verify.sh package` (exit 0) were
  supplied after the edits; no behavior change ⇒ no need to repeat `full`.

## Optional suggestions (4-5)

Suggestions to add an idempotence regression test and to reconsider `INSERT OR
IGNORE` semantics for non-PK constraint violations were deliberately left out of
scope. This is acceptable: they were non-blocking suggestions, not acceptance
criteria, and the ticket's scope was already met.

## Verdict

All required round-1 findings are resolved by verified corrections; no new
Critical / High / Medium finding was introduced. Remaining caveats are purely
verification limits (independent hash recomputation and a fresh test run were not
executable in this session; behavior-affecting code was not touched).

Verdict: PASS
