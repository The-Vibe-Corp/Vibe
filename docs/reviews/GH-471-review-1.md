# Review Report — GH-471 (Round 1)

**Scope of review:** Full uncommitted change set in `/var/log/custom/vibe-dev/worktrees/vibe-GH-471-y0lz_42o` (branch `feature/korbat/gh-471`, start commit `34f41a9`), inspected via `git status --short` and `git diff` plus file reads: modified `src/vibe/vibe_assistant.py`, `src/vibe/vibe_audit.py`, `tests/unit/test_assistant_sandbox.py`, `tests/unit/test_assistant_integration.py`, `docs/features/current/security-sandbox.md`, `docs/features/current/support-chat.md`, `docs/features/README.md`, `docs/import-manifest.json`; untracked `docs/features/GH-471.md`. No other files touched; no gate/baseline/verify-script changes; no secrets in the diff (all credentials are synthetic: `proxy.example`, loopback). Tests were not executed by me; all check results below marked "supplied" come from the orchestrator.

## Acceptance criteria

**AC-2 — "bwrap argument list contains proxy variables but no host secrets; existing secret-rejection tests stay green": PASS.**
- `vibe_assistant.py:60-70` adds `PROXY_ENV_KEYS` (HTTP_PROXY/HTTPS_PROXY/ALL_PROXY/NO_PROXY + lowercase) to `ENV_PASSTHROUGH`; `sandbox_env` (`:426-429`) copies only non-empty, trimmed values. No full environment takeover: `bwrap_argv` still starts with `--clearenv` (`:492`) and emits only allowlisted `--setenv` pairs (`:521-524`).
- `tests/unit/test_assistant_sandbox.py::AssistantProxyEnvTest` verifies all 8 keys trimmed and forwarded (`test_proxy_variables_are_passed_when_set_and_trimmed`), empty/whitespace-only keys omitted from both `sandbox_env` and argv (`test_empty_or_whitespace_proxy_variables_are_omitted`), and in `test_bwrap_argv_passes_proxy_variables_but_no_other_host_environment` asserts `--clearenv` present, exact proxy values in the parsed `--setenv` map, and absence of `OPENCODE_PASSWORD`, `AWS_SECRET_ACCESS_KEY`, `SSH_AUTH_SOCK`, `HOST_ONLY_NOTE`, `UNRELATED_HOST_SETTING` — by key in env/setenv/argv and by value in env/argv. Assertions are additive; no existing test was weakened (both test diffs are purely additive, confirmed against the diff hunks).
- Supplied: `test_assistant_sandbox` 47 OK in the full run; focused combined run 61 tests OK.

**AC-1 — "Chat job starts with HTTP_PROXY/HTTPS_PROXY set, yields a text event, persists an assistant answer": PASS with one environment caveat (see NOT VERIFIED).**
- `tests/unit/test_assistant_integration.py::AssistantChatProxyTest` (fake bwrap) is a valid stand-in for the sandbox boundary: `FAKE_BWRAP_SCRIPT` clears the child environment and applies only the `--setenv` allowlist, so the fake `opencode` script can only see allowlisted variables; it fails explicitly if `HTTP_PROXY`/`HTTPS_PROXY` are missing. `exercise_proxy_chat_job` runs a real loopback HTTP proxy, asserts the proxy received an absolute-form request (`http://provider.invalid/assistant`, `Host: provider.invalid`), that the job reached state `done`, that an assistant message containing "Proxy-Antwort" was persisted in the session file, that the audit contains the tool event, and that `proxyuser`/`proxypass`/the full proxy URL appear in neither session file nor audit log. No real external network: the probe connects to loopback only; `provider.invalid` is never resolved.
- The real-bwrap variant (`AssistantChatProxyBwrapTest`) mirrors the existing real-bwrap pattern (`VIBE_BWRAP=REAL_BWRAP`, fake provider script in `~/.local/bin`, shared network so loopback is reachable) and is correctly gated with `env_support.skip_if_sandbox_nested` per the ticket's "außerhalb verschachtelter Sandbox" requirement. The no-network property holds there too (connection target is the loopback proxy, not `provider.invalid`).

