# GH-324 review 1 — independent re-check of GH-312 / GH-313 / GH-314

**Ticket:** GH-324 — Fehlende Teambeteiligung
**Branch:** `feature/m0p/gh-324`
**Starting commit:** `b0e184b`
**Review basis:** complete working tree at the package start state (`b0e184b`)
plus the ticket file, SPEC.md, AGENTS.md, the feature records, the previous
self-reviews, the import manifest and the relevant tests.

## Summary

All three changes implement their stated intent in the current tree. GH-312
and GH-313 are clean and well covered. GH-314 fixes the reported defect and
has good unit/browser coverage, but two new medium-severity logic/test gaps
remain in the vault-key bootstrap. The three earlier self-reviews are claims,
not independent evidence; two of their three minor suggestions are still
open.

**Finding counts:** Blocker 0 · Major 0 · **Medium 2** · Minor 3 (2 of them
the still-open GH-314 suggestions).

## Acceptance criteria and evidence

### GH-312 — onboarding components / cryptography row

| Criterion | Status | Location and verification |
|---|---|---|
| `verify_files`, `container`, `android`, `adb`, `/dev/kvm`, `ANDROID_HOME` removed from general doctor | **Supported by code** | `src/vibe/vibe_cli.py:2177-2350` contains no such keys; grep over the repo shows remaining `distrobox`/`/dev/kvm` references only in the launcher (`scripts/vibe_starter.py`), sandbox device bindings (`src/vibe/vibe_sandbox.py:181-182`), their tests and historical docs — all explicitly out of scope. |
| New required `cryptography` row with hint/remedy | **Supported by code** | `src/vibe/vibe_cli.py:2219-2230`; detection `vibe_github.AESGCM is not None` matches the actual token-encryption dependency (`src/vibe/vibe_github.py:76-81`, `:218-253`); remedy `python3 -m pip install cryptography`. |
| DE/EN label maps aligned | **Supported by code** | `bin/web/nova-setup.js:152-186` — both maps cover the same stable keys incl. `cryptography`, no stale keys; placeholders match. |
| Tests would fail for the intended reason | **Supported by code** | `tests/unit/test_setup_systemcheck.py:40` (`cryptography` in `FIXED_GROUPS`); `:169-185` rejects any unexpected doctor key (so reintroduced removed entries fail) and missing expected keys; `:262-280` requires both label maps to be complete and identical. |

No code defect found. Check results in `docs/features/GH-312.md:36-48`
(10 unit tests, quick/package/full `BASELINE-OK`) are **supplied claims**,
not re-run by the reviewer.

### GH-313 — OpenCode 2.x package

| Criterion | Status | Location and verification |
|---|---|---|
| All install surfaces use `@opencode/cli` | **Supported by code** | `src/vibe/vibe_harness.py:53`; `src/vibe/vibe_cli.py:2327`; `src/vibe/vibe_setup_opencode.py:641`; `scripts/setup-vibe.py:148,255,488,1083`. Repo-wide grep finds `opencode-ai` only in historical records plus the intentional uninstall hint (`docs/OPENCODE.md:24`) and compatibility note. |
| Prerequisite texts updated | **Supported by code** | `bin/web/nova-setup.js` prerequisite/i18n strings, `README.md`, `docs/OPENCODE.md`, `docs/INSTALLATION.md`, `docs/handbuch.md` all name `@opencode/cli`. |
| No version gate reintroduced | **Supported by code** | Version remains diagnostic (`src/vibe/vibe_cli.py:2301-2328`); no comparison added. |
| Tests pin new contract | **Supported by code** | `tests/unit/test_harness.py:172`, `tests/unit/test_setup_vibe.py:390,1293,1348`, `tests/unit/test_setup_opencode.py:261`, `tests/unit/test_setup_i18n.py:120`, `tests/browser/test_setup_security_ui.py:341,381,462`. |

The functional claim that `@opencode/cli@latest` yields `opencode v2.5.1`
while `opencode-ai` is 1.19.6 is **supplied evidence** (feature record /
self-review); the reviewer could not query npm in this session.

