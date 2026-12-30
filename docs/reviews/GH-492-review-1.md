## Review — GH-492 (independent read-only)

**Change set reviewed:** uncommitted worktree on branch `feature/m0p/gh-492` relative to starting commit `2f7751f889fffef15cb5545e3531ad46d098c86d`, 12 modified files plus new `docs/features/GH-492.md`:
`src/vibe/vibe_setup.py`, `src/vibe/vibe_setup_opencode.py`, `bin/web/nova-setup.js`, `tests/unit/test_setup.py`, `tests/unit/test_setup_opencode.py`, `tests/unit/test_setup_i18n.py`, `tests/unit/test_ui_language_consistency.py`, `tests/browser/test_setup_ui.py`, `docs/features/GH-492.md`, `docs/features/README.md`, `docs/features/current/ui-shell.md`, `docs/handbuch.md`, `docs/import-manifest.json`. The complete diff and all listed files were inspected; no unrelated changes or scope creep found.

**Supplied verification (not re-run by this reviewer):** `verify.sh quick`, `package`, and `full` (`BASELINE-OK`, exit 0, 4755 tests, 8 failed modules all in the committed baseline; `test_ui_language_consistency` failure is the pre-existing `ToastLanguageTest.setUpClass` issue), plus focused unit, browser, ruff, and import-manifest runs as listed in `docs/features/GH-492.md`. All are reported as supplied evidence; not re-running them is not a finding.

### Acceptance criteria

**1. OpenCode step Done/green only with installation AND usable access — PASS**
- `src/vibe/vibe_setup.py:307-354`: `_opencode_access_connected()` calls `vibe_setup_opencode.access_connected(paths)` and fails closed on exceptions. Both `ready` and `unknown` harness probe results now return `state: "open"`, `code: "opencode_access_missing"` (with `params.version` when known for `ready`) when access is absent; only connected access preserves `opencode_ready` / `opencode_unknown_version`. `missing` remains `waiting`/`opencode_missing`.
- `src/vibe/vibe_setup_opencode.py:1560-1617` + `84-89`, `1554-1557`, `2240-2245`: `access_connected()` mirrors `state()`/`_access_view()` (`1093-1211`) exactly for the `connected` decision — GH-373 gate via `_gated_connected_providers` (`1034-1050`), `source == "vault"` gating of `matching_check` (`1569-1570` equivalent to `1132-1133`), keyless free models only with usable CLI (`ready`/`assumed` + readable version, no harness error), fast path without reading models for connected providers, fail-closed errors. Production cache is per state dir for `ACCESS_CACHE_TTL = 2.0`, injected `deps` bypass it, `forget_access_cache()` and `action()` `finally` invalidate it.
- Evidence: supplied `AccessConnectedTest` (7 tests: provider fast path, GH-373 rejected gate, keyless `ready`/`assumed`, paid/foreign/unusable CLI, TTL/per-state/forget/bypass) and `OpencodeAccessProbeTest` (6 cases incl. ready/unknown without access, connected provider, keyless, missing).

**2. Finish "what's missing" lists both missing provider access and missing Vibe agent — PASS**
- `bin/web/nova-setup.js:48`, `73`, `5467`, `5489`, `5926`, `5948`, `5177-5207`: `opencode_access_missing` has German source message/hint and English translations; `renderFinishMissing()` includes every required step whose state is not `done`/`skipped`, so installed-but-unconnected `opencode` and `vibe_agent` both appear with `: `-separated localized messages.
- Evidence: supplied `FinishMissingListUITest.test_finish_lists_opencode_without_access_until_provider_connected` (DE/EN both rows, provider wording, removal of OpenCode row after connecting provider while Vibe agent stays), plus bilingual code-text and UI-language-consistency tests.

**3. Progress counter and navigation no longer contradict OpenCode step — PASS**
- `src/vibe/vibe_setup.py:607-611`, `630-698`: `_detected_version()` now keeps/stores the detected version while the step is open; `_render_state()` counts only `done` steps, so with the other four required steps done the counter is `4/6` and `finish` stays `open`, with `opencode` not persisted as `done` on `sync`.
- `bin/web/nova-setup.js:360-376`, `1050-1057`: progress text uses `data.done` and tab `data-state`/`aria-label` use the step state, both `open` for `opencode_access_missing`.
- Evidence: supplied unit assertions (`done=4/6`, finish open, `setup.json` version stored without `opencode` step done) and browser assertions on `[data-state="open"]`, `done` count matching `[data-nv-setup-progress]`, and `opencode_version`.

**4. Browser/integration test for installed OpenCode without connected provider — PASS**
- `tests/browser/test_setup_ui.py:984-1042` (`SetupUIBase.test_opencode_version_is_detected_without_access`) and `5039-5170` (`FinishMissingListUITest.test_finish_lists_opencode_without_access_until_provider_connected`) use the hermetic fake CLI with `ready_marker` present and `auth_marker` absent (OpenCode state D), verify open step + `opencode_access_missing` + version + progress/nav consistency + DE/EN Finish list, then connect a provider and verify transition to `done`. `FinishMissingListUITest.setUp` now sets `auth_marker` for its other cases, and other browser fixtures that require done (`test_setup_vibe_agent_ui.py:39-41`, `test_setup_on4_ui.py:87-99`) already set both markers, so existing assumptions remain coherent.

**Documentation and manifest — PASS**
- `docs/features/GH-492.md`, `docs/features/current/ui-shell.md:70-89,256-260`, `docs/handbuch.md:175,178,196`, and `docs/features/README.md:279` accurately describe the new done semantics, code, 2s cache and invalidation, Finish list, and progress; `docs/import-manifest.json` adds the GH-492 entry and refreshed byte counts/hashes for the three changed program files (supplied manifest check: OK, 142 files).

### Optional suggestions (Minor, non-blocking)

1. **Cache invalidation race under `ThreadingHTTPServer`** — `src/vibe/vibe_setup_opencode.py:1590-1617`, `2240-2245`: an in-flight slow production `access_connected()` (e.g. `AUTH_TIMEOUT = 10`) that started before a POST action can write a stale `False` *after* `action()`'s `finally: forget_access_cache()`, keeping the step `open` for up to 2 seconds after a key save. Consequence is transient and self-correcting; a small generation counter checked before storing would close the race.
2. **Seam-parity test** — `tests/unit/test_setup.py:382-410`: `_patched_opencode_probe` derives the mocked `access_connected` value from the mocked `state()` payload. Combined with `AccessConnectedTest` this covers both contracts, but a single case using the real `access_connected` with injected deps would directly guard parity between the two seams.

No Critical, High, or Medium findings remain.

Verdict: PASS
