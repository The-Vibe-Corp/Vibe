# Review round 2 — GH-370

## Outcome and revision

Independent review of the GH-370 working-tree changes in the assigned worktree
(`/home/nutzer/vibe-workspace/_logs/worktrees/vibe-GH-370-5fo0l7h6`, branch
`feature/m0p/gh-370`, start commit `469b114`, all package changes uncommitted).
I compared every changed production, test and documentation file against the
pristine baseline copy next to the worktree
(`.../vibe-GH-370-5fo0l7h6-baseline`). No code, test, config or Git state was
modified by this review.

This session had no shell/execution tool, so I could not run commands myself;
my checks are static (full file comparison and code reading). The command
results quoted below are the orchestrator-supplied evidence, marked as such.

## Scope

Production files: `src/vibe/vibe_projects.py`, `src/vibe/vibe_sandbox.py`,
`src/vibe/vibe_web.py`, `src/vibe/vibe_settings.py`,
`bin/web/nova-project.js`, `bin/web/nova-project-core.js`,
`bin/web/nova-settings-base.js`, `bin/web/nova-core-base.js`,
`bin/web/nova.css`, `bin/web/i18n-de-2.js`, `bin/web/i18n-en-2.js`,
`bin/web/nova-settings-mcp.js`.

Tests: `tests/unit/test_setup_security.py`, `tests/unit/test_run_control.py`,
`tests/unit/test_settings_storage.py`, `tests/browser/test_project_ui.py`,
`tests/browser/test_settings_ui.py`.

Docs/evidence: `docs/features/GH-370.md`, `docs/features/current/security-sandbox.md`,
`docs/handbuch.md`, `docs/import-manifest.json`, `docs/reviews/GH-370-review-1.md`.

## Round-1 findings (F1–F3)

- **F1 (dead i18n/help entries) — fixed.** `bin/web/nova-settings-base.js:45-54`
  no longer contains the `sandbox` help entry, and the strings
  "Sandbox-Optionen für Projekte anzeigen." are gone from
  `bin/web/i18n-de-2.js`, `bin/web/i18n-en-2.js` and
  `bin/web/nova-settings-mcp.js` (a repo-wide grep finds them only in the old
  review record). The remaining `Sandbox*` dictionary entries are used by the
  sandbox section (`bin/web/nova-project-detail.js:61`).
- **F2 (double `remove()`) — fixed.** `closeDialog()` in
  `bin/web/nova-project-core.js:393-396` now only calls `dialog.close()` (with
  `remove()` as fallback when `close` is unavailable); the single removal path
  is the `close` listener at `bin/web/nova-project-core.js:416`. ESC, cancel and
  success all share it.
- **F3 (initial focus) — fixed.** The dialog gets `tabindex: '-1'`
  (`bin/web/nova-project-core.js:388-389`) and is focused after `showModal()`
  (`bin/web/nova-project-core.js:418-420`). The new browser test asserts
  `document.activeElement === dialog` and that it is *not* the primary disable
  button (`tests/browser/test_project_ui.py:852-879`).

## Contract check (D1–D3)

**D1 — setup waiver inheritance: implemented and documented correctly.**
`apply_sandbox_default` (`src/vibe/vibe_projects.py:303-344`) decides in the
required order: stored `sandbox_default is False` → `SANDBOX=off`
(line 325); otherwise stored `sandbox_consent` and
`vibe_sandbox.platform_state()["available"] is False` → `SANDBOX=off`
(lines 328-329); otherwise no write (lines 332-333). Demo paths and missing
`project.env` are still skipped (lines 319-320, 334-336), an already disabled
project is not rewritten (lines 341-342), and `True` is returned only after an
actual write (line 344). `platform_state()` returns a real boolean `available`
(`src/vibe/vibe_sandbox.py:703-709`), so the strict `is False` check is sound.
The platform condition (do not silently override `sandbox_default=true` on a
sandbox-capable platform) is documented in the function docstring, in
`docs/features/GH-370.md:87-92` and in
`docs/features/current/security-sandbox.md:85-91`, and user-facing in
`docs/handbuch.md:175`. The write hook still runs in `vibe init`/`vibe new`
(`src/vibe/vibe_cli.py:1118`, `1183`) and clone adoption
(`src/vibe/vibe_git.py:230`, `246`), i.e. on the same paths as GH-337.

