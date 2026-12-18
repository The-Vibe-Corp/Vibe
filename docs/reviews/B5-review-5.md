# B5 Review 2 — independent re-check of the round-2 delta

> Round 2 of the **new** B5 package ("System-check package commands from internal
> check keys", GH 368). The plain files `B5-review-1.md` … `B5-review-3.md` belong to
> the older, closed B5 (package-branch closure) under the reused ID; this record
> continues the numbering as `B5-review-5.md`. The round-1 report of this package is
> `docs/reviews/B5-review-4.md` (the reviewer was handed the short name; only this
> path reference was corrected by the orchestrator).

**Ticket:** B5 (P0, bug, GH 368) — system check: package commands from internal check keys
**Package worktree:** `vibe-B5-9irg7yl6`, branch `feature/m0p/b5` (branch/commit state NOT verified: no Git operations were run)
**Review basis:** the round-1 report (`docs/reviews/B5-review-4.md`), the complete worktree, the start-state copy `vibe-B5-9irg7yl6-baseline`, `TICKET-B5.json`, the feature records and the manifest
**Method:** read-only (`read`/`glob`/`grep`). This runtime has no shell tool, so I executed nothing; every command result below is supplied evidence unless marked *verified myself* (static reading only).

## Summary

The round-2 delta is correct and proportionate. The two behavioural fixes (conditional `privilege_note`, conditional `no_sudo` note) implement exactly what round-1 findings 2 and F-004 asked for, the janitor changes are behaviour-neutral, and the test additions are deterministic and do not weaken the existing contract. All five round-1 findings are addressed, four of them fully and finding 5 partially (the feature doc now records results, but two of the recorded numbers are stale). Remaining items are minor documentation/UI polish; none blocks the ticket.

## Round-1 findings status

| # | Round-1 finding | Status in round 2 |
|---|---|---|
| 1 | German doctor labels in the English card | **Handled as documented limitation** (`docs/features/B5-systemcheck-paketbefehle.md:89-91`). Acceptable: the ticket has no localization AC, and `_PACKAGE_LABELS` is German too, so the "neutral label" alternative would not localize either. |
| 2 | Contradictory privilege note next to `pip --user` | **Fixed in code** (`src/vibe/vibe_guides.py:453-461,542-546`). *Verified myself*: the note is only set when at least one displayed command contains the exact token `sudo`. |
| 3 | Full run not evaluated against an existing baseline section | **Addressed by the final run** `full --tests tests/unit --env head_of_vibe` → `BASELINE-OK`, exit 0 (accepted evidence). `--env` is documented (`scripts/verify.sh:3-5`) and the `head_of_vibe` section exists (`tests/verify-baseline.json:34-40,117-120`). *Verified myself* that both named modules are in that section. |
| 4 | `docs/baseline.md` stale for `GET /api/guides` | **Fixed** (`docs/baseline.md:268` now names the per-check/per-OS mapping, pip for Python packages and doctor remediation for internal keys). *Verified myself.* |
| 5 | Feature doc without observed results | **Partially addressed**: results are now recorded, but they are outdated (see Minor 1). |

## Findings

### Critical

None.

### High

None.

### Medium

None.

### Minor

1. **Feature-doc verification numbers are stale.** `docs/features/B5-systemcheck-paketbefehle.md:64-65` still says `65 tests OK`, and `:73-79` records only the exit-6 run and the exit-7 substitute run (4084 tests), not the final `--env head_of_vibe` run (4086 tests, `BASELINE-OK`, exit 0). The current count is 67 (48 + 19, *verified myself* by counting test methods), and 4084 + 2 = 4086 matches the two added tests. The round-1 finding asked for observed evidence; the doc now has some, but not the final ones. One update would keep it trustworthy.
2. **Static card texts still claim administrator rights for the user-local pip command.** `data/guides/packages.de.json:6,20` and `packages.en.json:6,20` say the command needs administrator rights, while a `pip install --user` entry now correctly says sudo is not needed. The dynamic privilege note was fixed; the static step text is generic and pre-existing (not part of the B5 manifest), but it is the same contradiction round-1 finding 2 mentioned. A neutral wording ("if the command needs administrator rights…") would close it.
3. **Container entries render two messages.** `bin/web/nova-setup.js:1118-1121` renders `label` ("… (Container)") as a note, and `:1124-1127` renders the backend container `note` as a second note. Cosmetic, pre-existing rendering structure; the new `note` field makes the duplication visible. F-005: acceptable as a limitation, not worth a payload change.
4. **`note` is always present but documented as optional.** The backend always emits `note` (possibly `""`, `src/vibe/vibe_guides.py:447`), the doc says "optional" (`docs/features/B5-systemcheck-paketbefehle.md:40`) and the JS treats it as optional. F-006: semantically fine (empty = absent); a wording precision at most.
5. **Pre-existing known-issues entry now contradicts the final run.** `docs/known-issues.md:86-94` says the full gate "cannot produce a green or `BASELINE-OK` result in this worktree"; the final B5 run reached `BASELINE-OK` with `--env head_of_vibe`. The entry predates this package (confirmed against the baseline in round 1) and the browser-inclusive run it describes is still different, but the entry could be narrowed.

## Checked artifacts (verified myself, static reading)

- `src/vibe/vibe_guides.py` in full: `_needs_admin` (exact `shlex` token, handles `None`, empty and malformed commands, no substring false positives such as `sudoers`), the `no_sudo` rule at `:433` (`""` for brew/winget or when sudo is available), the hoisted `packages`/`container` initialisation at `:420-421` (equivalent: every branch that changes them still assigns them), `privilege_note` at `:542-546` (key retained with `""`).
- `tests/unit/test_guides.py` in full: the adapted `test_command_action_carries_commands_and_privilege_note` keeps the German privilege-note text as an exact positive assertion (`:936-940`); `test_privilege_note_only_when_a_displayed_command_uses_sudo` (`:942-1019`) pins the sudo state at the real seam `mock.patch.object(vibe_distro, "sudo_available", …)` (module attribute is looked up at call time, so the patch is effective); `test_no_sudo_note_only_for_commands_that_need_sudo` (`:713-754`) passes `sudo` explicitly, so it is host-independent, and its red rationale is correct by inspection: the old rule `note = "" if resolved_sudo else notes["no_sudo"]` would have produced a non-empty note for macOS.
- Test-method counts: round 1 documented 46 + 19 = 65; now 48 + 19 = 67, so two were added and none removed.
- `tests/unit/test_setup_systemcheck.py`: no `inspect`/`pick`/`os.`/`platform.` leftovers; imports `re, sys, tempfile, types, unittest, Path, mock` are all used; `_sudo_available` (`:449-453`) calls the documented injection parameters directly and the 4-case table plus the 2 non-Linux systems are unchanged in substance.
- `src/vibe/vibe_distro.py:144-181` (`sudo_available`, `pip_install_command`) and `src/vibe/vibe_cli.py:2226-2234` (doctor detail uses the same pip function as the card).
- `bin/web/nova-setup.js:1102-1132`: the only consumer of `privilege_note` and entry `note`; both are checked for truthiness, so `""` renders nothing and is backward-safe.
- `docs/baseline.md:268`, `docs/features/B5-systemcheck-paketbefehle.md`, `docs/import-manifest.json` (B5 entry `:4-19` lists the three test files and `docs/baseline.md`; the `vibe_guides.py` file entry at `:3856-3860` carries the stated 21013 bytes / `0eeef4b0…`), `docs/known-issues.md:86-109`, `tests/verify-baseline.json`, `scripts/verify.sh:1-17`.
- No baseline/gate entries exist for `test_guides`, `test_setup_systemcheck` or `test_core_cleanup`, and I saw no evidence of changed gates or thresholds.

## Accepted evidence (not independently verified)

- All command results in the handoff: 67 unit tests OK, `ruff format --check src/vibe`, `check-import-manifest.py` OK, `verify.sh quick` exit 0, the single browser case OK, and all three full runs including the final `BASELINE-OK` run (4086 tests, 2 failed modules, exit 0). I could not execute anything in this runtime.
- The byte counts and SHA-256 values in the manifest (not recomputable without a shell).
- Test authorship (tester-only changes) and the "no assertion weakened" guarantee beyond what I could read; without a round-1 snapshot I can only confirm that no test method disappeared and that the assertions I read are exact, not relaxed.
- Branch/commit state and the statement that no unrelated work was disturbed.

## Remaining risks

- The browser suite was not run fully; only the changed case was executed.
- `sudo_available` is a presence check only (namespaced root, PEP 668, missing pip are not detected), and outside Linux it always returns true, so macOS/Windows never get the `--user` pip variant (`src/vibe/vibe_distro.py:154-164`). Pre-existing and documented.
- The static card texts and the container double message remain as cosmetic inconsistencies (Minor 2 and 3).
- Without a round-1 snapshot I cannot prove that no undisclosed change happened between rounds; everything I read matches the described delta.

Verdict: PASS
