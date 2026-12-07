# Review Report — GH-193 (WEB-001), Round 1

**Change set reviewed** (working tree on `feature/korbat/gh-193`, base `0ce4f89`, all uncommitted): `M src/vibe/vibe_web.py`, `A tests/unit/test_web_dispatch.py`, `M tests/unit/test_baseline_inventory.py`, `M tests/unit/test_settings.py`, `M docs/baseline.md`, `M docs/import-manifest.json`, `M docs/known-issues.md`, `A docs/features/GH-193.md`. Scope matches the ticket: WEB-001 refactor of routing/validation/domain-logic separation in `vibe_web.py`. Untracked files were inspected in full.

**Evidence basis and gaps:** Shell access in this review session is restricted to git read commands, so I could not execute tests, ruff, or pylint myself. All green test/lint results are **supplied** by the implementer (full: exit 0, 3441 tests, `BASELINE-OK` with the three known env-bound modules; focused runs: 21 + 176 + 3 tests OK; ruff clean). I compensated with a full static comparison of old vs. new logic (old file read via `git show 0ce4f89:src/vibe/vibe_web.py`), which is documented below. No material evidence gaps beyond that.

## Acceptance criteria

| Criterion | Evidence | Status |
|---|---|---|
| Change implemented (route table + handler per domain, access check in dispatcher) | `Route` namedtuple + `GET_ROUTES` (35) / `POST_ROUTES` (45) dict literals (`vibe_web.py:1303-1389`); `do_GET` 31 lines (`1565-1595`), `do_POST` 47 lines (`1599-1645`); `_client_allowed` → `_guard` → route lookup → public exception / `_authorized` → body parse → handler, all in the dispatchers; 80 handlers on `H` grouped by domain; structural tests pin all of this (`test_web_dispatch.py`) | Met |
| Existing tests and linter green | Supplied: `verify.sh full` exit 0 with `BASELINE-OK` (only known baseline-red `test_private_server`, `test_project_guide`, `test_sandbox`); `test_web_dispatch`+`test_baseline_inventory` 21 OK; `test_web_routes`+`test_web_api_security` 176 OK; `test_code_quality` (pylint gate on `vibe_web.py`) 3 OK; ruff check/format clean on changed files | Met (supplied) |

## Behaviour preservation (verified line-by-line against `0ce4f89`)

- **Routing set exact:** the 34 old GET `/api/...` paths + `/` and all 45 old POST paths appear 1:1 in the new tables; only the stream `allow_query` check remains as inline `u.path` logic. No route added, dropped, or renamed. `/api/limits` is actively guarded against return.
- **Dispatch order:** `vibe_paths.current()` (POST only) → `_client_allowed` → `_guard(False/True)` → route/public/`_authorized` → logout `no_body` → `_read_json` → 404/envelope — identical to the old chain, including 403-before-404 for unknown paths without token, body-parse-before-404 for unknown paths with token, login public before `_authorized`, logout between `_authorized` and body read, stream query token restricted to `/api/stream`.
- **Handlers:** every GET handler and every POST handler (login, logout, ui_settings, settings, language, sessions limit/continue, teams, project-team, ticket incl. `action: team`, gates, runs, emu, package, agents, security incl. restart, steer, continue, run, stop, verify, init, feedback, ticket, new, clone, roots, rights, sandbox, github, pause, costs, questions, autonomous, guide, agents_file, global_agents_file, priority, project-agents, agent_template, agent, mcp, profiles, model, server, harness, shutdown) is a verbatim carry-over of the old branch logic, including messages, payloads, `extra` keys, 409 `ConcurrentChangeError` returns, and direct `return self._error(...)` paths.
- **`known()` precheck:** preserved on exactly the old 18-path list with the `prices_global` exception; placed *outside* each handler's internal `try`, so an unknown project still yields 400 `invalid_request` via the dispatcher's `except AssertionError` (old: outer `except`) — not a 200 `{"ok": false}`.
- **Envelope:** dispatcher builds the identical `(ok, message, extra)` → 200/400 response with `redact(msg)` and `error.code = "rejected"`; handlers that send their own response return `None` and the dispatcher correctly sends nothing further.
- **Exception semantics:** the `envelope=False` flag for teams/project-team/gates/runs/emu/package preserves the old "outside the big try" propagation semantics; generic handlers map AssertionError/ValueError → 400 and unexpected → 500 exactly as before.
- **Helpers:** `RequestError`, `known`, `known_scope`, `team_names`, `team_result`, `_currency_view`, gates/runs/sessions/emu helpers, `stream`, `STATIC_FILES`, and the module tail are byte-identical (diff hunks exist only in class `H` plus one import, `from collections import namedtuple`, which is used).

