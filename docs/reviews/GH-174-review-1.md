# Review Report — GH-174 (Cannot choose data dir), Round 1

## Scope and method

Worktree `/var/log/custom/vibe-dev/worktrees/vibe-GH-174-n9c7kkla` (branch `feature/korbat/gh-174`), start commit 14c3df6. This review session has no shell/git execution rights, so I could not re-run checks or `git diff`; I established the change set by direct file inspection and by comparing the worktree against the untouched baseline checkout (`vibe-GH-174-n9c7kkla-baseline`, start-state files). All check outputs cited below are **supplied** by the orchestrator/coder; my own contributions are code reading and structural diffing.

Established change set (matches the handoff description exactly): `scripts/setup-vibe.py` (data feature only), `tests/unit/test_setup_vibe.py` (new `DataDirectorySetupTest`), `docs/import-manifest.json`, `tests/verify-baseline.json`, `docs/features/current/install-release.md`, new `docs/features/GH-174.md`, new `docs/known-issues.md`.

Regression containment evidence: the function inventory of `setup-vibe.py` is identical to baseline except the new `default_data` (line 451) and `validate_data` (line 482) plus the modified `save_paths_config` (line 531); region-by-region comparison of `main` (baseline 1431–1889 ↔ worktree 1464–1941) shows the only deltas are the data block (1539–1548, 1555), dry-run lines (1769–1770), mkdir loop (1856), hint texts (1867, 1878), save call (1871–1872), and the `VIBE_DATA` tuple entry (1889). No unrelated changes.

## Findings

### Blocking
None.

### Minor (suggestions, non-blocking)

1. **Doc wording inaccuracy — `docs/features/current/install-release.md:20-21`.** The new Setup bullet says "`--yes` uses the defaults without prompting". That is true for install/logs/data (guards at `scripts/setup-vibe.py:1519,1532,1543`) but not for the workspace prompt, which is guarded only by `if interactive:` (`scripts/setup-vibe.py:1508`) — pre-existing baseline behavior (baseline line 1475): with `--yes` on a TTY the workspace question still appears. The GH-174 behavior itself is correct and tested (the existing `YesFlagPromptTest.test_yes_does_not_ask_for_install_or_log_directories` asserts `prompts == []`, so a data prompt under `--yes` would fail). Suggest rewording the bullet to scope the `--yes` claim to the install/logs/data prompts (or, as a separate future change, aligning the workspace guard).

2. **Test-coverage suggestion — `tests/unit/test_setup_vibe.py` / `save_paths_config` (`scripts/setup-vibe.py:531-567`).** The backwards-compat rule "data omitted → existing `profiles.prod.data` key untouched" is implemented (`if data is not None` guards at 560/566) but not directly asserted: no test seeds a `data` key and then runs setup *without* `--data` to confirm it survives. `DefaultProfileProtectionTest` exercises the `data=None` write path (no spurious key added, unknown keys kept via the dict copy), so risk is low; a one-case test would close the gap.

3. **Pre-existing observation (not introduced by this package).** `validate_data` reuses `validate_target`, which rejects targets equal to or inside home/kit and all `BAD_TARGETS`, but — outside that list — does not reject a target *above* the kit (e.g., kit under `/srv/kit` with `data=/srv`). The identical gap already applies to workspace/install/logs in the baseline, and no data-loss path is created (uninstall removes only program files/templates/version meta). Optional future hardening; do not fix in this package.

## Verification assessment

