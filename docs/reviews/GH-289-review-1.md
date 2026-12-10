# Review report — GH-289 (ON-1 Erststart-Assistent)

## Summary

The complete supplied change set (new and modified files against start commit
`23d991f`) was inspected. The implementation satisfies all acceptance criteria;
verification is supported by the supplied green check output. No Critical, High
or Medium findings remain. Five optional, non-blocking suggestions are listed.

**Finding counts:** Critical 0 · High 0 · Medium 0 · Minor/Optional 5

## Acceptance criteria

| Criterion | Status | Location / evidence |
|---|---|---|
| Six-step state computation, server-side persistence, checksum vs. foreign edits, no secrets in `setup.json` | PASS | `src/vibe/vibe_setup.py:24-33,64-176,322-425`; stores only `state/updated/opencode_version/seen/schema/checksum`. Domain evidence: `tests/unit/test_setup.py:143-238,241-329,383-420` (33 OK incl. i18n/coverage, supplied). |
| `first_run`/`seen` logic; redirect only once | PASS | `src/vibe/vibe_setup.py:405-417,440-492`; `bin/web/nova-home.js:44-52`. Evidence: `tests/unit/test_setup.py:331-381`; `tests/browser/test_setup_ui.py:346-374` (`test_00_fresh_install_redirects_to_setup_only_once`). |
| API contract: token on GET+POST, 400 `unknown_step`/`unknown_action`, 409 conflict, side-effect-free GET, Host/Origin/CSRF | PASS | `src/vibe/vibe_web.py:1341,1396,1574-1604,1608-1654,1946-1949,2183-2206`; routes are non-public, dispatcher enforces guard; `_get_setup` only reads. Evidence: `tests/unit/test_setup.py:521-573` (403/400/state shape); `ConflictTest:303-316` verifies `progress_conflict` (mapped to 409 at `vibe_web.py:2198`). |
| Frontend: tablist roving tabindex/Arrows/Home/End/visible focus, 390 px, open+visibilitychange sync without loop, run button, Home progress card, dismiss preserved | PASS | `bin/web/nova-setup.js:141-349`; `bin/web/nova.css:2700-2765`; `bin/web/nova-home.js:156-206`; `bin/web/nova-core-shell.js:28,129-135`; `bin/web/index.html:29,79`. Evidence: `tests/browser/test_setup_ui.py:375-478,480-509,542-595` (24 OK with `test_home_ui`, supplied); dismiss test `tests/browser/test_home_ui.py:323-346` unchanged. `history.replaceState` avoids hashchange re-render loops; `loading`/`NV.stale` guards prevent races. |
| i18n DE/EN completeness and identical placeholders | PASS | `bin/web/nova-setup.js:353-464`; `tests/unit/test_setup_i18n.py:107-201`; general coverage `tests/unit/test_i18n_coverage.py` (static scan of all web JS). Supplied: 33 tests OK. |
| Test quality (behaviour over implementation; no weakened assertions) | PASS | Probes injected per step in `test_setup.py`; stable `data-nv-*` selectors and state codes in `test_setup_ui.py`; fixture changes in `test_setup_vibe.py:92,105` and `test_install_lifecycle.py:83,96` only add the two new installed files. |
| Scope/hygiene, manifest, documentation (repo + Trillium) | PASS | `docs/import-manifest.json:2709-2723` records GH-289 and all 8 changed program files have hash entries (`:2778,2808,2823,2893,2903,2928,3123,3168`). Docs: `docs/features/GH-289.md`, `docs/features/current/ui-shell.md:29-55`, `docs/handbuch.md:90-102`, `docs/baseline.md:255-256`. Personal home path removed from `docs/reviews/GH-277-review-1.md` (baseline line 20 contained an absolute user home path). Trillium note `8KTAMBSLuWMg` exists with German scope and how-to. |

## Findings

**Required fixes:** None.

**Optional suggestions (non-blocking):**

- **Minor** — `src/vibe/vibe_web.py:2198` — The 409 mapping for `progress_conflict` has no API-level test; only the domain `SetupError.code` is asserted (`tests/unit/test_setup.py:303-316`). Suggest one API case that tampers with `setup.json` and asserts HTTP 409 plus unchanged file bytes.
- **Minor** — `bin/web/nova-setup.js:343-349` — The `visibilitychange` re-sync branch has no direct browser case; the acceptance criterion's "next open" branch is covered, "return to tab" is not. Suggest dispatching a visibility change with a changed environment and asserting step 2 flips to `done`.
- **Minor** — `bin/web/nova-setup.js:285-290,317-322` — `payload.conflict` is never read. A foreign-modified progress file is silently ignored after the 409→GET fallback, with no visible explanation or reset prompt. Suggest a conflict banner pointing to "Zurücksetzen".
- **Minor** — `bin/web/nova-setup.js:391,445` — `'{{count}} Projekt(e) gefunden.'` / `'{{count}} project(s) found.'` use slash plurals instead of true singular/plural keys, unlike the progress text (`:85-93`) and ticket i18n rule 5.
- **Minor** — `bin/web/nova-setup.js:329-334` — The enabled "Run starten" button navigates to `#/` instead of starting a run. This is documented as delegated to the project assistant and not an explicit ticket criterion; noted only for expectation management.

## Reviewed change set and limits

- Reviewed revision: branch `feature/m0p/gh-289`, start commit `23d991f`,
  reconstructed from the supplied file list plus the scratch baseline
  `vibe-GH-289-zncutiu3-baseline`.
- Shell/Git commands were denied for this read-only reviewer, so `git status`/
  `git diff` could not be executed; the supplied change-set list was taken as
  authoritative and spot-checked file-by-file against the baseline.
  `__pycache__` artifacts present in the worktree were treated as untracked test
  residue, not part of the change set.
- No tests were re-run. All check results are supplied evidence: 33 unit/i18n
  tests OK, 24 browser tests OK, `verify.sh quick` Exit 0, `verify.sh full`
  Exit 0 / `BASELINE-OK` (3559 tests, 100/107 modules, 7 known baseline
  failures). Manifest hashes were not independently recomputed; the full
  verification result is relied upon for that.

Verdict: PASS
