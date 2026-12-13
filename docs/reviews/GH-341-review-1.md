# Review Report — GH-341 (first project / first workpackage → finish step)

**Scope reviewed:** Full uncommitted change set vs start commit `74abb91` on `feature/korbat/gh-341` (worktree `vibe-GH-341-u6uj_c93`): 17 modified files plus new `docs/features/GH-341.md`, exactly matching the orchestrator's list. `git status --short` shows nothing else. All diffs inspected: `src/vibe/vibe_setup.py`, `bin/web/nova-setup.js`, `bin/web/nova.css`, four unit/browser test modules plus `test_setup_ui.py`/`test_guides_ui.py`/`test_setup_security_ui.py`, five docs, manifest, two regenerated screenshots. All check outputs below are **supplied** by the tester/coder; I ran no tests myself (read-only brief).

**Material evidence gaps:** none blocking. I verified code and tests by inspection only; screenshot PNG content is accepted on the strength of the supplied screenshot run (2 OK).

## Satisfied criteria (grouped by shared evidence)

**Backend step contract and finish derivation** (`src/vibe/vibe_setup.py`)
- Five-step contract `systemcheck, opencode, security, workspace, finish` (lines 35–38), `finish` probe (438–448), derivation in `_render_state` (555–567): `done`/`finish_ready` only when all four required steps are done/skipped; stored skip stays skipped; non-open injected states preserved. `_probe_ids` (462–467) keeps `project` as internal probe for `first_run` (572, unchanged semantics vs `74abb91`) and honors an injected `package` probe; production never passes probes (checked `vibe_web.py` `_post_setup`).
- Honest removal handling: `update()` rejects `project`/`package` with `unknown_step` (607–610), mirrored by `vibe_web.py:2577`; old progress entries are dropped by `_valid_steps` without checksum conflict (old checksum still validates), documented as limitation in `docs/features/GH-341.md`.
- Unit evidence (supplied): `FinishStepTest` (derivation, open/waiting/error stays open, stored skip, unknown_step), `SetupApiTest` (5 steps/total, API rejects removed steps, finish skip persists), `FirstRunTest` (first_run true/false), `SchemaOneMigrationTest` updated to assert the removed step is dropped with known steps intact — the test change is honest, not weakened. Red-run evidence supplied before implementation.

**Finish UI, gating, relocated forms/guide** (`bin/web/nova-setup.js`, `bin/web/nova.css`)
- `renderFinishPanel` (3755–3797): four option buttons with stable `data-nv-finish-*` hooks, project form + project guide inside `[data-nv-first-project]` (3407/3258–3263), package form `[data-nv-first-package]` only with an own project, else localized hint; exactly one footer. `createProject`, guide save/skip, and `savePackage` all stay on `finish` (3426–3468, 3324–3345, 3636–3690); legacy hashes `#/setup/project|package` fall back to finish (786–790) — verified by browser test.
- Work-package gating: `disabled` + `title`/`aria-label` without an own project (3762–3769), own-project check excludes the read-only demo project via `NV.demo.isProject` (3724–3739); form drafts hoisted to module scope so language switches keep values.
- Browser evidence (supplied): renamed `test_new_project_enables_the_workpackage_option_on_finish` (disabled → enabled around project creation), five-tabs keyboard test asserting order and "Finish" label, `FinishProjectOptionUITest`/`PackageStepUITest` re-based on finish (invalid-name no-request, guide save writes SPEC.md and stays, package template/save creates one open ticket, new project stays selected for package form), legacy-hash test, mid-flow language switch, 390 px overflow for all panels. The removed project/package step tests are obsolete contract cases, not silent deletions.

**Four option buttons each trigger their own detailed tutorial** (`nova-setup.js` 593–805)
- `NV_TUTORIAL_TOPICS` defines per-topic stations; project → `#/home`, package → `#/project/<name>/work`, agents → `#/agents`, team → `#/teams` with real targets that exist (`nova-home.js:275`, `nova-project-list.js:347`, `nova-project.js:104` via `data-nv-action`, `nova-agents.js:200/204/318/334`, `nova-settings-teams.js:76/78`). Overlay lives in `body` (survives re-render), station progression with disabled `Weiter` on the last station, `nv-tutorial-focus` highlight with polling and timeout, close removes focus class; `vibe:langchange` rebuilds texts; package tutorial refuses to start without a project and sends nothing.
- Browser evidence (supplied): `FinishTutorialUITest` walks every topic end-to-end — route, topic marker, station counter, visible targets, clean close with zero POSTs (WRITE_ENDPOINTS incl. `/api/chat`), no run log — plus 390 px overflow with the overlay open, and fixed DE/EN labels.

**i18n, docs, manifest**
- `test_finish_step_and_option_labels_are_bilingual` covers the four labels (accepting the documented "First work package" spelling), gating hint, station texts registered in both `VIBE_I18N` blocks; `finish_ready` message resolved through the code→template map (329, 55).
- `docs/handbuch.md`, `docs/features/current/ui-shell.md`, `docs/features/README.md`, `docs/features/GH-341.md` consistently describe five steps, the four options, gating, demo exclusion, and the limitations. `docs/import-manifest.json` has a dated GH-341 entry with updated sizes/SHA-256 for the three program files (docs are not hash-tracked); the supplied `verify.sh package` run (exit 0, 134 manifest files) validates integrity. Screenshots regenerated by `test_setup_screenshot` (2 OK).

## Full-gate assessment (exit 7)

The authorized `verify.sh full` returned exit 7 (`failed_modules=2`) on two modules untouched by this change set: `test_output_view_api` (pagination race, reproduced on the unchanged baseline copy 2/3, then 80/80 — matching the required "same signature on an unchanged reference state" standard in `docs/verification-baselines.md`) and `test_pause_after_package` (ENOTEMPTY under parallel load, 16/16 twice in isolation and in four concurrent copies). Neither failure involves GH-341 code or tests; both signatures are documented in `docs/known-issues.md` with explicit instruction not to baseline flaky unit tests, and GH-343 already accepted the same two classes on a failing full gate. Focused reruns of all GH-341-relevant modules are green, and the two defects found by the first full run (obsolete security expectation, ruff format) were fixed. **Acceptable; not a blocker.** Residual risk: the package may report exit 7 on other gates until the flakes are made deterministic — correctly recorded as known issue, no baseline entry added.

## Findings

**Critical / High / Medium:** none.

**Minor (suggestions, non-blocking):**
1. The demo-project exclusion of the work-package option (`nova-setup.js:3724–3739`) is implemented and documented but has no direct test: the setup browser suites never have the demo project present. A case in `test_demo_ui.py` or the on4 suite booting with only `demo-vibe` and asserting the package option stays disabled would pin the documented decision. The main gating criterion (project existence) is already covered both directions.
2. The tutorial overlay's `vibe:langchange` rebuild (`nova-setup.js` ~795–805) is untested; only the form-value survival is covered by `test_language_switch_midflow_keeps_entered_values`. An assertion while a tutorial is open would verify the documented "rebuilds its texts" claim.
3. Legacy hashes `#/setup/project|package` render `finish` but leave the stale URL hash instead of rewriting to `#/setup/finish`; cosmetic only (the legacy-hash test checks rendering, which is sufficient).

All acceptance criteria and documented decisions are implemented with adequate supplied verification evidence; test changes strengthen rather than weaken coverage.

Verdict: PASS
