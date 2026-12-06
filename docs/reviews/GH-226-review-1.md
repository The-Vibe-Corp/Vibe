# Review report — GH-226 "Full overhaul through team feature"

## Summary

The change set was inspected in full (all committed-file diffs since 119d0ab plus the five untracked files: `src/vibe/vibe_teams.py`, `bin/web/nova-settings-teams.js`, `tests/unit/test_teams.py`, `tests/browser/test_teams_ui.py`, `docs/features/GH-226.md`). The implementation matches the ticket's target situation and the design contract closely: global `teams.json` store with an always-present, editable, non-deletable `default` team; ≥1 agent per saved team; two-step team editor (mandatory agent selection, optional per-agent model overrides with visible override markers); opencode-only `general`/`explore` team fields (disabled by default, model required and prefilled from the vibe agent); project team selection (default `default`) with an opt-in per-workpackage override stored only in local `.vibe/tickets.json`; runner-enforced resolution ticket > project > default > agent default with fail-closed behavior and per-package baseline reset (no model leak). Sidequests (shared agent picker without quick filters, aligned combobox search icon, shared model combobox for the agent default model, team-only runtime model selection) are implemented and documented. Counts: Critical 0, Major 0, Medium 0, Minor 3.

## Acceptance criteria

| Criterion | Status | Location / evidence |
|---|---|---|
| Teams store, always-present editable `default`, never deletable | PASS | `vibe_teams.py` (`list_teams` synthesizes default without writing, `delete_team` rejects default); `tests/unit/test_teams.py` TeamStoreTest |
| ≥1 agent per saved team; new teams seeded with vibe agent | PASS | `vibe_teams.save_team/create_team`; TeamStoreTest (empty team rejected, seed verified) |
| Two-step editor: mandatory agents, optional overrides, override visibility | PASS | `nova-settings-teams.js` (`stepAgents`/`stepModels`, `data-nv-team-override`, `overridden_count` in list); browser `test_teams_ui.py` (mandatory-agent error, save of override, marker visibility) |
| opencode-only general/explore, disabled by default, model required/prefilled | PASS | `vibe_teams.resolve_models` (harness gate), `save_team` (model fill/reject); UI `opencodeRow`; unit + browser tests incl. hiding for non-opencode harness |
| Project team selection (default `default`) in project settings | PASS | `vibe_agents.py` `project_team_settings/set`, `.vibe/agents.json` keys; browser tests verify persistence across reload |
| Per-workpackage team override, disabled by default, all ticket types, local only | PASS | `team_per_workpackage` flag; `/api/ticket action=team` gated on flag; all four ticket types in `ServicesTeamsTest` and browser test; `team` never reaches GitHub (vibe_issues syncs only title/body/state) |
| Runtime hierarchy enforced by runner; agent cannot choose own model; non-team agents disabled | PASS | `vibe_runner.merge_project_config` team mode (resolved models authoritative, non-members `disabled: true`); `_apply_package_team` fail-closed (rc 2) on invalid team/model; RunnerTeamsTest |
| No model leak across packages/teams | PASS | BASE_*/HOST_* capture and reset per package; PackageTeamIsolationTest (ticket team reset, no leak into next package) |
| Sidequests: shared agent picker, no quick filters, aligned search icon, shared model combobox, team-only runtime selection | PASS | `NV.agentPicker` (search only), quick-filter absence asserted in `test_quick_filters_ui.py`; `.nv-combobox-field` CSS alignment; `nova-agents.js` model combobox; per-project model matrix removed (asserted absent); CLI has no model path |
| Security/data integrity: atomic writes, digest conflicts, validation before write | PASS | `vibe_storage.write_text` with expected digest; conflict test; validation-before-write tests; no secrets in new endpoints (model IDs/names only) |
| Documentation | PASS | `docs/features/GH-226.md`, updated `agents-models.md`, `handbuch.md`, `baseline.md` rows, manifest record with justification |

## Findings

Required fixes: none.

Optional suggestions (do not block):
1. **Minor (doc accuracy)** — `docs/baseline.md`, row `POST /api/ticket`: the new `team` action's verification is attributed to `tests/unit/test_teams.py` (`TicketTeamTest`), which only covers normalize-level validation; the route-level gate (per_workpackage required, unknown team rejection) is exercised only by the browser test `test_teams_ui.py`. Recommend citing the browser suite as well.
2. **Minor (suggestion)** — `NV.agentPicker` is an always-visible searchable checkbox list rather than a literal "searchable dropdown" as the ticket/contract wording suggests. Intent (searchable, shared, no quick filters) is met and docs describe the implemented form; no change required.
3. **Minor (evidence wording)** — `docs/features/GH-226.md` lists `verify.sh full`; the observed evidence is a full run on the commit-before-fix state plus focused reruns of the three newly failing modules (test_code_quality, test_settings_storage, test_setup_vibe) under an operator waiver. Suggest phrasing the evidence precisely.

## Revision and verification limits

Reviewed revision: worktree `/home/nutzer/vibe-logs/worktrees/vibe-GH-226-uv4pi9v2`, branch `feature/m0p/gh-226`, change set = all uncommitted diffs since 119d0ab plus untracked files. Test execution via shell was permission-denied in this session, so no checks were rerun; all test results are supplied evidence, not my own reruns: `verify.sh quick` OK; full run on the pre-fix state (3137 tests, 10 failed modules, 3 new regressions since fixed and focused-verified OK, remainder baseline-known); focused bundle 395 unit tests OK, 26 browser tests OK, import-manifest check OK, `node --check` OK, no secrets; legacy `test_project_agents` (249) green.

Verdict: PASS
