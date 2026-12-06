# Re-Review Report — GH-224 delta since review-1

Independent read-only re-review of the delta since
`docs/reviews/GH-224-review-1.md` (PASS). Worktree
`vibe-GH-224-en1zjils`, branch `feature/m0p/gh-224`, base `2f9c0de`. There are no commits since review-1; the
delta lives in the uncommitted working tree and was inspected directly
(current file state plus full `git diff` of the named files; the branch tip is
still `2f9c0de`).

**Finding counts:** Critical 0 · High 0 · Medium 0 · Minor 1 (suggestion,
non-blocking)

## Delta criteria

| Criterion | Status | Location / Evidence |
|---|---|---|
| Janitor pass behavior-preserving | PASS | `vibe_runner.py:1751-1753`: the broad exception now logs one line via existing `log_only` (defined `273-275`, run-log append only; message is `type name: str(error)`, and all reachable parse errors from `jsonc_loads`/`json` are generic with no content echo, so no secret leakage path). `vibe_runner.py:1756-1763`: `_disabled_mcp_requires_private_server()` docstring documents the test seam and names `HAS_MCP_OVERRIDES` (in `merge_project_config`) as the real decision (`1924`, `2602`). `vibe_mcp.py`: `CONFIG_NAMES` alias gone; grep shows it only in `vibe_opencode.py:34`; `vibe_mcp.cfg_candidates` delegates to `vibe_opencode.config_candidates` (`vibe_mcp.py:176-183`). `vibe_opencode.py:273-275`: `config_path()` now returns `_first_existing_config(base) or config_candidates(base)[0]`, behavior-identical to the duplicated loop. |
| Inline entry can no longer re-enable a disk-disabled server; disk later-wins unchanged; inline-disabled still adds | PASS | `vibe_opencode.py:341-378`: `mcp_disabled_stubs(bases, inline="")` collects each disk base with `allow_enable=True` (active entry pops an earlier stub `363-364`, disabled entry adds `366`, so later-wins across disk bases is preserved); the inherited inline is collected with `allow_enable=False` (active entry cannot pop `363`, disabled entry still adds `366`). Matches the documented rule exactly (docstring `342-350`). Runner-side guarantee intact: stubs still computed from global+project+inline env (`vibe_runner.py:1745-1750`), merged last into `mcp.servers` with `HAS_MCP_OVERRIDES=1` (`1909-1924`), written to `OPENCODE_CONFIG_CONTENT` (`2570`), shared server avoided while stubs exist (`2601-2610`). Before the fix the new-rule case (disk-disabled plus active inline duplicate) produced no stub and thus no override; now the stub is always emitted and wins at the final `servers.update(stubs)`. |
| New tests meaningful, not weakened | PASS | `test_mcp_disable.py:299-324`: disk-disabled `g-off` plus active inline duplicate keeps the exact secret-free local stub **and** private-server preference True; logically RED under the old pop-always code (the supplied RED-before claim is consistent). Inverse sanity `326-338`: inline active-only gives `{}` and preference False, guarding against over-blocking from `allow_enable=False`. Secret tests `209-268` unchanged (no `environment`/`headers`). No test weakened; net +2 tests matches 71→73 MCP tests. |
| `runner_support.py` change correct | PASS | `runner_support.py:76-103`: copy tuple lists `vibe_opencode.py` with corrected comment ("Der Läufer liest deaktivierte MCP-Server ebenfalls über vibe_opencode (nicht vibe_mcp)"); `vibe_mcp.py` is not copied. Only `vibe_cli.py:2095` imports `vibe_mcp` (not in the copy list); `vibe_runner.py:36` and `vibe_harness` import `vibe_opencode`; `src/vibe/__init__.py` is inert, so the test installation is complete without `vibe_mcp`. Supplied: 335 runner/adapter/agent/lifecycle tests OK. |
| Docs/manifest accuracy | PASS | `compatibility.md:168-177` and `mcp.md:89-92` state the new rule precisely (later files win; inherited active inline cannot re-enable a disk-disabled server; disabled inline still adds) and match the implementation. `GH-224.md:47-63` post-review section documents the janitor pass and the correction plus re-run evidence. `import-manifest.json`: GH-224 entry with rationale covering the post-review cleanup and the inline-stub correction; bytes/SHA-256 updated for all seven changed src files; supplied manifest check OK (99 files). |

## Findings — required fixes

None.

## Findings — optional suggestions

1. **[Minor] Disk later-wins across bases is untested** — the
   `allow_enable=True` pop path (`vibe_opencode.py:363-364`), i.e. an active
   project-config entry clearing a stub from the global config, is documented
   (`compatibility.md:168-170`, docstring) but has no direct test fixture
   (same name in global disabled plus project active). Pre-existing coverage
   gap, not a delta regression; a same-name fixture in
   `RunnerDisabledMcpPreferenceTest` would pin it.

## Verification limits

- As in review-1, the shell permission filter allowed only `git` commands;
  `python3`/script invocations were rejected. The reviewer could not re-run
  tests, `verify.sh`, or the manifest check. All test outcomes are supplied
  evidence (focused MCP 73 tests OK; adapter/agent/run/lifecycle 335 tests OK;
  `verify.sh quick` exit 0; manifest OK 99 files; RED-before for the new
  test), not the reviewer's observation. The evidence is static inspection of
  the current files and full git diffs.
- The final `verify.sh full` ran separately; not observed by the reviewer.
- Trilium page `bGEnsv1FENfi` remains unverifiable from the read-only context
  (same limit as review-1).

## Reviewed revision and change set

Worktree `vibe-GH-224-en1zjils`, branch `feature/m0p/gh-224`, tip `2f9c0de`;
delta inspected in
`src/vibe/vibe_runner.py`, `src/vibe/vibe_mcp.py`,
`src/vibe/vibe_opencode.py` (full diffs), `docs/compatibility.md`,
`docs/features/current/mcp.md`, `docs/features/GH-224.md`,
`docs/import-manifest.json`, `tests/unit/test_mcp_disable.py`, and
`tests/unit/runner_support.py`. No regression found to the main GH-224
guarantee or the version-free refactor; the described delta is present and
coherent.

Verdict: PASS