### GH-314 — vault key bootstrap

| Criterion | Status | Location and verification |
|---|---|---|
| Save button unblocked after creating a key | **Supported by code** | `src/vibe/vibe_setup_opencode.py:863-880,1022`; state recomputed via `_success` (`:761-771`) and re-rendered (`bin/web/nova-setup.js:1857-1866,1921-1928`); `save.disabled = !vault.available` (`:1432`); UI button/note (`:1495-1504`); browser flow `tests/browser/test_setup_ui.py:1045-1083`. |
| Lookup order env → file → keyring; refusal to orphan entries | **Supported by code** | `src/vibe/vibe_keys.py:362-391`, `:331-359`, `:346-350`; state_dir threaded through all vault operations (`:495-500,508-563,611-632`); tests `tests/unit/test_keys.py:507-563`. |
| Secret handling / no plaintext in responses, state or logs | **Supported by code** | `_success` returns only `source` (`vibe_setup_opencode.py:880`); `_short`/`_redact_secrets` (`:107-117`); `subprocess.run(..., input=secret, capture_output=True)` (`vibe_keys.py:324-326`); lookup uses `stdin=DEVNULL` (`:266-270`); browser test asserts secret absent from `keys.json` (`:1081-1082`). |
| Sandbox boundary (explicit `environ`, no runner → no process) | **Supported by code** | `vibe_keys.py:377-378` and `_keyring_store_available` `:295-305`; browser test uses a failing fake `secret-tool` (`test_setup_ui.py:1038-1043`). |
| Action wiring / i18n | **Supported by code** | `vibe_web.py:2577-2584`; `_ACTIONS` `vibe_setup_opencode.py:1019-1027`; DE/EN strings `nova-setup.js:3182-3186,3460-3493`; error map `:104-116`. |
| Test coverage | **Partially supported** | Good breadth, but one new path is falsely validated — see Medium 1. |

## Required fixes (Medium)

### M1 — Injected-runner keyring store never receives the secret; its test cannot detect this

`src/vibe/vibe_keys.py:320-326`: `secret` is computed, but the
`runner is not None` branch calls `runner(command)` and returns without
passing `secret`. Only the `subprocess.run(... input=secret ...)` branch
actually stores the key. `tests/unit/test_keys.py:532-548`
("ensure stores in keyring when available") injects
`def runner(command)` returning `stdout=""`, checks only that `store`
appeared in the recorded command list, and therefore passes even though no
key material ever reached `secret-tool store`.

**Consequence:** any caller using the documented `runner` seam gets
`"keyring"` reported and a success UI message while no usable key exists;
the test gives false assurance for the keyring bootstrap path. No current
production caller passes a runner to `ensure_vault_key`, so the defect is
latent, but the test is part of GH-314's claimed coverage.

**Recommendation:** either pass the secret through the runner (define/extend
the runner contract, e.g. `runner(command, input=secret)`) and make the test
assert the secret value reaches the store call, or declare injected runners
unsupported for storing by having `_keyring_store_available` return `False`
when `runner is not None` and remove the dead branch. Amend the test
accordingly.

### M2 — A malformed `VIBE_KEYS_VAULT_KEY` makes the bootstrap report success but leave Save disabled

`src/vibe/vibe_keys.py:340-345` swallows *every* `ValueError` from
`vault_key(...)` as "no key", and `:369-372` always checks `ENV_KEY` first.
If the variable is present but invalid (bad base64 / not 32 bytes),
`ensure_vault_key` generates and stores a new key, yet every later
`vault_key()` call re-reads and rejects the same env value first, so
`_vault_view` still reports `available: false`
(`vibe_setup_opencode.py:477-485,515`). The UI then shows
"Tresorschlüssel angelegt." (`nova-setup.js:1924-1927`) while the reported
bug persists.

**Consequence:** the exact failure GH-314 fixes recurs silently for a
documented configuration source, with a misleading success message.

