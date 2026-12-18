# B5 Review 1 — independent re-check

> Round 1 of the **new** B5 package ("System-check package commands from internal
> check keys", GH 368). The plain files `B5-review-1.md` … `B5-review-3.md` belong to
> the older, closed B5 (package-branch closure) under the reused ID; this record
> continues the numbering as `B5-review-4.md`. See `docs/features/README.md`
> ("Reused ticket IDs and naming collisions").

**Ticket:** B5 (P0, bug, GH 368) — System check: package commands from internal check keys
**Package worktree:** `vibe-B5-9irg7yl6`, branch `feature/m0p/b5` (branch/commit state NOT verified: no Git operations were run)
**Review basis:** complete worktree, the start-state copy `vibe-B5-9irg7yl6-baseline`, `TICKET-B5.json`, `SPEC.md`, `AGENTS.md`, the feature records, the manifest and the relevant tests
**Method:** read-only (`read`/`glob`/`grep`). No command was executed by me; every test/verify/browser result below is supplied evidence unless marked *verified myself*.

## Summary

AC1–AC3 are met in code and covered by meaningful tests. The mapping is per check key (`_PACKAGE_MAP`, `_PYTHON_PACKAGES`, doctor remediation) and per OS (`_PLATFORM_MANAGERS`), internal keys no longer become package names, Python packages go through pip (`--user` without sudo), and the cryptography doctor detail and card command are built by the same function. The implementation is small, well-documented and backward compatible. Only minor polish/documentation findings remain; the non-green full run is correctly classified.

## Acceptance criteria

| Criterion | Status | Location and verification |
|---|---|---|
| AC1: no `dnf install` line contains a check key | **Supported by code + tests** | `src/vibe/vibe_guides.py:411-449` (system map → manager, Python map → pip, otherwise doctor `remediation` or no command); tests `tests/unit/test_guides.py:488-534`, `:654-694`, `:878-946`. The start state's fallback `_PACKAGE_MAP.get(key, (key,))` is gone (*verified myself* against the baseline file). |
| AC2: transition and detail line name the same `cryptography` command | **Supported by code + tests** | `src/vibe/vibe_cli.py:2226-2234` and `src/vibe/vibe_guides.py:430-434` both use `vibe_distro.pip_install_command`; tests `tests/unit/test_setup_systemcheck.py:220-288` (with and without sudo, through `card()`). |
| AC3: a test covers the mapping | **Supported by code + tests** | `tests/unit/test_guides.py:535-619` covers every card platform; `tests/unit/test_setup_systemcheck.py:443-547` covers `sudo_available`/`pip_install_command`. |
| Soll: per-check/per-OS mapping, pip/`--user`, no-sudo hint | **Supported by code** | `_PACKAGE_MAP`/`_PYTHON_PACKAGES`/`_NOTES` (`vibe_guides.py:44-98`), `install_command(manager=…)` (`:426-428`), `sudo_available`/`pip_install_command` (`vibe_distro.py:144-181`). |

## Findings

### Critical

None.

### High

None.

### Medium

None.

### Minor

1. **German doctor labels leak into the English card.** `src/vibe/vibe_guides.py:417` prefers the doctor entry's `label`, and doctor labels are German (e.g. `src/vibe/vibe_cli.py:2229` "Python-Paket cryptography (Schlüsseltresor)", "OpenCode installiert (opencode)"). `bin/web/nova-setup.js:1115` renders `record.label` verbatim, without the DE/EN label maps used elsewhere in the setup UI. The new `lang` parameter localizes only `note` (`vibe_guides.py:399`). Before the change the label was the language-neutral key/`_PACKAGE_LABELS`. Not covered by a test (`tests/unit/test_guides.py:713-772` checks notes only). Recommendation: localize labels, or use the neutral `_PACKAGE_LABELS` for known keys and the doctor label only for internal keys.
2. **Contradictory privilege note in the no-sudo path.** `src/vibe/vibe_guides.py:531` always attaches `_PRIVILEGE_NOTES` ("Dieser Befehl braucht Administratorrechte. Gib … dein Passwort ein", `:115-124`) for command actions, while a cryptography entry without sudo says "sudo ist nicht nötig" (`:82-84`) and the static card texts also claim administrator rights (`data/guides/packages.de.json:6,20`). The new `--user` command is the only case where this is wrong. Recommendation: make the privilege note conditional on at least one privileged command, or reword it.
3. **Full run was not evaluated against the existing baseline section.** `--env` is a documented engine parameter (`scripts/verify.sh:3-5`), the `head_of_vibe` section exists (`tests/verify-baseline.json:34`), and GH-360 used `full --tests tests/unit --env head_of_vibe` to reach `BASELINE-OK` (`docs/features/GH-360.md:87-95`). The B5 substitute run used only `--tests tests/unit`, so the engine counted every failure as a regression. The package evidence is honest about this and mitigates it with a baseline reproduction, but a run with `--env head_of_vibe` would have separated known from new failures directly. Process observation only; the orchestrator owns the run choice.
4. **`docs/baseline.md:268` is now partially stale.** It still describes the `/api/guides` commands as coming from the setup plan; the card now also uses doctor remediations and pip. One sentence would keep the API record accurate.
5. **The new feature doc records coverage but no observed results.** `docs/features/B5-systemcheck-paketbefehle.md:56-65` names the test files but not the focused counts/exit codes or the full-run classification; `docs/features/README.md:3` says ticket records keep the verification evidence. The orchestrator's ticket evidence covers it, so this is polish.

## Checked artifacts (verified myself)

- Read in full: `src/vibe/vibe_guides.py`, `src/vibe/vibe_distro.py`, `tests/unit/test_guides.py`, `tests/unit/test_setup_systemcheck.py`, `docs/features/B5-systemcheck-paketbefehle.md`, `docs/verification-baselines.md`.
- Read in relevant regions: `src/vibe/vibe_cli.py:2150-2249`, `src/vibe/vibe_web.py:2295-2334`, `bin/web/nova-setup.js:1090-1144`, `bin/web/nova.css:3625-3642`, `tests/browser/test_guides_ui.py:120-239,400-444,715-752`, `docs/import-manifest.json` (B5 entry and the four program-file entries), `tests/verify-baseline.json`, `docs/known-issues.md:80-109`, `docs/baseline.md:268-269`, `docs/features/GH-360.md:75-97`, `docs/reviews/GH-324-review-1.md`, `.vibe/project.env`, `TICKET-B5.json`, `scripts/check-import-manifest.py`.
- Compared with the start-state copy: `vibe_guides.py` (old fallback key-as-package, no notes), `vibe_distro.py` (no `sudo_available`/`pip_install_command`), `vibe_cli.py` (fixed `"python3 -m pip install cryptography"`), `nova-setup.js` (no `record.note`), the three test files, `docs/features/README.md`, `B5.md`, `scripts/verify.sh` (identical), `tests/verify-baseline.json` (identical, 134 lines), `data/guides/packages.de.json` (identical in the compared region).
- Consistency checks: 46 + 19 = 65 test methods in the two unit modules; 37 + 2 = 39 in `test_bazzite_starter`/`test_core_cleanup`; `.vibe/project.env` has no `VERIFY_TESTS`; the baseline has exactly the two env sections named in the ticket; `head_of_vibe` contains `test_bazzite_starter` with the `StarterError` signature; the known-issues entry pre-exists in the baseline; `docs/features/README.md` changes are exactly the new link and the reused-ID line; the manifest B5 entry lists all 10 declared files; no line in the two source files exceeds 100 characters.

## Accepted evidence (not independently verified)

- All command results: 65 unit tests OK, `test_core_cleanup` 2 OK, `check-import-manifest.py` OK, `verify.sh quick` exit 0, `ruff format --check` exit 0, the single browser case OK.
- The full runs (exit 6 without flags; exit 7 with `--tests tests/unit`, 4084 tests, 121/123 modules), the baseline reproduction of `test_bazzite_starter`, and the statement that `test_core_cleanup` was green on the baseline.
- SHA-256/byte values in `docs/import-manifest.json` (no shell available to recompute them).
- That the coder did not touch tests and that the test agent authored the test changes; that earlier uncommitted work was removed; branch and commit state.

## Remaining risks

- No full run after the formatting fix; only focused checks. The fix was formatting-only, so the risk is low, but "full is green" is not demonstrated.
- The browser suite was not fully run (one case only).
- `sudo_available` is a presence check only; in a user namespace `geteuid()==0` may be namespaced root, and `pip install` without sudo/`--user` can still fail (PEP 668, missing pip). Also outside Linux it always returns true, so Windows/macOS never get the `--user` variant (`vibe_distro.py:154-164`). These are documented/pre-existing limitations, not B5 regressions.

Verdict: PASS
