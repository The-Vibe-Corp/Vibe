# Focused Review — GH-237, Round 2 (post-Janitor delta)

## Summary
Round 1 ended `PASS`; the code-janitor then changed only comments/docstrings in `src/vibe/vibe_runner.py` (resolving round-1 nit 1) plus the necessitated size/SHA refresh in `docs/import-manifest.json`. I verified the delta is comment/docstring-only and that the round-1-approved behavior contract is intact. **0 Critical, 0 High, 0 Medium; 2 Minor suggestions (non-blocking).**

## Verification results
| Check | Result | Evidence |
|---|---|---|
| Comment on `AGENT_TERM_WAIT_SECONDS` names `_terminate_group` as runtime reader | ✔ | `vibe_runner.py:876–878`; the constant is read at line 908 inside `_terminate_group` on every stop. Exactly one definition (879) and one use (908). |
| `AgentProcess.start` docstring documents the `log_path` call contract; signature unchanged | ✔ | `vibe_runner.py:932–937`: `start(self, argv, env, log_path, *, cwd=None)` — identical signature to round 1; docstring states `run_agent_in` owns the open handle and spawning does not touch the file; body still never uses `log_path` (documentation-only nit-1 resolution, as round 1 suggested). |
| No logic / signature / ordering / exit-code change vs round-1 state | ✔ (read-based) | `run_agent_in` still orchestrates build → clean env → `with _open_log` → spawn (127 on failure) → wait/collect → key sync → return code, with exit codes 2/127/code unchanged. Round-1-cited anchors shifted uniformly: `_main` finally 4462–4463 → 4467–4468 (**+5**), `run_agent_in` 1586–1612 → 1591–1617 (**+5**), `_terminate_group` guard 897–899 → 899–901 (**+2**), `def start` 930→932 (**+2**) — fully explained by the +2 comment lines and +3 docstring lines; no code line moved between the constant and EOF. |
| `run_agent_in` still 27 lines; no `global` statements | ✔ | Lines 1591–1617 = 27 lines by reading; `^\s*global\s+\w` finds zero matches (only the `"global --ours/--theirs"` string literal at 2013); no leftover `AGENT_PID`/`_AGENT_PROC`/`EXTERN_ENDED`. |
| Manifest size/SHA match `src/vibe/vibe_runner.py` | ✔ via supplied check | Manifest entry at `docs/import-manifest.json:2799–2803` = 153876 bytes, sha256 `ab562b43…`; GH-237 record (2485–2491) lists only `src/vibe/vibe_runner.py`; mandatory keys present (`stand: 2026-12-06`). Supplied observed output: `python3 scripts/check-import-manifest.py` → `OK: 106 Dateien …`, exit 0. The script (`scripts/check-import-manifest.py:120–144`) compares exact `st_size` and SHA-256 per entry plus full scope coverage, so exit 0 proves the match. I could not independently recompute the hash/size (see limits). |
| Janitor touched nothing else (tests/docs/reviews/tickets) | ✔ (read-level) | `test_agent_process.py` sits at the exact round-1 line numbers (505, 552–581); all four helpers still module-level (1420/1499/1504/1516) as the AST test asserts; `docs/reviews/` contains only `GH-237-review-1.md`; `docs/features/GH-237.md` / `current/runner.md` match the round-1 state; `TICKET-GH-237.json` unchanged runtime state (in-progress, empty commit). |

## Findings
**Required fixes:** none.

**Suggestions (non-blocking):**
1. `docs/features/GH-237.md` § "Post-review edits" still reads `_Pending review._`. Before commit, record the round-1 PASS and this janitor correction (comment fix, `log_path` docstring, manifest refresh) with its focused verification, per the project rule "record the correction and its focused verification".
2. Ensure the recorded `check-import-manifest.py` / `ruff` runs postdate the janitor's manifest update (the sequencing note "danach Kommentaränderung" is ambiguous); both are one-second local checks — re-run or confirm, and note the result in the delivery record.

## Verification limits
- Shell, Git, and code execution were permission-denied for this read-only session (every attempt). No `git diff`/`git status`, no manifest re-computation. The diff was reconstructed by reading the worktree and cross-checking round-1 line anchors; state above line 876 could not be independently diffed. Manifest bytes/SHA rest on the supplied check output, assessed for plausibility and structure only.

Reviewed revision: current state of the GH-237 package worktree (pre-commit; starting commit b9a9771).

Verdict: PASS
