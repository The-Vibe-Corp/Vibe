# Independent Review — GH-294 (ON-6 Begriffshilfe und verständliche Fehlermeldungen)

## Summary

The work package delivers the 15-term glossary with full DE/EN coverage, keyboard/touch-accessible tooltips with `aria-describedby`, stable error-class keys, and the required i18n/placeholder plumbing. The core design is sound and the supplied test evidence is consistent with the code for those areas.

Five required-fix findings (all Medium) and five optional suggestions were reported. No Critical/High defect. Because Medium findings remained, the package was not ready for handoff.

Finding counts: Critical 0 · High 0 · Medium 5 · Minor/suggestions 5.

## Change set reviewed

Reviewed from starting commit `ec6c499` using direct file reads/grep (shell/git were denied in the review role, so it could not independently execute `git status`/`git diff` or rerun `verify.sh`). Inspected: the two new web modules (`nova-glossary.js`, `nova-errors.js`), all four new test files, `docs/GLOSSARY.md`, `docs/features/GH-294.md`, `docs/handbuch.md`, `docs/import-manifest.json` (GH-294 entry), and every integration point found by grep: `nova-widgets.js`, `nova-core-shell.js`, `nova-project.js`, `nova-project-actions.js`, `nova-setup.js`, `nova-evals.js`, `nova-agents.js`, `nova-settings-mcp.js`, `nova-settings-teams.js`, `index.html`, `nova.css`, plus backend `vibe_runs.py`, `vibe_tmux.py`, `vibe_runner.py`, `vibe_services.py`, `vibe_web.py`, `vibe_packages.py`, `scripts/setup-vibe.py`, and modified tests (`test_runner_package_phases.py`, `test_setup_vibe.py`, `test_install_lifecycle.py`).

## Acceptance criteria

| # | Criterion | Status | Evidence |
|---|---|---|---|
| 1 | All 15 glossary terms DE + EN, plain language | PASS | `bin/web/nova-glossary.js:14-54` (15 keys/labels/defs), `:63-169` (DE identity + EN translations); `tests/unit/test_glossary_i18n.py:178-293`; browser `test_glossary_errors_ui.py:435-463` checks all 15 labels and sample definitions in both languages. |
| 2 | Tooltips keyboard-reachable, `aria-describedby` linked | PASS | `nova-widgets.js:1039-1086` (`tabindex=0`, unique `nv-term-<n>` id, `role=tooltip`, Enter/Space/Escape); CSS `nova.css:3327-3377`; browser `:301-397` asserts tabindex, unique tooltip id, role, focus/hover/Escape/tap. |
| 3 | Every error class leads in one click to the right step | PASS (assertion weak — suggestion S1) | `nova-errors.js:15-52,174-225`; `nova-core-shell.js:418-426`, `nova-project.js:141-155`, `nova-project-actions.js:707-724`, `nova-setup.js:1200-1213`; browser `:527-563`. Code targets are correct; the test assertion is permissive. |
| 4 | No new error classes beyond existing ones | PASS | `nova-errors.js:11-13` (six codes); `vibe_runs.py:81`. The sixth UI code `opencode_version` maps ON-2 state B (`nova-setup.js:1203-1210`) and is explicitly listed in the ticket error table; runner records only `auth/quota/network/other/signal` (`vibe_runner.py:1029,4478`). |
| 5 | DE/EN via i18n, stable keys, consistent placeholders, long DE text wraps at 390×844 | NOT VERIFIED (partial) | i18n/keys/placeholders: `nova-errors.js:242-317`, `test_error_i18n.py:234-274`, `test_error_i18n.py:191-203`. Wrapping CSS exists (`nova.css:3415,3425`), but no 390×844 test for error cards — finding F4. |
| 6 | Raw provider errors original in detail area, no tokens/headers | NOT VERIFIED | Sanitizer `nova-errors.js:70-87`; only a synthetic card is tested (browser `:565-593`). No production path supplies raw text — finding F2; sanitizer coverage incomplete — finding F5. |
| 7 | Security: no credentials in repo/logs/messages; external links `_blank` + `rel` | PARTIAL | No new credentials or external links in the change set; browser test composes its sample at runtime (`test_glossary_errors_ui.py:572-576`). Credential-in-message guarantee weakened by F5. `docs/import-manifest.json:2799-2824` contains the GH-294 entry. |

## Required fixes

**F1 (Medium) — Stale `error_class` produces error cards on successful runs.**
`src/vibe/vibe_runner.py:4478` sets `summary.error_class` for *any* non-zero agent attempt that is classified as retryable; nothing ever clears it (only assignment in the file). All final `register_finish` calls pass it unconditionally, including the success path (`vibe_runner.py:4716-4722`, and `:4593-4732`). A run that recovered from a transient `network`/`other` error therefore ends with `state="finished"` **and** `error_class="network"`. Consumers gate only on the class, not on state: `bin/web/nova-project.js:141-155` and `bin/web/nova-project-actions.js:707-724`. Consequence: the dashboard hero and ticket detail show a false "connection failed"/"unexpected error" card with a retry/restart action for a successful run. The backend test `test_error_keys_backend.py:264-300` even enforces that every final finish passes the class, so this is not caught. Correct by clearing `summary.error_class` when an attempt/package succeeds (or passing a class only for `failed`/`blocked`/`ended` outcomes), and/or gating the UI on `state`/`running`; note `/api/run-state` currently omits `state` (`vibe_web.py:1813-1821`), so gating requires adding it or using the existing `vibe_tmux.run_state` state.

