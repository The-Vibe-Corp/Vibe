# GH-373 — Independent review, round 1

Ticket: TICKET-GH-373.json — "Anbieter-Schlüssel wird ungeprüft als „Connected“ gezeigt" (bug, P1)
Branch: `feature/m0p/gh-373` · Start commit: `469b1140d73c98544eac5a5c256423c203223a40`
Worktree: `/home/nutzer/vibe-workspace/_logs/worktrees/vibe-GH-373-ahx23lai`

## Scope

- Reviewed the complete 13-file change set (12 modified files + new `docs/features/GH-373.md`) by reading the final files and comparing the five changed program files and the living doc against `<worktree>-baseline`.
- **Session limit:** no shell/git tool is available to me, so I could not produce a `git diff`, run tests, or recompute manifest hashes. Everything below is a static review; the `quick`/unit/browser results are supplied evidence from the tester/coordinator, not my own runs.

## Findings

### Blocker

None.

### Major

None. Two risks would be "major" only if they turn out to be reachable in the normal single-tab flow; both are listed under minor with their mitigations, because I could not demonstrate them.

### Minor

1. **Multi-client race on the shared key check.** The "exactly once per pending state" guard is per browser tab (`bin/web/nova-setup.js:966-969, 2636-2671`), while `_action_check_key` performs unsynchronized `sync → run → reset` on shared state (`src/vibe/vibe_setup_opencode.py:1417-1458`). Two tabs/clients can interleave: one `sync_reset` (`src/vibe/vibe_keys.py:814-845`) can remove the credential while the other run is in flight (false `rejected`), and a late-finishing check can overwrite a newer `pending` record. There is no server-side lock (none in `vibe_keys.sync`/`sync_reset`, `src/vibe/vibe_keys.py:772-845`). Recoverable by re-saving; single-tab flow is protected.
2. **Credential hygiene around the check.** `sync` overwrites `auth.json[provider]` (`src/vibe/vibe_keys.py:800-804`) and `sync_reset` pops it plus the session file (`:830-838`). A pre-existing legacy `auth.json` entry for that provider is therefore removed after every check, even a successful one. On OpenCode 2.x the real credential lives in `opencode.db` (`docs/features/GH-290.md:53-64`), which limits the impact, but the legacy file entry is not restored. Additionally, a sync that wrote the file and then failed returns `unchecked` without cleanup (`src/vibe/vibe_setup_opencode.py:1417-1441`), and reset errors are silently swallowed (`:1454-1458`).
3. **Real-key authentication path unproven.** `check_key` syncs only `auth.json` (`vibe_keys.sync` without server URL/password, default at `src/vibe/vibe_setup_opencode.py:426-430`), while the project documents that writing `auth.json` alone does not register a provider in OpenCode 2.x (`docs/features/GH-290.md:53-64`). All check tests use a fake `run` that ignores credentials. If a real `opencode run` does not see the synced key, `_classify_test` would store `rejected` for a valid key. This is a residual risk, not demonstrated, and it extends the known limitation at `docs/features/GH-373.md:65-68`.
4. **`_classify_test` substring matching.** Any output containing `auth` (e.g. "author", "authority") is classified as an auth rejection before the network checks (`src/vibe/vibe_setup_opencode.py:1292-1322`), so an offline/inconclusive error with such wording would be stored as `rejected` instead of `unchecked`. Tests use clean messages only (`tests/unit/test_setup_opencode.py:1776-1784`).
5. **Stale/corrupt record semantics.** A record is matched only by name+provider (`src/vibe/vibe_setup_opencode.py:451-472, 728-733`), so a key replaced externally under the same name inherits an old `ok`; a corrupt/unreadable record returns `None` and falls back to "connected". The no-record legacy fallback is deliberate and tested (`tests/unit/test_setup_opencode.py:2038-2044`) but is fail-open by design.
6. **Docs: legacy case imprecise (known finding 1).** `docs/features/current/ui-shell.md:88-89` says "the vault provider counts as connected only for `ok`", which is wrong when there is no record or the record belongs to another key; `docs/features/GH-373.md:44` only implies it ("ok or no record keeps the existing OpenCode letter mapping"). Does not block, but should be corrected in both docs.
7. **Docs: broken link.** `docs/features/GH-373.md:72` links `../current/ui-shell.md`, which resolves to `docs/current/ui-shell.md`; the convention is `current/ui-shell.md` (e.g. `docs/features/GH-339.md:133`).
8. **Docs: stored result list incomplete.** `docs/features/GH-373.md:27-31` and `docs/features/current/ui-shell.md:88` list `ok`/`rejected`/`unchecked` but omit `pending`, which is also persisted (`src/vibe/vibe_setup_opencode.py:61, 1164-1166, 1220-1223`).
9. **Module docstring outdated.** `src/vibe/vibe_setup_opencode.py:5-7` still states the module makes no model call except `test_request`; `check_key` now runs `opencode run` (`:1443-1446`). The injectable-deps list (`:17-25`) also omits `key_sync`/`key_sync_reset`.
10. **Setup step state not refreshed after the check.** `refreshAfterKeyCheck` reloads the OpenCode panel and guides (`bin/web/nova-setup.js:2708-2723`) but not the setup steps; `syncOnce()` is only called from `openCodePost` (`:2758`), so the tab/progress can stay in D while the panel already shows F until the next sync.
11. **Private helper and unguarded pending write.** `_write_key_check` uses `vibe_keys._write_private_json` (`src/vibe/vibe_setup_opencode.py:477`); an `OSError` there after a successful vault save turns a 200 into a 500 (`:1164-1166`).
12. **Automatic model request with hard-coded consent.** The client always sends `consent: true` (`bin/web/nova-setup.js:2684, 2821-2822, 2843-2844`) and the check may pick a paid model first (`src/vibe/vibe_setup_opencode.py:1381-1384`), unlike the existing `test_request`, which shows a consent dialog (`bin/web/nova-setup.js:2299-2302, 2417-2421`). The ticket mandates an automatic check, so this is a product decision, but a notice (or preferring a free model) would be safer.
13. **Delivery record lacks observed results.** `docs/features/GH-373.md` maps criteria to test classes but does not record the observed runs (quick exit 0, 156 unit tests, RED proof, browser counts) that other records keep (cf. `docs/features/GH-369.md:65-109`). The quoted RED evidence (`FAILED (failures=3)`, `400 unknown_action: check_key`) demonstrates the missing action only; the gating/guide/UI red runs are not shown.

