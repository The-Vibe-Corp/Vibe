# Review Report — GH-224 "Agents can use disabled mcp"

Independent read-only review. Worktree `vibe-GH-224-en1zjils`, branch
`feature/m0p/gh-224`, starting commit `2f9c0de`. The reviewer inspected all
20 modified files plus both untracked files (`docs/features/GH-224.md`,
`tests/unit/test_mcp_disable.py`).

**Finding counts:** Critical 0 · High 0 · Medium 0 · Minor 5 (suggestions,
non-blocking)

## Verification limits

- The shell permission filter allowed only `git` commands; every
  `python3`/script invocation was rejected. The reviewer could not execute
  tests, `verify.sh`, or the manifest check. Test outcomes below are supplied
  evidence from the coder/coordinator, not the reviewer's observation; the
  reviewer's own evidence is static inspection of the complete diff.
- Trilium page `bGEnsv1FENfi` (claimed in `GH-224.md`) could not be verified
  from the read-only context.
- Direct opencode merge-precedence proof (inline `mcp.servers` overriding a
  file entry of the same name) is not separately evidenced; the fix is robust
  under either merge semantics (see criterion 1).

## Acceptance criteria

| Criterion | Status | Location / Evidence |
|---|---|---|
| Disabled MCP blocked for Vibe-managed agent runs | PASS | `vibe_runner.py:1738-1757` (`_mcp_disabled_stubs`: global base, project `P`, inline env), `1900-1918` (stubs into merged `mcp.servers`, `HAS_MCP_OVERRIDES=1`), `2564` (written to `OPENCODE_CONFIG_CONTENT`), `2595-2600` (shared server avoided while stubs exist). Both start paths inherit it: agent `opencode run` env `_clean_env()` (`1253-1258`), private `opencode serve` (`598-633`); `_clean_env` strips only `VIBE_*` keys (`49-61`, `336-337`). Supplied: 71 tests OK including `test_mcp_disable.py`; real integration evidence: opencode 2.4.5 normalizes `{"enabled":false,"disabled":true}` to `disabled:true`. If inline merges over files, the stub disrupts; if files win, opencode's own `disabled:true` handling applies — the fix holds either way. |
| Every connection/tool call disrupted | PASS | `vibe_opencode.py:327-342` `_disabled_stub`: local uses `/bin/false`, remote uses `http://127.0.0.1:1/`; secrets never copied (tests `test_mcp_disable.py:209-268` assert no `environment`/`headers`/URL). Active later definitions pop earlier stubs (`360-366`), matching inline-over-file precedence. |
| `vibe mcp test` refuses disabled servers | PASS | `vibe_mcp.py:1337-1350`: persisted disabled entry refused before any process/HTTP; explicit draft still testable (deliberate, tested `test_mcp_test.py:549-633`, documented `mcp.md:69-70`, `compatibility.md:153-155`). |
| Dual state and normalization | PASS | `vibe_mcp.py:585-607` (save: enabled > disabled > previous > true, writes both keys, preserves unsupplied fields via `setdefault`), `645-666` (toggle), `436-494` (`list_all`/`get_entry` normalized); `vibe_opencode.py:282-290` (`mcp_active`); tested extensively (`test_mcp_config.py` `EnabledStateNormalizationTest`). |
| Version-free refactor complete | PASS | Removed APIs (`TESTED_VERSION`, `PROFILES`, `probe`, `CompatibilityError`, `VersionInfo`, `require_supported`, `mcp_entry_fields/oauth_fields`, `version_notice`, `agent_version*`) have no remaining src/bin/web references (grep-verified); remaining mentions only in historical ticket/review records (appropriate history; `F26.md` got a supersession banner, record link updated in `agents-models.md`). Doctor uses `vibe_harness.probe` diagnostics-only (`vibe_cli.py:1988-2002`), `cmd_server` gate-free (`1480-1487`). |
| Edge cases (JSONC, classic, masked secrets, object timeout, unknown-field acceptance, mixed-layout refusal, empty config) | PASS | `vibe_mcp.py:274-307` (`_store` refuses non-object/mixed blocks), `511-563` (object timeout, structural validation only), `407-432` (secret restore); whitelist removal documented (`mcp.md` "Schema", `compatibility.md` "Verlustfreie Bearbeitung") with substantive replacement tests. |
| Docs/artifacts | PASS | `GH-224.md` delivery record (start commit, changes, verification, links); living `mcp.md`/`compatibility.md` updated including honest residual boundary (system/managed config, shell-escaping agent); README link added; manifest rationale recorded. |

## Findings — required fixes

None.

## Findings — optional suggestions

1. **[Minor] Dead production helper** — `vibe_runner.py:1755-1757`
   `_disabled_mcp_requires_private_server()` is referenced only by tests; the
   real decision uses `HAS_MCP_OVERRIDES`. Remove it or wire the decision
   through it.
2. **[Minor] Misleading comment** — `tests/unit/runner_support.py:100-102`
   says the runner reads disabled servers via `vibe_mcp`, but the runner
   imports only `vibe_opencode` (`vibe_runner.py:36`); copying `vibe_mcp.py`
   is harmless but unnecessary.
3. **[Minor] Silent fail-open of the stub layer** — `vibe_runner.py:1746-1751`
   uses a broad `except Exception: return {}` and drops the stub defense in
   depth without a log line if it errors unexpectedly. Not blocking:
   opencode itself honors `disabled:true` (supplied integration evidence) and
   best-effort is documented; a log line would improve observability.
4. **[Minor] UI consistency** — the web form always sends a draft entry
   (`nova-settings-mcp.js:81-82`), so a loaded disabled server can still be
   connection-tested from the UI. User-initiated (not an agent path),
   deliberately documented/tested; consistency nit only.
5. **[Minor] Stale shared-server stub after re-enable** — a long-lived shared
   server started during a stubbed run keeps its inline stub; after
   re-enabling, a later run (`HAS_MCP_OVERRIDES=0`) may attach and see the
   now-enabled server blocked. Same staleness class as the pre-existing
   `HAS_PROJECT_MODELS` pattern, over-blocking direction, not a security hole.

## Reviewed revision and change set

Worktree `vibe-GH-224-en1zjils`, branch `feature/m0p/gh-224`, base
`2f9c0de`; 20 modified + 2 untracked files, all inspected. Supplied check evidence (not re-run by the reviewer): 71 MCP tests
OK; `verify.sh quick` exit 0; manifest check OK (99 files); coder focused runs
108/298/128/25/3 OK; `verify.sh full` exit 0 `BASELINE-OK`, 3077 tests, 81/88
modules, seven baseline-accepted red modules.

Verdict: PASS
