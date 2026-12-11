# Independent Review — GH-295 (ON-7: Demo project without model access)

## Summary

The change set implements a self-contained, read-only `demo-vibe` project seeded from bilingual data packages, with a five-station glossary tour, a stable `demo_read_only` API contract, and defense-in-depth write protection. I inspected the complete change set against starting commit `d0da85d` (tracked diffs via the provided baseline copy plus all seven new files), including backend, frontend, installer, docs, and both test suites.

**Finding counts:** Critical 0 · High 0 · Medium 0 · Low/suggestions 3 (non-blocking).

Everything required by the ticket is implemented and backed by executed-test evidence. The three low items are hardening/consistency suggestions, not defects that block acceptance.

## Scope assessment

- **New files read fully:** `src/vibe/vibe_demo.py`, `bin/web/nova-demo.js`, `data/demo/{de,en}.json`, `tests/unit/test_demo.py`, `tests/browser/test_demo_ui.py`, `docs/features/GH-295.md`.
- **Modified files reviewed:** `src/vibe/{vibe_paths,vibe_projects,vibe_services,vibe_tickets,vibe_tmux,vibe_web}.py`, `bin/web/{index.html,nova-core-shell,nova-home,nova-project-actions,nova-project,nova-setup}.js`, `bin/web/nova.css`, `scripts/setup-vibe.py`, `docs/{handbuch,baseline,import-manifest,trilium-index}`, `tests/unit/{test_install_lifecycle,test_package_structure,test_setup_vibe}.py`.
- **Verification limits:** `shell`/`git` were unavailable to this reviewer, so the diff was reconstructed from the worktree and the adjacent `-baseline` copy (committed start state) rather than a literal `git diff`. I relied on the supplied, already-observed check output and did not rerun gates. No test was executed by me. The code-janitor pass was unavailable (model not configured) — reported by the orchestrator as tooling, not a code finding.

## Acceptance criteria — status and evidence

