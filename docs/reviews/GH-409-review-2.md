# Final Code-Quality Review — GH-409 (Round 2)

Reviewer: code-janitor (read-only mandate), round 2.
Revision: HEAD `e47f088` on `feature/m0p/gh-409`; change set `git diff e47f088`
(11 modified files, 496 insertions / 41 deletions) plus new untracked
`docs/features/GH-409.md`. Prior review: `docs/reviews/GH-409-review-1.md` (PASS).

## Mandate conflict (stated, not acted on)

The assignment asked this reviewer to also *apply* wording fixes (notably the
`agents_file_create` docstring). That conflicts with the read-only janitor
mandate ("Do not implement fixes", "Write only the review record"). The mandate
prevails: **no production code, docs, tests, manifest, or Git state was changed
by this review.** The checks below were run in isolated/read-only mode only.
Fixing F1 requires an orchestrator-assigned coder; the exact smallest wording
is proposed under F1.

## Scope inspected

- Full diff of all 11 files in context: `cmd_init` (`src/vibe/vibe_cli.py:1127-1173`),
  `_post_init` (`src/vibe/vibe_web.py:3620-3632`), `NVP_TYPE_HELP` /
  `nvpTypeHelpText` / `nvpBasicsSection` (`bin/web/nova-project-status.js:382-480`),
  i18n registrations (`bin/web/nova-project.js`), `docs/handbuch.md:433-441`,
  `docs/features/current/projects.md`, `docs/features/GH-409.md`, manifest
  entries, and the added unit/browser tests as behavioral evidence.
- Triggered expansions (stopped locally): `agents_file_create`
  (`src/vibe/vibe_agents.py:126-151`) and its web caller (`src/vibe/vibe_web.py:4218-4231`,
  because its docstring claims parity with the changed `cmd_init`);
  `_post_newproject` type check (`src/vibe/vibe_web.py:2856-2859`, same rule/message);
  `types()`/`ptype()` (`src/vibe/vibe_projects.py:214-227,424-434`, direct inputs);
  `_adopt_checked_out_project`/`_adopt_project_env` (`src/vibe/vibe_git.py:182-247`,
  same generic-coercion pattern); `docs/baseline.md:350` (checked and dismissed:
  dated 2026-10-25 snapshot of the initial commit, not a current-state claim).

## Findings (all non-blocking recommendations)

### F1 — Stale fallback documentation after the `cmd_init` policy change — Low, confirmed (docstring) / probable (handbuch scope)

- `src/vibe/vibe_agents.py:130-132`: `agents_file_create` says an unknown type
  uses `generic` "wie `cmd_init`", but GH-409 removed that coercion from
  `cmd_init` (`src/vibe/vibe_cli.py:1131-1146` now rejects unknown differing
  types and copies no template for a stored legacy type). The function's own
  fallback (`:141-143`) is intentional and pinned by
  `tests/unit/test_agents_md.py:289-295`; only the parity claim is false.
  Origin: worsened/introduced by GH-409 (parity statement was true at `e47f088`).
  Impact: maintainer-facing only; runtime unchanged (the web "create" action at
  `src/vibe/vibe_web.py:4220` still creates a missing `AGENTS.md` from `generic`).
  Smallest action (coder, wording only): reword to describe this function's own
  fallback, e.g. "Ein unbekannter Projekttyp verwendet die Vorlage `generic`
  (eigenes Fallback-Verhalten dieser Funktion; `cmd_init` kopiert für einen
  gespeicherten Legacy-Typ dagegen keine Typvorlage)." Because
  `src/vibe/vibe_agents.py` is manifest-covered, refresh its byte count/SHA-256
  in `docs/import-manifest.json` afterwards and re-run
  `python3 scripts/check-import-manifest.py` plus `bash scripts/verify.sh quick`.
- Same cause, `docs/handbuch.md:436-441` (changed by GH-409): "es wird keine
  `templates/generic`-Vorlage kopiert" is accurate for project creation via
  `cmd_init`, but unscoped it reads as if no path copies `generic` for a legacy
  type — `agents_file_create` still does. Probable wording-scope issue only.
  Smallest action: scope the sentence to `vibe init`/project creation (or note
  the later missing-file creation exception). `handbuch.md` is not
  manifest-covered, so no hash update is needed for that edit alone.

### F2 — Duplicated type validation; `types()` called twice per rejection — Low, confirmed

- The rule and message "Unbekannter Typ '<typ>'. Vorhanden: …" now live in
  `cmd_new` (`src/vibe/vibe_cli.py:1187-1188`, pre-existing), `_post_newproject`
  (`src/vibe/vibe_web.py:2857-2859`, pre-existing pattern), `cmd_init`
  (`src/vibe/vibe_cli.py:1135-1136`, new, correctly snapshots `available = types()`
  once at `:1132`), and `_post_init` (`src/vibe/vibe_web.py:3628-3630`, new —
  calls `vibe.types()` twice, each call rescanning the templates directory,
  `src/vibe/vibe_projects.py:424-434`). The web/CLI duplication is partly
  justified by different error contracts (HTTP 400 `type_unknown` vs. `SystemExit`
  text), so this is not a defect; the concrete cost is message drift across
  three sites and the double scan. Origin: introduced by GH-409 (new sites),
  pattern pre-existing. Smallest no-behavior-change action: snapshot
  `available = vibe.types()` once in `_post_init` (optionally likewise in
  `_post_newproject`); a shared message helper only if the orchestrator wants
  the three sites unified. Validation: existing `InitProjectTypeTest` /
  `NewProjectErrorTest` cases.

