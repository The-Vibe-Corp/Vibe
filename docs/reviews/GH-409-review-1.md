# Independent Review — GH-409

Reviewer: independent code-reviewer (read-only), round 1.
Start commit: `e47f088`, branch `feature/m0p/gh-409`.
Change set: `git diff e47f088` (11 modified files) plus new untracked `docs/features/GH-409.md`.
Supplied check output: `bash scripts/verify.sh quick` Exit 0 (141 manifest files, no `BASELINE-OK`),
31 targeted unit tests OK, 3 focused browser settings cases OK, 156 broader unit tests OK,
`check-import-manifest.py` 141 OK, `tests.unit.test_i18n_coverage` 5 OK, red run before
implementation: 13 failures (unit/API/browser).

## Summary

All four scope items are implemented consistently: settings now derive their type options
from `GET /api/types` while preserving the stored legacy type, help texts cover the template
types with a neutral typed fallback in EN/DE, `cmd_init` persists `TYPE` without rewriting an
unchanged `project.env` and rejects unknown differing types, and `_post_init` validates like
`/api/new` with HTTP 400 `type_unknown`. Test coverage directly exercises the ticket behavior
and was strengthened, not weakened. No gate/baseline manipulation, no secrets, no scope creep.

Finding counts: **Blocker 0 / Major 0 / Minor 2 / Nit 2** (all optional; none block PASS).

## Acceptance Criteria

| # | Criterion | Status | Location | Evidence |
|---|---|---|---|---|
| 1 | Settings options from `GET /api/types`, stored legacy type additionally selectable | PASS | `bin/web/nova-project-status.js:402-431` | `fillTypeOptions` normalizes string/object entries, deduplicates, falls back to `['generic']` on empty list, appends stored `type`, keeps current selection across async update, guards with `NV.stale(token)`; `GET /api/types` returns `vibe.types()` (`src/vibe/vibe_web.py:2197-2198`, `src/vibe/vibe_projects.py:424-434`), the same source as creation (`nova-setup.js:3630`, `nova-home.js:27`). Browser tests assert exact option-set equality with `/api/types` for `generic`, `web`, and `legacytyp` (`tests/browser/test_project_ui.py:6011-6165`). |
| 2 | `NVP_TYPE_HELP` for `docker`/`web`/`rebuild` + neutral fallback naming the real type; EN+DE | PASS | `bin/web/nova-project-status.js:382-400`, `bin/web/nova-project.js:702-712,811-821` | `nvpTypeHelpText` returns a dedicated translation or `'Projekttyp {{type}} (ohne eigene Vorlage).'` with `{type}`; all new keys registered in both languages. Unit test `test_project_type_help_covers_every_template_type_bilingually` (`tests/unit/test_setup_i18n.py:703-748`) checks distinct entries and translation/placeholder parity; browser tests check help changes per type and legacy name mention. Supplied: `tests.unit.test_i18n_coverage` = 5 OK. |
| 3 | `cmd_init` persists `TYPE` on change (byte-identical if unchanged); `SystemExit` for unknown differing type; legacy type tolerated without generic template | PASS | `src/vibe/vibe_cli.py:1127-1173` | Known type → `copy_tree` + conditional `set_env_values(name, {"TYPE": typ}, quote=False)` only when `read_env_file(...).get("TYPE") != typ`, so identical `TYPE` (quoted or unquoted) causes no write. Unknown `typ != stored_type` → `sys.exit(...)` before any copy. Stored legacy type/no type → no error, no type template copied, prints actual type name. `set_env_values` preserves other keys (`src/vibe/vibe_projects.py:245-300`). Tests: `tests/unit/test_project_management.py:345-458` covers persistence, preservation of existing files/keys, rejection, legacy no-copy, and fresh-project env creation. |
| 4 | `_post_init` validates like `/api/new` (400 `type_unknown`), allows stored legacy type and type-less call | PASS | `src/vibe/vibe_web.py:3620-3632`, dispatch `:1852-1862` | Rejects `typ not in vibe.types() and typ != vibe.ptype(name)` with `{"error": {"code": "type_unknown", ...}}` → `ok:False` → HTTP 400. Otherwise delegates to `cmd_init`. Tests: `tests/unit/test_onboarding_api.py:284-372` covers known change + key preservation, 400 `type_unknown` mentioning requested and available types, stored legacy type, and omitted `type`. |
| Docs / manifest | `docs/features/GH-409.md` (new), `projects.md`, `handbuch.md:435-437`, `import-manifest.json` | PASS | see listed files | Living docs describe the unified source, legacy tolerance, validation, and additive `AGENTS.md` behavior accurately; manifest entry lists all 12 files with reason and updated byte counts/hashes for the 4 program files. Supplied: `check-import-manifest.py` = 141 OK, `verify.sh quick` = Exit 0 (141 files OK, no `BASELINE-OK`). |