**D2 — run preflight error contract: implemented.**
- Single prefix source: `SANDBOX_NOT_STARTABLE_PREFIX` and
  `is_not_startable_message` in `src/vibe/vibe_sandbox.py:959-969`;
  `check()` builds its message from the constant (line 1037). No other Python
  location hardcodes the prefix.
- `_post_run` maps a failed preflight to `error.code: "sandbox_not_startable"`
  with the unchanged message (`src/vibe/vibe_web.py:3345-3370`); the existing
  envelope sends HTTP 400 for `ok:false` (`src/vibe/vibe_web.py:1840`), and the
  `extra` error replaces the generic `rejected` code (line 1839). The run
  preflight exits with exactly `check()["message"]`
  (`src/vibe/vibe_cli.py:642-646`), and `capture` returns the `SystemExit`
  text unchanged (`src/vibe/vibe_services.py:82-89`), so the UI sees the prefix
  unchanged.
- Frontend: the run action uses `api('/api/run', …)` and opens the dialog on
  that code, keeping the old toast/render behavior for other failures
  (`bin/web/nova-project.js:62-79`). The dialog shows the server message, has
  the exact primary button, posts `{name, action: "off"}` to `/api/sandbox`,
  closes, toasts and re-renders on success, and offers cancel/ESC
  (`bin/web/nova-project-core.js:382-422`). `POST /api/sandbox` with
  `action:"off"` needs no feature flag (`src/vibe/vibe_web.py:3243-3272`).
  Styles: `bin/web/nova.css:3950-3978`.

**D3 — `sandbox` feature key fully removed.**
`FEATURE_IDS` (`src/vibe/vibe_settings.py:47-56`), `SETTINGS_FEATURE_IDS`
(`bin/web/nova-core-base.js:331-332`), the function group list and help map
(`bin/web/nova-settings-base.js:39-54`) and the remaining i18n/help strings are
clean. `nvpSandboxSection` is rendered unconditionally in the placeholder and
the final panel (`bin/web/nova-project.js:233`, `588`); a repo-wide grep finds
no `NV.feature('sandbox')`, `data-nv-feature='sandbox'` or `features.sandbox`
outside the new negative test assertion
(`tests/browser/test_settings_ui.py:1030-1033`). Stored `"sandbox"` entries in
old settings files are ignored by `_effective_features`
(`src/vibe/vibe_settings.py:189-195`) and by `normalizeFeatures`
(`bin/web/nova-core-base.js:354-361`); keeping unknown keys in the file is the
documented forward-compatibility policy (`src/vibe/vibe_settings.py:230-234`),
not a leftover.

## Acceptance criteria

- **AK 1 (new project starts without bwrap after the waiver):** satisfied.
  Consent plus unavailable platform writes `SANDBOX=off`; a project with
  `SANDBOX=off` is reported as disabled by `vibe_sandbox.status`
  (`src/vibe/vibe_sandbox.py:719-726`) and the run preflight skips the sandbox
  check (`src/vibe/vibe_cli.py:642-646`), so the run starts without further
  configuration.
- **AK 2 (one-click disable from the error dialog):** satisfied. The dialog
  path is wired end to end and is exercised by a real browser test that lets
  `/api/sandbox` hit the test server and verifies `SANDBOX=off` in the project
  file, the dialog removal and the re-rendered section
  (`tests/browser/test_project_ui.py:915-968`).
- **AK 3 (no feature switch needed):** satisfied via D3.

## Test changes

No existing test was removed or weakened. Counts: `test_project_ui.py` 96 → 97
tests, `test_run_control.py` 85 → 86, `test_settings_ui.py` unchanged in count,
and all five pre-existing `ApplySandboxDefaultTest` cases are byte-identical
(`tests/unit/test_setup_security.py:390-438` vs baseline `370-418`).

- `tests/unit/test_setup_security.py:440-514` adds one case per D1 branch:
  consent+unavailable writes off, consent+available keeps the template, no
  consent+unavailable keeps it, missing `project.env` is not created and the
  demo stays untouched. Platform behavior is mocked explicitly
  (`install_platform`, lines 370-385) instead of relying on the host.
