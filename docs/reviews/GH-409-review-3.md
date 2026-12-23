# Focused Delta Review — GH-409 (Round 3)

Reviewer: independent read-only reviewer, round 3 (focused re-review of round-2 finding F1).
Worktree: `vibe-GH-409-m9bspman`, branch `feature/m0p/gh-409`, start commit `e47f088`.
Reviewed state: working tree as delivered after the F1 wording correction (12 modified files, 505 insertions / 47 deletions vs `e47f088`, plus untracked `docs/features/GH-409.md`, `docs/reviews/GH-409-review-1.md`, `docs/reviews/GH-409-review-2.md`). Round 1 (`docs/reviews/GH-409-review-1.md`, PASS) and round 2 (`docs/reviews/GH-409-review-2.md`, PASS, F1 non-blocking) are out of re-litigation scope.

## Summary

The only changes since round 2 are the two wording fixes proposed by F1 (`src/vibe/vibe_agents.py` docstring and `docs/handbuch.md` sentence scoping) plus the required byte-count/SHA-256 refresh of `src/vibe/vibe_agents.py` in `docs/import-manifest.json`. No runtime line changed; no test or baseline was weakened. F1 is resolved and verified against the current `cmd_init` behavior and the pinned generic-fallback test. Supplied final-state check output covers the documentation-only delta.

Finding counts: **Critical 0 / High 0 / Medium 0 / Minor 0 (blocking); 2 non-blocking notes** below.

## What changed since round 2

| Evidence | Observation |
|---|---|
| `git status --short` / `git diff --stat e47f088` | 12 modified files (505+/47-) vs round 2's 11 modified files (496+/41-). The newly modified 12th file is `src/vibe/vibe_agents.py` (5+/3-), i.e. F1's docstring fix. |
| `git diff e47f088 -- src/vibe/vibe_agents.py` | Only docstring lines 130-134 changed; no executable line in the file differs from `e47f088` (5 insertions, 3 deletions). |
| `git diff e47f088 -- docs/handbuch.md` | Only the AGENTS.md paragraph at lines 435-440 changed (6+/3-), scoping the no-generic-copy claim to `vibe init`. |
| `git diff e47f088 -- docs/import-manifest.json` | GH-409 `aenderungen` entry and 4 program-file hash updates are as described in review 1; the `src/vibe/vibe_agents.py` file entry changed from `bytes: 56412, sha256: f2fd41b7...` to `bytes: 56531, sha256: 3afa9767...` — exactly the F1-prescribed refresh, with no other new manifest hunks. |
| Stat reconciliation | Current minus `vibe_agents.py` (5+/3-) and the handbuch rewording (6+/3-) = 494+/41-, matching round 2's 41 deletions exactly; review 2's reported 496 insertions appears to be a 2-line miscount in its stat header (no other changed content indicates any further edit). |

## Verification of F1's resolution

1. **Docstring accuracy — `src/vibe/vibe_agents.py:127-135`.** The new text states: "Ein unbekannter Projekttyp verwendet die Vorlage ``generic`` (eigenes Fallback-Verhalten dieser Funktion; ``cmd_init`` kopiert für einen gespeicherten Legacy-Typ dagegen keine Typvorlage)." This matches F1's proposed wording verbatim (in the file's RST double-backtick style) and is accurate on both sides:
   - The function's own fallback at `src/vibe/vibe_agents.py:143-145` (`typ = ptype(name)`; `if typ not in types(): typ = "generic"`) still coerces an unknown type to `generic` before reading `templates/<typ>/AGENTS.md`.
   - `cmd_init` at `src/vibe/vibe_cli.py:1131-1146` snapshots `available = types()`, exits with `Unbekannter Typ '<typ>'...` when `typ not in available and typ != stored_type`, and copies `templates/<typ>` only when `typ in available` — so for a stored legacy type it copies no type template. The false "wie ``cmd_init``" parity claim is gone.
