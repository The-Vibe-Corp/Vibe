# Review — GH-313 (OpenCode 2.x installation)

Round 1, reviewed against starting commit `2379269` on `feature/m0p/gh-313`.

Reviewer: the orchestrating agent performed an adversarial re-review of its
own package. No reviewer subagent and no second model are available in this
session, so the review is not independent; every acceptance item below was
re-derived from the ticket, the baseline copy and executed commands rather
than from the author's intent.

## Summary

The package fixes the reported defect at its source: the setup installed the
npm package `opencode-ai`, whose `latest` tag is the old 1.x line (1.19.6).
The npm registry publishes the 2.x CLI as `@opencode/cli` (latest 2.5.1), and
every install surface now uses that package. No version gate was introduced,
consistent with GH-224. The change is small, fully covered by updated tests
and documented in feature, user and compatibility docs.

**Finding counts:** Critical 0 · High 0 · Medium 0 · Minor 2.

## Acceptance check

| # | Requirement | Result | Evidence |
|---|---|---|---|
| 1 | The setup installs the latest 2.x OpenCode, not 1.19.6 | PASS | `npm view opencode-ai version` → `1.19.6`; `npm view @opencode/cli version` → `2.5.1`. Scratch `npm install -g @opencode/cli --prefix <tmp>` → `opencode v2.5.1`. All install surfaces changed: `src/vibe/vibe_harness.py:53` (`setup_plan`/`install`), `src/vibe/vibe_cli.py:2354` (doctor remediation), `src/vibe/vibe_setup_opencode.py:640`, `scripts/setup-vibe.py:148,255,488`. |
| 2 | Prerequisite text no longer demands the old package | PASS | `bin/web/nova-setup.js:1750,3135,3410`; `README.md:89`; `docs/OPENCODE.md:10`; `docs/INSTALLATION.md:89`; `docs/handbuch.md:126,144,155`. `grep opencode-ai` over code/tests is empty except historical records. |
| 3 | No behavior change beyond the install source | PASS | Only package-name literals changed in production code (diff: 1 line each in three modules, 3 lines in `scripts/setup-vibe.py`). Probe, state machine, consent, argv-only execution and error handling untouched. |
| 4 | No reintroduction of version targeting (GH-224) | PASS | No version comparison added; `docs/compatibility.md` states the installed version stays diagnostic. |
| 5 | Tests derive from the ticket and pin the new contract | PASS | Red phase before the fix: 9 failures across `test_harness`, `test_setup_vibe`, `test_setup_opencode`, `test_setup_i18n`, each pinning `opencode-ai`. Green phase after: same modules 260 tests with only the pre-existing error in item M2. `tests.browser.test_setup_security_ui` (11 tests, Chromium) OK. |
| 6 | Package checks on the final state | PASS | `bash scripts/verify.sh quick` exit 0 (manifest 133 files, syntax 227 Python/8 Bash/13 JSON, no secrets); `package` exit 0; `full` exit 0 with `BASELINE-OK` (3932 tests, 4 known baseline modules, none from GH-313). |
| 7 | Import manifest updated and justified | PASS | New `aenderungen` entry GH-313 plus refreshed size/SHA-256 for the five scoped files; `check-import-manifest.py` → OK, 133 files. |
| 8 | No secrets or personal data in the change set | PASS | `check-no-secrets.py` OK; diff contains only package names and documentation. |

## Minor observations (non-blocking)

- **M1 — Existing 1.x installs are not replaced automatically.** The setup
  treats any installed `opencode` as present, so a user who already has
  1.19.6 keeps it until they upgrade manually. Automating that would require
  a major-version check, which GH-224 deliberately removed. The package
  documents and verifies the manual path (`npm uninstall -g opencode-ai`
  then `npm install -g @opencode/cli`; scratch check: 1.19.6 → 2.5.1) in
  `docs/OPENCODE.md` and records the limit in `docs/features/GH-313.md`.
  Follow-up ticket material if a guided upgrade is wanted.
- **M2 — Pre-existing order-dependent test error.**
  `DefaultApplyModelTest.test_select_model_creates_coder_writable_and_reviewer_readonly`
  errors when run together with other modules (state leakage) and passes in
  isolation. It exists in the package start state, is unrelated to this
  change, and is not among the baseline's failed modules. Not fixed here to
  keep the package scope narrow.

## Recheck after documentation-only edits

`docs/compatibility.md`, `docs/OPENCODE.md` and `docs/features/GH-313.md`
changed after the `full` run; they are outside the manifest scopes and do not
affect code or tests. The final `quick` run before the commit re-validated
the final state.

Verdict: PASS
