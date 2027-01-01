# GH-474 independent review — round 8

## Scope and evidence

Reviewed the complete working-tree change set against `f8dac1b` on `feature/korbat/gh-474`: seven modified files and eight new files (`docs/features/GH-474.md` and reviews 1–7). `git status --short` showed no additional paths, and `git diff --check f8dac1b` was clean. I inspected the production changes, relevant existing and new tests, documentation, manifest, and previous reviews. I made no changes and ran no tests.

The following results are **supplied, not reproduced**: chat 128 OK, including four concurrent copies; assistant integration 14 OK with 5 skipped; sandbox 103 OK with 14 skipped; core cleanup 2 OK; Ruff formatting for 57 files; the documented test-first red history, including round 7’s 128 tests with 4 intended failures; `quick`, `full`, and `package` exit 0; and `full` reporting 4888 tests across 126/126 modules without a baseline override. Real bwrap and kernel namespace/cgroup containment remain unexercised under the supplied environment constraints.

## Round-7 follow-up

- The specific **post-environ external-subreaper ordering** is now addressed: `_vanish_is_suspicious()` unconditionally marks observed post-snapshot vanishes as churn (`src/vibe/vibe_chat.py:970-1002`), and both confirmation loops reset their clean count and fail closed at the six-attempt bound (`src/vibe/vibe_chat.py:1072-1082`, `1451-1460`).
- The four new regressions are present. Natural completion and orphan recovery assert that E keeps the job running and rejects replacement; cancel/timeout assert that E is dead before terminal completion and that external parent P survives (`tests/unit/test_chat.py:5581-5850`, `5852-6026`).
- The cancel/timeout helper reaches its second in-`_tree_gone` table call before injecting the chain and pausing D, so the requested second-pass stop coverage now exists (`tests/unit/test_chat.py:5896-5977`).
- Documentation now discloses userspace `/proc` confirmation, bounded churn, and unavailable kernel containment. However, the wording correction is only partial, as detailed below.

## Blocking findings

### High — Fork/exit during `_proc_table()` enumeration still permits false terminal confirmation

**Locations:** `src/vibe/vibe_chat.py:1095-1111`, `1182-1193`, `1266-1285`, `1059-1081`, `1445-1459`; terminal callers at `745-758`, `1725-1726`, and `2024-2045`. Insufficient ordering coverage at `tests/unit/test_chat.py:2303-2349`.

`_proc_table()` silently skips a numeric PID returned by `os.listdir("/proc")` when its first `_proc_stat()` read finds that it has disappeared:

```python
info = _proc_stat(pid)
if info is None:
    if _proc_read_error(pid):
        return None
    continue
```

No enumeration-churn state is recorded. Consequently, `_proc_environ_token()`, `_post_token_liveness()`, and the new `_vanish_is_suspicious()` check are never reached for that process.

A remaining C→D→E counterexample is:

1. The captured leader/PIDs are gone; uncaptured token-bearing C is alive under external subreaper P.
2. Pass 1’s `listdir()` returns C but not future D. After `listdir()` returns and before C’s first `stat`, C forks D into a new session, exits, and is reaped. D is absent from the names list; C is silently omitted at lines 1103-1110. With no other changes, this counts as clean pass 1.
3. Pass 2 repeats the ordering with D: `listdir()` returns D but not future E; D forks E, exits, and is reaped before its first `stat`. Both D and E are absent from the usable table, so this counts as clean pass 2.
4. `_tree_gone()` returns `True` at lines 1457-1459, or `_agent_tree_has_live_pid()` returns `False` at lines 1079-1081, although token-bearing E remains alive.

The monitor can therefore persist `done`/`job.exit`, cancel/timeout can persist their terminal states without ever signalling E, and orphan reconciliation can authorize a replacement while E lives. This directly leaves both acceptance criteria violated.

The round-7 hook pauses only inside `_proc_environ_token()` (`tests/unit/test_chat.py:2314-2349`), after table construction, so the supplied green tests do not exercise this earlier window.

**Required correction:** propagate enumeration churn from `_proc_table()`—at minimum, a PID present in the returned `listdir()` names but vanished before its first `stat`—instead of silently treating it as a clean omission. Initial capture must fail closed; local and orphan confirmation must reset the clean-pass count and retry within the existing bound, failing closed at that bound. Add deterministic regressions that pause after `listdir()` and before the first `stat` for both C→D and D→E, covering natural completion, cancel, timeout, and orphan recovery. This is a specific implementable fail-closed correction; it does not depend on obtaining the unavailable kernel backend.

### Medium — Absolute documentation guarantees remain despite the corrected caveat text

**Locations:** `docs/features/GH-474.md:8-10`; `docs/features/current/support-chat.md:217-220`, `297-300`, `463-481`.

The feature outcome still says cancel and timeout stop the “complete chat job process tree” including delayed forks. The living document says delayed forks are “therefore added” and that the mechanism “prevents” replacement while a delayed descendant lives. These unqualified claims contradict both the enumeration counterexample above and the document’s own narrower userspace-membership caveat. The specific environment-clearing limitation recorded at `docs/features/GH-474.md:241-250` is also absent from the living document.

**Required correction:** qualify these outcome and living-document statements with the actual bounded userspace confirmation behavior and remaining membership limitations, including descendants that clear the inherited token. Do not claim complete-tree or replacement guarantees while those cases can produce terminal confirmation.

## Acceptance assessment

- **Cancel/timeout leaves no job process and no contradictory completion:** **NOT VERIFIED**. Stop-state coordination and the supplied ordinary-tree tests support consistent states, but the enumeration counterexample permits terminal completion with E alive.
- **Reject replacement while an old process is not demonstrably ended; leave foreign processes untouched:** **NOT VERIFIED** for replacement protection because local and orphan confirmation retain the counterexample. The supplied pidfd and living-outsider tests continue to support the ordinary foreign-process signalling path; no new foreign-process signalling defect was found.
- **Round-7 regressions and verification evidence:** the requested post-environ and second-clean-pass cases are present, and the supplied gates are green, but they do not cover the enumeration-time ordering above.

## Optional suggestions

None.

Verdict: CHANGES REQUIRED
