# Review Report — GH-377: Assistant cards and forms follow the step state

Reviewer: independent code review agent (read-only), round 1.
Basis: `feature/m0p/gh-377`, starting commit `469b114`, uncommitted change set
(9 modified tracked files, 2 new files: `docs/features/GH-377.md`,
`tests/browser/test_setup_completion_ui.py`).

## Summary

The complete uncommitted change set against `HEAD` (`469b114`) was inspected:
9 modified tracked files plus 2 new untracked files (`docs/features/GH-377.md`,
`tests/browser/test_setup_completion_ui.py`). All ticket requirements are
implemented and backed by browser assertions that exercise the intended
behavior, including the end-to-end acceptance flow. No security, data,
operational, or behavioral defect was found. No required fix remains.

Finding counts: **Critical 0 · High 0 · Medium 0 · Minor 1 (suggestion only)**.

## Acceptance criteria

| # | Criterion (ticket "Soll" / AK) | Status | Implementation evidence | Verification evidence |
|---|---|---|---|---|
| 1 | Card state follows step status; no large waiting card after "Continue later", reload, or key save when the step is green | **PASS** | `bin/web/nova-setup.js:1090` `markProviderGuideDone`; `:1108–1113` `guideRefreshActions`; `:1123–1128` `refreshGuidesAfterOpenCodeChange`; `:1209–1240` `guideCompactSection` and the `done`/`waiting`/`skipped` early returns in `guideSection`; removal of the old inline waiting block at `:1320`; refresh trigger at `:2635–2638`; calls at `:2698` and `:2719`; compact styling `bin/web/nova.css:3580–3586` | `tests/browser/test_guides_ui.py:37–90` (`guide_settled_done`, `visible_big_guide_parts`), `:699` skip/reload/resume case, `:752` `test_done_after_waiting_shows_no_waiting_banner_or_instructions`, `:991`; `tests/browser/test_setup_completion_ui.py:85–93` (`assert_no_large_waiting_card`) and `:129–168`, `:260` |
| 2 | After "Create vault key" a confirmation appears with no unsolicited switch | **PASS** | `bin/web/nova-setup.js:2706–2713` persistent `opencodeFeedback` "Tresorschlüssel angelegt." plus toast; `create_vault_key` in `guideRefreshActions` at `:1111` reloads guides; vault gate disappears via the existing sync path | `tests/browser/test_setup_ui.py:1856–1920` `test_create_vault_key_confirms_in_panel_without_leaving_the_step`: asserts panel text (not only toast), gate count 0, `aria-selected == "true"`, URL `#/setup/opencode`, save re-enabled, and confirmation/gate state survive a 6.5 s poll |
| 3 | Finished steps show only the result | **PASS** | `bin/web/nova-setup.js:1221–1230` compact `done` card with `nv-guide-result`; `:2791–2798` `renderVibeAgentPanel` configured early return; removal of disabled form controls at `:2807–2851` | `tests/browser/test_setup_completion_ui.py:169–191` (status `done`, 0 visible vibe-agent controls); `tests/browser/test_setup_vibe_agent_ui.py:188–259` `test_created_vibe_agent_shows_only_the_result_without_the_form` including reopen; `tests/browser/test_guides_ui.py:618–671` |
| 4 | Forms are cleared or locked after success | **PASS** | `bin/web/nova-setup.js:4227–4250` package fields/template/save disabled when `packageResult` exists; `:4281–4287` template/save guards; `:4312`, `:4330` handler guards; `:4368–4373` draft/errors cleared on success; vibe-agent configured early return at `:2791` | `tests/browser/test_setup_on4_ui.py:886–945` project form cleared/replaced; `:1125–1205` `test_package_form_is_cleared_or_locked_after_success_no_duplicate` (exactly one open ticket, fields disabled or empty, save disabled/gone, re-trigger creates no second ticket); `tests/browser/test_setup_completion_ui.py:245–258` (one ticket, stable id, one project) |
| 5 | Acceptance: one browser test runs setup through the work package with no leftover waiting cards and no duplicate creation | **PASS** | `tests/browser/test_setup_completion_ui.py:112–263` `test_completed_setup_has_no_waiting_cards_or_duplicates`, isolated `SetupUIBase` instance with stubbed `secret-tool` (`:44–64`), inherited unrelated cases disabled (`:23–29`) | Assertions at `:141–153` (vault confirmation, gate gone, no step switch), `:159–167` (state F, step `done`), `:182–191` (vibe agent once, result only), `:233–243` (exactly one ticket with title and `open`), `:247–258` (re-click creates no duplicate; one project), `:260–263` (no waiting card, `vibe_agent` `done`, no page errors). Supplied check output records this as part of `Ran 18 tests ... OK`. |
| Support | Concurrent progress writes must not overwrite a card/step action | **PASS (implementation), see suggestion** | `src/vibe/vibe_setup.py:711–749`: reloads latest progress before writing, preserves `cards`, reapplies the current action's step/version/seen/consent; conflict still raises `progress_conflict` (`:717–722`) | Existing unit coverage for skip/sync/seen and `progress_conflict` in `tests/unit/test_setup.py:234–325`, `:498–510`; no dedicated case isolating the second load (see suggestion) |

Documentation and manifest: `docs/features/GH-377.md` records outcome,
behavior, verification, and limitations; `docs/features/current/ui-shell.md:108–121`
updates the living feature doc; `docs/import-manifest.json` adds the `GH-377`
work-package entry and refreshes hashes/byte counts for all touched files
covered by the manifest.

## Findings

### Required fixes

None.

### Optional suggestions (non-blocking)

1. **Minor — add a focused regression test for the concurrent progress reload.**
   `src/vibe/vibe_setup.py:711–749` introduces a second `load_progress` so a
   card write landing during a `skip`/`sync` is not overwritten. No test
   currently isolates that window; the existing unit cases cover skip/sync/seen
   and conflict but not preservation of a card written between the two loads. A
   small unit test that injects a card change before the second load would lock
   in the guarantee. This does not affect any ticket criterion.

## Verification limits

- This review is read-only: no tests or `scripts/verify.sh` were executed.
  Check results quoted above (`Ran 18 tests ... OK`, `Ran 170 tests ... OK`,
  `bash scripts/verify.sh quick` exit 0 with 137 manifest files) are supplied
  claims recorded in `docs/features/GH-377.md:46–60`, not independently
  reproduced here.
- The feature record notes that broader legacy `tests.browser.test_setup_ui`
  classes still fail in this isolated environment and that the unchanged
  baseline reproduces the same failures; the GH-377 browser cases pass.
- Reviewed change set: working tree of `vibe-GH-377-ujddq80e` versus
  `HEAD` = `469b114` — modified: `bin/web/nova-setup.js`, `bin/web/nova.css`,
  `src/vibe/vibe_setup.py`, `docs/features/current/ui-shell.md`,
  `docs/import-manifest.json`, `tests/browser/test_guides_ui.py`,
  `tests/browser/test_setup_on4_ui.py`, `tests/browser/test_setup_ui.py`,
  `tests/browser/test_setup_vibe_agent_ui.py`; new: `docs/features/GH-377.md`,
  `tests/browser/test_setup_completion_ui.py`. The complete diff of all eleven
  files was inspected.

Verdict: PASS
