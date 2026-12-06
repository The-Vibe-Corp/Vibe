# Review Report — GH-208 "Restore CLI help output" (Round 1)

**Change set reviewed** (starting commit `a08f4d4`, branch `feature/korbat/gh-208`, all uncommitted):
- `bin/vibe_cli.py` (M): three `print(__doc__)` fallbacks → `print(vibe_core.__doc__)` (lines 394, 1619, 3105)
- `docs/import-manifest.json` (M): new GH-208 record; `bin/vibe_cli.py` bytes 117894→117924, sha256 updated
- `docs/features/GH-208.md` (new): outcome, verification, limitation
- `tests/unit/test_cli_help.py` (new): process-level test for `--help` and unknown command

Verified via `git status --short`, `git diff`, targeted file reads, and `git log --grep/-S`/`git show` for history. No files modified.

## Satisfied criteria (shared evidence: the diff + supplied test runs)

- **Short-docstring regression fixed (red→green):** the ticket's broken output is exactly `vibe_cli.py`'s 2-line module docstring (lines 1–4). All three fallbacks now print `vibe_core.__doc__`, which contains the full overview. Supplied evidence: red run (2 failures, short output only) before fix; `python3 -m unittest tests.unit.test_cli_help -v` → 2 tests OK after; `quick`/`package` exit 0; authorized `full` → EXIT=0, BASELINE-OK (3038 tests, 82/86 modules, 4 baseline-accepted modules incl. `tests.unit.test_cli_help` OK). These are supplied results; I did not rerun them.
- **Minimality / regression risk:** the production diff is exactly three one-line changes. `import vibe_core` already existed at `bin/vibe_cli.py:18` (plus the large `from vibe_core import …` block), so no new import surface or side effects; streams (`file=out`, stdout) and exit codes (`sys.exit(2)`, implicit 0) are unchanged. No test pins the old short docstring (grep over `tests/`: no `__doc__` assertions). `vibe_sandbox.py`'s remaining `print(__doc__.strip())` sites print its own intended help and are out of scope.
- **Manifest accuracy:** the GH-208 record matches the established record format (cf. GH-207/GH-203). Byte delta arithmetic confirms internal consistency: +30 bytes = 3 added occurrences × 10 characters (`vibe_core.`), exactly matching the diff; the old hash appears nowhere else in the repo. The sha256 itself was not recomputed by me (my tooling is limited to read/grep/git); that check rests on the supplied `verify.sh quick` result ("manifest 103 files … OK").
- **Test quality:** `tests/unit/test_cli_help.py` observes the real process (`sys.executable bin/vibe`) in an isolated env (temp HOME, isolated VIBE/RUNTIME/STATE/DATA, `VIBE_NO_CONTAINER=1`), asserts 8 commands drawn from `vibe_core`'s docstring (all verified present at vibe_core.py lines 5, 6, 7, 22, 28, 36, 40, 52) and >3 non-blank output lines. This proves the ticket's observable behavior for the two reachable fallbacks and follows existing `tests/unit` conventions. Tester-authored per the project's independent-testing rule.

## Blocker

**[Medium] Restored help is still not "all commands": `vibe remote-clone` is missing from the printed overview; the feature doc's canonical-source claim is inaccurate.**
- **Location:** `bin/vibe_core.py` module docstring (lines 2–53) as printed by `bin/vibe_cli.py:394/1619/3105`; contrast `bin/vibe` line 26; dispatch entry `bin/vibe_cli.py:3061`.
- **Evidence (my own inspection):** `remote-clone` has zero occurrences in `bin/vibe_core.py`. The pre-split entrypoint overview — still present as `bin/vibe`'s docstring (lines 2–54), which I compared line-by-line against `vibe_core`'s — contains exactly one additional line: `vibe remote-clone <projekt|pfad> [--base <branch>]  lokalen Klon-Zustand (Upstream, origin/HEAD) für ein bestehendes Projekt einrichten`. `git show 701e278 --stat` shows GH-201 added that line to `bin/vibe` only, so the two docstrings had already drifted; GH-208 then selected the incomplete copy as the single source.
- **Impact:** `vibe --help` / unknown command / `remote-clone` without argument list 30 of 31 dispatched commands — a shipped, publicly tested command (`tests/unit/test_local_remote.py:1367` "Öffentlicher Befehl ``vibe remote-clone``") is undiscoverable via help. The ticket criterion is a *complete* help with *all* commands. The test's deliberately-subset command list (comment lines 21–23) does not cover this known drift point, so the gap is invisible to the new check. `docs/features/GH-208.md` line 10 claims the `vibe_core` docstring "was the canonical overview printed by the old entrypoint," which is factually wrong for the current tree — the evidence overstates completeness.
- **Required fix:** add the `vibe remote-clone …` line to `bin/vibe_core.py`'s module docstring (wording as `bin/vibe` line 26, inserted after the `vibe clone` line), update the manifest entry for `bin/vibe_core.py` (bytes/sha256) and list it in the GH-208 record's `dateien`, correct the feature-doc sentence, and add `"vibe remote-clone"` to `DOCUMENTED_COMMANDS` in the test. Rerun the focused unit test and `quick`/`package` gates afterward.

## Suggestions (optional, non-blocking)

- Consider making the test pin the printed overview against the entrypoint docstring (e.g., compare `bin/vibe.__doc__` text or assert both docstrings are equal) so future single-source drift is caught automatically rather than relying on a hand-picked subset.
- The test's env-pop list covers the path-relevant `VIBE*` variables but not all `VIBE_*` variables read anywhere (e.g., `VIBE_BWRAP`, `VIBE_MODEL`); building the child env as a minimal whitelist would be more robust. Adequate for this test's purpose as-is.
- The `-OO` limitation (docstring stripped → `None` printed) is correctly documented in the feature doc as matching prior behavior; no `known-issues.md` entry required since the fix does not change that behavior class.

## Material evidence gaps

- sha256 of `bin/vibe_cli.py` not independently recomputed (relies on supplied quick-gate output; byte-delta arithmetic is consistent).
- The "49 overview lines" manual-run figure in the feature doc is an author claim I could not re-execute; it is consistent with the docstring length and immaterial to the verdict.

## Criterion status summary

- Help restored (not the short docstring): **met** (supplied red→green + diff inspection).
- Complete help with **all** commands: **NOT met / NOT VERIFIED as complete** — see blocker (one documented command absent; evidence claim inaccurate).
- No regression to successful-call behavior / minimal change: **met**.
- Manifest + feature-doc record: **partially met** — manifest accurate, feature-doc completeness claim inaccurate (same root cause as blocker, reported once).

Fixing the blocker is a one-line docstring sync plus manifest/doc/test touch-ups; after that, this package should pass on re-review.

Verdict: CHANGES REQUIRED
