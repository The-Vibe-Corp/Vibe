# Independent Review — GH-291 (ON-3 Systemcheck und Sandbox-Schritt)

## Summary

The work package implements the system-check and security steps across backend (`vibe_cli.py`, new `vibe_distro.py`, `vibe_sandbox.py`, `vibe_setup.py`, `vibe_web.py`), frontend (`nova-setup.js`, `nova-core-shell.js`, `index.html`, `nova.css`), tests and documentation. I reviewed the complete tracked diff against starting commit `e0373ec` plus all six untracked new files, and verified the Trilium documentation note.

The implementation is coherent and the acceptance criteria are genuinely exercised by tests (not merely asserted in comments). I found no Critical, High, or Medium issues.

**Finding counts:** Critical 0 · High 0 · Medium 0 · Low 0 · Optional 2

## Acceptance criteria

| Criterion | Status | Location / evidence |
|---|---|---|
| Every failed check has a copyable remediation | PASS | `src/vibe/vibe_cli.py` `doctor_entries().add()` (`remediation` set on all failure branches); rendered as `<code>` + copy button in `bin/web/nova-setup.js` `nvDoctorRow()`/`nvCommandBlock()`. Unit: `test_setup_systemcheck.py::test_every_failing_entry_has_a_copyable_remediation`; browser: `test_setup_security_ui.py::test_systemcheck_failed_rows_are_copyable_and_recheck_refetches`. |
| Platform without sandbox reported "not available", never "off" | PASS | `src/vibe/vibe_sandbox.py::platform_state()` (states never contain `off`; `available` only for `linux_bwrap`); `vibe_setup.py::_security_probe()` uses `security_no_sandbox`/`security_acknowledged`; `nova-setup.js::securityUnavailable()/securityNoBwrap()`. Unit: `test_sandbox_platform.py::test_unavailable_platforms_are_never_reported_as_off`; browser: `test_security_unavailable_platforms_are_not_labeled_off`. |
| Enabling sandbox affects only selected project | PASS | `nova-setup.js::sandboxAction()` sends `{name, action}`; browser test `test_security_linux_bwrap_toggle_targets_only_selected_project` verifies per-project POSTs (alpha vs beta); backend `vibe_web.py::_post_sandbox()` scopes via `vibe.sandbox_set(name, …)` and `known(name)` (pre-existing, unchanged). |
| Grouping identical in DE/EN via stable keys | PASS | Backend `group` field; `renderSystemcheckPanel()` groups by `row.group`, `nvDoctorStepLink()` by `key`. Unit `FrontendLabelMapTest` checks DE/EN label maps have identical key sets and placeholders; browser test uses deliberately misleading labels to prove no label-text coupling. |
| Unit tests: grouping by stable keys, platform detection (Linux ±bwrap, Windows, macOS simulated) | PASS | `tests/unit/test_setup_systemcheck.py`, `tests/unit/test_sandbox_platform.py` (all dependencies injected; no real OS/binary/network). |
| Browser tests: check rows, re-check, sandbox toggle mock, both languages; existing sandbox tests unchanged | PASS | `tests/browser/test_setup_security_ui.py` (11 ON-3 cases). Existing sandbox test files are untouched in the diff; `_GH291SetupBase` only skips inherited ON-1/ON-2 cases still run by `test_setup_ui`. |
| i18n completeness and placeholders; commands untranslated | PASS | `nova-setup.js` `VIBE_I18N.extend` en/de blocks; `tests/unit/test_setup_i18n.py` enforces en↔de key parity, no empty values, identical `{{…}}` placeholders; `test_i18n_coverage.py` enforces EN resolution of literal `tr()` keys. Full gate reported green. |
| Security/privacy: no credentials, token/Host/Origin/CSRF on writes, safe external links | PASS | `do_POST()` (`vibe_web.py:1615–1630`) applies `_client_allowed()`, `_guard(True)` (host/origin/`Sec-Fetch-Site`) and `_authorized()` to all POST routes including the new one; `test_setup_security.py` asserts 403 for missing token, foreign host and foreign origin, and no secrets in `setup.json`. No new external links were introduced; no credentials in new code. |

## Verification evidence

Supplied by the orchestrator (not rerun by me): focused unit 68 tests OK; focused browser 45 tests OK; `bash scripts/verify.sh full` exit 0, `BASELINE-OK`, `VERIFY_RESULT: mode=full tests=3649 failed_modules=8 baseline_ok=1 env=head_of_vibe` with all 8 failures documented baseline entries; `check-import-manifest.py` OK (117 files); `verify.sh quick` exit 0. I independently confirmed the Trilium note `yjgdmZbCW6ya` exists, is in German, and describes the realized scope including a how-to.

Consent/checksum/schema review: `load_progress()` recomputes the checksum over the body excluding `checksum`, so schema-1 files (no `sandbox_consent`) still validate; `_payload()` always emits the new key under schema 2; `_valid_consent()` accepts only a non-empty ISO timestamp; `set_sandbox_consent()` checks `conflict` and delegates to the atomic checksum-guarded `write_text(..., mode=0o600)`; `reset` clears consent. Verified by `ConsentStorageTest` and `SchemaOneMigrationTest`.

## Findings

### Required fixes
None.

### Optional suggestions (non-blocking)

1. **`src/vibe/vibe_cli.py:2140`** — the `port` remediation `vibe ui start --port <port>` is attached to the case where a *foreign* service occupies the port, so running it would fail rather than fix the problem. Copyability criterion is met; suggest wording that frees the port or selects another port. This is not test-visible and does not block the ticket.
2. **`src/vibe/vibe_web.py:2004–2008`** — the success `message` of `POST /api/setup/security` is a hard-coded German string without a stable code; it is currently not displayed by `setSandboxConsent()` in `nova-setup.js`, so there is no user-visible i18n defect. If it is ever surfaced, give it a stable code / `bt()` translation to match the ticket's i18n rule 2.

## Reviewed change set and limits

Reviewed revision: worktree `vibe-GH-291-p0d9ktqm`, branch `feature/m0p/gh-291`, starting commit `e0373ec`, full `git diff` (14 tracked files) plus untracked `src/vibe/vibe_distro.py`, `tests/unit/test_sandbox_platform.py`, `tests/unit/test_setup_security.py`, `tests/unit/test_setup_systemcheck.py`, `tests/browser/test_setup_security_ui.py`, `docs/features/GH-291.md`. Documentation consistency checked in `docs/baseline.md`, `docs/handbuch.md`, `docs/import-manifest.json`, `docs/trilium-index.md` and the live Trilium note.

Limits: I did not execute any tests or gates (per the read-only review role); verification results are the supplied outputs. I did not exercise a real browser or a real sandbox toggle; browser behavior is assessed from the Playwright mocks and the static frontend code. The `port` branch of `doctor_entries()` is not exercised by the unit fixture (fake paths have no `ui_port`), but the helper functions `port_in_use`/`dashboard_health` are confirmed imported from `vibe_services`.

Verdict: PASS