**Scope point 2 — no proxy leaks in logs/audit/error messages; URL credential redaction: PASS.**
- `vibe_audit.py`: `_is_secret` now also matches the four proxy keys case-insensitively (`:58`), so proxy values are fully masked to `"***"` wherever they appear as dict keys in `args`; `_short_redacted` scrubs `schema://user:pass@host` in all free strings, and `record()` applies `redact` to both `args` (`:172`) and `reason` (`:175`). The regex `(?i)\b([a-z][a-z0-9+.-]*://)([^/\s@]+)@` handles any scheme, case-insensitively, and stops correctly at `/`, whitespace, `@`.
- Tests: `test_redact_masks_proxy_values_and_credentials_in_urls` (four proxy keys masked, credentials `pwp1-3` and `urlpass` absent, surrounding prose retained) and `test_record_redacts_proxy_credentials_in_args_and_error_reason` (args keys masked, credential in `reason` redacted, both in the returned entry and on disk in the JSONL file). Static check: no code path prints or logs `sandbox_env`/`bwrap_argv` values; audit args in `assistant_sandbox_run` contain only `command`/`chdir`, not the bwrap argv.
- `NO_PROXY` is masked although not secret-bearing — conservative, consistent with the documented behavior, not a defect.

**Scope point 4 — documentation: PASS.**
- `security-sandbox.md` and `support-chat.md` describe the allowlist, trimming/non-empty rule, explicit "not a full environment pass-through", secret exclusion, audit redaction, and the (correct) note that `isolated`/`--unshare-net` still blocks everything even with proxies set. README index entry added. `docs/features/GH-471.md` is proportional, links the living docs, and honestly records the nested-sandbox skip limitation.

**Manifest and AGENTS compliance: PASS.**
- Manifest entry `GH-471` dated `2026-12-30` lists exactly the nine changed files; byte counts and SHA-256 updated for the two hashed program files (docs are not hash-tracked in the `files` array — consistent with existing entries). Supplied evidence: `verify.sh quick` exit 0 (142 manifest files), `test_import_manifest` 8 OK in the full run.

**Full-run exit 7 — adequately explained.** The 8 failing modules (`test_architecture_refactor`, `test_baseline_inventory`, `test_code_quality`, `test_core_cleanup`, `test_i18n` OSError flake, `test_release`, `test_repository_hygiene`, `test_ui_language_consistency`) all live entirely outside this diff, are documented as pre-existing in prior packages (GH-461, GH-479, GH-490 reviews list substantially the same baseline set), and no baseline or gate command was changed. All GH-471-adjacent modules are green in the supplied full run. This matches established precedent for accepting a red full gate whose failures are demonstrably unrelated; runner gates run the full suite separately regardless.

## NOT VERIFIED (not a blocker)

- **AC-1 real-bwrap execution.** `AssistantChatProxyBwrapTest.test_chat_job_reaches_provider_through_proxy_in_real_sandbox` was skipped in every supplied run (nested sandbox, `VIBE_SANDBOX_ACTIVE=1`), so the ticket's egress-locked real-bwrap demonstration was never executed in this environment. The fake-bwrap test covers the identical allowlist handoff contract (`--clearenv` + only `--setenv`), and the skip is documented in `docs/features/GH-471.md` — consistent with existing real-bwrap tests in the same module. It should be confirmed green on a non-nested host (e.g., runner gate) before/at merge.

## Minor suggestions (optional, non-blocking)

1. `tests/unit/test_assistant_integration.py` (`LocalProxy.Handler`): `proxy_authorization` is recorded but never asserted. Either assert it is absent (would strengthen the no-credential-leak claim) or drop the field.
2. `vibe_audit.py:29-31`: the credential regex does not match protocol-relative (`//user:pass@host`) URLs or userinfo containing `@`. Narrow, and proxy keys are fully masked anyway; acceptable as documented.
3. `docs/import-manifest.json` (GH-471 entry): once the orchestrator saves `docs/reviews/GH-471-review-1.md`, prior entries (e.g., GH-490, GH-501) list the review files in the entry; consider adding it then for consistency.

## Evidence basis

Supplied (not re-run by me): focused combined run 61 tests OK (5 skipped real-bwrap tests, documented reason), `verify.sh quick` exit 0, `verify.sh package` exit 0, `verify.sh full` exit 7 with per-module breakdown, ruff format check on the two changed source files (2 files already formatted), GH-471-adjacent module results in the full run. Everything else in this report is from direct static inspection of the complete diff.

Verdict: PASS