- **Ticket resolution / path model** — VERIFIED. The runtime model in `bin/vibe_paths.py` already treats `data` as a first-class role (config key `data`, `VIBE_DATA`, default `<workspace>/_data`, env-over-config priority per `_pick`, lines 462-466); the setup now fills the missing selection path: `default_data` (env `VIBE_DATA` → `profiles.prod.data` → default), `--data PFAD`, interactive `Datenablage` prompt only when `interactive and not options.yes`, validation, directory creation (`mkdir(parents=True, exist_ok=True)` at 1856-1857), summary/dry-run reporting, and `VIBE_DATA` in the override-hint loop (1885-1893). Persistence matches the documented model: non-default → `profiles.prod.data`; default → stale key removed; other roles' semantics (including `keep_default_profile` skipping the config write) unchanged.
- **Setup-flow regressions** — none found. Install/reuse/update all flow through the single `save_paths_config` call site (1871); `--set-default`/`keep_default_profile`, dry-run (test asserts nothing is written), uninstall/rollback (no config write), and non-interactive/`--yes` behavior are preserved; the `--yes`-never-prompts property for data is indirectly enforced by the pre-existing prompts assertion.
- **Validation semantics** — VERIFIED. Empty → `SetupError`; equality with or containment of workspace/install/logs rejected (`validate_data` 489-498); data == home/kit and data inside kit rejected via `validate_target` (585-603, `BAD_TARGETS`, home, kit-inside, non-dir); `<workspace>/_data` accepted (child of workspace is deliberately allowed); traversal neutralized by `abspath` + `resolve(strict=False)`. Test evidence: `test_empty_data_value_is_rejected`, `test_data_must_differ_from_workspace_install_logs_and_kit` (4 subTests incl. kit), plus pre-existing `test_unsafe_targets_are_rejected` covering home/kit at the shared-primitive level.
- **`save_paths_config` compat** — VERIFIED by inspection: unknown keys preserved (`updated = dict(prod)` + targeted `update`/`pop`), backup-on-change and invalid-file protection byte-identical to baseline apart from the data logic; "keeps other settings" and backup count asserted by `test_custom_data_directory_is_persisted_with_backup_and_keeps_other_settings` and `test_choosing_the_default_removes_a_stale_data_entry`. The data-omitted case is covered only generically (see Minor 2).
- **Tests** — behavior-focused (end-to-end `setup.main` with real config files, backups, directories, precedence, error paths, dry-run non-mutation, interactive prompt content), not ticket-shaped. No existing test weakened: all 11 baseline classes and every pre-existing test-method name appear unchanged in the worktree; the pre-1241 region of the test file is line-offset identical to baseline and spot-checks (e.g., `YesFlagPromptTest`, lines 1030-1089) are byte-identical. Exactly 10 tests added (module count 67+10 = 77, matching the supplied run).
- **Manifest** — `docs/import-manifest.json` gained a properly prepended GH-174 entry (rationale present) and `scripts/setup-vibe.py` bytes 77755→80085 with a new SHA-256; the byte delta is consistent with the ~45 added lines including several long lines. The hash value itself rests on the supplied `verify.sh quick` exit 0 (the gate recomputes it via `scripts/check-import-manifest.py`); I could not recompute it independently.
- **Baseline extension** — justified and minimal per `docs/verification-baselines.md`: exactly one new entry (`tests.unit.test_code_quality`, AssertionError, signature `sha256:eac96ab3…`) under the existing `pi-aarch64-py3.14-namespaces` env; `min_tests` untouched; the supplied same-signature reproduction on the untouched baseline checkout satisfies the required comparison evidence; recorded in `docs/known-issues.md` with observation, impact, and evidence.

## Documentation assessment

`docs/features/GH-174.md` is accurate against the code (option, prompt guard, precedence, persistence rule, validation, directory creation, override hint, baseline/known-issues story). The claim of a pre-fix red run ("5 failures and 8 errors") is a supplied claim I cannot re-verify (the class does not exist in the baseline test file); it is plausible under subTest counting and consistent with the test-first rule. `docs/features/current/install-release.md` adds one Setup bullet that is accurate except for the `--yes` clause (Minor 1). `docs/known-issues.md` matches the baseline policy and the reproduced signature.

## Verdict

All criteria the orchestrator listed are supported by implementation evidence plus supplied check results (10/10 and 77/77 tests OK, quick exit 0, full exit 0 `BASELINE-OK` with 2929 tests after the policy-compliant baseline extension); my independent inspection found no Critical, High, or Medium defect. The three minor items above are optional.

Verdict: PASS
