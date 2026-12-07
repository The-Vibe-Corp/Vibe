# Review Report — GH-186 "Narrow the eight broad exception handlers in the GitHub module"

**Scope reviewed.** Independent read-only review of the uncommitted change set in `/var/log/custom/vibe-dev/worktrees/vibe-GH-186-sy2g4hl4` (branch `feature/korbat/gh-186`, HEAD = start commit `41cf2dd`). I inspected the complete tracked diff (`git diff`, plus `git diff -U0` for exact start-state line numbers) and both untracked files, and read in full: all eight narrowed handlers in `src/vibe/vibe_github.py` with their surrounding functions and every helper they call (`read_config`/`read_env_file`, `git()`, `_http_json`, `GitHubError`, `vibe_paths.resolve`/`ConfigError`, `branch_name`, `token_for_rest`, `credential_for_git`), the new `tests/unit/test_github_error_handling.py` (19 tests), `docs/features/GH-186.md`, the `current/github.md` "Failure handling" section, the README index entry, the `import-manifest.json` diff, and the `GH-258-review-1.md` edit. All 39 `except` clauses in the module were enumerated: none is broad, none is bare. `git status --short` shows exactly the 7 listed files; `TICKET-GH-186.json`, `.vibe/` and `tests/verify-baseline.json` are untouched.

**Summary.** The implementation is correct and complete. All eight broad handlers are narrowed exactly as recorded in the design decision; every expected operational failure is still covered (`GitHubError` and `ConfigError` are `ValueError` subclasses; `git()` converts subprocess failures into return codes internally; `_http_json` wraps network/JSON errors into `GitHubError`), message prefixes, credential masking and result shapes are unchanged, and no waiver or stale broad-catch comment remains. Unexpected defects now propagate; in all runner paths they land in the run log via the CLI-subprocess traceback (`vibe_runner.py` `_run_logged`/`_capture_stdout` + `_append_text(config.log, …)`), in the web path via the server's default error handling — this satisfies the ticket's "Unerwartetes protokollieren" reasonably; a logging catch-all would have reintroduced the very handler the ticket removes. I judge the design decision (option A) as meeting the ticket. **One Medium finding remains: the delivery record's red-evidence counts are not reproducible** and misstate the package's test-first evidence.

## Findings

### Blockers (Medium)

1. **Medium — `docs/features/GH-186.md:91-95` (also repeated in the supplied evidence summary): the red-run counts are wrong.**
   - *Claim:* "Red evidence on the start state: 14 of 19 tests failed … The five remaining behaviour tests were already green."
   - *Derived actual outcome* (start state `41cf2dd` + the final test file, deterministic from its control flow): **6 of 19 test methods fail** — the 3 structural guard methods and the 3 propagation methods — and **13 behaviour methods pass**. The "14" is exactly the number of FAIL *entries* in verbose output when subTest failures are counted separately: 1 (`test_no_handler_catches_exception_or_is_bare`) + 3 waiver-marker subTests + 7 per-function subTests of `test_each_narrowed_function_names_its_expected_errors` + 3 propagation tests = 14; "5" is then just 19−14 arithmetic. No behaviour test can fail on the start state: every behaviour expectation (result shape, message prefix, fallback) is produced identically by the old broad catch.
   - *Consequence:* the package's permanent record misstates its own test evidence — it implies eight behaviour tests were red before the change (i.e., that behaviour changed), when only the structural/propagation guards were red. An auditor re-running the red experiment gets 6/13 and contradicts the record.
   - *Required fix:* restate the sentence with method-level counts (e.g., "6 of 19 test methods failed — the three structural guards, whose subTests flag every site and waiver marker, and the three propagation cases; the 13 behaviour tests were already green"), or re-run the red experiment against `41cf2dd` and record the observed counts. I could not re-run the red experiment myself (read-only role); the derivation above is static but exact.

### High
None.

### Medium
None beyond the blocker.

