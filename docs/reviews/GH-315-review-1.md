# GH-315 Review

**Ticket:** GH-315 — *Missing provider variety in onboarding*
**Branch:** `feature/m0p/gh-315`
**Starting commit:** `1a167e2`
**Rounds:** 2 (independent review, then focused re-review after fixes)

## Round 1 (independent review) — CHANGES REQUIRED

The reviewer inspected the complete uncommitted change set in the worktree
(including the new `src/vibe/vibe_providers.py`) against `SPEC.md`, `AGENTS.md`
and the ticket. Verdict: CHANGES REQUIRED with one required fix.

**Required fix (Major/Medium): cache-provided `doc` URL rendered without scheme
validation.** `_entry_from_cache` took `doc` from the untrusted local
`models.json` cache verbatim, `_catalog_view` copied it unchanged, and
`bin/web/nova-setup.js` set it as `href`. A crafted `javascript:`/`data:` value
in the cache could become a clickable link in the dashboard origin; the
handbook claimed links came only from an allowlist. Recommended: accept only
`https://` targets (mirroring the guide-link guard), guard again in the
frontend, add a negative test, and correct the handbook sentence.

**Optional suggestions (non-blocking):** cap the cache read size (S1),
`aria-live` announcement for the explorer filter (S2), remove an unused i18n
key (S3).

## Round 2 (focused re-review after fixes) — PASS

Finding 1 is **fully resolved**. Defense is applied at all three layers (cache
projection, cache-entry extraction, embedded merge), the frontend re-checks the
scheme, negative tests cover both the backend response and the rendered DOM in
DE/EN, and the handbook now states the two link policies accurately. No new
problems were introduced. No Critical/High/Medium findings remain.

| Aspect | Status | Evidence |
|---|---|---|
| Backend doc validation | PASS | `vibe_providers.py` `SAFE_DOC_RE = ^https://` (IGNORECASE), `_safe_doc()` applied in cache projection, cache-entry extraction and embedded merge. Non-https cache docs become `""`. |
| Size cap | PASS | `MAX_CACHE_BYTES = 32 MiB`; `os.stat().st_size` checked before parsing and the read is bounded to `MAX_CACHE_BYTES + 1` bytes; oversized files fall through to the embedded catalog silently. |
| Frontend guard | PASS | `nova-setup.js` renders `[data-nv-opencode-provider-doc]` only when the doc matches `/^https:\/\//i`. |
| Negative unit test | PASS | `ProviderCatalogTest.test_catalog_drops_non_https_doc_from_the_cache`: `evil-provider` with `javascript:` doc becomes `""`, `anthropic` https doc preserved, `"javascript:"` absent from the whole response JSON. |
| Negative browser test | PASS | `ProviderCatalogUITest`: `evil-provider` is visible but has zero doc links; `anthropic` keeps its https link, in DE and EN. |
| Handbook claim | PASS | `docs/handbuch.md` distinguishes the transition-card allowlist from the explorer's https-only catalog links (lines 107 and 114). |
| No regression | PASS | Embedded https fallback still fills empty/rejected cache docs; cache projection stores only validated values; no new I/O, secrets, network or process calls. |

**Optional (non-blocking):** the 32 MiB cap has no dedicated automated test; its
fallback path is covered by the unreadable-cache case. S2 (`aria-live`) and S3
(unused i18n key) are deliberately deferred.

**Verification supplied to the reviewer:** `quick` exit 0 (134 manifest files);
focused unit 325 OK, focused browser 21 OK; `full` exit 0 `BASELINE-OK`
(`VERIFY_RESULT: mode=full tests=3971 failed_modules=4 baseline_ok=1
env=head_of_vibe`, four committed baseline modules).

## Post-review quality pass

A code-janitor pass then cleaned the GH-315 delta without behavior changes
(duplicate name/label assignment, source-order of the search field, duplicated
doc-target guard, cache pruning on invalid/missing/oversized files, bounded read
at `MAX_CACHE_BYTES + 1`). Focused re-verification after that pass: 286 unit
tests and 21 browser tests OK, `quick` exit 0, `full` exit 0 `BASELINE-OK`
(3971 tests).

Verdict: PASS
