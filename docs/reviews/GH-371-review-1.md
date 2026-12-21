# GH-371 — Independent review (round 1)

Reviewer: independent reviewer subagent (read-only)
Starting commit: 469b114
Basis: full change set (8 modified files plus new `docs/features/GH-371.md`) compared against the package baseline, plus the recorded check output.

## Blockers

None.

Evidence for the central review points:

- **Derivation correct:** `src/vibe/vibe_sandbox.py:758-764` sets `unavailable` when `bwrap` is missing regardless of `SANDBOX`, otherwise `active`/`inactive` from `enabled`; `"state"` is returned at `src/vibe/vibe_sandbox.py:768`. `enabled` stays unchanged (`:721-726`).
- **No name conflict:** the local state directory variable is still `state` (`src/vibe/vibe_sandbox.py:738`), the new value is `sandbox_state` (`:759-764`), and the returned keys `state`/`state_dir` stay separate (`:768`, `:772`).
- **UI:** `bin/web/nova-project-detail.js:51-54` prioritises `unavailable`/`active`/`inactive` and otherwise falls back to `enabled`; `:64-65` still shows the error text ahead of the status line (identical to the old line in the baseline). The toggle keeps using `enabled` unchanged (`:40-45`).
- **No consumer regressions:** CLI, setup screen, guide/results, and runner continue to use `enabled` (`src/vibe/vibe_cli.py:331-333`, `:590`, `:643`; `src/vibe/vibe_setup.py:375`; `src/vibe/vibe_guide.py:606`; `src/vibe/vibe_results.py:440`). The setup screen builds its sandbox object without `state` (`src/vibe/vibe_web.py:2238-2244`); the project detail returns the full status (`src/vibe/vibe_services.py:289`). No test asserts an exact key set.
- **Test:** `tests/unit/test_sandbox.py:147-194` covers four cases including both acceptance cases; host-independent through `VIBE_BWRAP=""` plus an empty `PATH` instead of a real `bwrap` (`:180-185`), with cleanup for `PATH`/`VIBE_BWRAP` (`:160-162`). Pure addition, no existing check weakened.
- **i18n:** `bin/web/i18n-de-2.js:136` and `bin/web/i18n-en-2.js:80` are consistent; `tr('nicht verfügbar')` is captured by the coverage test (`tests/unit/test_i18n_coverage.py:348-367`), `inaktiv` is covered via `nova-project.js:609`.
- **Manifest:** the GH-371 entry with rationale exists (`docs/import-manifest.json:3318-3332`); the four in-scope files have updated sizes/hashes (`:3366-3368`, `:3376-3378`, `:3466-3468`, `:3736-3738`). The size increases (+40, +37, +181, +184 bytes) were recomputed against the actual diff contents and match exactly.

## Suggestions (optional, not blockers)

1. **`bwrap` override only checked for truthiness:** `src/vibe/vibe_sandbox.py:758-764` treats `VIBE_BWRAP` like `platform_state()` (`:694`) as present/absent. A non-existent or non-executable path would yield `state: active` even though `bwrap` cannot actually start; `check()` only exposes that via `_bwrap_ok` (`:780-781`, `:983`). An `_bwrap_ok` check or a documentation note would close the edge case.
2. **Two sources for `bwrap` detection:** `status()` duplicates the lookup from `platform_state()` instead of using it. Identical on Linux; on non-Linux systems with an existing `bwrap` binary the UI could show "active" while `platform_state()` reports "not available". The design deliberately derives purely from `bwrap` presence — a single source would be preferable long term.
3. **Browser test:** `tests/browser/test_project_ui.py:5718` already checks the sandbox section; an assertion on the status text for `state: unavailable` and `state: active` would cover the UI branch end to end.
4. **Manifest convention:** the GH-371 entry does not list `docs/import-manifest.json` under `dateien`, while other entries such as GH-360 (`docs/import-manifest.json:125`) do. Informational only; the checker does not validate this list (`scripts/check-import-manifest.py:86-137`). *(Applied by the orchestrator after PASS: the entry now lists `docs/import-manifest.json`; `check-import-manifest.py` and `verify.sh quick` were re-run green.)*

## Limitation assessment

The documented limitation (no browser/render test of the status line, `docs/features/GH-371.md:33-36`) is acceptable for this ticket: the defect was in the payload contract, and that contract is covered host-independently by both acceptance cases plus the `enabled` contract; the UI mapping is a short ternary proven by i18n coverage and code reading. The residual risk concerns only the deliberately chosen fallback for stale payloads/mocks without `state`: there `enabled: true` can still show "active" — in real operation the bundled server always delivers `state`. The edge cases `VIBE_BWRAP=""` (falls back to `PATH`) and `error` (error text takes precedence) are handled correctly; a set but invalid `VIBE_BWRAP` path remains the suggestion above.

Verdict: PASS