### Non-blocking (assessed, no action required)
- **Out-of-ticket edit `docs/reviews/GH-258-review-1.md`:** accepted. One literal personal home path replaced with the established `/home/nutzer/` placeholder; statement and verdict unchanged. This follows the documented precedent (`docs/reviews/AP6-Korbat-review-2.md` records the `/home/nutzer/`-Praxis and an identical neutralization for AP6-review-1) and is the sanctioned "localized documentation defect" path in AGENTS.md.
- **Full-run limitation (run 2 exit 7 → no third run):** assessed sufficient, not a blocker. Run 2's only failure was `test_release`, caused solely by a literal home-path example in the new `GH-186.md`; after removing that documentation line, the exact failing modules pass focused (`test_release` + `test_repository_hygiene`, 25 tests OK) and `quick` is exit 0. The delta after run 2 is documentation-only, the content scan is content-based, and AGENTS.md forbids a third full per package. Residual risk is negligible; runner gates run the full suite separately regardless.
- **"Unerwartetes protokollieren" judgment:** met. The module has no logger by design; propagation surfaces defects with full tracebacks — logged into the run log on every runner path (`ensure-mergeable`, `github-complete`, `github-merge` are CLI subprocesses whose stdout+stderr are appended to `config.log`), and visible on the web/CLI caller paths. The record documents the rationale and the deliberate end of the unconditional "wirft niemals" contract.

### Suggestions (non-blocking, optional)
1. `merge_pull_request`'s inner re-raise (non-405/409 `GitHubError` from the PUT at `vibe_github.py:1593`) landing in the outer handler is verified statically (GitHubError ⊂ ValueError → `:1608`), and the outer handler itself is covered by `test_rest_failures_report_a_failed_merge` — but no test exercises the re-raise path specifically (GET succeeds, PUT raises). A small case would lock it.
2. Two pre-existing docstrings in the same module still claim "wirft niemals" although unexpected errors can propagate from them: `connection` (`:1054`, which has no handler at all) and `pull_integration` (`:1116`). Out of this ticket's eight-handler scope and pre-dating the change; a follow-up could align them for consistency.

## Acceptance criteria

| Criterion (ticket) | Status | Evidence |
| --- | --- | --- |
| Änderung umgesetzt (concrete catches, waivers removed) | Supported | All eight handlers narrowed — verified at exact start-state lines 338, 1198, 1280, 1424, 1504, 1591, 1638, 1690 via `git diff -U0`; the delivery record's scope-note table matches all eight exactly. Zero `except Exception`/bare `except:`/`BLE001`/`broad-exception-caught` markers remain in the module. Expected-failure coverage verified per site (see summary). |
| Bestehende Tests grün | Supported (supplied) | 395 existing unit tests OK across the five GitHub-related modules; full run 2: all modules green or baseline-accepted; the two content-scan modules fixed and verified focused (25 OK). Not re-run by me. No existing test asserted the broad-swallow behaviour (grep over `tests/`), so nothing needed weakening. |
| Linter grün | Supported (supplied) | `ruff check`/`ruff format --check` clean; pylint without W0718/BLE001. Not re-run by me; statically, no waiver markers remain, so the former invalid-noqa warnings cannot recur. |

The delivery record is otherwise accurate (scope-note line table verified exact; "What changed" table matches the diff; manifest entry text matches the implementation; the `current/github.md` section matches the code), except for the red-evidence counts in blocker 1.

## Verification observed

- **Verified statically by me:** complete diff and untracked files; all 39 except clauses; exception-type coverage per handler; mask/shape/prefix preservation in the diff; the `merge_pull_request` re-raise landing; test-file structure (19 methods = 3 structural + 13 behaviour + 3 propagation), hermetic isolation (stubbed `git`/`_http_json`, isolated env, no network), and no weakened expectations; start-line table via `git diff -U0`; `/home/nutzer/` precedent; manifest entry wording.
- **Supplied only — not re-run by me (test execution and hashing are outside my permitted tools):** the red run and its counts, the 19-test green run, the 395-test green run, `ruff`/`pylint`, `verify.sh quick` (108 manifest files) and full runs 1–2, and the `sha256sum`/bytes match of `src/vibe/vibe_github.py` against the manifest entry (`e33506d5…74819`, 85920 bytes — the quick gate validates these against the working tree).

## Reviewed change set

- Modified: `src/vibe/vibe_github.py` (8 handlers narrowed, waivers/comments removed, 6 docstrings softened), `docs/import-manifest.json` (GH-186 entry + new bytes/sha256), `docs/features/current/github.md` ("Failure handling" section + link), `docs/features/README.md` (index entry), `docs/reviews/GH-258-review-1.md` (one-line home-path placeholder).
- New: `tests/unit/test_github_error_handling.py` (19 tests), `docs/features/GH-186.md` (delivery record).
- Unchanged as claimed: `tests/verify-baseline.json`, `TICKET-GH-186.json`, `.vibe/`.

Verdict: CHANGES REQUIRED
