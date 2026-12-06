# Review Report — GH-241 (RUN-106): Narrow remaining broad exception handling, name unnamed values

## Summary

The package narrows the last three broad `except Exception` handlers in `src/vibe/vibe_runner.py` (`_wait_and_collect`, `_mcp_disabled_stubs`, `remove_continued_sandbox_state`), adds `log_only` reporting where errors were swallowed silently, and introduces four named module constants replacing the magic literals (128, 129/130/143 via `128 + signal`, 127, 65536, 0.2). The full change set (5 modified + 2 new files) was inspected against start commit `ada89ca`, the ticket, SPEC/AGENTS, and the actual source. All ticket acceptance criteria are supported by direct code inspection; behavior preservation was verified by reading (numeric values and cleanup paths unchanged). No Critical, High, or Medium findings. Re-execution of tests/manifest check/ruff was attempted but permission-denied in this review session; those results are treated as supplied evidence only (internally consistent with the static inspection).

Finding counts: Blocker 0 · High 0 · Medium 0 · Non-blocking/Minor 2 (both suggestions).

## Findings

### Blockers (must fix)

None.

### Non-blocking

None beyond the two suggestions below.

### Suggestions (optional, do not block)

1. **runner.md could state the removed safety net explicitly** — `docs/features/current/runner.md:76-78` describes the expected-failure path (`OSError`, `ValueError`, `subprocess.SubprocessError` → stop server/agent group, log `Agenten-Streamfehler`, propagate) but does not say that *unexpected* exceptions in the stream error path are no longer cleaned up immediately at that point (cleanup then happens only at the run-level `finally` in `src/vibe/vibe_runner.py:4646-4648`). The delivery record `docs/features/GH-241.md:60-63` discloses this honestly and precisely, and the run-level `finally` (`_stop_agent_and_server`) still covers unexpected errors, so there is no orphan risk — this is a wording suggestion only.
2. **Theoretical new failure mode in the sandbox cleanup handler** — `src/vibe/vibe_runner.py:4674-4678`: the handler now calls `log_only`, which itself appends to `config.log` and could raise `OSError` if the run log becomes unwritable at run end (the old `except Exception: pass` could not fail). Risk is negligible because the same log is appended throughout the run; noting for completeness, no change demanded.

## Acceptance criteria check

| Criterion | Status | Location | Evidence |
|---|---|---|---|
| No `except Exception: pass` remains; no broad handler / bare `except:` left | **PASS** | whole file | Grep over `src/vibe/vibe_runner.py`: all 68 `except` clauses are named; zero `except Exception`, zero bare `except:`, zero `BaseException`. The three ticketed sites are now `except (OSError, ValueError, subprocess.SubprocessError)` (line 1540), `except (OSError, ValueError, RecursionError, TypeError)` (line 2281), `except (OSError, subprocess.SubprocessError, ValueError)` (line 4674). All log via `log_only` before re-raise/return; no `BLE001`/`pylint disable` leftovers. |
| Constants instead of literals at the named sites (ARCH-006) | **PASS** | `vibe_runner.py:79-83, 841, 1023-1034, 1144, 1518-1526, 1584, 1598, 1612` | `SIGNAL_EXIT_BASE=128`, `COMMAND_NOT_FOUND_EXIT=127`, `STREAM_CHUNK_SIZE=65536`, `SERVER_START_POLL_SECONDS=0.2` defined and used; grep confirms no remaining numeric 128/129/130/143/65536/0.2 literals (all `127` matches are the string `127.0.0.1`). `65535`/`MAX_TCP_PORT` correctly **not** invented: the literal does not exist in this file (verified by grep); port validation lives in `vibe_paths.py:117`, `vibe_mcp.py:501`, `vibe_opencode.py:203`, `vibe_web.py:647`. This is accurately documented in `docs/features/GH-241.md:20-23`; no unused constant added. |
| Non-goal: no abort-behavior change | **PASS** | `vibe_runner.py:1023-1034, 1530-1554, 1557-1599, 4646-4648` | `SIGNAL_EXIT_BASE + SIGHUP/SIGTERM/SIGINT` = 129/143/130 on POSIX (unchanged values); `_shell_code` and `_stream_agent_output` keep `128 + (-code)`; `_spawn` still returns 127 on failed start; chunk size and server poll interval numerically unchanged. `KeyboardInterrupt`/`SystemExit` keep their separate cleanup-and-propagate branch; the `finally` state reset is unchanged. Named stream errors still call `stop_private_server` + `agent.stop()` before re-raising. `remove_continued_sandbox_state` still early-returns without `continue_session` and stays non-fatal. The removed broad safety net is ticket-intended narrowing and is honestly documented (`GH-241.md:60-63`); unexpected errors are still stopped by the run-level `finally` at 4646-4648. |
| Ticket test: sandbox cleanup failure appears in log, run still ends normally | **PASS** (design verified; green result supplied) | `tests/unit/test_runner_error_handling.py:107-218` | `SandboxStateCleanupTest` drives the real `remove_continued_sandbox_state` with a patched `_capture_stdout_silent_stderr` raising `OSError` / `subprocess.SubprocessError`: asserts no exception escapes, `--remove-state` was invoked, and `config.log` contains `Sandbox` + the error text. Non-raising = run end unaffected (function sits in the run `finally`). Static RED analysis matches the supplied evidence (on start state: `except Exception: pass` swallows silently → log assertions fail; 8/9 failures expected, matches claim). |