| Requirement | Status | Location / evidence |
|---|---|---|
| Demo button in assistant and empty start page | PASS | `nova-setup.js:645-652` (`data-nv-demo-open` in setup/assistant run row); `nova-home.js:216-228` (`demo-open`, shown only when no own projects). Browser test `test_demo_ui.py:365-371, 200-204` asserts both. |
| Project `demo-vibe` in runtime area, 5 tickets in different states, finished run + log + complete ON-5 result card | PASS | `vibe_demo.py:139-175` seed; `data/demo/*.json` (AP1–AP5 states draft/open/in-progress/blocked/done; finished run, log, result summary); `vibe_paths.py:398-400`; `vibe_services.py:355-423`; `vibe_tmux.py:206-254`. Unit `DemoDataPackageTest`, `DemoCreateTest`, `DemoServiceTest` (`:156-426`); browser tour step 4 asserts summary+criteria. |
| Read-only; agent-starting actions disabled and explain "In der Demo startet kein echter Lauf." | PASS | Client: `nova-demo.js:54-102, 231-296` (`disabled`, translated `title`, `aria-disabled`, MutationObserver re-lock), `nova-project.js:192, 264-265`, `nova-project-actions.js:916`, `nova-core-shell.js:77-80`. Server: 20 `is_demo_project` guards in `vibe_web.py:2494-3721` returning `demo_refusal` with `demo_read_only` code. Browser `test_demo_ui.py:315-345` asserts disabled + explanation; API test `:670-686` asserts stable code and exact messages on 6 routes. |
| Five-station tour using ON-6 glossary; reloads on language switch | PASS | `nova-demo.js:21-52` (steps + `term` keys work_package/agent/run/verification/provider), `:325-506` (build, reveal, navigate, `vibe:langchange` rebuild). Browser `test_demo_ui.py:294-306` checks all 5 stations, `[data-nv-term]`, progress text; `:383-401, 393-401` checks tour text changes after DE↔EN switch. |
| "Demo entfernen" deletes only the demo project | PASS | `vibe_demo.py:224-245` (marker check, symlink/file refusal, `rmtree` only on demo path). Unit `DemoRemoveTest:428-505` uses foreign project + runtime-folder sentinels; browser `:347-356` removes demo and confirms it disappears from the list. |
| Data under `data/`/`templates/`, no secrets | PASS | `data/demo/{de,en}.json` are entirely fictional. `verify.sh quick` secret scan passed (supplied evidence). |
| i18n DE/EN, per-language content packages; tickets/log stay in creation language | PASS | Data packages parallel (same IDs/structure, different text — unit `DemoDataPackageTest:174-230`); `vibe_demo.py:86-121, 178-221` selects package by UI language and is idempotent; browser `test_demo_ui.py:359-410` confirms EN titles/log survive switch to DE; DE/EN UI keys complete in `nova-demo.js:508-593`, covered by `test_i18n_coverage` in the integrated batch. |
| Works without OpenCode/network; no model calls or writes outside demo | PASS | `vibe_tmux.py:52-53, 220-239` and `vibe_services.py:368-386` serve the sample run from the demo record without registry/tmux. Setup demo button is always enabled (`nova-setup.js:645-647`). Guards prevent all demo writes; storage-layer `_refuse_demo_write` (`vibe_tickets.py:103-117, 127, 292, 610, 653, 688, 717`) blocks bypass handlers. |
| Security: path/symlink/removal safety, no secrets | PASS | `vibe_demo.py:68-83, 205-211, 224-245` (realpath checks, `lexists`, symlink/file refusal, validated result IDs `_ID_RE`), `_seed` cleanup on failure `:173-175`. Symlink-removal test skipped only because the FS cannot create the fixture — the file-path and markerless-directory cases still pass. |
| Token/Origin/CSRF stays in dispatcher | PASS | `vibe_web.py:1404, 1456` marks `/api/demo` non-public; central checks at `:1507, 1586-1614` (X-Token, Origin, Sec-Fetch-Site). No security logic in `_post_demo`. Unit `test_post_create_requires_a_valid_token:665-668` → 403. |
| Import graph acyclic | PASS | `vibe_demo.py:10-13, 42-44` imports only paths/storage/ui_config at load; `vibe_projects.py:14` and `vibe_services.py:33`/`vibe_tmux.py:10` import `vibe_demo` but are lazily loaded by it; `vibe_tickets.py:109-115` lazy import with `ModuleNotFoundError` fallback. All import-using tests pass. |
| Test quality/coverage | PASS | 28 unit tests + 3 browser tests, isolated HOME/VIBE/ports; ticket-mandated cases present (foreign-path removal, bilingual data completeness, disabled actions, DE/EN, 390×844). No assertions were weakened. |
| Docs: English feature record, German handbook, manifest, Trilium target | PASS | `docs/features/GH-295.md` (English delivery record) and `docs/handbuch.md` German section; manifest entry `docs/import-manifest.json` lists changed files and rationale; `docs/trilium-index.md` updated. Trilium page creation is the coordinator's step; repository documentation is present. |

## Findings

### Required fixes
None. No Critical, High, or Medium defect was found.

### Optional suggestions (non-blocking, labeled Low)

1. **Low — `_post_feedback` has no explicit demo guard / stable code.** `src/vibe/vibe_web.py:2749-2790` calls `known(name)` without an `is_demo_project` check, so a direct POST with `name=demo-vibe` returns a generic `ok:false` with a German message rather than `demo_read_only`. Writes are still blocked at the storage layer (`vibe_tickets.py:383, 405, 422` → `_refuse_demo_write`), so no data is modified. *Suggestion:* add the same guard used by `_post_ticket` (`:2628`) so the API contract is uniform and the UI can translate via stable code.

2. **Low — absolute log path accepted from the run record.** `src/vibe/vibe_demo.py:258-264` returns an absolute `log` path verbatim, so a tampered `<demo>/.vibe/demo-run.json` could point `run_log_tail` outside the demo directory. Shipped data uses `.vibe/demo-run.log` and the app prevents writes to the demo, so this is theoretical. *Suggestion:* constrain the value to a relative path inside `demo_path()` (reject `..` and absolute paths).

3. **Low — agent-start message mismatch on one server action.** `_post_verify_scripts` (`src/vibe/vibe_web.py:3130`) returns `READ_ONLY_MESSAGE` for `ai_start`, which starts an agent; other agent-start routes use `AGENT_MESSAGE`. The client already shows the correct AGENT_MESSAGE (`nova-demo.js:60`), so user-visible behavior is correct. *Suggestion:* use `vibe_demo.AGENT_MESSAGE` for the `ai_start` branch for consistency.

## Verdict

Verdict: PASS
