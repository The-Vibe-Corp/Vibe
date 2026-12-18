# Review B3 (GH-366) — round 2 (delta + regression check)

Reviewer: independent, read-only. Scope: the current worktree of the assigned
package worktree (branch `feature/m0p/b3`, starting commit `ed244ec`),
specifically the round-2 delta against `docs/reviews/B3-review-3.md` and a
regression check of the round-1 contract. The reviewer read
`docs/reviews/B3-review-3.md`, `docs/features/B3.md`, the changed program
files, the three changed test modules, the documentation, and
`docs/import-manifest.json`. It did not edit any file, did not commit, and did
not touch the integration checkout or the baseline copy.

## Summary

- Critical: 0
- High: 0
- Medium: 0
- Minor: 5
- Verdict: PASS

The round-2 delta is implemented correctly: the assistant now prepends
`<prefix>/bin` to the server `PATH` only after a fresh successful user-local
install, the install view no longer queries npm while OpenCode is installed,
and doctor offers the `--prefix` remediation only when the global prefix is
unwritable and the harness is missing. The round-1 contract points are
unchanged (the installer itself was not modified in this round; its manifest
byte count is unchanged). The test-hermeticity patches in `test_opencode_adapter`
and `test_setup_systemcheck` do not remove assertions or mask the behavior
they touch. No regression found.

## Delta evidence

| Delta item | Implementation | Test / evidence | Assessment |
|---|---|---|---|
| 1a PATH prepend after fresh user-local install | `src/vibe/vibe_setup_opencode.py:941-951` (`_prepend_user_bin`, idempotent, dedup, early return) and `:970-976` (only `code == 0`, `not already`, `npm_prefix` dep present and non-None) | `tests/unit/test_setup_opencode.py:613-638` (`test_install_with_user_prefix_prepends_local_bin_to_path`, asserts PATH head and `result["ok"]`), `:640-691` (`..._leaves_path_unchanged` for already/failed/no-prefix/no-dep) | Correct: no-op on already/failed/no-prefix; mutation happens before `_success` rebuilds state. Tester's 58 OK attributed |
| 1b Lazy npm-prefix query in the install view | `src/vibe/vibe_setup_opencode.py:742-747` (`not probe.get("installed")` guard) | `tests/unit/test_setup_opencode.py:265-284` (`test_install_view_does_not_query_npm_prefix_when_installed`, recording mock, asserts zero calls), `:286-302` (prefix still shown when missing) | Correct: the fallback command block is already guarded by `not installed`, so no behavior change |
| 2 Doctor `--prefix` remediation | `src/vibe/vibe_cli.py:2290-2302` (only when package exists, not installed; `user_npm_prefix` via module attribute in try/except; `opencode_version` rows at `:2343` and `:2355` unchanged) | `tests/unit/test_setup_systemcheck.py:250-263` (`test_harness_remediation_uses_user_local_prefix_when_global_unwritable`, exact string), `:265-275` (`..._stays_global_when_no_user_prefix_needed`), `:219-227` (existing version-row test unchanged) | Correct: both branches pinned with exact remediation text |
| 3 Test hermeticity | `tests/unit/test_opencode_adapter.py:525-539` (HOME already isolated by `VibeCliTestCase:423-441`, PATH narrowed, `user_npm_prefix → None`, adds `assert_called_once`), `tests/unit/test_setup_systemcheck.py:120-126` (fixture-wide patch) | Same tests | No assertion weakened; the adapter test gained a call-count assertion. The fixture patch only removes real read-only npm spawns; the two remediation tests re-patch narrower and win. 37 and 15 OK attributed |
| 4 Documentation | `README.md:89`, `docs/OPENCODE.md:20-27`, `docs/INSTALLATION.md:89`, `docs/handbuch.md:144`, `docs/features/B3.md:154-275`, `docs/features/README.md:120,176,251` | Code comparison (see M2) | Claims match the code except the residual wording in M2 |
| 5 Manifest | B3 record `docs/import-manifest.json:3-20`; entries `:3441-3445`, `:3486-3490`, `:3541-3545`, `:3651-3655` | Byte counts changed exactly for the round-2 files: `vibe_cli.py` 112839 → 113215, `vibe_setup_opencode.py` 43311 → 44151; `vibe_harness.py` (31084) and `setup-vibe.py` (127880) unchanged | Structurally consistent; hashes not recomputable in this session (see limits). Record text is stale (M1) |

Merged record `docs/features/B3.md`: lines 1-152 are the older 2026-11-08
password-file record, lines 154-275 the new installer section. The old section
is internally coherent and matches the references in the older
`docs/reviews/B3-review-1.md` (commit `8447de7`, baseline `eb05351`, Trilium
note `VeT8g41vNy9Y`). A byte-exact comparison against the historical file was
not possible here.

## Findings

- [Minor] `docs/import-manifest.json:3-20` — the B3 record was not refreshed
  for round 2. Its `grund` still describes only the round-1 work (no assistant
  PATH prepend, no doctor remediation, no lazy query), and
  `docs/features/README.md` is missing from `dateien` although it was changed
  (the GH-334 record at `:3218-3227` lists it). The hashed file entries
  themselves were refreshed. Suggested fix: add a short round-2 sentence and
  the README index entry.