- `tests/unit/test_run_control.py:4426-4470` asserts HTTP 400, `ok:false`,
  the prefix-bearing unchanged message, `error.code == sandbox_not_startable`
  and that no run was started. The unstartable sandbox is produced
  deterministically with a missing `SANDBOX_TOOLS` entry, so the result does not
  depend on the host's `bwrap`.
- `tests/browser/test_project_ui.py:155-161`: `sandbox` moved from
  `HIDDEN_SECTIONS` to `VISIBLE_SECTIONS`; the section is now positively
  asserted (`:1215-1219`), not just no longer asserted absent.
- `tests/browser/test_settings_ui.py:48-52` removes `sandbox` from
  `FEATURE_IDS`/`PROJECT_FEATURES`, and lines 1030-1033 and 1077-1088 add the
  explicit negative toggle assertion plus a positive always-rendered sandbox
  section assertion with a control.
- `tests/unit/test_settings_storage.py:53-56` updates `EXPECTED_FEATURES`; the
  changed feature payload at line 180 keeps an equivalent true/false pair.

## Regression risks

- **GH-337 `sandbox_default` behavior:** preserved; a stored `False` still
  wins (line 325) and the existing tests for it are unchanged and pass.
- **`SANDBOX=true` on a capable platform:** not overwritten by the consent
  branch (`test_setup_consent_keeps_template_sandbox_when_sandbox_is_available`).
- **Run-start toast/render semantics:** success and generic failures keep
  toast+render; only the sandbox failure replaces the toast with the dialog
  (`bin/web/nova-project.js:64-78`). No test relied on the old error toast.
- **Settings feature contract:** backend and frontend lists stay in sync (8
  ids), and the group/help maps still cover every id
  (`bin/web/nova-settings-base.js:39-54`).
- **i18n completeness:** all new `tr()` literals are in the local
  `VIBE_I18N.extend` blocks (`bin/web/nova-project.js:650-653` and
  `753-756`); `Abbrechen` exists globally (`bin/web/i18n-en-1.js:34`,
  `bin/web/i18n-de-1.js:33`).

## Documentation and manifest

`docs/features/GH-370.md` records outcome, changes, verification and
limitations. `docs/features/current/security-sandbox.md:85-106` documents the
new waiver rule, the removed toggle and the dialog contract;
`docs/handbuch.md:175` and `181` describe it for users.
`docs/import-manifest.json:2-24` has a GH-370 work-package entry listing all
changed program files, the F1 files and the docs, with a rationale. The
orchestrator-supplied `python3 scripts/check-import-manifest.py` run reports
`OK: 137 Dateien`, and the final `bash scripts/verify.sh quick` reports exit 0
(manifest, Python/Bash/JSON syntax, secret scan).

## Minor observations (optional, not blocking)

- The demo read-only lock does not cover the Sandbox section's
  `sandbox-toggle`/`sandbox-check` buttons, which are now always visible in the
  demo project's settings (`NV_DEMO_WRITE_SELECTORS` in
  `bin/web/nova-demo.js:71-109`). The server still refuses demo writes
  (`src/vibe/vibe_web.py:3245-3246`), so nothing is written; the buttons merely
  toast a refusal instead of being disabled and explained. This gap pre-existed
  whenever the feature was enabled, so it is not introduced by this change, but
  it is now unconditional.
- `docs/features/GH-370.md` does not record the final `verify.sh quick`
  result; the gate evidence is supplied by the orchestrator.
- `is_not_startable_message` has no direct unit test with a negative case;
  it is covered indirectly through `test_run_control`.

## Gaps

- I could not execute any command in this review session (no shell tool), so I
  did not rerun the unit, browser or manifest checks. The supplied results are
  quoted as evidence: 50 unit tests OK, browser subset 12 run with 2 failures
  reproduced identically on the baseline (header height; mobile-only priority
  strip), manifest OK, quick gate exit 0.
- The F33 demo/settings browser suites were not part of the supplied browser
  run; code reading found no assertion there that depends on the sandbox
  section being hidden (the F33 fixture never enables `sandbox`, and no F33
  test references it), so I see no regression risk, but it is not execution-verified.

Verdict: PASS
