# Review round 1 — GH-370 (code janitor)

## Outcome and revision

Reviewed the GH-370 working-tree changes in the assigned worktree
(/home/nutzer/vibe-workspace/_logs/worktrees/vibe-GH-370-5fo0l7h6, branch
feature/m0p/gh-370, base commit 469b114). Analysis only; no code, test,
config, lockfile or Git state was modified. Only the review record was
written. Revision: working tree of 469b114 plus the unstaged package
changes.

## Scope

In-scope production files, with rationale:

- `src/vibe/vibe_projects.py` — `apply_sandbox_default`: new projects
  inherit the setup waiver (`sandbox_consent`) while the platform has no
  available sandbox.
- `src/vibe/vibe_sandbox.py` — `SANDBOX_NOT_STARTABLE_PREFIX` and
  `is_not_startable_message` as the single source of the preflight prefix;
  `check()` builds its message from the constant.
- `src/vibe/vibe_web.py` — `_post_run` maps a failed sandbox preflight to
  HTTP 400 with `error.code: "sandbox_not_startable"`.
- `src/vibe/vibe_settings.py` — `sandbox` removed from `FEATURE_IDS`.
- `bin/web/nova-core-base.js` — `sandbox` removed from `SETTINGS_FEATURE_IDS`.
- `bin/web/nova-settings-base.js` — `sandbox` removed from the feature
  group list and the help map.
- `bin/web/nova-project.js` — run start switched from the `nvpPost` chain
  to the `api()` chain with the `sandbox_not_startable` dialog path;
  the sandbox project section is rendered without the feature gate;
  i18n entries for the new dialog strings.
- `bin/web/nova-project-core.js` — `nvpOpenSandboxErrorDialog` added and
  exported (export bridge updated).
- `bin/web/nova.css` — `.nv-dialog` styles for the new `<dialog>`.

Scope expansions (triggers from the review brief, no further repository
scan): dead remnants of the removed `sandbox` feature key (i18n
dictionaries, settings help translation map), and the dialog
close/focus semantics of `nvpOpenSandboxErrorDialog` versus the old
`nvpPost` chain semantics of the run start button.

## Prioritized findings

F1 (required cleanup): dead i18n/help entries of the removed `sandbox`
feature key.

- Evidence: `sandbox` is gone from `FEATURE_IDS`
  (`src/vibe/vibe_settings.py`), from `SETTINGS_FEATURE_IDS`
  (`bin/web/nova-core-base.js`) and from `NV_SETTINGS_FEATURE_GROUPS` /
  `NV_SETTINGS_FEATURE_HELP` (`bin/web/nova-settings-base.js`);
  `fillFeatures` only iterates the group ids and looks up the help map.
  The strings survive only here: `bin/web/i18n-de-2.js:331`,
  `bin/web/i18n-en-2.js:274`, `bin/web/nova-settings-mcp.js:507`
  ("Sandbox-Optionen für Projekte anzeigen." / "Show sandbox options for
  projects."). No `tr()` call uses them.
- Impact: dead translation data for a removed feature toggle and help.
- Action: remove the three entries; `bin/web/i18n-de-2.js`,
  `bin/web/i18n-en-2.js` and `bin/web/nova-settings-mcp.js` are tracked
  in `docs/import-manifest.json`, so refresh the manifest (size/SHA-256)
  for those files; `python3 scripts/check-import-manifest.py` must stay OK.

F2 (required cleanup): the dialog `remove()` is called twice.

- Evidence: `bin/web/nova-project-core.js:393-396` (`closeDialog()`
  removes the dialog) and `bin/web/nova-project-core.js:416` (the
  `close` event listener also removes it). Cancel and the
  disable-success path go through closeDialog(); ESC only triggers
  the close listener. On the cancel and disable-success paths
  `remove()` therefore runs twice (the second call is a no-op
  because the node is already detached).
- Impact: redundant removal path; only one of the two should exist.
- Action: drop the explicit `dialog.remove()` in `closeDialog()` (keep
  the `close` listener) or vice versa; then re-check the dialog browser
  test.

F3 (probable, accessibility): initial focus of the modal dialog.

- Evidence: the dialog's first focusable descendant is the primary
  button "Sandbox für dieses Projekt deaktivieren" (DOM order: h3, p,
  actions with disable then cancel); `nvpOpenSandboxErrorDialog` has no
  focus management (no `tabindex="-1"` on the `<dialog>`, no
  `.focus()` call). With `showModal()` the browser focuses the first
  focusable element.
- Confidence: probable (browser default). Would confirm: open the
  dialog in a browser and check `document.activeElement`.
- Impact: keyboard users land on the primary action instead of a
  neutral control.
- Action: deliberately focus the dialog container (e.g.
  `tabindex="-1"`) or the cancel button; needs a browser check.

## Checks

- `python3 scripts/check-import-manifest.py` → OK: 137 Dateien stimmen mit docs/import-manifest.json überein.
- `python3 -m py_compile` über alle geänderten Python-Dateien (src/vibe/vibe_projects.py, src/vibe/vibe_sandbox.py, src/vibe/vibe_web.py, src/vibe/vibe_settings.py, tests/unit/test_run_control.py, tests/unit/test_settings_storage.py, tests/unit/test_setup_security.py, tests/browser/test_project_ui.py, tests/browser/test_settings_ui.py) → exit 0.
- `python3 -m unittest tests.unit.test_setup_security.ApplySandboxDefaultTest tests.unit.test_run_control.WebRunApiTest tests.unit.test_settings_storage tests.unit.test_i18n_coverage -v` → Ran 50 tests, OK.
- `node --check bin/web/nova-project.js bin/web/nova-project-core.js bin/web/nova-core-base.js bin/web/nova-settings-base.js` → OK (extra syntax check; no node-based test runner was authorized).

## Gaps

- Browser tests (dialog and settings UI tests) were not run in this
  review; no browser run was requested/authorized.
- The focus behavior (F3) is not verified by a browser; confirmed by
  code reading only.

## Discarded candidates

- Stale token + failed run request: the old `nvpPost` catch toasted
  even when the token was stale; the new `api()`-chain catch skips
  the toast when stale. Discarded: the new behavior is self-consistent
  (the `.then` path already skips toast/render for stale tokens) and
  avoids toast noise for an abandoned view.
- `sandbox` in the glossary (`NV_GLOSSARY_TERMS`/`NV_GLOSSARY`):
  discarded; contractual, `tests/unit/test_glossary_i18n.py` pins
  exactly the 16 glossary keys including `sandbox`.
- localStorage mirror (`nv-features`): a stored `sandbox` entry is
  dropped by `normalizeFeatures` (filtering to known ids); not a
  leftover.

## Documentation reference

`docs/features/GH-370.md` (outcome), `docs/features/current/security-sandbox.md`
(updated behavior), `docs/import-manifest.json` (verified; must be
refreshed if the F1 files are edited).

## Verdict

Verdict: CHANGES REQUIRED