**F2 (Medium) — "Originalmeldung" detail area and copy button have no real data path for run errors.**
`nova-errors.js:206-224` always renders the "Bereinigtes Protokoll kopieren" button for `other`, but renders the detail block only when sanitized text is non-empty. Both real call sites pass only `note` (`nova-project.js:150-154`, `nova-project-actions.js:720-724`); in the runner `note` is set only by `external_end` (`vibe_runner.py:1027`), and the final finish calls pass no note. Consequence: for real `other` runs the copy button copies an empty string yet toasts "Protokoll kopiert" (`nova-errors.js:210-213`), and no raw provider text is ever displayed — the acceptance criterion "raw provider errors stay in a detail area" is demonstrated only by a synthetic injected card (`test_glossary_errors_ui.py:565-593`). Correct by feeding the real sanitized log tail from the runner/API into `errorCard` (e.g. via `run.note`/`log_tail`), or by hiding/disabling the copy button and detail area when there is no content, plus a regression test along the real data path.

**F3 (Medium) — Claimed German Trillium page does not exist.**
`docs/features/GH-294.md:115` stated a German Trillium page "GH-294 — Begriffshilfe und verständliche Fehlermeldungen" was created, as required by `AGENTS.md`. Read-only Trillium searches for `GH-294`, `Begriffshilfe`, `ON-6`, and `Glossar` returned no such note (other GH-290…GH-293 feature pages exist). Consequence: required documentation target unmet and the delivery record inaccurate. Correct by creating and verifying the German page describing the realized scope and how-to (term tooltips, glossary route, error cards/actions), or by correcting the delivery record.

**F4 (Medium) — 390×844 German wrapping claim is not exercised.**
`tests/browser/test_glossary_errors_ui.py:185-187` creates every test context at 1400×900; the only 390×844 context is inside the tooltip tap test (`:399-433`), which checks horizontal overflow for the tooltip only. All error-card tests (`:466-703`) run at 1400×900. `docs/features/GH-294.md:100-103` nevertheless claimed "13 tests OK … including 390 × 844 touch emulation … all six error cards". Consequence: the ticket's layout criterion ("long German texts wrap at 390×844") is unverified for error cards; the CSS (`nova.css:3415,3425`, `overflow-wrap: anywhere`, `flex-wrap`) appears correct but is untested. Correct by adding a 390×844 DE case that asserts no horizontal scroll and wrapping of the long German hints/buttons, or by correcting the verification record.

**F5 (Medium) — Sanitizer misses common credential formats.**
`nova-errors.js:70-83` redacts `Bearer`, `sk-*`, and several header/query forms, but not e.g. `ghp_/gho_/github_pat_` tokens, AWS `AKIA…`, Google `AIza…`, `x-goog-api-key:`, or `x-access-token:`. Consequence: such values would appear verbatim in the "Originalmeldung" area and in the copied log, violating the SPEC rule that tokens never appear in messages. Correct by broadening the patterns to a conservative deny-list of known secret prefixes and generic secret header names, and extending the sanitization test beyond the single `Bearer sk-…` sample.

## Scope decisions assessed (not findings)

- **Sixth UI code `opencode_version`:** justified — the ticket error table includes "OpenCode-Version unlesbar" (ON-2 state B), and the runner never records it. Documented at `docs/features/GH-294.md:76-78`.
- **Latest-run attribution in ticket detail:** the card is explicitly titled "Letzter Lauf" (`nova-project-actions.js:719`) because no ticket–run link exists; reasonable mitigation of a real ambiguity.
- **Glossary route without nav item:** justified — the ticket requires the "Mehr im Glossar" link, not a nav entry, and F34's five-item nav is preserved (`index.html:21-25`; route at `nova-core-shell.js:30`).
- **`opencode_version` condition includes `versionCode === ''`:** acceptable fallback inside the already-established ON-2 state B (`nova-setup.js:1193-1210`).

## Optional suggestions

- **S1:** Browser `:527-563` accepts `retried or "/output" in hash or log_open` for `network`/`other`/`signal`; tighten this to the intended route per class (output for network/other, work for signal) so a wrong destination cannot pass.
- **S2:** The ticket specifies signal action as "Hinweis auf Neustart" (a hint), but `nova-errors.js:141-147,197` auto-starts a run via `api('/api/run')`. Consider navigating to the work view with a restart hint instead of performing an implicit mutating action, or document why the stronger action was chosen.
- **S3:** `docs/features/GH-294.md:46-47` says `GET /api/run-state` exposes `state` and `exit_code`; it only forwards `running`, `pause_after`, `error_class`, `error_detail`, `note` (`vibe_web.py:1813-1821`). `state`/`exit_code` come from `vibe_tmux.run_state` (`vibe_tmux.py:229,236`). Correct the wording.
- **S4:** `role="alert"` on every error card (`nova-errors.js:183`) can cause duplicate screen-reader announcements when hero and ticket-detail cards coexist; consider `role="status"` for non-urgent surfaces.
- **S5:** `nvErrorCopy` toasts "Protokoll kopiert" even on clipboard failure (`nova-errors.js:149-171,212`); surface failure instead.

## Verification limits

Shell/git execution was denied in the review role, so it could not run `git status --short`, `git diff ec6c499`, or `bash scripts/verify.sh`. It reviewed the supplied file list plus every integration point discoverable by grep, but could not certify that no other files changed relative to `ec6c499`. Supplied check outputs (`quick` exit 0; `full` exit 0 / `BASELINE-OK` with 8 baseline-failed modules; browser 13 OK; 63 focused unit OK) were treated as claims, corroborated by reading code and tests, not independently rerun. Trillium was searched read-only; no writes were performed.

Verdict: CHANGES REQUIRED
