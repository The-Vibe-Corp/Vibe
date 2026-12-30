# Review Report — GH-479 (V-AP1-3, double-start / port conflicts, runtime owner binding)

**Scope reviewed:** Full diff of `src/vibe/vibe_cli.py`, `vibe_cli_usage.py`, `vibe_services.py`, `vibe_web.py`, all five changed test files, `docs/features/current/install-release.md`, `docs/features/README.md`, new `docs/features/GH-479.md`, and `docs/import-manifest.json` against starting commit 86b0cb4 (uncommitted package changes). Surrounding code (`InstanceRegistry`, `_registry_lock`, `write_private`, web main block/signals, `/api/health`) inspected for contract fit. I ran no tests; all check results below are the supplied observations, not my runs.

## Satisfied criteria (grouped evidence)

- **AC1 (no second start on another port; clear conflict message; state intact):** `_registry_stale_ids` now builds the existing instance URL and the UI duplicate message names it plus `vibe ui stop`, non-zero exit (`vibe_cli.py` ~1789–1808, ~2498–2515). `InstanceRegistryStopTest.test_ui_start_refuses_a_duplicate_instance_and_reports_actual_port` asserts non-zero exit, URL, `vibe ui stop` hint, unchanged registry/session/`web.instance`/`web.token`, and unchanged health instance. An unregistered live dashboard is additionally caught via `web.owner` before the port check.
- **AC2 (consistent binding, atomic owner, direct-start refusal, takeover, explicit health instance):** `prepare_runtime` serializes `web.token`/`web.instance`/`web.owner` writes under `web.lock` and refuses a live foreign owner *before* any token/instance write (`vibe_web.py` ~193–239); graceful shutdown releases the owner (`release_runtime_owner` in the `finally`), SIGTERM is handled so graceful release happens. `active_web_owner` liveness gate enables dead-owner takeover. `dashboard_health(..., instance=...)` takes precedence over `web.instance`. Covered by `PrepareRuntimeOwnerTest` (live owner blocks + preserves files, dead takeover, same-process repeat), `DashboardOwnerTest` (direct second start refused with files intact; kill-crash takeover; post-`ui stop` takeover), and the two explicit-instance `DashboardHealthTest` cases. Assertions are behavior-focused and none were weakened; the `test_web_api_security` fixture change is isolation-strengthening, not a weakened check.
- **AC3 (prod/dev independence):** `TwoRuntimeIsolationTest.test_prod_and_dev_dashboards_with_separate_paths_are_independent` verifies separate sessions, registries, instances, and health attribution. Lock files (`ui-start.lock`, `web.lock`) are per-runtime, so no cross-profile serialization issue.
- **AC4 (`ui status` without side effects):** `_ui_status` reads only (`instance_registry(...).all()` is read-only when the file is absent; `active_web_owner` reads only); `UiStatusTest` asserts the empty-runtime-dir case and correct URL/instance reporting, including ignoring a different requested port.
- **Docs:** `install-release.md`, `README.md`, and `GH-479.md` describe the behavior accurately, including the documented limitation that legacy pre-GH-478 dashboards without registry/owner records are not discovered, and the FUSE/NTFS lock caveat.

## Evidence status

- Supplied: red run before implementation (10 failures + 2 errors), post-implementation focused runs (41/35 OK, security module 118 OK, syntax/secrets OK), `verify.sh quick` exit 0, `verify.sh full` exit 7 with 9 modules reproducing on the unchanged baseline and the one GH-479-caused module (`test_web_api_security`) since fixed and green in isolation. Full was not rerun after the test-only fixture fix; given the change is confined to one test module and the focused rerun of that module is green, this satisfies the project's narrow-fix rule. Supplied red-run and baseline claims are taken as reported; I could not independently rerun them.

## Findings

**Medium — manifest work-package entry omits a changed file**
- Location: `docs/import-manifest.json`, GH-479 entry `dateien` list (lines ~3–18).
- Impact: `tests/unit/test_web_api_security.py` is modified in this package (allowlist extra-server fixture isolated to its own runtime per the new owner contract) but is absent from the required change record, so the manifest — an explicit acceptance item — is not fully accurate. Every sibling entry (GH-478, GH-461) lists all changed files, including test files.
- Required fix: add `tests/unit/test_web_api_security.py` to the GH-479 entry's `dateien` list (and mention the fixture isolation in `grund` if desired). No code change.

**Minor (suggestion, non-blocking) — stale-owner PID reuse**
- Location: `src/vibe/vibe_services.py` `active_web_owner`/`_web_owner_pid`.
- A dead owner whose recorded PID was reused by any unrelated live process is treated as a live owner and blocks starts of that runtime until the unrelated process exits. Suggest verifying the PID is actually a vibe-managed web process (e.g., recorded start metadata or process identity) before trusting liveness. Not required for this ticket.

**Minor (suggestion, non-blocking) — narrow cross-lock race on managed start**
- Location: `src/vibe/vibe_cli.py` ~2494–2587 (`ui-start.lock` vs. the child's `web.lock` in `prepare_runtime`).
- If a direct `vibe-web` start wins between the parent's owner check and the child's binding, the spawned tmux child exits but the parent still prints a success line whose port/token URL can be wrong, and the registry keeps a stale entry until the next invocation prunes it. Only ever one dashboard runs and behavior self-corrects; concurrency of managed starts is properly serialized. Suggest confirming the child's health before the success print. Not required.

## Verdict

All four behavioral acceptance criteria are implemented and evidenced by behavior-focused tests; documentation is accurate. One manifest accuracy defect (missing changed file in the required change record) remains.

Verdict: CHANGES REQUIRED
