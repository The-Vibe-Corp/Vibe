> Orchestrator note: saved as `B2-review-2.md` because `B2-review-1.md` is the
> PASS review of an earlier, unrelated B2 ticket (AGENTS.md availability). The
> report below is reproduced verbatim from the independent reviewer.

# B2 Review Runde 1

**Package:** B2 — Runner closes a ticket despite a failed final verification (branch `feature/vibe/b2`, base `0012cb6`)
**Scope:** the change set named in the assignment (5 runner modules, 4 test modules, `docs/features/B2.md`, `docs/features/B2-agentsmd-verfuegbarkeit.md`, `docs/import-manifest.json`)
**Method and limits:** This session has no shell tool, so I could not run `git diff`/`git status --short`, the tests, or `check-import-manifest.py`. I compared the worktree against the package baseline copy (`vibe-B2-kb7a7d51-baseline`), traced every affected caller, and re-derived the evidence arithmetic from the repository sources. Hash/byte equality of the manifest and test runs remain supplied evidence, not independently reproduced.

## Findings

| # | Severity | Finding | Evidence (file:line) | Verdict |
|---|---|---|---|---|
| 1 | — | Acceptance: on `verify_rc != 0` nothing is finalized; ticket and worktree stay untouched. `finish_closed_package` no longer writes the ticket or cleans up; it only defers state and records it. | `src/vibe/vibe_runner.py:2867-2911` (deferral), `:2914-2950` (finalize), `:4768-4795` (success branch finalizes before `register_finish(0)`), `:4796-4810` (failure branch never finalizes) | PASS |
| 2 | — | All three `finish_closed_package` callers propagate a finish failure (`stop=1`) and none of them finalizes directly. | `src/vibe/vibe_runner.py:4267-4275` (local), `:4331-4353` (auto-merge), `:4375-4379` (direct merge) | PASS |
| 3 | — | GH-233 order preserved in the deferred path: proof write → worktree cleanup → branch unregister. | `src/vibe/vibe_runner.py:2921-2949` | PASS |
| 4 | — | `confirm_done` hardening: `normalize` requires it for a `done` transition; `update` forwards it; an already-done ticket without a state change stays implicitly confirmed; `close()` is unchanged. | `src/vibe/vibe_tickets.py:431-537`, `:654-691`, `:694-726` | PASS |
| 5 | — | Caller audit of the new `confirm_done` rule: `sync-ticket` CLI (`vibe_packages.py:1633-1645,2044-2056`), tmux `package_close` (`vibe_tmux.py:105`, default), issue sync (`vibe_issues.py:335-341,350,500`), demo (`vibe_demo.py:145`), `read_ticket_file` (`vibe_tickets.py:832`), `add` (`:646`). No transition to `done` exists on an unguarded path. | as listed | PASS |
| 6 | — | Selection: handed-off packages are excluded from candidates and count as done for dependencies. | `src/vibe/vibe_runner.py:1243-1268`, `src/vibe/vibe_packages.py:611-652` (`skip \|= closed` at `:643`, `done` set at `:650-652`) | PASS |
| 7 | Medium | The `stop` and `paused` branches also finalize (`done` write + worktree removal) although no final verification ran on those paths. This is documented and keeps the pre-existing report contract (`ReportTest` expects F1 closed after a blocked F2), but it keeps a "done without final verification" window: if no later run verifies the integration state, the ticket stays done despite a failed run. It does not contradict the literal acceptance criterion. | `src/vibe/vibe_runner.py:4690-4715`, `:4716-4742`; rationale in `docs/features/B2.md:29-32`; report contract `tests/unit/test_runner_package_gates.py:294-307` | Documented deviation, not blocking |
| 8 | Minor | The closing report lists a package as "Geschlossen" as soon as the handoff happens, even when finalization is later skipped (verify failure), so a failed run can print both "Geschlossen: F1" and "Offen: F1". | append `src/vibe/vibe_runner.py:2900-2907`; rendering `:2996-3007`; failure path `:4796-4810` | Open (minor) |
| 9 | Minor | `summary.skip` duplicates the package already passed via `--closed`; harmless but redundant. | `src/vibe/vibe_runner.py:2898`, `:1246-1249`; `src/vibe/vibe_packages.py:643` | Open (benign) |
| 10 | Minor | Test gaps: no focused test for `select_package(closed=...)` (exclusion and dependency credit), for a failing `sync_work_notes` during finalization, for bookkeeping updates on an already-done ticket, or for the stop/pause finalization. | `tests/unit/test_worknotes_sync.py:584-687` (no `closed=` case; no `closed=` occurrence in `tests/`); `src/vibe/vibe_runner.py:2921-2929`; `src/vibe/vibe_tickets.py:676-680`; `docs/features/B2.md:85-90` names only the multi-package case | Open (minor) |
| 11 | Minor | `sync-ticket --no-confirm-done` on a done ticket raises an uncaught `ValueError` (traceback) instead of a clean `FEHLT:` message. | `src/vibe/vibe_packages.py:1633-1645`; `src/vibe/vibe_tickets.py:531-535` | Open (minor) |
| 12 | Minor | `B2.md` says `package close` and the tmux merged-PR path pass confirmation at their call sites; they actually rely on `sync_ticket`'s default `confirm_done=True`. | `docs/features/B2.md:47-52`; `src/vibe/vibe_tmux.py:105`; `src/vibe/vibe_packages.py:334` | Open (minor) |
| 13 | Minor | After `B2.md` was rewritten, two indexes still describe it as the AGENTS.md ticket and the preserved old record is unindexed. | `docs/features/README.md:82`; `docs/features/current/agents-models.md:265`; `docs/features/B2.md:1`; `docs/features/B2-agentsmd-verfuegbarkeit.md:1` | Open (minor) |
| 14 | Minor | The living work-package doc is now stale: it says the runner closes a ticket after a successful auto-merge and describes the store write at package finish, not after final verification; the done invariant also omits the confirmation rule. | `docs/features/current/work-packages.md:38-40`, `:42-47`, `:55-57` | Open (minor) |
| 15 | Note | `docs/reviews/B2-review-1.md` already exists: it is the PASS review of the earlier B2 (AGENTS.md availability, `feature/korbat/b2`). Saving this report to that path would overwrite another ticket's evidence; a suffixed name is advisable. | `docs/reviews/B2-review-1.md:1-36` | Open (process) |
| 16 | Note | Manifest: the B2 change entry exists and lists the 5 changed source files plus `B2.md`; the `files` array has exactly 135 entries, matching the documented "OK (135 files)". All five changed source entries differ from the baseline manifest (bytes and SHA-256 were refreshed). Exact hash equality could not be recomputed in this session. | `docs/import-manifest.json:2-15`, `:3482`, `:3512`, `:3547`, `:3607`, `:3777`; baseline manifest `:3469`, `:3499`, `:3534`, `:3594`, `:3764` | Structurally PASS; hash not independently verified |