### F3 — Duplicated option-fetch boilerplate across the three new browser tests — Low, confirmed

- `tests/browser/test_project_ui.py` (new settings cases): the identical
  `option_values()` closure plus `/api/types` fetch/assert block is repeated in
  `test_basics_type_help_and_confirm`, `test_basics_type_shows_a_stored_web_type_as_selected`,
  and `test_basics_type_keeps_a_stored_type_without_template_selected`.
  Origin: introduced by GH-409. Cost: a future `/api/types` shape change must be
  edited in three places; each test otherwise remains independently readable.
  Smallest action (tester-owned; tests were not changed here): extract one
  helper on `F34ProjectBrowserTest`. No behavior change; re-run the three cases.

### Carried recommendations from review 1 (explicitly out of change scope here)

- R1 (Minor 1): silent `/api/types` fetch failure, `bin/web/nova-project-status.js:423-431`.
  Unchanged; fixing it alters observable behavior, so it stays a recommendation.
- R2 (Nit 3): `if (type)` guard around the fetch, same location. Unchanged for
  the same reason. (Verified: lines still as in review 1.)
- R3 (Nit 4, pre-existing): clone/import still coerces unknown types to
  `generic` (`src/vibe/vibe_git.py:186-188,216-247`). Untouched by GH-409;
  separate ticket if legacy types should survive clone/import too.

## Negative results (checked, no finding)

- Dead/unused variables: none in the changed Python (Ruff `F` rules pass,
  below) or JS (`prepared`, `current`, `stored_type`, `available` all used);
  the `swift`/`python`/`node`/`rust`/`go` help entries are not dead — they
  serve stored types without a current template.
- Formatting: no reproducible violation of repository rules (Ruff config
  `pyproject.toml:22-36` pass; no JS linter is configured; changed lines
  respect the 100-column Python limit; JS follows the file's existing style).
- Error handling changeable without behavior change: none found beyond F2.
  `cmd_init`'s `read_env_file`/`set_env_values` propagation, `_post_init`'s
  `capture` of `cmd_init`, and the JS `.catch` (R1) were inspected; altering
  any of them would change observable behavior, so no agent-side fix is proposed.
- No other comments falsified by GH-409 were found in the searched scope
  (`SPEC.md` grep negative; F31 documents describe `agents_file_create`'s own
  fallback, which still exists).

## Checks executed by this reviewer

| Command | Scope / purpose | Status |
|---|---|---|
| `git diff e47f088`, full-file reads, targeted greps | Change set, callers, stale-comment search | done (evidence above) |
| `ruff check src/vibe/vibe_cli.py src/vibe/vibe_web.py src/vibe/vibe_agents.py` | Repo lint rules incl. unused-variable (`F`) on changed/touched Python | passed (exit 0; only pre-existing `# noqa` warnings in `vibe_web.py`) |
| `node --check bin/web/nova-project-status.js bin/web/nova-project.js` | JS syntax of both changed web files | passed |
| `PYTHONDONTWRITEBYTECODE=1 python3 -m unittest tests.unit.test_setup_i18n.NewConstantTableI18nTest tests.unit.test_project_management.InitTest -v` | Orchestrator-requested focused unit check | passed (21 tests OK) |
| `PYTHONDONTWRITEBYTECODE=1 bash scripts/verify.sh quick` | Orchestrator-requested gate (isolated temp dir; manifest+syntax+secrets) | passed (exit 0; 141 manifest files OK) |
| `python3 scripts/check-import-manifest.py` (standalone) | Not run separately | covered by `verify.sh quick` above on the same revision/configuration; manifest was not touched by this review, so the run is not required |

A `py_compile` probe was run during inspection; its three disposable `.pyc`
outputs were removed immediately, and `git status` afterwards shows only the
original GH-409 change set plus untracked `docs/features/GH-409.md` and
`docs/reviews/GH-409-review-1.md`.

## Gaps

- Browser suite not re-run by this reviewer (not required; new cases rely on
  review-1 supplied evidence plus the unit/verify runs above).
- Black is not installed in this environment, so formatter conformance rests
  on Ruff (repository-selected rules) and the syntax checks in `verify.sh quick`.
- Unresolved reachability: none for F1–F3; R3's intended scope remains an
  orchestrator decision.

## Persistence

This record is persisted at `docs/reviews/GH-409-review-2.md` (the only file
written by this review). Trilium was neither required nor designated for this
assignment and was not used; no repository source file was used as a fallback
for the record itself.

Verdict: PASS
