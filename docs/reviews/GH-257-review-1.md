# Review Report — GH-257 „Team Feature revision“ (Worktree `vibe-GH-257-nbcggt_a`, Branch `feature/m0p/gh-257`)

## Summary

The complete uncommitted change set (29 modified files, 3 new files) was inspected against starting commit `a2e8cff`: migration module, startup wiring, settings removal, project settings, work-card dropdown, browser/unit tests, SPEC/README/handbook/feature docs, and the import manifest. The implementation satisfies all four ticket areas with concrete behavioral tests. No Critical, High, or Medium defect was found; findings below are non-blocking suggestions.

Finding counts: Critical 0 · High 0 · Medium 0 · Low/suggestions 3.

## Acceptance criteria

| Criterion | Status | Location / evidence |
|---|---|---|
| Nav „Agents“ → „Agents & Teams“; Agents primary with full functionality; new Teams tab in Vibe style | PASS (implemented + tested) | `bin/web/nova-core-shell.js` (NAV_KEYS + i18n, `#/teams` route); `bin/web/nova-agents.js` `nvAgentsTabBar`, agents tab default (`context.tab` logic, title „Agenten & Teams“ in toolbar/error paths); browser `test_agents_view_has_tab_bar_and_agents_tab_is_default` (tab bar, single toolbar, list/search/wizard intact, tab switching both directions) |
| Teams view: all teams as cards with key facts; create/view/edit/delete; details in dynamic sidebar/popup | PASS | `bin/web/nova-settings-teams.js` (`teamCard` members/count/overrides/opencode roles; `openDetails` → `NV.context.open`; `openEditor` two-step; `deleteTeam`); tests `test_team_cards_mark_default_and_protect_delete`, `test_team_details_open_in_context_sidebar`, `test_team_create_two_step_requires_agent_and_adds_card`, `test_team_edit_updates_state_and_name_is_readonly`, `test_team_delete_removes_card_and_keeps_default` |
| Two-step editor: 1) name + filterable agent list, 2) optional per-member models; validation | PASS | `openEditor` step 1 (`NV.agentPicker` with search, all global agents, opencode rows) → `nextStep` validates ≥1 agent, name, default-name conflict, duplicates; step 2 model comboboxes with override markers; tests assert error path stays in step 1 and override marker appears |
| Delete protection for default team | PASS | `teamCard` disables delete (`isDefault`), guards in `deleteTeam`/`openDetails`; test asserts protected + normal team deletable |
| Settings: remove Teams + Profiles components | PASS | `nova-settings-base.js` (sections/featured/groups/help maps trimmed), `nova-settings.js` no longer imports the teams file, `fillProfiles`/`fillTeams` deleted from `nova-settings-models.js`; `FEATURE_IDS` trimmed in `src/vibe/vibe_settings.py` and `nova-core-base.js`; no lingering `fillTeams`/`fillProfiles` references found |
| Migration deletes all saved profiles | PASS (documented decision) | `src/vibe/vibe_migrations.py`: clears `profile`→`{}`, `aktiv`→`default`, removes `profile-backups`, preserves `rollen` (agent identity); 7/7 unit tests incl. corrupt/unreadable/second-run byte-identical; decision documented in `docs/features/GH-257.md` |
| Project settings: default team + teams-per-ticket toggle; ticket→team list removed | PASS | `nova-project-status.js` `nvpTeamSection` retains combo + toggle, ticket rows deleted; test `test_project_settings_team_combobox_toggle_and_no_ticket_rows` asserts zero `[data-nv-project-team-ticket]`/`ticket-team` combos, reload persistence |
| Work cards: dropdown for draft/ready package cards between title and action; default = project team; local save, no GitHub sync; toggle off → unchanged | PASS | `nova-project-list.js` `teamAvailable` conditions (`per_workpackage === true`, kind `package`, raw `draft`/`open`), dropdown inserted between `nv-ticket-title` and actions; save via `/api/ticket {action:'team'}` → `vibe.ticket_update` → `vibe_tickets.update` → local `.vibe/tickets.json` („nie synchronisiert“, `vibe_tickets.py:41`); backend guard requires `per_workpackage` and valid team (`vibe_web.py:1940–1962`); tests cover toggle-off, per-state/kind matrix, DOM order, default value, POST payload, local persistence |

## Ticket-vs-context decisions (assessed)

- **SPEC conflict**: documented coherently — `SPEC.md` „Model profiles“ replaced by „Agent teams“ (incl. resolution chain team-on-ticket > project team > default > agent model); recorded in `GH-257.md` §Decisions. Legacy CLI/`/api/profiles` kept for compatibility without dashboard exposure — acceptable.
- **`profiles.json` partial clearing**: correct; wholesale deletion would destroy the `rollen` identity map. Satisfies „saved profiles deleted“ for the profile data while preserving roles; documented.
- **„Ready“ = raw `open`**: restricting to raw `draft`/`open` and kind `package` matches the ticket intent (blocked/waiting-merge sit in the ready column but are not selectable work packages); documented.
- **`save` instead of legacy `create`**: single atomic append via `save_team`; legacy action remains in API; documented.

## Findings

**Required fixes:** none.

**Suggestions (non-blocking, Low):**
1. `src/vibe/vibe_migrations.py:55–68` — `_write_marker` replaces the whole `migrations.json`, discarding entries of future migrations, and an unhandled marker-write failure would propagate out of `apply()` during startup (all other steps are best-effort). Today there is only one migration ID and prior steps are re-runnable, so impact is theoretical; recommend merging entries and making the marker write best-effort.
2. `bin/web/nova-settings-teams.js`, `nova-project-list.js` — several bespoke classes (`.nv-team-card`, `.nv-teams-toolbar`, `.nv-ticket-team`, …) have no rules in `nova.css`; rendering leans on generic classes. Purely cosmetic; the code-janitor already flagged orphaned legacy CSS.
3. `nova-project-list.js` `nvpTicketTeamValue` falls back to `'default'` when neither ticket nor project team is set — safe, but a named constant shared with the backend default would be clearer. Style only.

## Verification evidence and limits

- Supplied (observed by implementer, plausible and internally consistent): `verify.sh quick` exit 0; `verify.sh full` BASELINE-OK exit 0 (3383 tests, 92/99 modules; the 7 red modules are the committed baseline exceptions, none added/removed); focused units green (incl. new `test_migrations` 7/7, packaging lists updated in `tests/unit/test_setup_vibe.py`, `test_install_lifecycle.py`); browser suites green except two baseline-confirmed pre-existing failures (`ParityTest` priority strip, `ShellChromeTest` animation-toggle label).
- Transparency note weighed as instructed: the full `tests.browser.test_settings_ui` module was stopped after ~20 min without summary; the relevant classes were run individually and passed. This is a **verification limit, not a product failure**; the removed 341 test lines correspond to the removed profiles/teams settings sections, and no valid check was weakened in what I inspected.
- Import manifest properly maintained (new module entry with size/SHA-256, `änderungen` entry listing all 13 program files).

**Reviewed revision:** uncommitted change set on `feature/m0p/gh-257` vs. starting commit `a2e8cff` (read-only inspection; no tests rerun by reviewer).

Verdict: PASS