## Evidence consistency

- The focused command's "34 tests" is exactly reproducible from the class contents: NormalizeTest 9 + AddUpdateDeleteTest 10 + TicketTeamTest 3 + IntegrationVerificationTest 3 + AutoMergeRunnerTest 3 + SyncTicketCommandTest 5 + PackageCloseTest 1 = 34.
- The full-run command is internally consistent: the worktree `.vibe/project.env` indeed has no `VERIFY_TESTS`/`VERIFY_ENV`; without `--tests` the engine exits 6 (`scripts/verify_engine.py:697-703`), and without a label no baseline section matches (`:569-577`). `tests/verify-baseline.json:34-40` does contain `head_of_vibe` with `tests.unit.test_bazzite_starter`. The `VERIFY_RESULT` format matches the engine (`:830-835`). The deviation from "full without flags" is justified by the runner-owned configuration and did not change any file, threshold, or baseline.
- The RED evidence is plausible against the baseline code (ticket written before verification; `confirm_done` did not exist), and the new tests assert observable behavior (store state, worktrees, REST merge), not internals.

## Residual risks

- Stop/pause finalization can leave a ticket `done` before any final verification (finding 7).
- Worktrees of handed-off packages accumulate until the end of the run (limited by `MAX_PACKAGES`), and in the auto-merge path the session mapping is forgotten before finalization, so a failed verification preserves the worktree but not necessarily a resumable session.
- The manifest hash equality and the green test runs were not reproducible in this review session; they rely on the supplied evidence (the structural checks above are consistent with them).

Verdict: PASS
