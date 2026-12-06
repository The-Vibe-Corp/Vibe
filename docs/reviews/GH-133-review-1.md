# GH-133 — Review round 1

Reviewer: independent code-reviewer. Scope: full change set on
`feature/m0p/gh-133` from start commit `e97fce6` through the working tree,
including the new `docs/features/GH-133.md` and Trillium note `z5WvKNeF9uF8`.
The reviewer read current file contents; shell/Git commands were denied in its
session, so the diff was not re-executed there. Evidence below is a mix of
reviewer observation and the coordinator's supplied check output.

## Findings

- **[Medium] Run-start → in-progress propagation gap.** `nvpStartRunPoll`
  (`bin/web/nova-project.js:277–304`) refreshes only the run pill, start/stop
  buttons and resume-busy state. Backend run start marks the package
  `in-progress` (`bin/vibe_packages.py:1173–1206`), but a background start does
  not refresh the work view, so the card can remain rendered as Ready, still
  draggable and without the running badge until a later render. The button path
  does call `NV.render()` (`nova-project.js:2557–2560`), but an API/runner start
  does not. Requirement 2 asks for consistent updates after changing ticket
  status.
  Required fix: sync the work view on a run-state transition (e.g. render once
  when `running` flips), without adding a render on every poll.
- [Minor, optional] `docs/features/GH-133.md:115` says the full run was not
  repeated after documentation edits; the coordinator re-ran `quick` and
  `package` afterwards, which is consistent. No action required.
- [Minor, optional] The Trillium note content could not be re-read in the
  reviewer session; treat that write as unverified there. The coordinator
  created it successfully and confirmed the returned content.

No Critical or High findings. No missed UI `/api/ticket` state-change call site
was identified: UI state changes converge on `nvpMoveTicketState`, the board
drop, or the detail save → `nvpSyncCardState` → `nvpRefreshPriority`. No draft
ID leak into persisted order and no accidental running-card movability were
found in the reviewed handlers. Documentation reads were consistent with the
implementation.

## Acceptance criteria (partial restatement)

| Criterion | Status | Evidence |
|---|---|---|
| Running badge and no reorder interaction | Supported | `nova-project.js:198–209, 457, 469–499, 673–737, 795–800, 885–889, 1286–1675`; new browser cases green per supplied output |
| Board/strip one source of truth for UI flows | Supported with one gap | `__nvWork` shared state, `nvpApplyPriority`, `nvpPersistOrder`, `saveOrder`; see Medium finding for background run start |
| Drafts have no priority, legacy safe | Supported | `vibe_tickets.py:461–467`, `vibe_packages.py:386–396, 1338–1457`, `vibe-web.py:1954–1973`; unit/browser cases green per supplied output |

## Verification and Exit 7 assessment

Supplied observed output: tester red phase `5 tests / 6 failures` and
`11 tests / 8 failures`; after implementation `176 unit tests` with only three
baseline-known `NovaWaitingSurfaceTest` failures, `72 browser tests OK` for
`PrioritizationRulesTest` plus retargeted GH56/GH67 cases, `30 test_project_ui`
tests with an unchanged failure set at `e97fce6`; `node --check` OK;
`check-import-manifest.py` OK (71 files); `quick` and `package` Exit 0;
`full` Exit 7 with `2830 tests, 64/79 modules passed, 15 failed`.

The four flagged signatures are acceptable for handoff: `test_release`
(`31cf3e67…`) and `test_repository_hygiene` (`dc16b000…`) reproduce identically
at the starting commit in the same environment (stale baseline);
`test_github_issues` (`ee89e04a…`) already fails at HEAD with the same five
stale static assertions and only the printed `nvpTicketCard` excerpt changed;
`test_private_server` (`4898f355…`) is load-sensitive and its alternate
signature is accepted in another committed baseline section. No GH-133 file is
named in any failure. The baseline was deliberately left unchanged, following
the GH-131 precedent. This does not block handoff.

## Required next step

Fix the Medium run-start propagation gap with tester-owned regression evidence,
rerun affected checks, and obtain a focused round-2 review.

Verdict: CHANGES REQUIRED
