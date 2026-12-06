# Review Report — GH-190 (RUN-002: Zeile 1215)

## Summary

The change set is small, focused, and correct. `run_agent_in()` in `bin/vibe_runner.py` no longer catches `BaseException`; abort signals (`KeyboardInterrupt`, `SystemExit`) are handled explicitly, the agent process group is stopped on every failure path, and the exception always propagates. The `finally` reset and the normal return path are unchanged. No existing test was modified or weakened (216 additions, 0 deletions in the test file). The three `ValueError` baseline entries were independently corroborated: I reimplemented SHA-256 (validated against the `abc` test vector) and reproduced all three committed signatures exactly from the documented `cryptography`-missing message, so the entries encode the pre-existing environment failure, not a hidden regression. No Critical, High, or Medium finding remains.

**Finding counts:** Critical 0 · High 0 · Medium 0 · Minor 4 (all optional).

## Acceptance criteria

| Criterion | Status | Location | Evidence |
|---|---|---|---|
| `except BaseException` at the problem site is removed | PASS | `bin/vibe_runner.py:1264-1282` | Diff: old `except BaseException:` (3 deleted lines incl. comment) replaced by three handlers. `grep BaseException` finds no occurrence left in `bin/vibe_runner.py`; the base content is proven by the diff hunk itself. |
| Abort signals handled explicitly, cleanup + propagation preserved | PASS | `bin/vibe_runner.py:1266-1271`, `:1283-1285` | `except (KeyboardInterrupt, SystemExit)` → `stop_agent_group(); raise`; `finally` resets `AGENT_PID`/`_AGENT_PROC`; normal return path `return code` untouched. Behavior for KI/SystemExit is identical to before (cleanup + re-raise), now explicit. |
| Existing tests green | PASS (supplied) | `tests/unit/test_local_git_runner.py` (22 OK), `test_run_control.py` (82 OK), `test_import_manifest.py` (8 OK) | Supplied results; test method count reconciles (22 `def test_` incl. 7 new). |
| Linter green | PASS (supplied) | `bin/vibe_runner.py` | `ruff check bin/vibe_runner.py` — all checks passed. `black` not installed; `ruff format --check` deviations are pre-existing and unrelated. |
| Package/full acceptance | PASS (supplied, BASELINE-OK) | `scripts/verify.sh quick`/`package` exit 0; `full` exit 0 `BASELINE-OK`, 3022 tests | Documented in `docs/features/GH-190.md:55-79`. |
| No unrelated changes | PASS | `git status --short`, `git diff` | Exactly 4 modified + 1 untracked file; `--cached` empty; diff hunks are exactly the described areas (15/3, 10/2, 216/0, 15/0). |

## Required fixes

None.

## Optional suggestions (Minor)

1. **Dangling cross-reference** — `docs/features/GH-190.md:68-70`: the doc cites "GH-189 recorded as pre-existing on an unchanged clone of `621e57c`", but no `docs/features/GH-189.md` or `docs/reviews/GH-189*` exists in this branch (GH-189 is listed ahead of GH-190 in `.vibe/project.env:21` but its worktree is gone). The claim is plausible but unverifiable for a later reader. Correction: name the sibling commit/report, or drop the cross-reference and keep the `git archive`-clone reproduction statement as the primary comparison evidence.
2. **Run-count arithmetic** — `docs/features/GH-190.md:62` vs `:74-79`: "78/85 modules passed" on the first run versus "77/85" after the baseline update, with the same 3022 tests. Adding already-failing signatures cannot change test outcomes, so one module (likely flaky `test_sandbox`/`test_bazzite_starter`) changed outcome between runs; the run was exit 0 only because that extra failure is baseline-accepted, so no regression is hidden. Correction: explain the extra failing module or correct the figure.
3. **Trilium wording** — page `GtKrdAYuZssv` states "Es gibt kein nacktes `except:` mehr"; the previous code was `except BaseException:`, not a bare `except:`. The repo doc correctly says "No bare `except:` is used". Correction: drop "mehr".
4. **Missing living-doc link** — `docs/features/GH-190.md` does not link the relevant living feature doc, although the Trilium page names `docs/features/current/runner.md` (which exists and is consistent). Project rule: the delivery record should link relevant feature docs. Correction: add that link.

## Answers to the review questions

1. **Correct and minimal?** Yes. Only the single problematic handler changed; KI/SystemExit get an explicit branch, cleanup, propagation and the normal path are preserved (`bin/vibe_runner.py:1264-1285`).
2. **`except Exception` safety net?** Defensible. It is a concrete class (not `BaseException`), immediately re-raises, and cannot swallow abort signals because KI/SystemExit are handled first and neither derives from `Exception`. It matches the ticket's "concrete exceptions" intent and is behavior-equivalent to the old code for ordinary errors. The preceding `(OSError, ValueError)` handler has an identical body and is therefore redundant, but it documents intent and is not a defect.
3. **Tests meaningful?** Yes. The five behavior tests drive the real `run_agent_in()` with patched `Popen`/`stop_agent_group`/`_stream_agent_output`, assert exactly-once cleanup, propagation, and global reset; the normal-path test asserts no stop. The two AST tests use the existing project convention (`test_vibe_paths.py:825`, `test_setup_vibe.py:122`), reject `BaseException` and bare `except:`, require the signal names, and require `stop_agent_group()` in the failure path. They are neither too broad (scoped to the one `run_agent_in` stream `try`) nor too narrow (structure + behavior complement each other). No existing assertion was weakened.
4. **Baseline addition justified?** Yes. I independently recomputed `sha256(module + "\nValueError\n" + "Neue GitHub-Token können nicht verschlüsselt werden: das Python-Paket 'cryptography' fehlt")` and obtained exactly the committed `f662ed9c…` (test_github), `907f5a44…` (test_github_runner), `8f1ac5ef…` (test_project_view). The source of the error is `bin/vibe_github.py:235-239` (guarded optional dependency); `run_agent_in` is not referenced by any of the three modules, so no real regression is masked. `min_tests` and all pre-existing entries are unchanged.
5. **Manifest / docs / Trilium?** Manifest: GH-190 entry plus updated `bytes`/`sha256` for `bin/vibe_runner.py`, consistent with the `quick` gate (manifest checker recomputes both, exit 0). Feature doc: accurate English delivery record. Trilium page: created under Features (`IjRpjYJTtqam`, parent verified), German, content matches the implementation; only the minor wording issue in suggestion 3.
6. **Blockers?** None.

## Reviewed revision and verification limits

- Reviewed working tree of branch `feature/m0p/gh-190` against start commit `621e57c` (4 modified files + untracked `docs/features/GH-190.md`).
- I did **not** run tests or gates (read-only review). All suite/gate outputs are supplied evidence, treated as such.
- Shell access was restricted to read-only Git commands, so I could not re-run `ruff`/`pytest`/`verify.sh`; I did not recompute the manifest size/SHA of `bin/vibe_runner.py` (covered by the supplied `quick` exit 0). The baseline signatures and the SHA-256 algorithm were verified independently in JS against the standard test vector. A reference log `/dev/shm/gh190-ref-report.log` exists but was not read before the step limit; the remaining evidence gaps are limited to the optional suggestions above.

Verdict: PASS
