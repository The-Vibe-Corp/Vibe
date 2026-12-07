# GH-188 Review — Round 1

**Change set reviewed** (all uncommitted work in worktree `vibe-GH-188-x_8itmq5`, branch `feature/korbat/gh-188`, base `aad5269`):
- `src/vibe/vibe_paths.py` (M, 152+/71−, two hunks confined to the `resolve()` region)
- `tests/unit/test_vibe_paths.py` (M, 36+/0−)
- `docs/import-manifest.json` (M), `docs/features/GH-188.md` (A), `docs/features/README.md` (M)
- `TICKET-GH-188.json` is runtime state, correctly excluded.

**Evidence method note:** this review session's shell is restricted to read-only git commands, so I could not re-run tests, ruff, or the manifest check myself. I verified the change set by line-by-line comparison of the old (`git show aad5269:…`) and new code and by reading all touched files. All check outputs below are **supplied** by the coordinator; my static analysis is independent.

## Satisfied criteria

**"Änderung umgesetzt" — decomposition with behavior preserved (independently verified by inspection):**
- Layering is unchanged: `extra_config` type guard (same first statement, same message) → `environ`/`home`/`overrides` handling incl. `profile` kwarg injection → config-file resolution (`overrides.config_file` vs `default_config_path`) → `load_config` → `_resolve_profile` → `_profile_config` → `if extra_config:` merge over the working copy only, with `base_config` kept as the dev-conflict reference. All identical to the old inline code.
- Path roles: same call order (workspace → install → runtime → state → data), same defaults chain (install/runtime/data derived from workspace, state from install), same German labels and `_path` normalization.
- Dev-profile conflict: same trigger (`profile == "dev"`), same `_productive_reference(base_config, environ, config_file)` inputs, same four (label, path, prod path, env var) tuples, same comparison, character-identical error message (now via `layers.config_file`/`layers.base_config` — same values). Position between role resolution and settings validation is preserved.
- Validation: same order and messages for `ui_port`, `opencode_port`, `ui_bind`, container (strip + whitespace check), `agents_dir`, `source`; same `_pick` defaults (`PROFILE_UI_PORTS[layers.profile]` etc.).
- `Paths` construction: identical field mapping incl. `code_bin = os.path.join(source, "bin")`.
- Public API unchanged: `resolve(profile, overrides, environ, source, extra_config)` signature, `Paths` fields/FIELDS/properties, `current()`, `ensure()`, `release_info()`, `ConfigError`, constants and module docstring are untouched (diff hunks start after `_productive_reference` and end before the `ARCH-002` comment). New names (`_load_layers`, `_resolve_path_roles`, `_refuse_productive_overlap`, `_validate_settings`, `_ConfigLayers`, `_PathRoles`, `_Settings`) are private and use only already-imported machinery; no new dependencies.

**"Bestehende Tests … grün" (supplied):** `unittest tests.unit.test_vibe_paths` → 49 tests OK; `verify.sh full` → exit 0, `BASELINE-OK`, 3410 tests, 97/100 modules, only `test_private_server`, `test_project_guide`, `test_sandbox` red. I confirmed these three modules are committed baseline entries in `tests/verify-baseline.json` (environment/bwrap failures documented across GH-145/GH-151/GH-183/GH-186), so the `BASELINE-OK` wording in the feature doc matches reality. AP13 `extra_config` (ui.json) priority and rejection coverage still exists in `tests/unit/test_web_api_security.py` and ran within the full suite.

**"Linter grün" (supplied):** `ruff check` and `ruff format --check` pass on the module; `verify.sh quick` exit 0.

**New tests (independently reviewed):** the diff is purely additive (36/0 per numstat); no existing assertion was weakened or removed. The three cases target exactly the split concerns and go through the public API only (no reference to the new private helpers anywhere in the test suite): config-file `profile` key → env → explicit priority (previously uncovered — no prior test read `profile` from `config.json`), unknown-profile rejection from both env and kwarg with the unchanged message substring, and three distinct validation branches (container whitespace, blank `agents_dir`, control character in `VIBE`) asserting the unchanged production messages. They are meaningful regression locks, not duplicates of existing coverage.

**Documentation/manifest:** feature doc's helper table matches the actual helper names and responsibilities; priority/order/error-preservation claims match the code; linked living doc exists; README index entry correct. Manifest entry names the four real helpers, states order/messages/priority unchanged, and updates bytes (28793) and SHA-256 (`c701a170…`); `scripts/check-import-manifest.py` genuinely verifies both size and SHA-256 per file (supplied result: OK, 108 files).

**Scope discipline:** only this package's files changed; no baseline file touched, no unrelated refactors, no dependency additions.

## Blockers

None.

## Suggestions (optional, non-blocking)

1. `docs/features/GH-188.md` mixes counting rules: "48 text lines, 29-line body" counts the new function def-inclusive (lines 643–690) and body exclusive of docstring, while "down from 133" repeats the ticket's figure — by the def-inclusive rule the old raw span is 135 lines (old 477–611). Harmless, but a one-phrase note of the counting rule would make the numbers comparable.

## Evidence gaps

- Supplied-only: unittest/ruff/verify.sh quick+full and the manifest check outputs; the manifest bytes/SHA-256 could not be recomputed here (git-only shell). The supplied results are internally consistent with the inspected state (baseline contains exactly the three reported red modules; the manifest checker does verify both size and hash).

Verdict: PASS