**Recommendation:** distinguish "no key present" from "key present but
invalid". If `ENV_KEY` is set but undecodable, propagate a clear error naming
the variable (surfaced through `vault_key_error`) instead of creating a key
that can never be read. Add a unit case with an invalid env key asserting
the error, not a new key file.

## Minor suggestions (non-blocking)

1. **GH-314 suggestion 2 — still open.** `_write_file_key`
   (`src/vibe/vibe_keys.py:288-292`) chmods 0600 only *after*
   `write_text_atomic` (`src/vibe/vibe_packages.py:182-188`), leaving a
   brief umask-dependent readable window for `vault.key.tmp`/`vault.key`,
   and does not best-effort chmod the parent to 0700 as
   `_write_private_json` does (`:423-434`). Defence in depth; consider a
   0600 temp file/chmod-before-replace plus parent chmod.

2. **GH-314 suggestion 3 — still open.** `NV_OPENCODE_ERRORS.vault_key_error`
   (`bin/web/nova-setup.js:110`) plus `:1272-1280` always return the generic
   string, hiding the backend's actionable refusal text from
   `vibe_setup_opencode.py:869-874` / `vibe_keys.py:346-350` (which names
   `VIBE_KEYS_VAULT_KEY`). Consider falling back to `error.message` for this
   code — it is already redacted by `_short`/`_redact_secrets`.

3. **Success message ignores backend result.** `createVaultKey()`
   (`bin/web/nova-setup.js:1921-1928`) always toasts "Tresorschlüssel
   angelegt." even when the backend returned `source == "existing"` with
   message "Tresorschlüssel ist bereits verfügbar."
   (`vibe_setup_opencode.py:875-880`). Use `answer.message` where mapped.

## Status of the three previously noted GH-314 minor suggestions

| # | Suggestion | Status |
|---|---|---|
| 1 | Pass `vault_key=None` on the `create_vault_key` action call in `tests/unit/test_setup_opencode.py` | **ADDRESSED** — `tests/unit/test_setup_opencode.py:644-646` passes `vault_key=None`; `_deps` (`:181-185`) pops the override so the real default dep is used, with env cleared and `shutil.which` forced to `None` (`:642-643`). Confirmed by code reading. |
| 2 | 0600 chmod timing / parent dir permissions in `_write_file_key` | **NOT ADDRESSED** — still valid, minor (see above). |
| 3 | Generic `vault_key_error` UI mapping hides backend message | **NOT ADDRESSED** — still valid, minor (see above). |

## What was verified vs. taken from supplied documents

**Independently verified by reading current files:** all implementation
locations cited above; correctness of the doctor entry and its dependency
check; completeness of DE/EN label maps; the absence of `opencode-ai` in
code/active tests; the full vault-key bootstrap, lookup, sandbox-guard,
refusal and redaction paths; the three action/UI wiring paths; test
assertions in `test_setup_systemcheck.py`, `test_keys.py`,
`test_setup_opencode.py` and `test_setup_ui.py`; manifest `aenderungen`
entries for GH-312/313/314; HEAD hash from the worktree reflog.

**Taken from supplied documents / not reproduced:** `quick`, `package` and
`full` (`BASELINE-OK`) results, the 84-test unit run, the 8-test browser
run, `ruff`/`node --check`/manifest-hash checks, npm registry versions and
the scratch install, and the claimed Trillium page. The three prior reviews
were treated as claims; their PASS verdicts were not relied on.

**Verification limits:** the reviewer had no shell execution in that
session, so it could not run `git show <hash>` for `2d1c3b1`, `086ec8e` or
`b0e184b`, nor any test/lint/gate command. Exact diff boundaries and the
claim that no unrelated files were touched were inferred from the feature
records and manifest entries, not independently confirmed against parent
commits. File:line numbers refer to the reviewed HEAD state.

**Recommendation:** CHANGES REQUIRED — resolve M1 and M2 with focused unit
verification, then re-review; the two open minor suggestions may be fixed in
the same pass but do not block on their own.

Verdict: CHANGES REQUIRED
