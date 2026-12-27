# Independent Review — GH-420 (round 1)

Reviewer: independent code reviewer (read-only)
Scope: working tree of `vibe-GH-420-1m4t9koy` (branch `feature/m0p/gh-420`, start commit `e47f088`) compared against the sibling start-state copy `vibe-GH-420-1m4t9koy-baseline`; no shell or `git diff` is available in this session, so all comparisons were done by reading both file versions.

## Summary

The change set implements the ticket's substance: the OpenCode step now separates *key stored* (`connected`), *provider reachable* (`check`/`reachable`, `access.reachable`) and *this model really works* (`check`, `provider_reachable`, `verified`), surfaces the last check reason (including `subscription_expired` → *Mitgliedschaft abgelaufen*), supports a consented per-row mini request with an optional `model`, and persists check records with 0600 mode and redacted error text. `usable` and the GH-373 gating logic are unchanged, and the existing tests were extended rather than weakened. One Medium UI defect remains: negative check states reuse the green success styling.

Finding counts: **Critical 0 · High 0 · Medium 1 · Minor 3**

## Findings

### Required fix

**Medium — Negative check states are rendered in the green success colour (`bin/web/nova-setup.js:1702-1704`, `bin/web/nova.css:3002-3007`)**
- **Evidence:** `openCodeProviderCheckBadge()` builds `class: 'nv-opencode-provider-badge nv-opencode-provider-check'` with `data-result: ok|failed|unchecked`. The only CSS rule for that class is `.nv-opencode-provider-badge { color: var(--nv-ok-text); ... }` (green, `#3f7d54`/`#79b591`). There is no rule for `[data-result]` or `.nv-opencode-provider-check` anywhere in the repository. Consequently *Nicht erreichbar* and *Nicht geprüft* appear in the same green as *Verbunden*. The same applies in `openCodeSetupSection()` (line 2186) and the provider cards. The model status span (`bin/web/nova-setup.js:2331-2333`) has no styling at all, so *Mitgliedschaft abgelaufen* is not visually distinguished from *Modell geprüft* either.
- **Consequence:** This is exactly the failure mode the ticket targets ("grüne Flags dürfen kein falsches Sicherheitsgefühl erzeugen"): a failed provider check is displayed as a green badge. The existing key-check states in the same panel do it correctly (`bin/web/nova.css:2893-2909`: rejected red, unchecked/pending muted), so the new check states are inconsistent with the established pattern.
- **Recommended correction:** Style by `data-result` (ok = green, failed = error colour, unchecked = muted) or use neutral classes for the new spans, and add `bin/web/nova.css` to the change set and manifest if the CSS is touched. The text and `data-result` contracts already pinned by `ProviderModelCheckUITest` need not change.

### Optional suggestions (non-blocking)

- **Minor — Stale check records win over a fresh key check (`src/vibe/vibe_setup_opencode.py:974-999`, `:1451`, `:1489`):** `add_key`/`select_key` only reset `key_check.json`; an existing `provider_check.json`/`model_check.json` entry survives. Because an explicit provider record takes precedence over the mapped key-check result, replacing an expired key can keep showing *Nicht erreichbar* even after the automatic key check returned `ok`. Consider clearing the affected provider/model records on key change or preferring the newer record by `checked_at`.
- **Minor — `access.reachable` includes non-connected providers (`src/vibe/vibe_setup_opencode.py:1022`):** `any(row["reachable"] for row in rows)` can be true from a stale `ok` record of a provider that is no longer connected; the access point can then be green even though a connected provider is unchecked (the hint still fires). Restricting the aggregate to connected rows would make the signal stricter.
- **Minor — Provider check reason is never rendered (`bin/web/nova-setup.js:1697-1705`):** the badge shows only the generic state, and the model table is collapsed by default (`opencodeModelsOpen = false`, line 918), so *Mitgliedschaft abgelaufen* is visible only after expanding *Modelle (optional)*. Showing the reason (or a tooltip) on the provider badge would make the last error visible in the default view.

## What was checked

- **Ticket fulfilment:** three states are exposed and rendered separately; `reachable`/`verified` are true only for an actual `ok` record; `usable` remains the eligibility flag; a failed subscription check keeps *Nutzbar* but shows *Mitgliedschaft abgelaufen*; a connected provider without a record is not reachable and produces `provider_unchecked`.
- **Backend contract:** `_read_check_map`/`_write_check_map` tolerate missing/defective/wrong-schema files, skip invalid results, merge foreign entries, and write via `vibe_keys._write_private_json` (atomic, 0600, parent 0700). Error text is stored via `_short()` (redaction + 400-char cap).
- **GH-373 interplay:** the vault-provider gating (`connected.discard` on non-`ok`), `access.check` payload and key-check notice are unchanged; `pending` maps to no provider verdict, `rejected` → `failed`, `unchecked` → `unchecked`, `ok` → `ok`.
- **Write semantics:** `test_request` always writes a model record and writes a provider record only for `ok`/`auth_error`/`subscription_expired`; model-side failures leave the provider file untouched. Unknown explicit model IDs answer 400 `model_unknown` before any run or write.
- **Classification order:** `subscription has ended` is recognised case-insensitively before the generic auth matching; all reasons have messages in `TEST_MESSAGES` and in the DE/EN UI tables.
- **Frontend:** selectors and texts match the pinned browser expectations (`data-nv-opencode-provider-check`, `data-nv-opencode-provider-unchecked-hint`, `data-nv-opencode-model-check-status`, `data-nv-opencode-model-check`, consent for `openCodeTestModel`, provider and price warning for the checked row, global test request without `model`). Both i18n tables contain the new strings with identical placeholders.
- **Regression surface:** all pre-existing test methods still exist (unit 87 → 102, i18n 18 → 21, browser +7 new cases); sampled existing bodies (`OpencodeFixture`, module helpers, `KeyCheckGatingTest`, `ActionTest.test_request*`, `KeyCheckAfterSaveUITest`) are unchanged except for additive GH-420 assertions. Baseline comparisons of `_access_view`/`_models_view` show the previous logic preserved with additive fields.
- **Docs and manifest:** `docs/features/GH-420.md`, `README.md`, `ui-shell.md` and `known-issues.md` are consistent with the implementation; the manifest contains 141 file entries including both changed program files with updated byte counts and SHA-256, plus the GH-420 work-package entry.

## Verification and limitations

- I could not execute tests or `python3 scripts/check-import-manifest.py` in this session (no shell tool is available); all test results are the orchestrator-supplied observations (`verify.sh quick` exit 0, 102/21/7/11 tests green). I independently verified the manifest structurally (141 entries, both changed files present, hashes recorded) but not the hash values.
- No files were modified, added, or committed by this review.

Verdict: CHANGES REQUIRED