Two error-path deltas exist, both strict improvements where the old code dropped the connection with a traceback; no existing test asserts the old crash behavior and the full run is green. They are reported as non-blocking below.

## Security / access

Public routes are exactly GET `/`, GET `/api/health` (table `public=True`) and POST `/api/login` (`public=True`); `/static/` is served before lookup as before. `_client_allowed` and `_guard` run before route lookup in both dispatchers; `_authorized` runs before body parsing (pinned by `test_unauthenticated_post_without_body_fails_at_authorization`, which would see 415 instead of 403 if that ordering regressed). Logout keeps `no_body`; stream keeps the query-token allowance. No new unauthenticated surface, no weakening found.

## Test integrity

- `test_baseline_inventory.py`: not weakened — strengthened. The old source-slicing regex `"(/api/[a-z_]+)"` silently missed hyphenated paths; the AST-based table extraction sees them. The three previously undocumented routes (`GET /api/run-state`, `GET/POST /api/project-agents` — exactly the previously invisible ones) had rows added in `docs/baseline.md` with valid status vocabulary and accurate handler names; the documentation-coverage assertion itself is unchanged. Both directions (documented⇄routed) are covered jointly with `test_route_keys_cover_the_documented_api_surface`.
- `test_settings.py`: the determinism fix parses the cache and excludes only the top-level `stand`; `models`, `info`, `info_unvollstaendig`, `providers` and all other keys are still compared exactly, and the follow-up `info` and GET-view assertions remain. I verified in `vibe_models.py` that the scheduler's first write happens at server start with the working stub and the next write is 86400 s away, so excluding `stand` cannot mask a genuine failed-refresh overwrite. This implements exactly the next step prescribed by the now-removed `known-issues.md` entry; the removal is correct.
- New tests are meaningful, not tautological: the structural tests (missing tables, handler resolution, no access helpers in handlers, 120-line dispatcher ceiling, access-check-before-lookup) all fail on `0ce4f89`; the behavioural tests pin preserved contracts (404/403/auth-before-body/public/login/logout/stream token).

## Documentation / manifest

Manifest adds the GH-193 entry and refreshes `src/vibe/vibe_web.py` bytes/sha256 — the only manifest-hash-covered changed file (no `docs/` or `tests/unit/` files are hash-covered, so the later whitespace-only `test_settings.py` fix cannot stale it). `known-issues.md` removal is limited to the resolved flake entry. `docs/features/GH-193.md` is proportional, links V-019, and its verification section matches the supplied evidence (browser suites honestly declared as not run). No dead code, no unused imports, no orphaned `H` methods; every handler is table-referenced and all route entries resolve.

## Non-blocking findings

1. **Minor (suggestion — doc nuance):** `docs/features/GH-193.md` (Behaviour section) and the manifest entry state behaviour is "unchanged" without qualification. Two previously crashing error paths now answer structurally: (a) POST `/api/sessions` with a non-continue action and unknown project — old: `known()` raised outside any `try` (old `do_POST`, sessions-limit block) → dropped connection; new: dispatcher envelope → 400 `invalid_request`; (b) GET `/` and GET `/api/health` handler bodies now run inside the dispatcher's exception handling (old: before the `try`) → structured 404/500 instead of a dropped connection. Both are strict improvements with no test impact; a one-line note in the feature doc would make the "unchanged" claim precise. Non-blocking.
2. **Minor (observation):** `bash scripts/verify.sh quick` ran before the final whitespace-only fix to `test_settings.py`; afterwards only ruff and the module's 56 tests were re-run. The fix is disclosed, is not manifest-covered, and the narrow-verification rule in AGENTS.md covers it. Non-blocking.

**Verdict basis:** complete relevant change set inspected (including both untracked files), all required criteria supported by supplied green results plus full static verification of behaviour preservation and security ordering; no Critical, High, or Medium findings remain.

Verdict: PASS
