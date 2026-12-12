## Independent Review — GH-316, focused round 2

Reviewer: code-reviewer (independent, read-only) · Worktree: `vibe-GH-316-c74ds_0i` · Start commit: `309f351` · Date: 2026-12-12

**Scope:** exact delta since round 1 (base `309f351`), inspected read-only: `src/vibe/vibe_projects.py`, `bin/web/nova-core-base.js`, `bin/web/nova-setup.js`, and the three new tests. Round-1 review (`docs/reviews/GH-316-review-1.md`) and project rules read.

**Summary:** All four delta items are implemented correctly and coherently. The broad-path guard is complete (symlink/HOME/relative cases covered via `_real`), the browser no longer silently jumps on an explicitly entered invalid path, error codes now reach the translated UI, and the new tests genuinely fail against round-1 behaviour. No correctness, security, or regression defect found. One non-blocking documentation gap.

**Finding counts:** Critical 0 · High 0 · Medium 0 · Low 1 · Optional 0

### Focus areas / criteria

| Area | Status | Location & evidence |
|---|---|---|
| Broad-path guard in `workspace_override()` | PASS | `vibe_projects.py:73-76` (`_root_too_broad` via `_real` → realpath+expanduser), `:95-108` (accept only if `isdir` **and** not broad), `:111-114` (fallback to `paths.workspace`). Symlink→`/` and HOME aliases resolve to the denied real path; relative values are `abspath`-ed consistently with `_root_input` (`:481-487`); `or` short-circuits before `_root_too_broad` on NUL/invalid names. |
| Fallback behaviour | PASS | `default_workspace()` `:113-114`; `roots()` `:117-129` puts the effective default first. Guard is not applied to the trusted `paths.workspace` config value — correct. |
| `list_dir()` dead-code/doc cleanup | PASS | `:571-608`; dead `try/except` around `os.path.isdir(full)` removed, `:596` keeps files excluded; docstring `:572-579` now correctly states unreadable subdirs are still listed and only the top folder can yield `path_unreadable`. No behaviour change. |
| GET error code/params propagation | PASS | `nova-core-base.js:41-62`, specifically `:51-58` sets `error.code`/`error.params` only on non-OK GET; POST path unchanged. Server emits `{"error":{"code":...}}` for `/api/fs` (`vibe_web.py:1631-1636`, `:1883-1890`), so `nvSetupErrorInfo` (`nova-setup.js:514-526`) resolves `NV_FS_ERRORS` (`:199-205`) and `nvSetupErrorMessage` (`:529-537`) translates with `{path}` fallback params. |
| Explicit-path browser behaviour | PASS | `nova-setup.js:637`, `:2628` (reset), `:2643` (explicit from trimmed value), `:2675-2681` (fallback only when `!workspaceBrowserExplicit`), `:2682-2686` (requested path kept, translated error), `:2781-2784` (error node), `:2818-2822` (browse passes typed value/`rootDraft`; empty input → non-explicit so fallback still works). Up/entry handlers (`:2738-2742`, `:2753-2758`) are untouched; for non-explicit sessions they still fall back, for explicit ones they navigate without silent jump. No regression found. |
| New tests are real Fachlichkeit | PASS | `test_onboarding_api.py:485-528` checks `/api/roots` and actual `/api/new` placement for both `/` and the isolated `HOME` (`test_web_routes.py:86,102` sets `HOME`), not just the helper directly. `test_setup_on4_ui.py:563-602` would fail on round-1 code (silent fallback), asserts visible error with the requested path and unchanged browser path; `:604-620` opens the browser at 390 px in DE/EN, implementing round-1's optional suggestion. Count progression 24→25 and 15→17 matches the three added tests. |
| Regressions | PASS | Extra properties on thrown `Error` are additive; `list_dir` change is a no-op; broad guard only rejects configs that were previously unsafe. No weakened assertions observed. |

### Findings

**Required fixes:** none.

**Low (non-blocking suggestion) — documentation not fully updated for the round-2 delta**
- `docs/features/current/projects.md:12-15` still says the stored `workspace` is used "when it names an existing directory"; after this delta an existing but broad directory is ignored. Recommended: add "and is not a broad/system/home path".
- `docs/features/GH-316.md:65-104` still quotes round-1 counts (24/15) in Verification and its "Post-review janitor pass (round 2)" paragraph records only the `vibe_projects.py` changes and manifest hashes; it does not record the `nova-core-base.js` code propagation, the `nova-setup.js` `workspaceBrowserExplicit` behaviour, or the three new tests, contrary to "Record post-review edits here" (AGENTS.md:36). Recommended: append a short round-2 record with the new counts (25/35/17) and a link to this review.

### Reviewed revision and verification limits
- Reviewed the exact four delta items described by the orchestrator; all changed files are listed in `docs/import-manifest.json:2-18` (134-file manifest reported OK).
- Shell/Git execution is permission-denied in this reviewer session (same as round 1), so `git diff`, tests, `ruff` and `verify.sh` could not be re-run independently. It relied on the supplied check output (onboarding 25 OK; core-cleanup + baseline-inventory + onboarding 35 OK; browser 17 OK; `ruff format --check src/vibe` clean; `verify.sh quick` exit 0; manifest 134 OK) and on direct source inspection. Those results are reported as supplied evidence, not as the reviewer's own runs.
- No Critical, High, or Medium finding remains; the only finding is non-blocking.

Verdict: PASS