2. **Handbuch scoping — `docs/handbuch.md:435-440`.** The paragraph now explicitly ties `AGENTS.md` creation to "beim Anlegen mit `vibe init`" and scopes the sentence to "`vibe init` kopiert keine `templates/generic`-Vorlage; ein Wechsel auf einen unbekannten Typ ohne Vorlage wird abgelehnt". It no longer reads as if no code path copies `templates/generic` for a legacy type, leaving `agents_file_create`'s additive fallback uncontradicted.
3. **No runtime change / pinned fallback intact.** The `vibe_agents.py` diff is confined to the docstring; lines 136-153 (including the `typ = "generic"` fallback) are byte-identical to `e47f088`. `tests/unit/test_agents_md.py` is unmodified from `e47f088`, and `test_create_unknown_type_falls_back_to_generic` (`:289-295`) still asserts that `agents_file_create("fancyproj")` writes `templates/generic/AGENTS.md` with `{{NAME}}` replaced and without the managed block. The supplied 43 passing `test_agents_md` tests include this pinned case.
4. **Manifest entry consistency.** `docs/import-manifest.json:3957-3961` declares `bytes: 56531` and `sha256: 3afa97676de7d45a5946faeee2e09d2b8fdbc9ecde2c30381131d2f76a55368f` for `src/vibe/vibe_agents.py`. The +119 byte delta from the base 56412 bytes is exactly accounted for by the 5 added / 3 removed docstring lines (319 added bytes − 200 removed bytes = 119), and the SHA-256 matches the supplied final-state `verify.sh quick` manifest check (141 files OK, exit 0).

## Check table

| Check | Source | Result | Coverage of delta |
|---|---|---|---|
| `bash scripts/verify.sh quick` (141 manifest files, 235 Python / 8 Bash / 14 JSON syntax OK, no secrets) | Supplied tester output on final state, exit 0 (not rerun by this reviewer) | PASS | Covers the manifest byte/SHA-256 refresh and Python syntax of the edited docstring; no `BASELINE-OK`. |
| 144 unit tests (`test_project_management`, `test_onboarding_api`, `test_setup_i18n`) | Supplied tester output on final state (not rerun) | PASS | Confirms GH-409 behavior covered in rounds 1/2 remains intact; no runtime behavior changed in the delta. |
| 43 tests (`test_agents_md`, incl. pinned `test_create_unknown_type_falls_back_to_generic`) | Supplied tester output on final state (not rerun) | PASS | Directly verifies the unchanged runtime generic-fallback behavior that F1's docstring now describes. |
| 3 browser settings cases | Supplied tester output on final state (not rerun) | PASS | Confirms settings behavior unchanged; unaffected by the doc-only delta. |
| `git diff e47f088` (full stat + three specified files), `git status --short` | Executed by this reviewer | done | Establishes delta scope and static accuracy of both wording fixes and the manifest hash table. |
| `python3 scripts/check-import-manifest.py` | Attempted by this reviewer; blocked by shell permission policy (non-Git command denied on repeated attempts) | NOT RUN | Covered by the supplied `verify.sh quick` exit 0 on the same final state plus byte-delta arithmetic above. |

The supplied checks are appropriate and sufficient for the delta: the only executable-effect change is the manifest hash/byte refresh (checked by `verify.sh quick`), and docstring/handbuch correctness is a static claim verified by the source comparisons above.

## Remaining non-blocking notes

1. **Manifest work-package file list omits `src/vibe/vibe_agents.py`** — `docs/import-manifest.json:4-21` (GH-409 `aenderungen` entry). The `dateien` array lists 12 files, matching the package before F1; the docstring-only `vibe_agents.py` edit was added afterwards and its `files` hash entry was refreshed, but the `dateien` list was not extended. Suggestion (optional): add `src/vibe/vibe_agents.py` to that entry for complete change provenance. No gate or runtime impact.
2. **Round-2 stat header off by 2 insertions** — `docs/reviews/GH-409-review-2.md:4-5` reported 496 insertions; delta arithmetic against the current tree yields 494 insertions / 41 deletions before F1. Documentation-only discrepancy in a past review record; no action needed.

Carried non-blocking recommendations from rounds 1/2 (F2 double `types()` call in `_post_init`, F3 browser-test helper extraction, R1 silent `/api/types` fetch failure, R2 `if (type)` guard, R3 clone/import generic coercion) remain untouched and are explicitly outside this delta review's scope.

## Verification limits

- Read-only delta review: no files other than this report were written, and no test suites or gates were rerun; check results are the supplied tester output on the final state, distinguished above from this reviewer's static/git inspection.
- Standalone `python3 scripts/check-import-manifest.py` was denied by the shell permission allowlist (non-Git commands rejected), so the manifest match rests on the supplied `verify.sh quick` exit 0 (141 files OK) and independent byte-delta arithmetic (56412 + 119 = 56531).
- Round 2's exact pre-F1 file snapshots are not committed in Git; the delta was established from review 2's documented stat/counts, F1's verbatim proposed wording, and the current full diff against `e47f088`.

Verdict: PASS
