# Code Janitor review — GH-411

**Conflict reported (no fixes applied):** The assignment asks me to make small behavior-preserving fixes. My Code Janitor mandate forbids code changes (read-only review; the orchestrator decides). I therefore inspected only, changed nothing, ran no fix/manifest-update commands, and return the findings below for the orchestrator/coder/tester. Working tree untouched by me (still: HEAD `e47f088` + the package diff + untracked `docs/features/GH-411.md`, `docs/reviews/GH-411-review-1.md`).

**Revision/scope:** Diff vs start commit `e47f088` on `feature/m0p/gh-411` — `bin/web/nova-setup.js`, `bin/web/nova-core-shell.js`, `src/vibe/vibe_web.py`, `src/vibe/vibe_setup.py`, docs (`handbuch.md`, `INSTALLATION.md`, `features/current/security-sandbox.md`, `features/README.md`, new `features/GH-411.md`, `import-manifest.json`) and the 4 tester test files. Read in context: `nvSecurityPlatform`, `securityUnavailable`/`securityNoBwrap`/`renderSecurityPanel`, `initChrome`/`applySandboxWarning`/`setChromeLabel`, `_setup_security_view`, `_security_probe`, plus direct callees `platform_state`/`sudo_available`. Expansion stopped at direct `sudo`/`remediation` consumers and repo-wide `Sandbox-Warnung`/Podman-Docker greps. Excluded per assignment (not findings): presence-based sudo, `other`-platform wording, dead i18n entries in `i18n-en-2.js`/`i18n-de-2.js`.

## Findings (all non-blocking)

**CJ-411-1 — P3, dead code, introduced, confirmed.** `bin/web/nova-core-shell.js:109,114` still register `Sandbox-Warnung` EN/DE, but the label was replaced at `:216` and no `tr('Sandbox-Warnung')` use remains anywhere (repo grep: only these entries + prose). Maintenance cost: suggests the old short label is still live. Smallest action (orchestrator/coder): delete both entries, refresh `nova-core-shell.js` bytes/SHA-256 in `docs/import-manifest.json`; validate with `test_i18n_coverage` + `test_ui_language_consistency`. Distinct from the excluded `i18n-*-2.js` leftovers because this diff orphaned it.

**CJ-411-2 — P3, consistency/duplication, introduced, confirmed.** The same only-sandbox sentence exists in two wordings in adjacent functions: `bin/web/nova-setup.js:3342` "Vibe nutzt bubblewrap als einzige Sandbox; …" vs `:3352` "Bubblewrap ist die einzige Sandbox in Vibe; …" (each ×EN/DE), while the server text `src/vibe/vibe_web.py:2280` matches the first. Future wording fixes must hunt 3+ surfaces, and the drift is already visible. Optional action (needs tester, constants lock both variants): pick one wording for both UI branches; validate with browser security-UI + i18n tests. Orchestrator may defer.

**CJ-411-3 — P3, test hygiene, introduced, confirmed.** `tests/browser/test_setup_security_ui.py:1227-1229` failure message "Die Empfehlung fehlt: " is stale — the loop now checks mere mentions of Docker/Podman/WSL in the explanatory text, directly below `assertNotIn("Nutze Docker, Podman oder WSL.")` at `:1224`. Impact is misleading failure diagnosis only. Action (tester only): reword when next touching that file; no production change.

Pre-existing observation, not a GH-411 finding: the server `remediation` for unavailable platforms (`vibe_web.py:2279-2284`) is API-only text the UI does not render (`securityUnavailable` hardcodes its lines) — same pattern as before this package.

## Checks run by reviewer (read-only, revision as above)

| Command | Result |
|---|---|
| `git diff e47f088` (stat/name-status/full/check) | Scope as assigned; `git diff --check` clean |
| `python3 scripts/check-import-manifest.py` | OK: 141 files match (bytes/SHA-256 of the 4 program files also recomputed by hand — match) |
| `python3 scripts/check-syntax.py` | OK: 235 Python, 8 Bash, 14 JSON |
| `ruff check --no-cache` on the 6 changed Python files | 2 errors, both pre-existing in `test_ui_language_consistency.py` (I001 `:94`, E741 `:1993`); identical on baseline `e47f088` (verified via `git show`), outside the diff hunk — not a package finding |
| Unit/browser suites, `verify.sh quick` | Not run by me (no changes made); relying on supplied tester evidence (Unit 110 OK, Browser 23 OK, `verify.sh quick` exit 0) |

No code, test, gate, baseline, or manifest changes by me: **keine Änderungen**. Persistence: this record is returned to the orchestrator for saving as `docs/reviews/GH-411-review-2.md` (platform assigns saving to the coordinator; no Trilium destination designated, no repo write by reviewer). If the orchestrator applies CJ-411-1, that is a suggestion-sized hygiene fix needing coder + focused tester check, no behavior re-review.

Verdict: PASS
