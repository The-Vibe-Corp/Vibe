# Review Report — GH-191 (round 1)

**Reviewed change set** (worktree `vibe-GH-191-6qvv77z8`, branch `feature/korbat/gh-191`, base `8ca9a25b`, uncommitted): `git status --short` shows exactly `src/vibe/vibe_sandbox.py` (M), `tests/unit/test_sandbox.py` (M, +110/−0), `docs/import-manifest.json` (M), `docs/features/README.md` (M, +1), plus untracked `docs/features/GH-191.md`. This matches the declared scope; no unrelated changes. `TICKET-GH-191.json` exists in the worktree but is absent from git status (runtime state, correctly unstaged). No secrets or temp artifacts in any changed file.

**Method note:** my shell access is limited to read-only git commands, so I could not rerun test/lint gates or recompute the SHA-256. All check results below are labeled as supplied or independently derived from code inspection (`git diff`/`git show` + file reads).

## Acceptance criteria

**1. Change implemented — three concerns separated, targeted tests** — **verified independently.**

- The original 207-line `bwrap_argv` (base lines 1019–1225, def-inclusive) is now a 51-line facade (new lines 1245–1295) plus 11 private helpers, grouped exactly as documented: path validation (`_runtime_paths`, `_write_directories`, `_state_homes`), tool permissions (`_tool_devices`, `_device_bindings`), argument construction (`_base_arguments`, `_write_bindings`, `_runtime_bindings`, `_guard_bindings`, `_credential_bindings`, `_environment_arguments`). Each helper is called exactly once; no dead code.
- I reconstructed the original function from `git show 8ca9a25:src/vibe/vibe_sandbox.py` and compared it line-by-line against the new helpers: the extracted bodies are verbatim; the only textual differences are equivalent variable plumbing (`state["project"]` → `project` parameter, `state_path` → `state["state_dir"]` — same values, since `_write_directories` sets `state_path = state["state_dir"]` and nothing reassigns it).

**2. Behavior preservation** — **verified independently, line-by-line.**

- Public signature unchanged; all callers (`run`, `main`, `vibe_guide.py:608`) still use the public API only.
- argv element order identical: base head (ro-bind `/` → dev → proc → tmpfs `/tmp` → conditional tmpfs `/dev/shm` → unshare-pid → die-with-parent → new-session → `--chdir`) → write binds with `/tmp/opencode` alias (`--bind backing /tmp/opencode`, source ≠ target) → runtime questions bind + `--ro-bind-try autonomous.json` → `/tmp` remount-ro guard + `.vibe` ro-bind → deduplicated `--dev-bind-try` → credential binds + `PI_CODING_AGENT_DIR` → environment setenv block ending `--` → `argv += list(command)`.
- Same `ValueError` type and every message (missing command, sandbox off, status error, missing bwrap, uncreatable directories) at the same check points.
- Side-effect order preserved: questions-dir creation → write-dir creation (incl. `git_write_dirs`) → four state homes → `_seed_opencode_credentials(data_home)` → credential/Pi agent-dir creation during argv building.
- The only duplicated logic is recomputing `normalize_dir(SANDBOX_OPENCODE_DIR)`/`normalize_dir(OPENCODE_STATE_ROOT)` in `_write_bindings` — deterministic constants, semantics-neutral (see suggestions).

**3. Targeted tests are meaningful regression locks; no weakening** — **verified independently.**

- All four new tests go through `self.sandbox.bwrap_argv(...)` (public API); no test references the new private helpers.
- `test_base_arguments_mount_root_read_only_and_private_devices` (line 603) locks the exact ordered base prefix — a real strengthening over the pre-existing `assertIn` membership checks at lines 579–580, and justified since bwrap stacks mounts in argument order.
- `test_opencode_extra_write_dir_uses_the_instance_backing` (line 631) covers the extra-dir alias remap input path (distinct from the existing status-level mapping test at line 143 and the default-write-dir argv test at lines 587–592) and strengthens it with `count == 1` plus the negative self-bind assertion.
- `test_duplicate_and_aliased_write_dirs_bind_once` (line 656) exercises dedup across sources and normalization variants (`/`, `/.`, symlink alias) at the argv level — no existing test covered this.
- `test_tools_without_device_permissions_add_no_device_binding` (line 884) is the negative complement of the existing android device test (line 870).
- The test diff contains only additions (`+110`, zero deletions); no existing assertion was changed or removed.

**4. Docs and manifest accuracy** — **verified (hash via supplied evidence).**

- `docs/features/GH-191.md`: helper table matches the code (11 helpers, correct grouping); "51 lines incl. signature/docstring, down from 207" independently confirmed from line numbers; the behavior-preservation bullets match my line-by-line comparison; the living-doc link target `docs/features/current/security-sandbox.md` exists.
- `docs/import-manifest.json`: GH-191 entry added with correct file list, date (2026-12-07), and accurate rationale; `vibe_sandbox.py` updated to 58101 bytes / `5252d227…`. Byte count is independently plausible (1500 lines at the file's ~38.9 B/line density). The exact bytes/hash match rests on supplied evidence: `verify.sh quick` → "manifest 108 files OK" and the manifest test passing inside the supplied full run. **NOT independently recomputed** (no hash tool available to this review session).
- `docs/features/README.md`: single index line added in the right section.

**5. Existing tests and linter green** — **supplied evidence, coherent and sufficient.**

- Supplied: focused `unittest tests.unit.test_sandbox -v` → 102 tests OK, 14 skipped (nested-bwrap cases); `ruff check` and `ruff format --check` clean; `verify.sh quick` exit 0; `verify.sh package` exit 0; `verify.sh full` exit 0 with `VERIFY_RESULT: mode=full tests=3414 failed_modules=3 baseline_ok=1`, failed modules `test_private_server`, `test_project_guide`, `test_sandbox`.
- I cross-checked the full-run claim against `tests/verify-baseline.json` (env `pi-aarch64-py3.14-namespaces`): it lists exactly `test_code_quality`, `test_private_server`, `test_sandbox`, `test_project_guide`, the file is untouched by this change set, and the reported failing set is a subset of it — so `BASELINE-OK` did not absorb any new failure. The claim that `test_sandbox`'s red cases are namespace/environment failures is consistent with the new argv-only tests (they build argv and pass `bwrap="/usr/bin/bwrap"` without executing it), which pass under the focused run.

## Findings

No Critical, High, or Medium findings.

**Optional suggestions (non-blocking):**
1. *Suggestion* — `src/vibe/vibe_sandbox.py:1122-1123`: `_write_bindings` recomputes the two `normalize_dir` constants that `_write_directories` already computed. Harmless (deterministic, raises nowhere after the first call), and a natural consequence of keeping helpers standalone; no change required for this ticket.
2. *Suggestion* — `docs/features/GH-191.md:52-56` marks the full-run claim ("four new cases pass in both runs") as verified; since the full-run output is aggregated per module, this is an agent assertion rather than directly visible check output. Plausible and consistent, but a one-word "supplied" qualifier would make the evidence provenance airtight.

**Material evidence gaps:** none beyond the SHA-256 recomputation noted above, which is covered by two independent supplied checks (quick gate and in-suite manifest test).

## Verdict

The decomposition is a faithful, behavior-preserving extraction verified line-by-line against the base commit; the three security-relevant concerns are genuinely separated behind a readable facade; the four new public-API tests are meaningful, non-duplicative regression locks with no weakening of existing coverage; docs and manifest are accurate; scope is exactly as declared; all gates are reported green with baseline coherence independently confirmed.

Verdict: PASS
