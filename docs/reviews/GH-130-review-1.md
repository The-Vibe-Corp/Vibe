## Independent Review — GH-130 (work package `vibe-GH-130-BnuqkJ`, branch `feature/m0p/gh-130`, start `7c7997d`)

### Summary

I performed a read-only review of the complete GH-130 change set (`bin/vibe`, `bin/vibe_models.py`, `bin/vibe-web.py`, `bin/web/nova-settings.js`, `bin/web/i18n.js`, tests, docs, `docs/import-manifest.json`, delivery record) against the ticket and `SPEC.md` ("Models and providers", "Model table", "Security and data integrity", "Architecture goals").

Finding counts by severity: **0 Critical, 1 Medium, 2 Minor**.

### Acceptance criteria status

1. **Refresh on startup / once per day / refresh button** — **Supported**. Scheduler wired in the web `__main__` block (`bin/vibe-web.py:2906`), `models_refresh_if_due()` (max age 86400 s, malformed/missing stand → refresh) at `bin/vibe:4123-4136`, immediate startup refresh in `bin/vibe:4138-4164`. Tests: `tests/unit/test_settings.py:1548-1633`. Startup wiring is not import-time (verified in `__main__`).
2. **Old data discarded and replaced after successful refresh** — **Supported** (`bin/vibe:4041-4107` always rebuilds and atomically rewrites the cache when models were retrieved; cache write goes through atomic `vibe_storage.write_text`/`os.replace`).
3. **All available models and providers from harness included** — **Partially supported**. Harness model list fully used; provider collection unions harness reply entries with model-ID prefixes (`bin/vibe:3963-3976`). However `vibe_harness.list_models()` never emits a `providers` key (`bin/vibe_harness.py:423-456`), so providers effectively come from ID prefixes only — NOT VERIFIED for provider groups without model-ID prefixes.
4. **Populate fields instead of "Unknown"** — **Supported** (`vibe_models.load_models_dev`/`match_models_dev`/`_models_dev_detail`, merge in `bin/vibe:3978-4013`); no invented IDs/capabilities (unique-provider fallback only).
5. **Persist locally** — **Supported** (atomic cache write to `<state>/models-cache.json`, read back by `models_state()`/`models_list()`).
6. **Removed/new models behavior** — **Supported** (refresh rebuilds from harness list; removal/addition covered by tests, e.g. `tests/unit/test_settings.py:1441-1456`).
7. **Error aggregation into ONE notification, preserve valid data, safe retry** — **Partially supported**. Aggregation (`errors` list + single German summary joined with `" | "`), retry safety (failed refresh keeps old cache when no models; retry succeeds) and one-toast frontend behavior are implemented and tested. **Preservation on partial failure is not met** (see Medium finding).

### Findings

**Required fix (Medium):**
- **Partial-refresh data loss / failure-preservation gap** — `bin/vibe:4041-4107` (`models_refresh`), concretely the rebuild + cache write at `bin/vibe:4090-4099`.
  - Evidence: On a refresh where the harness succeeds but models.dev fails, `models_refresh()` recomputes `info` via `vibe_models.enrich(models_info()…)` (shipped catalog) and merges the (absent) models.dev details, then overwrites the cache. The previous cache contents are never consulted in the refresh path (`bin/vibe:3907-3931`, only used by `models_list`/`models_state`/`models_refresh_if_due`). Consequently, previously persisted enriched details (prices, context, source/date) are discarded when the run partially fails, even though the ticket requires: "Preserve as much valid data as possible; do not discard successfully retrieved data solely because another part of the refresh failed" and the docs promise partial-failure persistence of valid data.
  - Consequence: during a transient models.dev outage (harness OK), a successful-harness/partial-failure refresh wipes previously retrieved detail data and marks those models incomplete/unknown until the next successful refresh.
  - Recommended correction: when the models.dev step fails but harness data succeeded, seed the new cache `info` from the previous cache entries for still-live model IDs before applying fresh models.dev details / marking incompleteness.

**Optional suggestions (Minor):**
- `bin/vibe_models.py:617-619` (`_models_dev_price`): hardcoded `"waehrung": "USD"` and `"einheit": "1 Mio. Tokens"` rather than sourcing currency/unit from the provider payload; values are presented as facts. Suggest sourcing or marking unknown when absent.
- `bin/vibe:4138-4164` + `bin/vibe-web.py:2906-2908`: scheduler-triggered startup/daily refresh failures are not surfaced through any user-facing notification (default `on_tick=None` discards results); only manual refresh errors produce the aggregated toast.

### Verification evidence and limits

- Supplied/observed check output accepted as given: red phase (29 new failures), green phase (`Ran 29 tests … OK`), unit suites OK, browser suites OK, `check-import-manifest.py` OK, `verify.sh quick`/`package` exit 0, `verify.sh full` exit 7 with pre-existing failures (control run at `7c7997d` matched, including stable signatures; `test_private_server` documented pre-existing flaky).
- **Important limit**: this independent reviewer session had no working shell tool (permission denied), so I could not re-run any checks or the Git diff myself; verification is based on full code inspection and the supplied check output, not on independent execution.

### Verdict

Verdict: CHANGES REQUIRED
