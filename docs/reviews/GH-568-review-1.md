# GH-568 independent review — round 1

## Change set and evidence

Reviewed branch `feature/korbat/gh-568` against starting commit `0bc62d0`. The complete change set is:

- New `docs/adr/chat-job-lifecycle.md`
- New `docs/features/GH-568.md`
- Modified `docs/features/current/support-chat.md`
- Modified `docs/features/README.md`
- Modified `docs/import-manifest.json`

I read both new files in full and inspected the tracked diff and Git status. There are no code or test changes and no unrelated files.

The manifest already lists `docs/reviews/GH-568-review-1.md`, and the delivery record says its review link will be updated after the review is saved. Per the orchestrator’s instruction, this expected post-review completion is not treated as a defect.

## Acceptance criteria

| Criterion | Assessment and evidence |
|---|---|
| ADR in repository, maintainer-approved, linked from `support-chat.md` | **Satisfied.** The ADR is marked Accepted and cites approval at `docs/adr/chat-job-lifecycle.md:3,13-15`; the link is present at `docs/features/current/support-chat.md:128-132`. I inspected `q20ea203950ea.json` and `q20ea203950ea.answer.json`: option A confirms all four proposed decisions at the cited timestamp. The characterization of the `web` respondent as the maintainer is supplied evidence. |
| D1–D4 scope and explicit decision wording | **Satisfied.** Timeout/no reattach, single-dashboard lock, optional best-effort sandbox, and total timeout are explicit **Decision (Entscheidung)** statements at ADR lines 41-44, 66-73, 101-110, and 137-147. No unresolved `ggf.` wording was found; “optional” describes the required sandbox decision, not an undecided point. Code inspection supports the principal claims in `vibe_chat.py:2188-2201,2363-2388`, `vibe_web.py:181-240`, and `vibe_assistant.py:710-748`. |
| Six states as table and diagram | **Satisfied structurally.** All required states are defined at ADR lines 162-182; T1–T15 and the Mermaid diagram appear at lines 190-228. |
| Every code state change maps to a transition-table row | **NOT VERIFIED as a complete criterion.** The mutation sites in `start_job`, `_finish`, `_reconcile_orphan`, and the stop helpers were inspected, but the T9/T15 failure-path mismatch below prevents confirming the table as a complete and accurate mapping. |
| Versioned job-file schema, fields, required/optional status, legacy defaults | **Supported overall.** ADR lines 268-355 document implicit schema version 1, all 19 writer fields, reader defaults, significant `agent_tree` key presence, and non-persisted fields. These principally match `vibe_chat.py:519-651`. One optional nested-default clarification is listed below. |
| Non-goal: no code changes | **Satisfied.** Git status/diff contain documentation only. |

## Blocker

### Medium — T9/T15 and the persistence-failure invariant contradict orphan-reconciliation fallback behavior

- **Locations:** `docs/adr/chat-job-lifecycle.md:200,206,259-261`; implementation at `src/vibe/vibe_chat.py:750-761,781-798`.
- **Evidence:** T9 and T15 require that “the reconciled write is accepted,” and the invariant says persistence failures never trigger a successful terminal state. However, `_reconcile_orphan` assigns `reconciled["state"] = "error"` before attempting persistence. If `_persist_record` returns `False`, lines 760-761 return the currently readable record **or, when that read returns `None`, the already-reconciled terminal `error` record**. `_effective_job` can then expose that record through `job_view`.
- **Impact:** The binding ADR misstates observable behavior on a reconciliation-write failure/read-failure path. A reader could reasonably rely on the documented guarantee that the job remains non-terminal, while the implementation can return a terminal `error`/`job.failed` view without an accepted reconciled write. This leaves the state-mapping acceptance criterion unsupported.
- **Required correction:** Align T9/T15 and the persistence-failure invariant with the actual branch: distinguish an accepted persisted transition from the fallback public/local terminal projection, including the “current record if readable, otherwise reconciled record” behavior. Alternatively, add explicit transition rows for that fallback. Because this package is docs-only, the simplest correction is to amend the ADR and have the tester cross-check that specific failure path; if fail-closed behavior was intended instead, that would require a separately authorized code change.

## Optional suggestion

- **Minor — clarify the nested `progress` default:** ADR line 297 says invalid progress objects read as `null`. In `vibe_chat.py:433-443`, a non-object, non-string/empty tool does produce `null`, but an object with a valid tool and missing/invalid `at` produces `{"tool": ..., "at": 0.0}`. Consider stating those two cases explicitly so the schema’s nested legacy default is unambiguous.

## Supplied verification

The following results were **supplied and not independently rerun**:

- `python3 scripts/check-import-manifest.py`: exit 0, 143 files OK.
- `bash scripts/verify.sh package`: exit 0.
- `bash scripts/verify.sh full`: exit 0; 4974 tests, 127/127 modules, zero failed modules.
- Focused documentation/manifest tests and `verify.sh quick`: supplied as passing after the documentation corrections.

For a docs-only package, the configured gates plus existing feature tests are procedurally adequate; no new test per ticket is required. I also inspected relevant existing assertions for orphan recovery, partial files, terminal persistence, and stop failures. No assertions were changed or weakened. The green supplied gates do not resolve the semantic ADR/code mismatch identified above.

Verdict: CHANGES REQUIRED
