# Code-Janitor report GH-412

**Worktree:** `vibe-GH-412-enm0hbfo`, branch `feature/m0p/gh-412`, basis/HEAD `28e6d81` (changes uncommitted).
**Scope:** all 14 modified files plus new `docs/features/GH-412.md`, read in context; the baseline copy `…-baseline` was compared read-only. The janitor mandate was read-only: no file was changed; findings and recommendations were returned to the orchestrator.
**Verdict of the run:** the change set is qualitatively clean; no demonstrated behavioral defect, no dead helpers/entries introduced by GH-412 in the provable sense. Four low, partly pre-existing findings (CJ-01…04) and three verification gaps (VG-01…03) were handed to the orchestrator.

## Findings (all low, non-blocking)

**CJ-01 — Documentation filed under the wrong section** · `docs/features/README.md:171`
The GH-412 index entry sits under *Security, permissions, and sandbox* although it is a UI-language change; it belongs under *Dashboard UI shell* next to `AP21.md`. Smallest action: move one line (coordinator documentation).

**CJ-02 — Installer help describes `--lang` incompletely** · `scripts/setup-vibe.py:424,668` (usage `:2304`)
`help_lang` only says "Ausgabesprache"/"output language". Since GH-412 `--lang` also sets the dashboard language in `ui.json`. Smallest action: extend both language strings with the dashboard reference (no test pins the wording), then refresh the manifest entry for `setup-vibe.py`.

**CJ-03 — Repeated `language == "en"` comparison instead of a local `en` variable** · `src/vibe/vibe_web.py:1423,1436,1448` and `:2808,2820,2828,2833`
A matching *existing* pattern is the local `en = ui_language(...) == "en"` variable in `src/vibe/vibe_packages.py:847,1195`; no additional helper exists or is needed. The repeated comparison also matches pre-existing style (`vibe_web.py:3281`, `vibe_runner.py:1972-1989`), so the concrete maintenance disadvantage is small. Optional smallest action: introduce a local `en` variable in `_sessions_set`/`_post_teams`. **No fix required.**

**CJ-04 — Duplicated key `"Bereit"`** · `bin/web/i18n-de-2.js:470,621` and `bin/web/i18n-en-2.js:376,518`
Confirmed, **pre-existing** (the baseline contains two occurrences in both files with identical values). In a JS object literal the second occurrence silently wins. Smallest action: remove one occurrence each and refresh the manifest. Optional. — Orchestrator decision: **out of package scope** (pre-existing, unrelated to GH-412, identical values, zero behavioral difference).

## Checked and explicitly found not to need correction

- **Backend trees (`vibe_web.py`):** localized messages in `_sessions_set`, `_post_teams`, `_post_ticket`, `_post_run` are correct at the web boundary; `vibe_agent_missing` keeps its stable code and the German CLI detection stays untouched. `ui_language()` (`vibe_packages.py:118-132`) catches config/IO errors internally, so no concrete exception path motivates moving the `_post_ticket` resolution (documented scope boundary, not flagged; same for chained toasts).
- **Key/vars propagation (JS):** the boxed `tr()` mark is adopted in `toast()`; `bt()` exact hits also deliver boxed strings; the `vars` round-trip through JSON is safe for scalar `{{…}}` values; an explicit `key` in `toast` options has defined precedence semantics (currently no caller — grep-proven, kept alive by the boxed path, not a dead helper). `readNotifications`↔`persistNotification` are symmetric; dismiss/clear preserve `key`/`vars`.
- **`nova-output` Continue button:** stale-mark deletion is correct; `langHandler` follows exactly the `keyHandler` pattern including cleanup in both render paths — no leak/double listener.
- **`setup-vibe.py`:** the `vibe_ui_config` import is safe; the write block lies after the dry-run return and after the harness save; `load`→`save` preserves all known fields via `validate()`; errors only warn; the resolved language is always valid.
- **i18n blocks:** exactly **101** new `de` keys (= the baseline en−de set, no deletions, no value changes to existing keys); merged dictionaries: en = de = 1176 unique keys, set-identical; entry form consistent throughout. **No entries/helpers orphaned by GH-412:** `NEWS_PHRASES` fragments (`gespeichert`, `gesetzt`, `Unbekannte Aktion`) stay alive through numerous other German backend messages; localized English texts pass `bt()` unchanged (test green).
- **Manifest/docs:** the `aenderungen` entry names exactly the 15 files; the statements in `ui-shell.md` and `GH-412.md` match the diff.
- **Lint:** ruff diagnostics of the changed Python files are count-identical to the baseline (0/0, 0/0, 83/83, 28/28, 2/2) — no newly introduced findings; the 113 hits are pre-existing patterns.

## Verification gaps

- **VG-01:** JS was not executed in the browser (regex simulations in the new tests; documented in GH-412.md). Closes with: the browser suite (run separately).
- **VG-02:** the new setup test does not directly cover the mixed case "ui.json without `language`, but with `password_hash`/`allowlist`" — it relies on the pre-existing `vibe_ui_config.save/validate` contract. Closes with a focused test if desired.
- **VG-03:** 21 of the 101 new central keys have no literal occurrence outside the dictionaries in src/bin/scripts/tests; their en counterparts existed in the baseline with the same status and the new parity test requires them. Non-use is therefore not proven (bt exact path, dynamic `tr(variable)` keys, tables) — no removal recommended.

## Checks executed (all read-only)

| Command | Purpose | Result |
|---|---|---|
| `git diff/status 28e6d81`, baseline comparison | scope/revision | 14+1 files |
| Python stdin scripts (dict parity, duplicates, literal corpus) | i18n analysis | findings as above |
| `ruff check --no-cache` (6 changed .py) + baseline count | lint comparison | exit 1 only pre-existing, counts identical |
| `python3 scripts/check-import-manifest.py` | manifest hashes recomputed independently | **OK, 141 files** |
| `python3 scripts/check-syntax.py` | syntax (Python/Bash/JSON) | **OK** |
| `node --input-type=module --check` (5 changed JS) | ES-module parse | all exit 0 |
| `PYTHONDONTWRITEBYTECODE=1 python3 -m unittest tests.unit.test_i18n_coverage` | central coverage | **9 OK** |
| `… unittest SessionLimitAndTeamMessagesLanguageTest PersistedNotificationLanguageTest ContinueButtonRetranslationTest` | backend/persistence/button behavior | **8 OK** |
| Not executed: `verify.sh quick`, `test_run_control`, `test_setup_vibe`, browser tests | — | covered by the documented tester runs in `docs/features/GH-412.md` (marked as foreign evidence) |

Verdict: PASS
