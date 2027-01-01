# GH-474 independent review — round 10

## Scope and evidence

Reviewed the complete working-tree change set against `f8dac1b` on `feature/korbat/gh-474`: 11 modified files and 10 new files (`docs/features/GH-474.md` plus reviews 1–9). `git status --short` showed no additional paths, and `git diff --check f8dac1b` was clean. I inspected the production changes, round-9 regressions, test-only load-stability changes, documentation, manifest, and previous reviews. I made no changes and ran no tests.

The following results are **supplied, not reproduced**: chat 136 OK, including four concurrent copies run twice; assistant integration 14 OK with 5 skipped; sandbox 103 OK with 14 skipped; core cleanup 2 OK; Ruff formatting for 57 files; test-first red history through round 9 with 136 tests and 4 intended failures; `quick`, `full`, and `package` exit 0; and `full` reporting 4896 tests across 126/126 modules without a baseline override.

## Round-9 High finding — resolved

The first-stat zombie C→D→E counterexample no longer consumes clean confirmation passes:

- `_scan_tree()` maintains per-tracker `(pid, starttime)` `known_zombies`; a newly observed table zombie sets `scan_churn`, while an already known zombie does not (`src/vibe/vibe_chat.py:1234-1243`). The set is initialized with the tracker at `src/vibe/vibe_chat.py:1151-1159`.
- `_agent_tree_has_live_pid()` uses call-local `known_zombies`; a new zombie marks the pass unresolved, and known zombies are skipped without churn (`src/vibe/vibe_chat.py:1055-1093`). Its 24-attempt bound still returns blocking/live on exhaustion.
- `_tree_gone()` resets its clean-pass count on `scan_churn` and fails closed after 16 attempts (`src/vibe/vibe_chat.py:1484-1509`). Initial capture retains its 16-attempt bound and marks unresolved capture unreliable (`src/vibe/vibe_chat.py:1175-1192`).
- Consequently, C’s first-stat zombie invalidates the first pass and D’s first-stat zombie invalidates the next. A subsequent enumeration can discover live E through its inherited token or captured ancestry; E then either keeps local confirmation unresolved or is added for stop signalling. Known C/D zombies cannot repeatedly manufacture clean passes because a zombie cannot fork another generation after becoming known.

The four regressions exercise the intended unreaped-zombie ordering:

- Natural completion and replacement rejection: `tests/unit/test_chat.py:6508-6623`.
- Orphan reconciliation and replacement rejection: `tests/unit/test_chat.py:6629-6758`.
- Cancel and timeout, including E’s death and survival of foreign parent P: `tests/unit/test_chat.py:6760-6891`.
- The helper now permits `reap_children=False` (`tests/unit/test_chat.py:1813-1886`), and the enumeration hook waits for C/D to become dead **or zombies** before their first production stat returns (`tests/unit/test_chat.py:2384-2430`). Natural/orphan tests assert that live E keeps the record running and prevents spawn; stop tests require terminal completion only with E dead.

The supplied four-intended-failure red run and subsequent 136-test green run support that these assertions exercise the fixed behavior.

## Other changes since round 9

The `test_gates` wait-margin increases and bounded `TemporaryDirectory` cleanup retries in `test_demo`, `test_project_view`, `test_web_api_security`, and `test_agent_management` do not weaken behavioral assertions. Cleanup failures still propagate after their deadlines.

## Acceptance assessment

- **Cancel/timeout leaves no job process and no contradictory completion:** **Supported** for the documented, observable Linux `/proc`/pidfd process-tree model by the stop coordination, confirmation loops, and natural/cancel/timeout regressions. The round-9 false-terminal counterexample is closed.
- **Reject replacement while an old process is not demonstrably ended; leave foreign processes untouched:** **Supported** by the natural/orphan zombie regressions, replacement-no-spawn assertions, surviving-foreign-parent assertions, and the unchanged pidfd signalling path. No new foreign-process signalling defect was found.

Real bwrap and kernel namespace/cgroup containment remain unexercised; the bounded userspace mechanism and token-clearing/discoverability limitations are disclosed in `docs/features/GH-474.md` and `docs/features/current/support-chat.md`. The ticket expressly permits process-group/process-tree modeling instead of real bwrap, so this remains a evidence limitation rather than a new blocker.

No Critical, High, or Medium findings remain. No optional suggestions.

Verdict: PASS
