# Review Report — GH-375 "Optional checks must not be counted as problems"

Worktree `vibe-GH-375-v2bb33ku`, branch `feature/m0p/gh-375`, package start `469b114`. The reviewer compared the changed files against the package-start baseline copy (`...-baseline`) file by file. The review session had no shell, so gates, test suites and manifest hashes rest on the supplied run evidence; structure, logic and consistency were verified by reading.

## 1. Required/optional split — correct

- `bin/web/nova-setup.js:2886-2895` (`renderSystemcheckPanel`): the attention count now filters `String(row.group || '') === 'required'`, `optionalHint` is set for failing optional rows, and `data-nv-systemcheck-summary` is `attention` only when a required row fails (`ready` for optional-only). This is the only producer of that attribute (grep over `bin/web`).
- `bin/web/nova-setup.js:421-428` (`nvDoctorSummary`): optional-only failures select `Alles Wichtige ist bereit`; no optional failure keeps `Alles bereit`.
- `bin/web/nova-setup.js:478-511` (`nvDoctorRow`): failing optional rows get mark `i` instead of `!`, a visible `Hinweis` tag (`:488`), the `nv-systemcheck-hint-row` class, and keep hint/remediation plus `data-nv-ok` `true`/`false` (`:511`). The `data-nv-ok` value domain and `data-nv-doctor-key` are unchanged, so existing selectors still match.
- `bin/web/nova.css:3259,3261`: warn colour for the hint mark and the tag; the more specific hint-row selector overrides the error colour at `:3258` (specificity 4 vs 3 class-level).
- `bin/web/nova-evals.js:894-903`: the environment view uses `HINW` for failing optional entries, keeps the warn pill and hint line; DE/EN entries at `:1046-1049` and `:1105-1108`.
- `src/vibe/vibe_cli.py:2604-2619`: `cmd_doctor` iterates `doctor_entries()`; failing optional entries print yellow `HINW` (with hint if present), required failures stay red `FEHL`, OK entries unchanged. `doctor_checks()` is kept (`:2485-2487`) and is only used by tests now; its tuple contract makes the iteration equivalent.
- Backend was already consistent and is untouched: `src/vibe/vibe_setup.py:250-252` and `src/vibe/vibe_web.py:2153-2156` count `required` only, `src/vibe/vibe_guides.py:464-474` passes only missing required keys to the package guide. No other consumer of `doctor_entries()`/`doctor_checks()` exists under `src/`.

## 2. Acceptance criteria / tests

- AC1 (missing optional → no attention): pinned in `tests/browser/test_setup_security_ui.py:563-619` (summary text DE/EN, `data-nv-systemcheck-summary="ready"`, no `!`, hint tag, remediation kept), in `tests/unit/test_setup_systemcheck.py:1212-1259` (`HINW java`, no `FEHL`), and in `tests/browser/test_activity_ui.py:2778-2843` (evals pill `HINW`, no `FEHL`, `data-nv-ok` present).
- AC2 (missing required → still attention): `test_setup_security_ui.py:621-677` (summary `attention`, count 1 although two rows fail) and the CLI test's git line (`FEHL`, no `HINW`).
- The updated existing expectation `tests/browser/test_setup_security_ui.py:521-523` (3 → 2) is justified: `_grouped_rows` has three failures, two required (`git`, `opencode_version`) and one optional (`android`).
- The tests would fail on the old behaviour (optional-only case would show `1 Punkt…` and `!`; the required case would count 2), so they genuinely pin the ACs.

## 3. CLI behaviour change

`vibe doctor` still exits 0 in both paths; `--json` output (`vibe_cli.py:2589-2591`) and `doctor_fresh()`'s JSON parsing are untouched. No script, docs or test parses the text `FEHL`/`HINW` markers; the only `FEHL` consumers in `bin/web` are the evals view itself and the unrelated project-status connection text. Nothing else depends on `FEHL` for optional entries.

## 4. i18n

Both new strings are registered in the setup extend block in EN and DE (`nova-setup.js:4791-4792`, `5187-5188`), and the parity/placeholder checks in `tests/unit/test_setup_i18n.py:201-355` apply to them. Evals has `HINW` in both dictionaries.

## 5. Docs and manifest

- `docs/handbuch.md:167` describes the split counting and hint rendering accurately.
- `docs/import-manifest.json:3318-3334` adds a GH-375 work-package entry whose file list matches the change set (4 program files, GH-375.md, handbuch, the manifest itself, 3 test files) and whose text matches the code. The four `files` entries exist (`:3432-3436`, `:3512-3516`, `:3522-3526`, `:3592-3596`) and their sizes/hashes differ from the baseline in plausible increments (+134, +732, +253, +273 bytes). Exact byte/hash equality could not be recomputed in the read-only session; `verify.sh quick` (which runs `check-import-manifest.py`) was reported green.

## 6. Minor, non-blocking observations

1. `docs/features/GH-375.md:44-45` records `EnvironmentTest - OK (2 tests)`, but the class now contains three tests (the new one is `test_activity_ui.py:2778`); the supplied evidence says 3 OK. — Fixed by the coordinator after this review (wording only).
2. `docs/features/GH-291.md:46-49` still says the summary counts *failed rows*; after this change only required rows count. It is a historical ticket record superseded by `GH-375.md` but now contradicts the delivered behaviour. — Left untouched (another ticket's evidence must not be overwritten).
3. The new assertions on `data-nv-ok` only check the domain (`true`/`false`) rather than pinning `false` for a failing optional row (`test_setup_security_ui.py:602-605`, `test_activity_ui.py:2839-2842`); the `Hinweis` tag text is also not pinned, because the regex `\b(hinweis|optional|i)\b` already matches the `i` mark. This matches the existing test style but leaves a small mutation gap.
4. Adding `'Hinweis': 'Hint'` to the setup dictionary overrides the global EN translation `Hinweis → Note` for the whole frontend (setup loads after evals, `index.html:87,90`). The evaluations hint prefix in EN becomes "Hint:" instead of "Note:". Cosmetic, no test depends on it. — Accepted as non-blocking.

## 7. Residual

The reported failure `FreshDoctorSubprocessTest.test_tool_from_login_profile_installed_after_start_is_seen_fresh` is consistent with the host having `opencode` under `~/.local/bin`: the harness entry is resolved independently of `PATH` (documented in `docs/known-issues.md:139-161`), so the test precondition fails. `doctor_entries()` is untouched by this package; it is not a regression and not covered by `tests/verify-baseline.json`.

No blocker found: the required/optional split is implemented consistently in all doctor consumers, the ACs are pinned by tests, and the docs/manifest are consistent apart from the minor items above.

Verdict: PASS
