# Focused Re-review — GH-307 (round 2)

Reviewed against starting commit `5101534`. Round-1 blockers from
`GH-307-review-1.md` were re-checked after the fixes. The reviewer is
read-only; check results are supplied evidence, not re-run by the reviewer.

## Summary

All three round-1 blockers are resolved in code with matching test
assertions. No new blocking defect was found.
**Finding counts:** Critical 0 · High 0 · Medium 0 · Non-blocking suggestions 4.

## F1 — Mount sources realpath/deny-checked — RESOLVED: yes

- `src/vibe/vibe_assistant.py`: `add()` realpath-resolves every source and
  applies `_deny_source()`, raising `ValueError` (fail closed) for any source
  in a deny root; mounts store the resolved source.
- `_ticket_stores()` rejects stores whose realpath leaves the owning project
  or lands in a deny root; the project-root guard remains; the opencode config
  goes through `add()` too; docstring aligned.
- Verification: `test_symlinked_ticket_store_never_exposes_the_secret` and
  `test_mount_spec_refuses_a_root_containing_home_or_a_deny_entry` exercise
  the intended behavior; suite 42 OK.

## F2 — Sandboxed process inherits host environment — RESOLVED: yes

- `bwrap_argv()` inserts `--clearenv` and re-adds only `sandbox_env()` keys via
  `--setenv`.
- `sandbox_env()` builds a fixed allowlist: `HOME`, a controlled `PATH`,
  locale/terminal passthrough when set, and the `VIBE*`/`XDG_*`/`TMPDIR`
  values. Host secrets (provider keys, `OPENCODE_*`, `SSH_AUTH_SOCK`) are not
  re-added.
- Verification: `test_bwrap_argv_clears_environment_and_passes_only_an_allowlist`
  asserts `--clearenv` present, host secret keys/values absent and allowlisted
  keys present.

## F3 — Edit grant missing recursive `/**` — RESOLVED: yes

- `vibe_agent_rules.assistant_rules` emits both `("edit", path, "allow")` and
  `("edit", path + "/**", "allow")`, consistent with `_edit_rules`.
- Verification: `test_edit_is_scoped_to_write_paths_only` asserts both forms.

## New blocking findings

None. No test assertions were weakened; `test_chat.py` only disables the
sandbox for chat-mechanics fixtures, with sandbox wrapping covered by the
integration suite.

## Non-blocking suggestions (optional)

1. The Trillium page still shows the earlier test count and skip wording; the
   repository docs are current (the page was subsequently updated with a
   final-state section).
2. Audit rotation docstring vs. lock placement: `os.replace()` runs after the
   lock is released; no lost-entry race was identified (accuracy only).
3. Fail-closed `ValueError`s from `mount_spec()` in `status`/`check`/`run` are
   caught at the CLI boundary; a friendlier CLI message is optional.
4. The controlled `PATH` assumes the opencode binary is reachable at its
   standard location; in this environment it is.

## Verification assessment

Supplied, not re-run by the reviewer: `quick` exit 0, `package` exit 0,
`full` exit 0 / BASELINE-OK (3921 tests, 114/122 modules passed, 8
baseline-accepted failures, none GH-307, baseline unchanged); focused suites
`test_assistant_sandbox` 42 OK, `test_assistant_integration` 12 OK (real-bwrap
cases executed outside the nested sandbox), `test_chat` 36 OK,
`test_setup_vibe` 143 OK, `test_architecture_refactor` 12 OK,
`test_baseline_inventory` 8 OK, `test_core_cleanup` 2 OK. The OS-boundary
criteria are supported at unit and real-bwrap level. Fixture hygiene is
compliant. The network criterion remains owner-accepted per the ticket
(variant 8 out of scope; `isolated` available and tested).

Verdict: PASS