### Nit

1. Duplication an optional janitor pass could remove: the `opencode run` argv is built twice (`src/vibe/vibe_setup_opencode.py:1341` and `:1443`), and the pending-write block repeats (`:1164-1166` and `:1220-1223`). Also the `sync_result` tuple normalization (`:1421-1429`).
2. Test helper `_call_with_key_check` (`tests/unit/test_guides.py:844-873`) discovers the parameter by introspection and catches `TypeError/AttributeError/ValueError/KeyError` raised inside the function, which can mask real errors; the speculative dependency names (`tests/unit/test_setup_opencode.py:49-63`) weaken the contract (partly compensated by patching the real `vibe_keys.sync`).
3. Browser precision: the loop guard is only waited out in the DE subtest (`tests/browser/test_guides_ui.py:849-857`), and the "nicht geprüft" match also matches the guide remaining line (`tests/browser/test_setup_ui.py:2717-2720`), so it does not pin the surface.

## Acceptance criteria

- **AC1 – a rejected key is not "Connected": met.** Gating in `_access_view` (`src/vibe/vibe_setup_opencode.py:722-737`), status/notice in the UI (`bin/web/nova-setup.js:1553-1601`), guide precedence (`src/vibe/vibe_guides.py:490-507`). Covered by `KeyCheckGatingTest` (`tests/unit/test_setup_opencode.py:1956-2087`), HTTP tests (`tests/unit/test_setup_opencode_api.py:420-450`) and browser tests (`tests/browser/test_setup_ui.py:2651-2693`). Legacy keys without a record still bypass this (deliberate, see finding 5).
- **AC2 – offline shows "not checked": met.** Inconclusive results are stored as `unchecked` (`src/vibe/vibe_setup_opencode.py:1408-1415, 1430-1441, 1468-1471`), the UI shows *Nicht geprüft*/*Not checked* (`bin/web/nova-setup.js:1566-1570, 1595-1598`), the guide stays `open`/`provider_key_unchecked`. Covered by unit (`tests/unit/test_setup_opencode.py:1768-1817`), HTTP (`tests/unit/test_setup_opencode_api.py:452-478`) and browser tests (`tests/browser/test_setup_ui.py:2695-2730`).
- **AC3 – a valid key shows "Connected" after the check: met in the covered path.** `ok` is the only result that keeps the vault provider connected (`src/vibe/vibe_setup_opencode.py:734`); the UI shows the connected badge and the guide `done` (`bin/web/nova-setup.js:1592, 2618-2637`). Covered by `tests/unit/test_setup_opencode.py:2028-2036`, `tests/unit/test_setup_opencode_api.py:343-397`, `tests/browser/test_setup_ui.py:2609-2649`. Residual limitation: it requires a usable model for the provider (`no_model` → `unchecked`) and the real-provider path is unproven (finding 3).

## Evidence

- **Own checks (read-only):** all changed files read in the final worktree; the five changed program files and `docs/features/current/ui-shell.md` compared against the baseline copies; `docs/import-manifest.json` inspected (GH-373 work-package entry at lines 2-22 lists all 13 files; the five program files appear in `files` with changed byte counts vs. baseline: `nova-setup.js` 257091→266059, `nova.css` 142130→142739, `vibe_setup_opencode.py` 46411→55228, `vibe_web.py` 193573→193890, `vibe_guides.py` 21013→21819). I could not recompute the SHA-256 values.
- **Supplied evidence (not my own runs):** `bash scripts/verify.sh quick` exit 0 ("137 Dateien stimmen…", 231 Python/8 Bash/13 JSON syntax OK, no secrets); 156 unit tests OK for the three modules; RED proof against the scratch baseline (`FAILED (failures=3)`, `400 unknown_action: check_key`); browser guides (2) and setup (4) cases OK after tester correction.
- **Janitor:** an optional pass could extract the duplicated argv/pending helpers and tighten the test helper; not required for handoff.

Verdict: PASS