## Findings

### Minor (optional improvements)

1. **Silent `/api/types` fetch failure in settings** — `bin/web/nova-project-status.js:423-431`. The `.catch` swallows errors and leaves only `['generic']` plus the stored type, with no visible indication, whereas `bin/web/nova-setup.js:3640-3646` surfaces `metaError` ("Projekttypen konnten nicht geladen werden."). Consequence: on a transient error/403 the settings dropdown does not reflect the dynamic list and the user gets no feedback. Recommended correction: display a non-blocking error (respecting `NV.stale`), as setup does, while keeping the fallback options.

2. **Stale docstring claiming `cmd_init` parity** — `src/vibe/vibe_agents.py:130-132`. `agents_file_create` still coerces an unknown `ptype` to `generic`, but now says "wie `cmd_init`", which no longer coerces unknown types. Consequence: misleading maintainer documentation after this behavior change (no runtime impact, outside the diff). Recommended correction: reword to describe `agents_file_create`'s own fallback in a follow-up, or align `agents_file_create` with the new legacy-type policy.

### Nit (optional)

3. **Unnecessary `if (type)` guard around the dynamic fetch** — `bin/web/nova-project-status.js:423`. `data.type` comes from `project_row`/`vibe.ptype` (`src/vibe/vibe_services.py:221`, `src/vibe/vibe_projects.py:214-227`), which always returns a non-empty string, so the guard is effectively always true; if it were ever false, settings would show only `generic` without attempting `/api/types`. Recommended correction: fetch unconditionally (or document why an empty type must skip it).

4. **Pre-existing generic coercion on clone/import** — `src/vibe/vibe_git.py:186-188,216-247`. `_adopt_checked_out_project` derives the type from markers and coerces unknown types to `generic`, and `_adopt_project_env` can overwrite a stored `TYPE` with `generic`. This is untouched by the change set and does not regress `cmd_init`, but it is the same "type silently becomes generic" pattern for cloned projects. Recommended correction: address in a separate ticket if clone/import should preserve stored legacy types too.

## Verification Limits

- Review was strictly read-only; tests were not executed by the reviewer. Pass status relies on supplied check output (`verify.sh quick` Exit 0, 31 targeted unit tests, 3 focused browser settings cases, 156 broader unit tests, `check-import-manifest.py` 141 OK, `tests.unit.test_i18n_coverage` 5 OK) plus static inspection of the full diff and all `cmd_init` / `/api/init` / `/api/types` callers.
- Shell access was intermittently denied for non-Git commands, so manifest byte counts/hashes were not independently recomputed; their correctness is supported by the supplied `check-import-manifest.py` and `verify.sh quick` results and the diff values.
- Browser verification covered 3 new settings cases plus 2 related cases (`test_settings_section_order`, `BasicsTest.test_basics_has_init_button`), not the entire browser suite; the shared `F34ProjectBrowserTest` templates symlink (`tests/browser/test_project_ui.py:4000-4006`) was inspected for side effects on other tests and appears confined to the isolated temp root.

Verdict: PASS