- [Minor] `docs/OPENCODE.md:20-27` (and `docs/features/B3.md:168-171`) still
  overstate the PATH guarantee. The prepend is process-local and happens only
  after a *fresh* install in that process
  (`src/vibe/vibe_setup_opencode.py:970-976`); it is lost on a dashboard
  restart, is not applied for `already=True`, and CLI `vibe run`
  (`src/vibe/vibe_cli.py:805` → `bin/vibe-run.sh`) never receives it. "Add it
  to PATH in your shell profile only if you want to call opencode yourself
  outside Vibe" therefore remains inaccurate for CLI-initiated runs. Suggested
  fix: qualify the sentence ("for dashboard runs started after a user-local
  install; add it to PATH for CLI runs or after a restart").
- [Minor] `tests/unit/test_setup_opencode.py:693-728`
  (`test_default_install_passes_the_detected_user_prefix`) leaks `PATH`: the
  action performs a fresh successful install with a non-None prefix, so
  `_prepend_user_bin` mutates the real `os.environ` and nothing restores it.
  Later tests in the same process see the temp `<prefix>/bin` first. Suggested
  fix: wrap the action in `mock.patch.dict(os.environ, {"PATH": ...})` like the
  two new tests at `:627` and `:666`.
- [Minor] `tests/unit/test_setup_systemcheck.py:124-126` — the fixture-wide
  `user_npm_prefix` patch is necessary for hermeticity, but there is no
  counterpart asserting it is *not* called when the harness is installed (the
  doctor analogue of `test_install_view_does_not_query_npm_prefix_when_installed`).
  The patch could therefore mask a future regression on that condition.
  Suggested fix: one `assert_not_called` case with an installed harness.
  Similarly, `_prepend_user_bin`'s idempotency (second call) is untested.
- [Minor] `tests/unit/test_sandbox.py:3311,3325` and
  `tests/unit/test_agent_management.py:563` call `doctor_checks()` with an
  isolated HOME, so when `opencode` is absent from PATH they still execute a
  real `npm config get prefix` through the new doctor path. Same
  harmless-but-non-hermetic subprocess class that the delta fixed in two other
  modules. Suggested fix: patch `user_npm_prefix` in those fixtures too.

## Checked and not flagged

- No privilege escalation or shell execution in the new code:
  `_prepend_user_bin` only rewrites `os.environ["PATH"]`; the npm command stays
  an argv list; no `shell=True`.
- `_action_install` still requires consent (`src/vibe/vibe_setup_opencode.py:955`)
  and the install command is unchanged by the delta.
- The round-1 contract points are intact: the installer file was not modified
  this round (`scripts/setup-vibe.py` manifest bytes unchanged), so
  harness-only exit 0, failed command exit 2, npm without privilege prefix, and
  `--skip-deps` semantics are unaffected.
- `_install_view` absent-key behavior still holds
  (`tests/unit/test_setup_opencode.py:319-335`).
- Doctor still passes the resolved local binary to `probe`
  (`src/vibe/vibe_cli.py:2309,2320,2346`) and the row stays OK without a PATH
  entry (`tests/unit/test_setup_systemcheck.py:277`).
- No secrets or personal home paths in the changed files: the only `/home/...`
  occurrences are the generic fixture value `/home/test/.local`
  (`tests/unit/test_setup_vibe.py:415`, `tests/unit/test_setup_systemcheck.py:256,260`),
  which the release scanner explicitly allows as a placeholder user;
  `docs/reviews/B3-review-3.md` no longer contains an absolute worktree path.
- DE/EN messages are unchanged this round; the four round-1 keys remain
  complete with matching placeholders.
- Docs index: `docs/features/README.md:120,176,251` now describes both B3
  records consistently.

## Residual risks

- The PATH mitigation is process-local: after a dashboard restart, an
  already-installed user-local OpenCode is again invisible to the runner/private
  server unless `~/.local/bin` is in the inherited PATH. A durable fix (resolve
  the harness binary via `vibe_harness.binary_path` in the runner, or persist
  the PATH entry) remains a worthwhile follow-up.
- Prepending the whole `<prefix>/bin` affects resolution for every child
  process, not just `opencode`; that is the agreed design (same as the
  installer) but broadens which user binaries the runner may pick up.
- The Windows edge documented at `docs/features/B3.md:269-273` is accurate for
  setup detection, but `_prepend_user_bin` in the assistant is not
  platform-guarded, so on Windows it would still prepend `<prefix>/bin` even
  though npm uses the prefix root for shims.
- The merged record's old section could not be byte-compared to its historical
  version in this session; preservation rests on content consistency.
- Process note: `docs/reviews/B3-review-3.md` has been annotated after the fact
  ("→ Fixed" arrows and references to `B3-review-4.md`), so it is not the
  verbatim round-1 reviewer text; the verdict itself was not changed.

## Verification limits

- Despite this round's allowance for read-only shell commands, this session
  exposes no shell/terminal tool, so the reviewer could not run `git status`,
  `git diff`, `python3 -m unittest`, `scripts/verify.sh`, or recompute manifest
  hashes. Everything below is what it ran or cross-checked statically; all test
  run results are the tester's/orchestrator's.
- Done by the reviewer itself: read the complete changed areas of the four
  program files and the three round-2 test modules; counted test methods
  statically (`test_setup_opencode` 58, `test_setup_systemcheck` 15,
  `test_opencode_adapter` 37, `test_release` 14) and they match the supplied
  OK counts exactly; the full-run delta (+5 tests: 4104 → 4109) matches the
  five new test methods; grepped the changed files for personal paths and
  secrets; compared the manifest byte counts, which changed only for the two
  files touched in round 2.
- Not possible: run the tests or gates, verify the SHA-256 values, or produce a
  git diff (hence the "old B3.md section untouched" and "no test weakening"
  checks are limited to the areas read).

Verdict: PASS
