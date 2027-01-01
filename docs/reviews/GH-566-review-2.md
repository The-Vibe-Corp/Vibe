# GH-566 Review — Round 2

## Focused re-review — round 2

The previous fork-safety blocker is **resolved**. No new Critical, High, or Medium finding was introduced.

- **Callback correctness:** `src/vibe/vibe_chat.py:2213-2228` registers an `after_in_child` callback when supported. It replaces the queue, worker reference, and worker lock with newly constructed objects without acquiring any inherited lock. Subsequent worker startup and queue access use those reset globals (`2245-2268`, `2296-2298`), so the child neither waits on the old lock nor consumes requests queued before the fork. Platforms without `register_at_fork` are explicitly documented as lacking this protection.
- **Held-lock regression:** `tests/unit/test_assistant_integration.py:1531-1589` deterministically holds the actual worker lock across `fork()`. The parent uses a five-second pipe wait, kills and reaps a stuck child with a further bounded wait, and asserts both `SPAWNED` and clean child exit. This directly exercises the former deadlock.
- **Inherited-queue regression:** `tests/unit/test_assistant_integration.py:230-291` uses a fresh interpreter, queues a marker-writing request before forking, and requires a fresh child spawn without executing that request. The outer test at `1594-1614` adds a 20-second bound and checks both successful output and marker absence. The supplied red results—inherited-lock hang and `INHERITED_REQUEST_EXECUTED`—show that both tests exercise the original defects.
- **Documentation and manifest:** `docs/features/GH-566.md:38-42,59-64` and `docs/features/current/support-chat.md:592-598` accurately describe the reset and its platform limit. `docs/import-manifest.json:14,5493-5496` updates the package rationale and refreshes the previous byte count and SHA-256 fields. Hash correctness is supported by the supplied green verification rather than independently recomputed here.

Supplied evidence, not rerun by this reviewer: both fork tests failed before the reset and pass afterward; fork tests repeated 10/10 and the thread-lifetime test 5/5; integration reports 31 tests OK with five skips; chat reports 136 OK; final unflagged full verification reports 4,974 tests, 127/127 modules, and exit 0. The count consistently reflects the two added tests. The expected fork `DeprecationWarning` and baseline `ResourceWarning` do not alter the result.

Optional suggestions: none.

Verdict: PASS
