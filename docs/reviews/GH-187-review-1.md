# Review Report — GH-187 (Independent Review, Round 1)

**Change set inspected** (worktree `vibe-GH-187-jsp0ak_4`, branch `feature/korbat/gh-187`, base 75facf9):
- `src/vibe/vibe_mcp.py` — behavior-preserving decomposition of `test_local`/`test_remote` (two diff hunks only, lines ~896–1080 and ~1221–1421; no other region touched)
- `tests/unit/test_mcp_test.py` — additive +54 lines (2 imports, 3 new test cases; diff is pure additions)
- `docs/features/GH-187.md` (new), `docs/features/README.md` (index entry), `docs/import-manifest.json` (size/SHA-256 update + GH-187 entry)
- `TICKET-GH-187.json` excluded as runtime state, per instruction.

**Evidence basis:** supplied check output (unittest 23 OK, ruff check/format green, import-manifest 108 files match, `verify.sh package` exit 0, `verify.sh full` exit 0 BASELINE-OK) plus my own line-by-line static equivalence analysis of the full diff. I did not rerun checks (read-only review; the two permitted `full` runs were already consumed). The known-issues flake entry for `tests.unit.test_settings` pre-exists from GH-203 — `docs/known-issues.md` is not part of this diff, consistent with the supplied note.

## Satisfied criteria

**"Change implemented" — transport/handshake/diagnostics separation, behavior-preserving.** Verified line by line against the base revision:
- Decomposition is genuine: 9 new module-level units (`_LocalTransport`, `_local_initialize`, `_local_tools`, `_local_no_reply`, `_LOCAL_EXIT_HINTS`; `_RemoteTransport`, `_remote_initialize`, `_remote_tools`, `_remote_protocol_hint`, `_remote_http_failure`, `_remote_url_failure`, `_remote_failure`) split along transport/handshake/diagnostic lines. `test_local` is now 24 lines (1151–1174), `test_remote` 22 lines (1400–1421) — matching the doc's figures.
- All observable values are byte-identical: every `steps`/`notes`/`error`/`hint` string (including `_LOCAL_EXIT_HINTS` vs. the original literals, tail-text and truncation-note concatenation order, and the exited-process branch correctly omitting the truncation note), all categories, limits, tools/server handling, `ok`, and the `_finish` call on every exit path (redaction/truncation preserved).
- Side-effect order preserved: local — cwd/env resolution → Popen (same kwargs) → pgid → reader threads → "Transport:"/"Prozess gestartet:" steps → initialize → notifications/initialized → tools/list → `_close_process` in `finally`; remote — url/headers resolution (still before the OAuth note) → initialize → session-id/protocol-version headers → `initialized` notification (same `(HTTPError, OSError, TimeoutError)` catch) → tools/list.
- Exception classification order preserved: `_remote_failure` dispatches HTTPError → TimeoutError → URLError → broad, matching the original except-clause order and subclass semantics (HTTPError still precedes URLError; TimeoutError is never a URLError subclass, so the reordering as `isinstance` chain is equivalent). `_remote_http_failure`/`_remote_url_failure` reproduce the original bodies verbatim, including the `detail` read/close and the `" – " + detail[:300]` append. The local `wait()` loop, queue/truncation state, and BrokenPipeError handler (`stderr_text()[-300:]` ≡ `"".join(errbuf)[-300:]`) are unchanged.
- Public signatures unchanged (`test_local(entry, cwd)`, `test_remote(entry, name)`); the only caller (`test()`, line 1474) and all shared helpers (`_fail`, `_finish`, `_stderr_tail`, `_read_http`) are untouched. The single `proc.poll()` call in the exited-branch (previously two) yields the same exit code and is strictly more consistent — no observable change.

**"Existing tests and linter green."** Supplied: `tests.unit.test_mcp_test` 23 tests OK; ruff check + format check green; package and full gates green (BASELINE-OK, only the three documented pre-existing baseline failures). Test quality: the three new cases are hermetic (loopback `ThreadingHTTPServer` for http 500; patched `urllib.request.urlopen` with `gaierror`/`SSLError`-wrapped `URLError` for dns/tls — no network), each covers one distinct relocated classification branch, and the TLS case additionally asserts secret redaction. Assertions on `result["hint"]` are valid (`_fail` sets that key); the 500-case asserts the generic HTTP hint (URL/Proxy/protocol wording), correctly distinguishing it from the 404/auth branches. No existing assertion was weakened or removed.

**Documentation and manifest accuracy.** `docs/features/GH-187.md`: outcome table matches the actual helpers, line counts verified, verification list matches the supplied results; correctly links to living MCP docs and needs no behavior-doc change since no behavior changed. `docs/import-manifest.json`: GH-187 entry text accurately describes the decomposition; updated bytes/SHA-256 for `vibe_mcp.py` confirmed by the supplied manifest check (108 files match). Scope discipline: no unrelated changes; no new dependencies; pylint `disable` comments carried over appropriately.

**Residual risk from uncovered relocated branches:** the local exited-process message and the remote `timeout`/generic `network` URLError sub-branches still have no dedicated regression cases. These branches carry text and flow identical to the base revision (verified statically) and lacked dedicated tests before the change as well, so risk is unchanged from the status quo ante — noted below as optional, not blocking.

## Blockers

None.

## Minor suggestions (non-blocking)

1. `docs/features/GH-187.md` ("Behavior preserved" section): the sentence "A comparison run loaded the original and refactored modules and matched complete result dictionaries for 20 local and remote scenarios" records a differential check whose method/results leave no persisted artifact. Suggestion: keep a short note of how scenarios were generated, or rely on the (already recorded) unit suite plus static equivalence. The claim is consistent with the green suite and my own diff analysis, so no correction is required.
2. Same file: the claim that the preceding pylint findings (`too-many-locals`, `too-many-branches`, `too-many-statements`) no longer point at either function is not backed by a configured gate (pylint is not part of `scripts/verify.sh` or `pyproject.toml`). Suggestion: drop the sentence or record the pylint output it is based on.
3. Optional future test work (not this ticket): dedicated cases for the remote `timeout`/`network` classification and the local exited-process diagnostic would close the remaining pre-existing coverage gaps in the relocated code.

Verdict: PASS
