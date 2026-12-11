# GH-324 review 2 — focused re-review after the fixes

**Ticket:** GH-324 — Fehlende Teambeteiligung
**Branch:** `feature/m0p/gh-324`
**Starting commit:** `b0e184b`
**Review basis:** the complete working-tree change set (12 modified files plus
the new `docs/features/GH-324.md` and the round-1 review), inspected against
the round-1 findings in `docs/reviews/GH-324-review-1.md`.

## Summary

Both round-1 medium findings are genuinely fixed in code and are now
exercised by tests that would fail if the fix were reverted. All three
round-1 minor suggestions were addressed. The janitor changes are
behavior-preserving and covered by new assertions. Two non-blocking minor
observations remain.

**Finding counts:** Blocker 0 · Major 0 · Medium 0 · **Minor 2 (suggestions)**.

## Verification of round-1 findings

| Round-1 finding | Status | Evidence in current files |
|---|---|---|
| **M1** — injected `runner` never received key material on keyring store; test recorded only the command | **RESOLVED** | `src/vibe/vibe_keys.py:325-351` — write path now calls `runner(command, input=secret)` at `:345`; docstring at `:328-331` defines the contract (writes with `input`, reads/lookups at `:374` without). `tests/unit/test_keys.py:532-571` — fake runner is `runner(command, **kwargs)`, asserts lookup `kwargs == {}` and that `store_kwargs["input"]` is a base64 string decoding to 32 bytes. This assertion fails on the old code. |
| **M2** — a set-but-invalid `VIBE_KEYS_VAULT_KEY` was silently replaced, UI showed success while Save stayed disabled | **RESOLVED** | `src/vibe/vibe_keys.py:372-380` resolves the effective environ and re-raises the `ValueError` when `env.get(ENV_KEY)` is set; a valid env key still returns `"existing"` (`:381-382`), and bootstrap runs only with no configured key. `tests/unit/test_keys.py:532-556` covers malformed base64 and wrong length, asserting the variable is named, no key file is written and no keyring call occurs; `tests/unit/test_keys.py:532-540` covers the valid-env-key path. `tests/unit/test_setup_opencode.py:662-694` confirms `vault_key_error` names the variable and `source="existing"` is returned. |
| **Minor 1** — 0600 after `os.replace`; no parent-dir 0700 | **RESOLVED to the suggested extent** | New shared `_restrict_dir` (`src/vibe/vibe_keys.py:288-298`) is used by both `_write_file_key` (`:309`) and `_write_private_json` (`:466`). `tests/unit/test_keys.py:558-561` asserts parent mode `0o700`. The brief umask window for the temp file remains, but it is the documented pre-existing pattern for all private JSON files, not a regression. |
| **Minor 2** — generic `vault_key_error` hides backend message | **RESOLVED** | `bin/web/nova-setup.js:1272-1281` — for `vault_key_error` with a message, returns `bt(message)` before the generic map (`:1281`); generic string remains as fallback. Backend text is already redacted by `_short`/`_redact_secrets` (`vibe_setup_opencode.py:107-117,869-874`). `tests/browser/test_setup_ui.py:1085-1114` renders the real refusal and asserts `VIBE_KEYS_VAULT_KEY` appears in the error alert. |
| **Minor 3** — success toast ignores backend `source` | **RESOLVED** | `bin/web/nova-setup.js:1926-1931` branches on `answer.source === 'existing'`; `answer.source` reaches the client unchanged via `src/vibe/vibe_web.py:2582-2588`. New bilingual string at `nova-setup.js:3191` (EN) and `:3470` (DE), covered by `tests/unit/test_setup_i18n.py:329-348`. |

**Additional tests added (no weakened assertions found):**
`tests/unit/test_setup_systemcheck.py:195-218` (cryptography row tracks
`AESGCM`, remedy text; doctor remediation uses current npm package),
`tests/unit/test_keys.py:601-652` (file-over-keyring precedence,
keyring-store failure fallback, select/sync with bootstrapped key). The
`_deps` fixture addition (`npm_package` at `test_setup_systemcheck.py:105`)
is required by the janitor change, not a weakening.

## Janitor changes reviewed

- `_vault_view` merged duplicate `except` branches
  (`src/vibe/vibe_setup_opencode.py:474-485`) — identical bodies, behavior
  preserved.
- `_install_view` fallback now reads
  `vibe_harness.definition(HARNESS_ID)["npm_package"]`
  (`vibe_setup_opencode.py:635-641`) instead of a literal; `HARNESS_ID` is a
  constant for a built-in harness, so no new failure path of practical
  relevance.
- `vibe_harness.setup_plan` builds argv in one pass
  (`src/vibe/vibe_harness.py:240-252`) — opencode and pi argv lists are
  byte-for-byte equivalent to before.
- `scripts/setup-vibe.py:255,488` interpolate `OPENCODE_NPM_PACKAGE`,
  defined at `:148`, so no forward-reference problem.
- `src/vibe/vibe_cli.py:2327` now derives the remediation from
  `info.get("npm_package")` like the sibling branch at `:2339`; the test
  fixture and new assertion cover it.
- Manifest `GH-324` entry present in `docs/import-manifest.json`, listing
  all six changed program files.

## New / residual minor observations (non-blocking)

1. **M2 pattern is only closed for the environment source.**
   `ensure_vault_key` re-raises only when `env.get(ENV_KEY)` is set
   (`src/vibe/vibe_keys.py:379`). A present but unreadable/invalid
   `vault.key` (`_read_file_key`, `:277-285`) with an available keyring
   still leads to `ensure_vault_key` storing a new keyring key
   (`:388-392`) while every later lookup re-hits the bad file first
   (`vault_key`, `:399-420`) — the same false-success shape as M2. Narrow
   and recoverable (delete/repair the file), but worth a dedicated case.
   Recommendation: treat an unreadable file key the same as an invalid env
   key, i.e. surface an error instead of writing a new key, or
   replace/remove the unusable file before returning `"keyring"`.

2. **Wholesale manifest reformat.** `docs/import-manifest.json` changed
   thousands of lines purely through indentation, plus the new entry and
   refreshed hashes. Semantics are unchanged and `verify.sh quick/package`
   reportedly pass, but this is unrelated formatting churn in a manifest
   file. Suggestion: restore the original indentation and keep only the
   GH-324 entry and the six hash/size updates, to keep the review diff
   minimal. *(Applied by the coordinator after this review: the manifest
   now keeps the original 1-space formatting and the diff is limited to
   the six hash/size updates plus the GH-324 entry; checked with
   `check-import-manifest.py`.)*

## Verified vs. supplied evidence

**Independently verified:** the full diff for all 12 modified files; exact
call sites and line numbers above; that the new test assertions inspect the
secret/input argument and backend message rather than only command
presence; that `answer.source` is transported by the web layer; that the
manifest entry exists; that janitor rewrites preserve argv/labels and
reference symbols defined earlier.

**Taken from supplied evidence:** the 321 focused unit tests OK, the 26
browser tests OK, `verify.sh quick` exit 0, `package` exit 0, and `full`
exit 0 with `BASELINE-OK`
(`VERIFY_RESULT: mode=full tests=3952 failed_modules=5 baseline_ok=1 env=head_of_vibe`).
The reviewer did not execute these gates in this read-only review, and shell
access was intermittently denied, so it did not independently recompute the
manifest SHA-256 values or re-run lint/syntax checks.

No Critical, High or Medium finding remains; the two items above are
optional suggestions and do not block handoff.

Verdict: PASS
