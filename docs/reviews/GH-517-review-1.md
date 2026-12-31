# Review — GH-517 (round 1)

**Change set reviewed:** working tree against starting commit `f3beb88` (`git status --short`, `git diff f3beb88`), plus untracked `docs/features/GH-517.md`. 27 modified tracked files + 1 new file:
- 24 historical Markdown files (`docs/features/GH-415.md`, 23 `docs/reviews/GH-*.md`): 26 changed lines / 29 path occurrences, purely `/home/<user>/` and `/home/<user>-test/vibe` → `/home/nutzer/`.
- `tests/verify-baseline.json`: removal of the two `head_of_vibe` `AssertionError` entries for `tests.unit.test_release` and `tests.unit.test_repository_hygiene`.
- `docs/features/GH-517.md` (new), `docs/features/README.md` index link, `docs/import-manifest.json` GH-517 `aenderungen` entry.

No test code, check scripts, or scan rules were modified; no manifest-scoped file changed, so no size/hash refresh was required.

### Acceptance criteria

**AC1 — 26 personal home paths replaced with neutral placeholders, historical meaning preserved, no deletions, no weakened rules: PASS**
- Independently verified the complete diff: every one of the 26 changed lines in exactly the 24 files named in the ticket is a path-prefix substitution only. Counts (26 lines, 29 occurrences, one `/home/<user>-test/` case in `docs/features/GH-415.md:75`) match the ticket and `docs/features/GH-517.md`.
- `/home/nutzer` is the established repository placeholder (`scripts/build-release.py:73-83` `PLACEHOLDER_USERS` includes `nutzer`; precedent in `docs/reviews/GH-186-review-1.md`, `AP6-Korbat-review-2.md`, and many existing docs).
- Repo-wide grep found no remaining `/home/<user>/` or `/home/<user>-test/` paths in repository content (only `.git`'s gitdir pointer, which is git-internal and outside content scans). Two historical mentions of `/home/vibe` without a trailing slash (`docs/reviews/GH-71-review-1.md:16`, `B15-review-1.md:80`) predate this package and are not matched by `HOME_PATH_RE`.
- Historical statements, verdicts, commands, and line numbers remain intact; `tests/unit/test_release.py` and `tests/unit/test_repository_hygiene.py` are untouched, so assertions were not weakened.

**AC2 — `python3 -m unittest tests.unit.test_release tests.unit.test_repository_hygiene` green: PASS (supplied evidence)**
- Supplied run: 25 tests OK (1 skipped); full-run split `test_release` 14 OK, `test_repository_hygiene` 11 tests (1 skipped). Not re-run by this reviewer per assignment.

**AC3 — Baseline entries removed per `docs/verification-baselines.md`: PASS**
- `git diff f3beb88 -- tests/verify-baseline.json` removes only the two specified entries under `envs.head_of_vibe`; `version`, `min_tests: 2500`, the other `head_of_vibe` entries, and the `pi-aarch64-py3.14-namespaces` section are unchanged. Removal follows "Remove an entry only after its module passes" using the supplied green focused runs; no `--write-baseline` or signature weakening.

**AC4 — Evidence: focused runs and `bash scripts/verify.sh full`: PASS with documented environment limitation**
- Supplied: `quick` Exit 0 (143 manifest files, syntax, no secrets), `package` Exit 0, `full` Exit 7 (`VERIFY_RESULT: mode=full tests=4767 failed_modules=3`, 123/126 modules passed).
- Both GH-517 target modules were green in `full`. The three failures are `test_run_autostop` and `test_ui_language_consistency` (both still in the committed baseline) and `test_setup` with `TimeoutError` signature `sha256:0d74a32dd3fb24b0f60ccfd5d10ef12ab08819a158e7bf1984515785701f3fc8`, which matches the pre-existing load-dependent flake recorded in `docs/known-issues.md:75-91`. The earlier self-inflicted literal-path failure in GH-517's own doc/manifest entry was corrected within the package before handoff.
- `docs/features/GH-517.md` reports the full-gate result honestly as Exit 7 and attributes it to the documented flake; no new known-issues entry is needed because that flake is already recorded once.

### Documentation, manifest, and secrets

- `docs/features/GH-517.md` is in English, proportional to the change (Outcome, What changed, Verification, Limits), and consistent with the file state. The `/home/<user>/...` and `/home/<user>-test/...` notation uses angle brackets, so it cannot match `HOME_PATH_RE`; `/home/nutzer/...` is whitelisted. No secret patterns (`scripts/check-no-secrets.py:22-44`) appear in the new/changed content.
- `docs/features/README.md:174` follows the existing index format and placement.
- `docs/import-manifest.json` GH-517 entry has the expected `arbeitspaket`/`dateien`/`datum`/`grund` schema, lists all changed/new files plus the intended review save path `docs/reviews/GH-517-review-1.md`, and states accurately that no manifest-scoped file changed. Supplied `quick` Exit 0 corroborates the manifest and secret checks.

### Findings

No Critical, High, or Medium findings.

**Minor (suggestion, non-blocking):** none required. The `/home/<user>-test/vibe` → `/home/nutzer/vibe` substitution in `docs/features/GH-415.md:75` collapses the "separate test home" nuance into the single placeholder, but the documented decision ("a root that is itself a project is not a broad-path special case") remains accurate and using a whitelisted placeholder is necessary to pass the hygiene scan.

Verdict: PASS
