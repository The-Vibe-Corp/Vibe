# Review Report — GH-240 (CORE-107), Round 1

## Summary

The package removes the four surviving internal audit IDs from the sites formerly in `vibe_core.py`, formats all of `src/vibe` with the already-configured `ruff format` in a separate layout-only commit, adds a pinned CI format check, and pins the acceptance criteria in a new AST-based unit test. The narrowed scope (audited sites only, not a tree-wide scan) is correct for the ticket and is honestly documented in three places. No Critical or High findings; one optional suggestion.

**Findings: 0 Critical / 0 High / 0 Medium / 1 Minor (suggestion).**

## Scope reviewed

- Revision: `cca49de..230b002` on `feature/m0p/gh-240` (3 commits: `d7e35c6` ID removal + test, `78a39fd` format + CI, `230b002` delivery record).
- Change set confirmed exactly as declared: 3 additions (`.github/workflows/quality.yml`, `docs/features/GH-240.md`, `tests/unit/test_core_cleanup.py`), 29 modifications (28 × `src/vibe/*.py` + `docs/import-manifest.json`). No pyproject change, no `bin/` change, working tree clean, nothing untracked.
- I read the complete diff of all three commits, including every hunk of the 27-file reformatting diff.

## Checks personally observed (vs. supplied)

