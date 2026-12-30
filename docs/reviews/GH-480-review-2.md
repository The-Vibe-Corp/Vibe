## Follow-up Review — GH-480 (round 2, after M1 fix)

**Scope of this round:** verification of blocker M1's fix and the delta since round 1. I inspected the current state of `src/vibe/vibe_git.py` (adoption handler), the new test `CheckoutTokenTest.test_adopt_project_env_failure_with_token_cleans_target_and_stored_token`, the updated docs, and the refreshed manifest. Manifest hashes confirm that `vibe_github.py`, `vibe_web.py`, `nova-home.js`, both i18n files, `test_web_routes.py`, and the browser test are byte-identical to what I reviewed in round 1; only `vibe_git.py`, `test_project_management.py`, the two docs, and `docs/import-manifest.json` changed. All check results marked "supplied" come from the tester's handoff; I did not rerun tests myself.

### M1 resolution — verified

- **Fix is in place and correctly scoped** (`src/vibe/vibe_git.py:232–246`): the adoption handler now catches `(OSError, ValueError, vibe_storage.StorageError)`, removes the target, deletes the stored project token, clears the project map, masks the supplied token out of the message, and re-raises a clear `ValueError("Übernahme fehlgeschlagen, Zielordner entfernt: " + str(error))` that retains the original cause text. The comment documents why `ValueError` is included (the wrapped `_adopt_project_env`/`_remap_project_agents` failures).
- **No over-broad degradation.** The try block covers only `_adopt_checked_out_project`, the slug `set_env_values` link, and `set_head_default` (which returns a bool, never raises). Any `ValueError` caught here necessarily originates from adoption-internal work while the project is half-configured, the target is always a freshly created folder (pre-existing targets are rejected earlier via `lexists`), and the underlying cause text is preserved in the re-raised message — so the catch cannot silently swallow a distinct failure mode or destroy pre-existing data. Programming errors (`TypeError`, `AttributeError`, etc.) still propagate uncaught, as before.
- **Discriminating regression test.** The new test drives `apply_sandbox_default` (called inside `_adopt_project_env`, whose `OSError` is converted to `ValueError` by `_adopt_checked_out_project`'s inner handler) so the exception can only reach cleanup via the newly added `ValueError` branch — it fails on the round-1 code and passes with the fix (red-first claim supplied and consistent with the test's construction). Assertions cover: token absent from the message, target folder removed, `read_project_token` empty, no registered project. The earlier `copy_tree`→`OSError` adoption test and the clone-failure/save-failure tests remain unchanged.
- **Docs now accurate.** `docs/features/current/github.md` and `docs/features/GH-480.md` no longer overstate "all follow-up Git calls": they now say the token is used for the clone, stored encrypted, and that follow-up calls resolve it through the existing credential chain where an environment `GITHUB_TOKEN`/`GH_TOKEN` still takes precedence (round-1 S1 resolved). The cleanup claim now matches the implementation including the `ValueError` path.
- **Defensive comment added** at `vibe_git.py:212–214` for the clone-failure `delete_project_token` call (round-1 S2 addressed).
- **Manifest refreshed** for the changed `vibe_git.py` (new bytes/hash, 13803 / `e918d5…`); `check-import-manifest.py` OK (supplied).

### Evidence after fix (supplied, consistent with the change)

Focused runs green: new test + `CheckoutTokenTest`/`CloneApiTokenTest`/`test_web_routes.CloneApiTokenTest` 11 OK; token store/precedence/routing 18 OK; `tests.unit.test_project_management` 109 OK (108 + 1 new, plausible); `tests.unit.test_web_routes` 51 OK; AP22 browser token test OK; `verify.sh quick` exit 0 (142 manifest files, syntax, secret scan). Not rerunning `verify.sh full` is proportionate: the fix touches one `except` tuple plus tests/docs/manifest, none of the 9 previously failing modules is in the touched production code, and round 1 established those failures as pre-existing via baseline reproduction. No baseline file was changed.

### Findings

- Blocker M1: **resolved.**
- Round-1 suggestions S1 (docs wording) and S2 (defensive comment): **resolved**; S2 was optional and is now documented in code.
- New findings: none. I specifically re-checked masking in the new path (`str(error)` from the wrapped adoption errors cannot contain the token; `mask_token` is applied anyway) and the no-token behavior (the `ValueError` branch addition does not alter any no-token flow; the adoption handler previously also caught `OSError`/`StorageError` with identical cleanup).

All acceptance criteria from round 1 remain supported, and the previously unmet adoption-failure cleanup criterion is now implemented and tested.

Verdict: PASS
