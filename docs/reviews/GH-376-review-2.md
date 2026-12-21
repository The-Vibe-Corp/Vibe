# Focused Re-Review — GH-376 (round 2)

## Summary

The round-1 **Medium** finding (German repair-limit reason / finding
fragments leaking into the English barrier question) is genuinely fixed. The
fix spans both construction sites, preserves German byte-for-byte, and is now
covered by a real-path, non-synthetic red→green test. The `test_gates.py`
assertions are intact, the manifest/doc omissions from round 1 are corrected,
and no new defect was introduced. No Critical, High, or Medium finding
remains.

Finding counts: **0 Critical / 0 High / 0 Medium / 2 Minor (non-blocking
suggestions)**.

## Acceptance criteria & review items

| Item | Status | Location / evidence |
|---|---|---|
| AC1 — automated foreign-language test for setup, preflight, toasts, sandbox, project guide in `en` and `de` | **PASS** | `tests/unit/test_ui_language_consistency.py` — 30 `test_*` methods confirmed by inspection; detector `foreign_hits()` (`:211-231`) checks umlauts + German/English marker sets. Supplied check output: `Ran 30 tests … OK` (red pre-fix: `FAILED (failures=6)`). |
| AC2 — known language exceptions documented | **PASS** | `docs/features/GH-376.md` `:76-83` ("Known language exceptions") + test allowlist (`ALLOWLIST_WORDS`, `:140-146`). |
| Round-3 Medium — barrier reason localized | **PASS (verified)** | `src/vibe/vibe_runner.py`: `_repair_limit_text()` `:1940-1945`, `_repair_finding_text()` `:1948-1960`; wired at `:1964/1966/1990/2065` (`barrier_repair_round`, incl. `state.repair_error`) and `:4112/4152/4161` (`_package_verify_phase`). Only one path feeds the barrier reason (`_package_verify_phase → repair_package_finding → barrier_repair_round`, `:4168 → 2080 → 1963`), and both fragments are localized there. `vibe_packages._barrier_text()` (`:1180-1228`) embeds `--reason` verbatim after "Reason:", so the fix at the source is the correct seam. |
| Test would catch a regression / not synthetic | **PASS** | `RunnerBarrierReasonLanguageTest` (`:1299-1531`) drives the real runner: `_package_verify_phase` with patched `run_package_tests`/`gate_ok`/`_capture_stdout`, captures the real `barrier` argv, then feeds it through `vibe_packages.build_parser().parse_args` → `command_barrier` → `assist_barrier` → `_barrier_text`, capturing the question text. `assert_language("en", …)` on the whole body (`:1484-1487`) plus `_assert_reason_line()` (`:1439-1461`) would fail on the old German reason (umlauts `für`/`grün` → `foreign_hits` hit; "package tests"/"repair\|limit" regex would miss). An English-default case (`:1490-1508`) and a free-form `--reason` control (`:1510-1531`) are present. |
| `test_gates.py` assertions not weakened | **PASS** | `write_ui_language()` helper `:724-730` writes `ui.json` to `self.state`, which is `VIBE_STATE` (`:699`, `:757`) → `config.state_dir` (`:3401`, `:3358`) → `ui_language(None, config.state_dir)`. Used in the two repair-rounds tests `:931`, `:947`; assertions `returncode==1`, `len(call_lines())==2/4`, `assertIn("nach 1 Runden"/"nach 3 Runden")` all unchanged (`:941-943`, `:957-959`). Fake toolchain copies `vibe_runner.py`, `vibe_packages.py`, `vibe_ui_config.py` (`runner_support.py:79/92/93`), so the new code runs in the subprocess. |
| German output byte-identical / no dead code | **PASS** | `_repair_limit_text` German returns exactly `Reparaturlimit für %s nach %s Runden erreicht.`; `"%s %s" % (limit, finding)` reproduces the old `... erreicht. %s` reason. `_repair_finding_text` German strings exactly match `Pakettests für %s sind nicht grün.` / `Abschlussschranke für %s nicht erfüllt.`. Both helpers are used at multiple live call sites — no dead code. |
| Manifest / docs consistent | **PASS (content)** | `docs/known-issues.md` is now in the GH-376 `dateien` list (`docs/import-manifest.json:15`); `grund` records the round-3 fix (`:30`). `docs/features/GH-376.md` adds the runner bullet (`:29-38`), 30-test verification (`:85-117`) and round-3 red run (`:105-107`). `docs/known-issues.md:107-111` browser evidence matches the feature doc's wording. |
| Scope / no regression elsewhere | **PASS (limited)** | No files beyond the manifest's GH-376 list were found anomalous; all round-3 edits are in `vibe_runner.py`, `test_gates.py`, `test_ui_language_consistency.py`, manifest + two docs. |

## Findings

### Required fixes

None.

### Optional suggestions (non-blocking)

1. **Minor (round-1 item 3, deferral is defensible).**
   `_post_questions()` (`src/vibe/vibe_web.py:3093-3105`) maps any non-`en`
   `lang` to German. Only `en`/`de` are supported (`LANGUAGES`), the frontend
   always sends a valid value, empty falls back to `ui_language(None)`, and
   the old code hardcoded German — so this is an out-of-contract robustness
   edge, not a regression or a ticket criterion. Agree it can stay deferred.
   If hardened later, validate `lang` against `vibe_ui_config.LANGUAGES` and
   fall back to the configured/default language.

2. **Minor (pre-existing, outside round-3 scope).**
   `barrier_repair_round()` still emits hardcoded German in `en` mode on the
   barrier-unavailable/note paths: `state.repair_error` at `:2004-2007`
   ("Rückfrage nicht möglich.") and `barrier_note` at `:2023-2024`/`:2037-2038`,
   plus the `tee` line at `:2050`. These are not part of the barrier
   *question* (the round-1 Medium finding) and were not touched by round 3;
   the `:2004` error can surface as a block reason in `en`. Consider routing
   them through the same language resolution in a future pass — no action
   needed for this package.

## Verification limits

- The `shell` tool was permission-rejected for this reviewer and no
  git/shell tool is exposed in Code Mode. I therefore could **not** run
  `git status`/`git diff`, independently recompute manifest hashes, or
  execute `scripts/check-import-manifest.py`, `check-syntax.py`,
  `check-no-secrets.py`, or any unit test myself. Manifest hash/byte
  correctness, the clean/untracked-file status, and all test results rest on
  the **supplied check output** (`verify.sh quick` Exit 0; 30-test,
  321/291/117-test green runs; documented browser results) rather than on my
  own execution.
- My own verification is static: code-path tracing, string comparison of
  German output, assertion review in the two changed test areas, and
  manifest/doc content consistency. These all support the conclusions above;
  nothing in the inspected change set contradicts the supplied green output.

Verdict: PASS
