# Review Report — GH-192 (STO-001), Round 1

**Change set reviewed** (vs. starting commit `91f6cc9`, branch
`feature/korbat/gh-192`): modified `src/vibe/vibe_storage.py`,
`docs/import-manifest.json`, `tests/unit/test_web_routes.py`,
`docs/features/README.md`; new `tests/unit/test_storage_error_handling.py`,
`docs/features/GH-192.md`. `TICKET-GH-192.json` excluded as runtime state.
The complete change set was established and inspected (full diffs + both new
files read in full).

**Evidence note:** Per my reviewer role I did not run tests or linters; all
quoted run output is supplied package evidence. Shell access was limited to
git, so the manifest hash was verified via the project's own gate rather than
recomputation (see below). Static inspection found no contradiction with any
supplied result.

## Satisfied criteria (ticket: "Änderung umgesetzt, bestehende Tests und Linter grün")

**Änderung umgesetzt — verified in the diff at all four sites:**

- Start state (`git show 91f6cc9`) confirms exactly four `except BaseException`
  handlers (`_stage_bytes`, `commit_staged`, `_commit_locked`, `backup_bytes`);
  none remain anywhere in `src/` today.
- Success-flag placement is correct in every site: set immediately after the
  last fallible operation (`chmod` / `os.replace` / re-check+`os.replace` /
  write+chmod block), before `return`. No temp leak on success (staged file is
  returned or moved by design), cleanup only when the flag was not reached.
- Propagation identity: no catch remains;
  `KeyboardInterrupt`/`SystemExit`/`OSError`/programming errors propagate
  unchanged with cleanup still running (lock release via the `locked()` context
  manager is unaffected). Return values and target contents are unchanged.

**Decision 1 (no catch instead of narrowed catch): accepted.** Cleanup-on-
every-exit via `finally` satisfies the ticket's measure; catching nothing
trivially satisfies "only expected exceptions"; nothing is converted into a
normal result. Docstrings state the new contract accurately.

**Decision 2 (`discard_staged` → `discard_quiet` in three sites): justified
and evidenced.** Old `discard_staged` swallowed only `FileNotFoundError`, so a
cleanup `unlink` `OSError` replaced the original failure; `discard_quiet`
preserves it. The new module asserts original-instance propagation (`assertIs`)
with a failing `unlink` at all four sites (the `_stage_bytes` case is a
regression guard — that site already used `discard_quiet`).

**Structure guards and tests: sound, not self-confirming.** The AST guards (no
broad/bare handler module-wide; per-site conditional-`finally` cleanup) are
backed by behavioral tests: failure tests (4 error types × 4 sites via
subTest, target untouched, temp/candidate removed), masking tests, and
success-path tests that would fail if the `finally` discarded valid results.
Existing tests were not weakened: `test_storage.py` is untouched (its
`test_write_error_keeps_original_and_removes_the_temp_file` and
`test_concurrent_saving_allows_exactly_one_writer` exist as claimed);
`test_web_routes.py` changes only two constructor arguments.

**Decision 3 (out-of-ticket test fix): appropriate and correctly scoped.** The
failing `CurrencyUiSettingsTest` inherits `BackendContractsDashboard` (line
1350), one of the two fixed server fixtures; the sibling `DashboardFixture` was
fixed symmetrically — both spawn a real dashboard subprocess writing into the
temp dir, so the same ENOTEMPTY teardown race applies.
`ignore_cleanup_errors=True` is the established repo pattern (12+ fixtures,
e.g. `test_private_server.py:1051`; the AP14 precedent was review-accepted). No
assertions, test bodies, or baselines changed; the second full run is green
without baseline extension.

**Manifest and docs:** `tests/unit/test_import_manifest.py` recomputes sha256 +
byte count for every entry and passed in the supplied runs (within `quick`,
both `full` runs, and the focused 33-OK run), so the new `bytes: 31431` /
sha256 for `vibe_storage.py` match the file; the +1241-byte delta is consistent
with the diff size. The GH-192 entry matches the schema of prior entries
(datum 2026-12-07). **Decision 4: proportional** — V-005.md already documents
exactly the preserved contract ("Schreibfehler beim Staging lässt Ziel und
Rechte unverändert und räumt die temporäre Datei ab"), so no living-doc change
was required; the delivery record is consistent with the code. No secrets or
absolute home paths in new files (test module uses repo-relative paths,
tempfile, and the real `VIBE_STORAGE_LOCK_DIR` override).

**Supplied green results (not rerun by me):** focused runs 14 OK / 51 OK /
33 OK; `quick` exit 0 (108 manifest files); first `full` exit 7 with one new
non-baseline `test_web_routes` teardown failure (diagnosed, fixed locally);
second `full` exit 0, `BASELINE-OK`, 3428 tests, 98/101 with only the three
baseline-accepted sandbox modules failing; ruff clean; pylint with no new
findings and no W0718.

## Blockers

None.

## Suggestions (non-blocking, optional)

1. **Dead code** — `src/vibe/vibe_storage.py:536`: `discard_staged()` no longer
   has any caller in the repo (only doc mentions remain). Suggestion: remove it
   in a follow-up, or leave as-is; harmless either way.
2. **Doc imprecision** — `docs/features/GH-192.md:82-84`: "8 failure entries
   across 3 test methods" — the described breakdown (module guard + 4 per-site
   subcases + 3 masking cases = 8 entries) spans 5 test methods, not 3.
   Cosmetic; the evidence itself is plausible and does not affect acceptance.
3. **Pre-existing, out-of-scope observation** — `src/vibe/vibe_storage.py:556`:
   in `commit_staged`, a `check_expected` failure *before* the `try` leaves the
   staged file behind (identical at the start commit; the module docstring's
   "höchstens eine temporäre Datei" covers it). Suggestion for a future
   package: move the pre-check inside the guarded block or add a conflict-case
   cleanup test.

**Risks/limits:** The module-wide no-broad-handler guard now forbids any future
`except Exception` in `vibe_storage.py` — intentional per the hygiene
direction; behavioral coverage of the `_commit_locked` re-check-conflict branch
relies on the shared `finally` path exercised via the `os.replace` failure test
(acceptable). All run evidence is supplied, consistent with the static
findings.

Verdict: PASS