**Personally observed** (git read access, file reads, grep/glob only — the sandbox denied non-git commands in this session):
- `git log/status/show/diff` over all three commits; the full format diff read hunk by hunk.
- `src/vibe/vibe_core.py` does not exist (glob: no match).
- Direct greps: `AP\d+|F\d{2}|GH-\d+` has zero matches in `vibe_cli_usage.py`; in `vibe_cli.py`/`vibe_services.py` remaining IDs (AP6, AP9-T6, AP11, AP13 in `cmd_ui`, `F19` in other functions, `# noqa: F401`, …) all sit in functions/sites **not** among the ticket's six audited ones; the four audited sites themselves are clean (`vibe_cli_usage.py:61`, `vibe_services.py:628` and `:664`, `vibe_cli.py:1561`).
- Original `vibe_core.py` at `59354d2` confirmed: audit line 50 (`AP9` in the github usage line), the AP10/AP13 `try:` shim comments (later shims, removed by GH-236 per that commit's message and stat), consistent with the mapping table in `docs/features/GH-240.md`.
- Manifest final state: `GH-240` entry is first, `dateien` lists exactly the 28 changed `src/vibe` files (no workflow/test/doc — consistent with the manifest convention of tracking shipped program files, as in the GH-236 entry), `datum` 2026-12-06, `grund` text accurately describes both the ID removal and the format/CI change.
- `pyproject.toml` unchanged in this change set and already contains `line-length = 100`, `target-version = "py39"`, `src = ["src"]` (GH-148); CI's Python 3.12 satisfies `requires-python >=3.9`.
- `src/vibe` contains exactly 41 `.py` files ("27 of 41 reformatted" is accurate).
- `TICKET-GH-240.json` was never committed (`git log --all` on the path: empty), git status is clean, so it is untouched and unstaged.

**Supplied evidence (coordinator/coder, not re-runnable here):** red run (4 offenders + "27 files would be reformatted"), `test_core_cleanup` 2 OK, 68 focused tests OK, `test_code_quality` 3 OK (pylint), `ruff format --check src/vibe` rc 0 / 41 files, manifest check OK (106 files), `verify.sh quick/package` exit 0, `verify.sh full` exit 0 `BASELINE-OK` (`env=head_of_vibe`, 3187 tests, 6 known baseline modules). These are mutually consistent with everything I could verify directly; the red-run line numbers map onto the post-format files as expected (e.g. `vibe_cli.py:1563` → 1561, `vibe_services.py:673` → 664).

## Acceptance criteria

| Criterion | Status | Location / evidence |
|---|---|---|
| No `AP\d+|F\d\d|GH-\d+` in the audited module's comment sites | **PASS** | `vibe_cli_usage.USAGE` (line 61, lost `(AP9)`), `vibe_services.dashboard_health` docstring (line 628, lost `(AP13: ui.json)`), `vibe_services.server_health` comment (line 664, lost `seit F19`), `vibe_cli.print_gates_status` docstring (line 1561, lost `(AP10)`) — verified by grep and diff; pinned by `test_audited_core_sites_contain_no_internal_ids`. Discriminating: on `cca49de` each ID sits inside the exact AST segment the test scans (docstring/constant/function slice includes in-body comments), matching the supplied red run. Not tautological: segments are re-derived from the live files; a renamed/missing site fails loudly via `AssertionError`. |
| `ruff format --check` without findings | **PASS** | Supplied: rc 0, "41 files already formatted" (red: 27 files). Pinned by `SourceFormattingTest` (skips only if ruff absent). CI `.github/workflows/quality.yml` pins `ruff==0.17.4`, checks the same path `src/vibe`, Python 3.12, standard `actions/checkout@v4`+`setup-python@v5`; YAML is valid and runnable. |
| Formatting is layout-only / non-goal "keine funktionalen Änderungen" | **PASS** | I read every hunk of the format commit: only added second blank lines (the ticket's PEP 8 point), call-argument rewrapping, joined adjacent string literals (AST-equivalent — Python folds them into one `Constant`), redundant-paren/lambda-paren normalization, f-string whitespace. No comment text, string content, or logic change. Supplied `ast.dump` equality for all 27 files corroborates my manual review. |
| Manifest integrity | **PASS** | Entry first, 28 files, hashes/bytes refreshed in two steps (3 in `d7e35c6`, rest in `78a39fd`); supplied `check-import-manifest.py` OK at final state (validates all 106 files incl. the 28); also wired into `VERIFY_QUICK`. |
| Rationale preserved ("Begründung behalten") | **PASS** | e.g. usage line keeps the token-storage and `test` explanation; `server_health` keeps the "Ohne Anmeldung … fälschlich aus" rationale; only the ID tokens were dropped. |

## Scope decision — judged justified

The ticket's criterion is anchored to "`src/vibe/vibe_core.py`", which GH-235 deleted; the six audit sites are the ticket's own Fundstelle. Two of the six (AP10/AP13 shims) were removed by GH-236 with its own ticket; the remaining four are cleaned here. A tree-wide scan would flag ~300 identifiers from other, still-open audit findings (I confirmed 100+ matches in just three modules) and would false-positive on `# noqa: F401` via `F\d{2}` (confirmed at `vibe_cli.py:22`). Enforcing repo-wide absence would contradict the ticket's own file scope and collide with other packages' work. The narrowing is documented in the test module docstring, `docs/features/GH-240.md` ("Scope decisions"), and the manifest `grund`. Remaining IDs (e.g. `cmd_gates` docstring `(AP10)` at `vibe_cli.py:1580`) belong to other findings and are correctly left alone.

## Findings

**Required fixes:** none.

**Optional suggestion (Minor, non-blocking):**
1. **CI ruff pin vs. locally verified version** — `.github/workflows/quality.yml:15` pins `ruff==0.17.4`, while this environment's recorded verification in `docs/features/GH-148.md` used ruff `0.17.6` (and I could not re-run ruff locally to confirm the installed version). Ruff's formatter is stable within a minor series, so a mismatch is unlikely, but if it existed the first CI run would go red despite green local checks. Suggestion: pin the version actually used for the local verification (or record the local version used for GH-240's rc 0) and confirm the first CI run is green.

## Residual risks

- The suite's format check silently skips where ruff is not installed; the pinned CI workflow is the actual gate, so this is acceptable and documented, but CI-green must be observed once in practice.
- Manifest hash values were validated by the supplied gate run, not re-computed by me (non-git shell access denied in this session).

Reviewed revision: `cca49de..230b002` (3 commits). Verification limits: ruff/unittest/manifest/verify.sh results are coordinator/coder-supplied evidence; everything else was personally inspected.

Verdict: PASS