Test-quality review (review focus 3): the AST guards are proportionate — the broad-handler guard enforces exactly the ticket acceptance (whole-file walk, catches tuple members and bare `except:`); `calls_named(handler, "log_only")` enforces "log before re-raise"; `numeric_literals` guards assert only *specific* literals are absent, so no over-rigidity, and no false positives exist in the current code (verified: the guarded functions contain no stray target literals). Existing expectations were not weakened — `test_local_git_runner.py` keeps the OSError/ValueError/KeyboardInterrupt/SystemExit cases via the unchanged `_assert_stream_error_cleans_up_and_reraises` helper and adds a separate SubprocessError case with extra log assertions. MCP behavior tests use the real loaded runner module and real `RunConfig`; RED claim (green on start state because the old handler already logged) is consistent with the code.

## Verification observed

Run by me (read-only, in the package worktree):
- `git status --short`: exactly 5 modified + 2 untracked files, matching the declared change set; no unrelated edits; baseline files untouched.
- `git diff ada89ca --stat` and full diffs of all five modified files (reviewed line by line).
- Full static review of both new files (`tests/unit/test_runner_error_handling.py` 440 lines, `docs/features/GH-241.md`).
- Greps confirming: no `except Exception`/bare `except:`/`BaseException` in `vibe_runner.py`; no leftover 128/129/130/143/127/65536/65535/0.2 literals; no `BLE001`/`pylint`/`noqa` remnants; `subprocess` imported; `log_only` defined at line 499; `RunConfig.continue_session` exists.

**Verification limits (important):** every non-git command was permission-denied in this review session (`python3 -m unittest ...`, `python3 scripts/check-import-manifest.py`, `python3 -m ruff check ...`, even `echo`). I therefore could **not** independently re-run the focused unittest commands, the manifest check, ruff, `verify.sh quick`, or the full run. Those results (51 tests OK; 17 OK agent-process; manifest OK 107 files; ruff clean; quick exit 0; full = BASELINE-OK exit 0, 3375 tests, 92/98 modules, six known baseline modules) are **supplied team evidence only**. I corroborated them statically: the RED pattern (9 tests / 8 failures; 1 signal-handling failure; MCP green) matches what the test design must produce on the start state; the six baseline modules match the committed baseline records of GH-237/239/240; `tests/verify-baseline.json` is not part of the change set. The manifest bytes/sha256 for `vibe_runner.py` (160292 / `5a46fc3f…`) could not be recomputed by me; the checker script (`scripts/check-import-manifest.py`) does verify them against the live file when run. The GH-241 manifest entry itself is structurally consistent with prior entries (same fields, correct date 2026-12-06, accurate description). Trillium documentation is outside this repository and not reviewable here.

## Reviewed revision / change set

- Branch `feature/m0p/gh-241`, start commit `ada89ca`, uncommitted worktree state:
  - Modified: `src/vibe/vibe_runner.py`, `docs/import-manifest.json`, `docs/features/current/runner.md`, `tests/unit/test_local_git_runner.py`, `tests/unit/test_mcp_disable.py`
  - New: `docs/features/GH-241.md`, `tests/unit/test_runner_error_handling.py`

Verdict: PASS
