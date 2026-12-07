# Review Report — GH-209 (Reassigned GitHub issues are removed locally)

**Reviewed change set** (branch `feature/korbat/gh-209`, base `429e91d`, working tree, uncommitted):
- `src/vibe/vibe_issues.py` (modified, +81/−31)
- `tests/unit/test_github_issues.py` (modified, +127/−2, additive)
- `docs/features/AP3-Korbat.md` (modified, additive cross-reference + limitation update)
- `docs/import-manifest.json` (modified: `aenderungen` entry + hash/bytes refresh)
- `docs/features/GH-209.md` (new, untracked)

All five files were read in full; the complete diff against `429e91d` was inspected, including the untracked feature doc. Evidence marked "supplied" below comes from the orchestrator/tester; I did not re-run test suites (my shell access is limited to read-only git commands), and I inspected the code and tests directly instead.

## Criteria assessment

**Reassigned issue removed locally under assignee filter** — Satisfied. `sync_issues` Phase A2 (`src/vibe/vibe_issues.py:364-381`) runs after the pull phase and before the push phase, only under `if assignee:`. It re-loads the store, deletes non-done tickets with a `github` number absent from `by_number` (the assignee-filtered remote map) and not in `tombstones`, via the normal `vibe_tickets.delete` path (protected, conflict-retried, digest-guarded — `src/vibe/vibe_tickets.py:692-709`). Proven by `test_reassigned_issue_is_removed_inside_the_assignee_scope` (GH-101 removed, GH-102 kept, `removed == 1`).

**No GitHub close/tombstone on removal; reassignment back recreates** — Satisfied. Phase A2 calls only `vibe_tickets.delete`, never `close_issue`/`mark_github_deletion`, so Phase A recreates the ticket on a later sync. Proven end-to-end by `test_reassigned_issue_reappears_when_assigned_back` (delete in round 1, recreate with `github == 101` in round 2). This test would fail if a tombstone had been used, since Phase A skips tombstoned numbers (`vibe_issues.py:326`).

**`done` tickets kept; tombstones untouched; no deletion without filter** — Satisfied. Phase A2 skips `state == "done"` and tombstoned numbers; the whole phase is gated on `assignee`. Proven by `test_done_ticket_linked_to_a_reassigned_issue_is_kept` (the local record carries `github=103` plus commit/test, i.e. a genuine GitHub-linked done ticket with a valid done invariant) and `test_linked_ticket_outside_the_remote_list_survives_without_assignee_scope` (regression guard against over-deletion; passes by design pre-fix as stated — legitimate as a guard, not manufactured red).

**Paging completeness** — Satisfied. `list_issues` (`vibe_issues.py:89-116`) pages with `per_page=100` + `page`, PR filtering after paging, and stop conditions that cannot skip data on real GitHub semantics: every page is fully processed before the break decision; `len(results) < page_size` (first observed raw length) is correct because GitHub returns fewer items only on the last page; empty page and `not fresh` (duplicate-page guard via `seen`) both terminate without data loss; a proxy capping `per_page` below 100 still works because comparisons use the observed size. A mid-pagination `GitHubError` propagates before any store write, so a partial list can never trigger deletion. The fake slices after state/assignee filtering (`tests/unit/test_github_issues.py:291-295`), faithfully emulating GitHub server-side filtering with raw page lengths. Proven by `test_list_issues_follows_pages`. `list_issues` has exactly one caller (`sync_issues`), so the blast radius is contained.

**Stats contract / message** — Satisfied. `removed` added to the stats dict and docstring; `sync_message` reports `%d nicht mehr zugewiesen entfernt` only when non-zero, in the module's German style. The three contract updates are purely additive (`contract` tuple at `test_github_issues.py:1546-1549` with exact-set assertion, `STAT_KEYS` at 2212, docstring 8→9 at 2932). No existing assertion was weakened — the entire test diff is additive apart from those contract extensions and the fake's backward-compatible `page_size=None` default.

**Evidence** — Supplied and sufficient. Supplied: `python3 -m unittest tests.unit.test_github_issues -v` → Ran 98, OK; `bash scripts/verify.sh full` → exit 0, 3446 unit tests, 3 baseline modules, RESULT: BASELINE-OK (env `pi-aarch64-py3.14-namespaces`). Per AGENTS.md, full covers the unit suite, which is the relevant suite for this backend change; integration/browser suites are unaffected. Red evidence (4 of 5 new cases failing pre-fix for the intended reasons) is supplied and consistent with my code reading: the removal, re-creation, and paging cases depend on the new behavior; the done case's pre-fix failure stems from the missing `removed` key (its keep-assertion was trivially true pre-fix), which is acceptable red evidence for the new contract. The manifest/quick gates green (exit 0) support manifest consistency — note I could not independently recompute the SHA-256 (no hashing tool within my git-only shell allowance); the recorded `bytes: 24687` / new sha for `src/vibe/vibe_issues.py` are the only manifest-covered change, since manifest scopes (`docs/import-manifest.json:3162-3172`) cover production code only, not docs/tests.

**Docs** — Satisfied. `docs/features/GH-209.md` matches the implementation point for point (phase placement, exemptions, no-tombstone rationale, message text, paging semantics, material limitation). `docs/features/AP3-Korbat.md` changes are additive except the §7 pagination line, which correctly replaces AP3's own superseded limitation with a fix note and link — no other ticket's evidence overwritten.

## Blockers

None.

## Suggestions (optional, non-blocking)

1. **Suggestion** — `tests/unit/test_github_issues.py:2271` (and class docstring at 2267): still says "genau die acht Vertragsschlüssel" while `STAT_KEYS` now has nine; the sibling docstring at 2932 was updated. One-word docstring fix; the assertion itself (`assertEqual(STAT_KEYS, set(stats))`) is correct.
2. **Suggestion** — The new `sync_message` part `"nicht mehr zugewiesen entfernt"` (`vibe_issues.py:452-453`) is not asserted by any test. A one-line assertion in one of the new cases would pin the user-visible message.
3. **Suggestion** — No pagination test places a PR at a page boundary to prove the stop logic counts the raw (unfiltered) response length. Current tests prove completeness, but a PR-last-item-on-page case would guard the raw-length semantics the doc promises.
4. **Nit** — In `list_issues` (`vibe_issues.py:105-110`), an item without a `number` is counted as `fresh` on every page. Unreachable with real GitHub (every issue object carries `number`) and harmless downstream (`int(... or 0)` is dropped in `sync_issues`), so only the theoretical no-new-entry guard is slightly weakened for malformed servers.
5. **Suggestion** — `docs/features/GH-209.md` §Verification records quick/package but not the stronger `verify.sh full` → BASELINE-OK run that was performed; adding one line would make the doc's evidence trail complete.

## Notes on judged materiality (no findings)

- Deleting tickets with active sessions/worktrees: `vibe_tickets.delete` is the established deletion path also used by the manual delete actions (`vibe_projects.py:374,468`, `vibe_web.py:2402,2446`); worktree/session registries live outside `tickets.json` and are unaffected by record removal. Automatic deletion under an explicit user-configured scope, with the user having explicitly chosen DELETE, is consistent with existing semantics.
- Open blocked/waiting/draft tickets linked to a reassigned issue are also removed (not only `open`/`in-progress`): this matches the ticket's explicit DELETE decision and the documented scope semantics.
- A remote-closed-and-reassigned issue deletes the still-open local ticket instead of marking it done — the documented consequence of the chosen scope semantics, with done tickets that were already synced kept as evidence.

Verdict: PASS