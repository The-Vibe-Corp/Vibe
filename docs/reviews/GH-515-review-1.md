## Review — GH-515: pylint-FIXME in `vibe_packages.py` bereinigen

**Change set reviewed:** worktree `vibe-GH-515-1wop3gou` (branch `feature/m0p/gh-515`) vs. starting commit `6050859`. `git status --short` and `git diff 6050859 --stat` show exactly the five expected files:
- `src/vibe/vibe_packages.py` (1 comment line)
- `tests/verify-baseline.json` (1 removed `head_of_vibe` entry)
- `docs/import-manifest.json` (GH-515 `aenderungen` entry; refreshed `bytes`/`sha256` for `vibe_packages.py`)
- `docs/features/README.md` (1 index link)
- `docs/features/GH-515.md` (new delivery record)

No other files, tests, gates, or thresholds were modified; `tests/unit/test_code_quality.py` and `.vibe/project.env` are byte-unchanged. I inspected the complete diff, the new record, the relevant test/baseline/manifest code, and the project rules. I did not re-run checks; all test results below are **supplied** evidence, not my own execution.

### Acceptance criteria

| Criterion | Status | Implementation & verification evidence |
|---|---|---|
| `python3 -m unittest tests.unit.test_code_quality` green; `fixme` gone; exception list unchanged | PASS | `src/vibe/vibe_packages.py:951` changes `# TODO bleibt auf jeder der drei Stufen ein Platzhalter …` to `# Ein Platzhalter bleibt auf jeder der drei Stufen ein solcher und blockiert mit …`, preserving the placeholder rule with no logic change. Remaining `TODO` occurrences in that file (`:975, :980, :986, :992`) are user-facing error string literals pointing at `.vibe/project.env` placeholders, not pylint comments. `tests/unit/test_code_quality.py:64-75` (`AUSNAHMEN_SYMBOLE`) does not include `fixme`, and `test_ak1_keine_befunde_ausser_ausnahmen` (`:194-225`) still fails on any finding outside that set — the check is intact, not weakened. Supplied focused run: 3 tests OK. |
| Baseline entry for `tests.unit.test_code_quality` under `head_of_vibe` removed per `docs/verification-baselines.md` | PASS | Diff of `tests/verify-baseline.json` removes exactly the `AssertionError` / `sha256:a28ce768…` entry under `envs.head_of_vibe`; `min_tests` (2500) and the other 9 `head_of_vibe` entries are unchanged, as is the unrelated `pi-aarch64-py3.14-namespaces` `test_code_quality` entry. `docs/verification-baselines.md:11` requires removal only after the module passes, under the matching `VERIFY_ENV` and identified explicitly in review — this review identifies it. No `--write-baseline` was used and `.vibe/verify-baseline` does not exist. |
| Evidence: focused module run and `bash scripts/verify.sh full` | PASS | Supplied: focused `test_code_quality` 3 tests OK; `verify.sh quick` exit 0; `verify.sh package` exit 0; `verify.sh full` exit 0 with `VERIFY_RESULT: mode=full tests=4763 failed_modules=7 baseline_ok=1 env=head_of_vibe`, `test_code_quality` 3 OK, and all 7 failed modules (`test_architecture_refactor`, `test_baseline_inventory`, `test_bazzite_starter`, `test_core_cleanup`, `test_release`, `test_repository_hygiene`, `test_ui_language_consistency`) matching committed baseline signatures. Per `scripts/verify_engine.py:801-835`, `baseline_ok=1` means zero unaccepted regressions. |
| Project rules: English docs, `docs/features/GH-515.md` record, manifest updated per convention | PASS | `docs/features/GH-515.md` is in English, states outcome, exact change set, and the check table with accurate `BASELINE-OK` wording (`baseline_ok=1`, 7 baseline-known failures). `docs/features/README.md:169` adds the link in the "Verification and checks" section. `docs/import-manifest.json` adds a GH-515 `aenderungen` entry with `arbeitspaket`, `dateien` (including the review file), `datum`, `grund`, matching the GH-510 precedent, and updates `src/vibe/vibe_packages.py` from 99393/`efb36926…` to 99400/`0a7c830c…` (the comment edit is exactly +7 bytes). `VERIFY_QUICK` runs `scripts/check-import-manifest.py`, so the supplied `quick` exit 0 (and `tests/unit/test_import_manifest.py` in the green full run) corroborates the refreshed size/hash; I did not recompute SHA-256 myself. |

### Findings

No Critical, High, or Medium findings.

**Informational note (not a finding):** `tests/verify-baseline.json` still contains a separate `test_code_quality` entry for `pi-aarch64-py3.14-namespaces` (`sha256:eac96ab3…`, 34 legacy findings documented in `docs/known-issues.md:7-31`). That is a different environment and out of scope for this ticket, which explicitly targets `head_of_vibe`; the delivery record correctly scopes the retirement to `head_of_vibe`.

**Optional suggestion:** None required.

Verdict: PASS
