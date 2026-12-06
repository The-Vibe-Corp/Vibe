# Review GH-230 (CORE-102) — Console output moved out of the core module into the CLI layer

## Summary

Static review of the complete change set against the start-commit baseline (scratch baseline tree = 3947d3b), since shell access is denied for this review session. The split is clean and behavior-preserving: `_model_detail`/`_model_sources`/`_model_value` and `_gates_show` moved line-by-line from `vibe_core` into `vibe_models.model_value/model_sources/model_detail_lines` and `vibe_gates.gates_view`, with byte-identical CLI renderers (`print_model_detail`, `print_gates_status`) and a side-effect-free `vibe/output.py`. All `col` consumers (including the unlisted-but-necessary `vibe_mcp` alias) were migrated; no stale references; no import cycles; installer, test mirror lists, and manifest cover the new module. No Critical, High, or Medium findings.

**Finding counts:** Critical 0 · High 0 · Medium 0 · Minor (informational) 1 · Optional suggestions 2

## Acceptance criteria

| Criterion | Status | Location / evidence |
|---|---|---|
| `grep -n "print(" src/vibe/vibe_core.py` without hits | **PASS** (statically re-verified) | Worktree `vibe_core.py` (738 lines vs. 844 baseline, −106 = removal of `C`, the three `_model_*` helpers, `_gates_show`, `col`); my own greps for `print(`/`\033`/`isatty`/`stdout` in the core: zero hits (the only `_model_detail`-pattern hits are the unrelated `_merge_model_details` symbol). Additionally pinned structurally by `test_core_split.test_core_source_has_no_print_calls` (tests/unit/test_core_split.py:196). |
| `vibe models <id>` byte-identical with/without TTY | **PASS** | Baseline `_model_detail` (baseline core 681–725) vs. `model_detail_lines` (vibe_models.py:1300–1353) + `print_model_detail` (vibe_cli.py:1275–1288): identical strings, order, conditions; header coloring `col("b",…)+"  "+col("d",…)` identical, `id_beleg` truthiness matches between data and renderer. Byte snapshots `MODEL_DETAIL_PLAIN`/`MODEL_DETAIL_TTY` (test_model_catalog.py:375–414) run the real CLI as subprocess (bytes) and via a real PTY (raw mode, no `\r\n` rewriting); snapshot strings verified against the fixture catalog with the old formatting logic. Deterministic: `models_info()` is a pure file read, env scrubbed. |
| `vibe gates status` byte-identical with/without TTY | **PASS** | Baseline `_gates_show` (809–824) vs. `gates_view` (vibe_gates.py:214–230) + `print_gates_status` (vibe_cli.py:1551–1571): same guard, project resolution, header, `where`, gate line format `  {key:<14}{str(value):<6}{origin}`, `Hinweis:` problems; `effective()` iterates `DEFAULTS` in the same order as before. Snapshots `GATES_STATUS_PLAIN/TTY/PROJECT_PLAIN` (test_gates.py:384–409) pin bytes/ANSI including the project-header case; `VIBE_MAX_PACKAGES` scrubbed in the tests. |
| No text changes | **PASS** | `cmd_models`/`cmd_gates` bodies identical to baseline except for the `_model_value`→`vibe_models.model_value`, `_model_sources`→`vibe_models.model_sources`, `_model_detail`→`print_model_detail`, `_gates_show`→`print_gates_status` substitutions; all three call sites match (1598/1615/1634 vs. baseline 1563/1580/1599). `output.py` `C`/`col` byte-identical to the baseline definitions (baseline core 544–551, 838–839), `col` keeps `stream=None → sys.stdout` semantics. |
| Implementation requirements (split, moves, callers) | **PASS** | All requirements implemented as specified; `gates_view` necessarily takes `state`/`project` parameters (deviation from the ticket sketch `gates_view(project)`, documented in the feature doc). Web `_gates_view` (vibe_web.py:1051) consumes the same `gates`/`problems` fields; `problems` still set only when non-empty (1073–1074); web response shape unchanged. Installability: `output.py` in `setup-vibe.py` PACKAGE_FILES (:49), in both test mirror lists (test_install_lifecycle.py:47, test_setup_vibe.py:56), manifest entry with bytes/SHA (import-manifest.json:2554–2558) plus the GH-230 "aenderungen" entry naming exactly the 10 program files. |
| Tests / red phase | **PASS** (supplied evidence) | Red phase and all test runs (103 + 77 + 10/37 + manifest + quick + full 3167 `BASELINE-OK`) are supplied coordinator/tester results that I could not re-run. Baseline not weakened: `tests/verify-baseline.json` structurally identical between baseline and worktree (25 entries, same lines, same signatures). New tests are behavioral and meaningful (dedup/fallback/unknown/no-ANSI; `GatesViewTest` covers defaults/origins/where/problems); all three existing `CatalogCliTest` cases retained. |

## Findings

**Required fixes:** none.

**Optional (suggestions, non-blocking):**
1. *Suggestion — positional coupling in the renderer:* `print_model_detail` (vibe_cli.py:1275–1288) discards `lines[0]`, recomputes the header, and indexes `lines[1]`/`lines[2]` positionally, coupled to `model_detail_lines`' ordering and the `id_beleg` condition. Correct today (verified), but a future reorder in `model_detail_lines` would silently misalign the coloring. Consider documenting the index contract in both functions or returning structured segments.
2. *Suggestion — architecture sample:* the new domain-side names (`model_value`, `model_sources`, `model_detail_lines`, `gates_view`) could be pinned in `DOMAIN_ENTRY_POINTS`/`FACADE_IDENTITIES` (tests/unit/test_core_split.py), like the existing samples.

**Minor (informational):**
- `tests/unit/test_setup_vibe.py` was changed (mirror list gained `output.py`, :56) but is missing from the coordinator-supplied change-set list. The change itself is required, correct, and mentioned in `docs/features/GH-230.md` ("both test mirror lists"). Only the handoff metadata should be amended; the work package itself is fine.

## Verification limits

- **Shell access denied in this review session:** I could not re-run `grep -n`, unit tests, `verify.sh`, or `git diff`. The grep criterion and byte-equality were verified statically with read/search tools; all test and verify runs (103/77/10/37 tests, manifest OK, quick, full 3167 `BASELINE-OK`) are **supplied evidence**, not independently re-executed.
- No `git`: diffs were derived by comparing the worktree file-by-file against the scratch baseline tree (`vibe-GH-230-seem2vpr-baseline`, start-commit content); a full tree diff outside the reported set was not performed — bounded by the manifest SHA scope check (covers src/scripts/bin/web; `check-import-manifest.py` OK with 106 files, supplied) and targeted test greps (new-API references exist only in the reported test files plus test_setup_vibe.py).
- Manifest SHA-256/byte values not recomputed myself (relies on the supplied manifest-check OK and `test_import_manifest` inside the full run).
- Red-phase output is claimed by the coordinator; the docs record the red-phase result, but no logs were available.

The change set is minimal, layer-correct, behavior-preserving, appropriately tested (real CLI, real PTY, byte snapshots), and honestly documented.

Verdict: PASS
