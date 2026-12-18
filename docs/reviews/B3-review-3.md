# Review B3 (GH-366) — round 1 of the 2026-12-18 installer package

Note: `B3-review-1.md` and `B3-review-2.md` are evidence of the older 2026-11-08
B3 package (password file) and must not be overwritten; this package's reviews
continue the sequence.

Reviewer: independent, read-only. Scope: current worktree state of the assigned
package worktree (branch `feature/m0p/b3`, starting commit `ed244ec`). The
reviewer did not edit any file, did not commit, and did not touch the
integration checkout or the baseline copy.

## Summary

- Critical: 0
- High: 0
- Medium: 0
- Minor: 7
- Verdict: PASS

The implementation matches the agreed contract point by point (1–5). The four
acceptance criteria are covered by meaningful tests, the i18n keys are complete
in DE/EN, the documentation is consistent with the code apart from the wording
notes below, and the manifest record for B3 exists with entries for all four
changed program files. The only substantive product gap found (agent runs still
resolve `opencode` through `PATH` only) lies outside this package's original
contract and acceptance criteria; it is recorded as a residual risk and was
addressed afterwards in round 2 (see `B3-review-4.md`).

## Acceptance evidence

All test results below are **tester-supplied, not run by the reviewer**. The
reviewer cross-checked the reported per-module OK counts against the static
test structure: `test_setup_opencode` has exactly 55 `test_` methods,
`test_setup_systemcheck` exactly 13, and `test_setup_vibe` has 121 definitions
plus 44 inherited `CliFlowTest` cases in `InstallerGuideTest` = 165, matching
the supplied numbers.

| Criterion | Status | Implementation (file:line) | Test method / evidence |
|---|---|---|---|
| Fedora 44 without sudo ends with exit 0 (or documented warning code) | PASS | `scripts/setup-vibe.py:2715-2721` (prefix detection + note), `:2798-2853` (consent, prefixed commands, PATH), `:2960-2984` (re-check; harness-only → warning, otherwise exit 2), `:2985-3001` (dashboard, `return 0`) | `tests/unit/test_setup_vibe.py:1226` (`test_fedora_without_writable_prefix_installs_opencode_locally_and_starts_dashboard`, exit 0), `:1390` (`test_only_missing_opencode_without_install_starts_dashboard_with_warning`), `:1268`, `:1291` (declined/accepted prompt both exit 0). Module 165 OK (tester-supplied) |
| OpenCode under `~/.local/bin`, `vibe doctor` OpenCode row OK | PASS with caveat (mechanism covered; no end-to-end installer test) | `src/vibe/vibe_harness.py:191-211` (`user_local_prefix`, `user_npm_prefix`), `:305-327` (`setup_plan` appends `--prefix`), `src/vibe/vibe_cli.py:2283-2305,2309,2335` (doctor resolves `binary_path` and passes `binary=`) | `tests/unit/test_harness.py:646` (unwritable prefix → `~/.local`), `:748` (prefixed install then probe of the local binary), `tests/unit/test_setup_vibe.py:1420` (`~/.local/bin` counts as present), `tests/unit/test_setup_systemcheck.py:222` (doctor `harness` row OK with PATH lacking `.local/bin`). Harness 86 OK, systemcheck 13 OK (tester-supplied). Caveat: `install-vibe.sh:10,12` always passes `--yes`, and `--yes` without `--install-deps` never installs dependencies (`scripts/setup-vibe.py:2799`, pinned by `tests/unit/test_setup_vibe.py:1987`); with the acceptance command the binary is only placed later by the setup assistant or an `--install-deps` run (see Residual risks R2) |
| Dashboard starts automatically | PASS | `scripts/setup-vibe.py:2985-2997`, `_start_dashboard` `:2353-2371` (launcher `ui start`, health probe, browser) | `tests/unit/test_setup_vibe.py:1226` (asserts `["…","ui","start"]`, health probe called, opener called once), `:1390` (same for the no-install warning path) |
| A test covers "npm prefix not writable" | PASS | `src/vibe/vibe_harness.py:199-211` | `tests/unit/test_harness.py:630,646,660` (`HarnessInstallTest`), `tests/unit/test_setup_vibe.py:410` (`DependencyPlanTest.test_npm_commands_carry_the_user_prefix_only_when_one_is_given`), `:1226`; `tests/unit/test_setup_opencode.py:265,592` |

Contract spot checks (all matched): `install_commands` adds `--prefix` only to
npm commands and never the privilege prefix (`scripts/setup-vibe.py:1084-1128`);
declining filters only npm commands (`:2816-2819`); `<prefix>/bin>` is
prepended idempotently after a successful npm install (`:2848-2853`,
`:1171-1178`); a failed npm install still exits 2 without starting the dashboard
(`:2973-2982`, test `tests/unit/test_setup_vibe.py:1348`); a missing non-harness
tool still exits 2 (`:1312`); `--skip-deps` is unchanged (`:2716`,
`:2983-2984`); `probe()` resolves explicit → PATH → local bin → bare name
(`src/vibe/vibe_harness.py:245-257`); `_install_view` keeps the old behavior
when the key is absent (`src/vibe/vibe_setup_opencode.py:741-746`, test
`tests/unit/test_setup_opencode.py:298`).

## Findings

- [Minor] `docs/OPENCODE.md:20-24` overstated `~/.local/bin` resolution for
  actual runs (runner/private server invoked the bare binary). → Fixed in the
  follow-up round: doc reworded and the assistant now prepends `<prefix>/bin`
  to the server `PATH`.
- [Minor] `src/vibe/vibe_setup_opencode.py:741-746`: the new default
  `npm_prefix` dependency ran `npm config get prefix` on every GET/poll of the
  setup page. → Fixed: query skipped when `probe["installed"]`.
- [Minor] `tests/unit/test_setup_opencode.py:1483-1499` executed a real
  `npm config get prefix` (raw `deps` dict bypassed the `_deps` default). →
  Fixed by the tester: `"npm_prefix": lambda *a, **k: None` added; verified 0
  calls.
- [Minor] `scripts/setup-vibe.py:347-354`, `:591-598`: prefix
  note/prompt/declined texts name OpenCode although the same path handles Pi.
  → Accepted as wording-only; the keys and placeholders are pinned by the
  contract and the primary scenario is OpenCode.
- [Minor] `src/vibe/vibe_cli.py:2291`, `:2332`: doctor remediation remained
  `npm install -g @opencode/cli` — the command that fails with EACCES in this
  scenario. → Fixed: harness row now offers `--prefix <prefix>` when the global
  prefix is unwritable (`opencode_version` rows intentionally unchanged).
- [Minor] Windows edge: `~/.local` proposal and `<prefix>/bin` prepend assume
  POSIX layouts; npm on Windows installs shims into the prefix itself. →
  Documented as a limitation in `docs/features/B3.md`.
- [Minor] `README.md:89` / `docs/OPENCODE.md:20-22` said the installer offers
  the user-local install "with consent", but the documented Linux entry point
  always runs `--yes` and `--yes` alone never installs dependencies. → Fixed:
  docs now name the printed command, `--install-deps`, and the setup assistant
  as the three real paths.

No unrelated changes or test weakenings were found: the adapted existing tests
still assert exact command lists (e.g. `tests/unit/test_setup_vibe.py:1148,
1201-1212,1499`), and `install_call_commands` filters only the new read-only
`npm config get prefix` call. (The reviewer had no shell tool in that session,
so the diff-coverage statement rests on reading the changed areas.)

## Checked and not flagged

- No `shell=True`, `os.system`, `os.popen`, `eval` or `exec` in the four
  changed program files; all install commands are argv lists
  (`scripts/setup-vibe.py:1084-1128`, `:1152-1168`).
- No privilege escalation: npm commands never receive `sudo`
  (`scripts/setup-vibe.py:1118-1127`); the prefix path comes from `HOME` or
  from npm output only after a writability check
  (`src/vibe/vibe_harness.py:199-211`).
- The harness-only warning cannot swallow non-harness failures or failed
  commands (`scripts/setup-vibe.py:2967-2982`; negative tests
  `tests/unit/test_setup_vibe.py:1312,1348`).
- DE/EN parity for the four new keys with matching placeholders
  (`scripts/setup-vibe.py:343-354`, `:587-598`; test
  `tests/unit/test_setup_vibe.py:1214`).
- No secrets or personal paths in the changed files; the only `/home/...`
  occurrence is the generic fixture value `/home/test/.local`
  (`tests/unit/test_setup_vibe.py:415`).
- No leftover `.orig`/`.rej`/`.bak`/patch artifacts or `__pycache__` in the
  worktree.
- Manifest structure: B3 record lists all four program files and the changed
  docs; `files` entries exist for `scripts/setup-vibe.py`, `src/vibe/vibe_cli.py`,
  `src/vibe/vibe_harness.py`, `src/vibe/vibe_setup_opencode.py`.

## Residual risks (as of this round)

- **R1:** after the setup assistant installs OpenCode into `~/.local/bin`,
  agent runs and the private opencode server still started the bare `opencode`
  from PATH, and the assistant did not prepend the prefix to PATH. → Addressed
  in the follow-up round; see `B3-review-4.md`.
- **R2:** the literal wording "OpenCode lies under `~/.local/bin` afterwards" is
  not produced by `install-vibe.sh --lang de` itself (always `--yes`, no
  dependency install); it depends on the setup assistant or an `--install-deps`
  run. The ticket's "Soll" explicitly accepts the assistant path. → Docs now
  state the three paths precisely.
- **R3:** no end-to-end test where a prefixed npm install materializes the
  binary and the final dependency check turns fully green; the links are covered
  separately (`tests/unit/test_harness.py:748`,
  `tests/unit/test_setup_vibe.py:1226,1420`).
- **R4:** with `--yes` and an unwritable prefix, the note says OpenCode "is
  installed user-locally" although nothing is installed in that run
  (`scripts/setup-vibe.py:347-350`, `:2720-2721`). → Mitigated by the README /
  OPENCODE wording fix; the runtime note text stays as contracted.
- **R5:** real npm behavior is only partially modeled (stderr warnings mixed
  into the prefix output; Windows prefix layout), and no real
  Fedora-44-without-sudo system was used (declared in `docs/features/B3.md`).
- **R6 (process):** `docs/reviews/B3-review-1.md` and `B3-review-2.md` already
  existed from the older B3 package; this report is stored under the next free
  round number instead of overwriting them. `docs/features/README.md` was
  updated to describe both records in `B3.md`.

## Verification limits

- The reviewer's session had no shell/terminal tool: it could not run
  `git status`, `git diff`, the unit tests, `scripts/verify.sh`, `ruff`, or
  recompute the manifest's bytes/SHA-256. The review is static plus
  cross-checking of tester-supplied results against the test structure.
- Without a diff against `ed244ec`, the "only package changes / no removed
  assertions" check was limited to the areas read.
- All test and gate results in this report are the tester's.

Verdict: PASS
