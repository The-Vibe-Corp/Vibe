# Review Report — GH-335 (round 1)

**Change set reviewed:** uncommitted changes on `feature/korbat/gh-335` atop
`b662f20`, confirmed via `git status --short` and full `git diff`:
`bin/web/nova-setup.js` (+264 lines region), `bin/web/nova.css` (+34),
`docs/features/current/ui-shell.md` (+22), `docs/import-manifest.json`
(+19/−4), `tests/browser/test_setup_ui.py` (+404/−1, tester-owned), plus new
untracked `docs/features/GH-335.md` (read in full). Nothing else is untracked;
no unrelated changes are mixed in.

**Method:** I read the full diff and the relevant current/prior source
(nova-setup.js render/poll/selection/key paths, `vibe_setup_opencode.py` state
builder, `vibe_setup.py` step probe, `nova-core-base.js` `el`/`tr`, nova.css
tokens and media query, docs). I did not rerun any test suite; all test results
below marked "supplied" are taken from the task/feature doc.

## Criterion assessment (ticket's three problems)

**1 — No periodic refresh / no input loss: PASS (verified in code + supplied
tests).**
I verified in code: `loadOpenCode` now renders only when `changed`
(`!!opencodeError || openCodePayloadChanged(...)`), error transitions force
`changed=true`; the guide poll path (`runGuideCheck` → `renderCurrentGuideHost`
→ `refreshOpenCodeGuideCard`) replaces only `[data-nv-guide]`, with a full
`renderOpenCodePanel()` only when the card is absent while a guide applies —
which I traced to occur only at first mount before user input, since polling
stops whenever no card is mounted (`syncGuidePolling`). Provider selection
updates in place (`selectOpenCodeProvider` → `syncProviderSelection` +
`refreshOpenCodeSetupSection`); `providerSearchDraft`/`providerCustomDraft`/
`keyDraft` are restored on rebuild (`search.value`, `input.value`, key form),
the search filter is re-applied on rebuild (`applyFilter()` at build end), and
`openCodeProviderCards` no longer resets a third-party selection (removed reset
verified; the old reset-to-first-card actually made the old carry-over worse).
Null-guards prevent crashes when panel/opencode/card nodes are absent;
stale-token guards are in place on all entry points. I checked the server
payload (`vibe_setup_opencode.state()`) contains no volatile fields (no
timestamps, deterministic ordering), so the JSON-compare skip is sound; the
supplied browser tests additionally assert DOM-node identity across a real poll
in D and F, with a counter-probe that a real state change still reaches the
panel.

**2 — Provider setup guidance, multi-provider: PASS (verified in code +
supplied tests).**
`openCodeSetupSection` (nova-setup.js:1923-1961) renders in D/E/F:
provider-name heading, HTTPS-only doc link (`data-nv-opencode-setup-doc`,
`rel="noopener noreferrer"`), provider-specific or generic numbered first step
plus two key steps, OAuth/connected badges, the key form (single
`[data-nv-opencode-secret]` + `[data-nv-opencode-save-key]`), and the
multi-provider hint. `addOpenCodeKey` (2568-2593) posts `add_key` with
`openCodeChosenProvider()` — the same resolver the heading uses, so heading and
save target always match; save is refused when the vault is unavailable; the
secret is only posted, never rendered (vault view exposes masked values only).
Accumulation as separate entries plus "Existing keys" select is pre-existing
code, exercised by the supplied multi-provider browser test (asserts the POST
body provider, both entries in the vault and UI after reload). All
tester-contract attributes exist as queried by the new tests.

**3 — Prominent blocking vault gate: PASS (verified in code + supplied
tests).**
The old `openCodeVaultMissingNote` is fully removed (no references left;
`data-nv-opencode-vault-missing` is kept on the gate). `openCodeVaultGate`
(2037+) has `role="alert"` and is spliced at index 1 of the panel parts —
directly after the heading, before intro/harness/prerequisites/status and
before the state body (catalog/cards/setup), matching the code comment, the
docs, and the placement test's `compareDocumentPosition` assertions. Save stays
disabled via the pre-existing `!vault.available` disable in `openCodeKeyForm`
(unchanged function), and `create_vault_key` returns full state, so the gate
clears and saving enables in the same render.

**i18n/CSS/manifest/docs:** All 15 new strings are registered in both the EN and
DE maps with consistent `{{provider}}` placeholders; existing block-wide parity
tests enforce this (supplied green). CSS uses existing tokens (`--nv-warn-*`,
`--nv-radius-sm`, defined in both themes), `min-width: 0` +
`overflow-wrap: anywhere`, and the button rule sits inside the existing
`max-width: 639px` media query covering 390 px. The manifest entry matches the
GH-336 convention (test files are not listed there either) and updates
size/SHA-256 for exactly the two changed web assets; hash correctness is
supplied evidence (`check-import-manifest.py`, 135 files OK). `ui-shell.md` and
`GH-335.md` match the implementation, including the "cleared only after
successful save or when leaving the step" claim (keyDraft touched only at lines
1967/1968/2575/2587/4403).

**Tests:** additive only — the sole deletion in `tests/browser/test_setup_ui.py`
is the replaced one-line class docstring (404 insertions/1 deletion confirmed).
New cases assert observable behavior (same DOM node after a poll, typed values,
POST body provider, gate placement/role/disabled save), not implementation
details.

## Explicit decisions assessed (non-findings)

1. **Gate blocks key setup, not wizard navigation — defensible.** I verified
   `docs/OPENCODE.md:34-35` and `docs/handbuch.md:126` document OAuth-only
   access via OpenCode without a vault entry, and `vibe_setup.py:266-301` marks
   the step `done` on install alone. Blocking tabs would lock out that
   documented path; "block progress" is implemented exactly where the vault is
   required (key saving).
2. **Docs-link guidance without Vibe-performed OAuth — adequate.** Consistent
   with the product boundary ("Vibe führt keine OAuth-Anmeldungen durch"); the
   section names the provider in every step, links its account/key page, marks
   OAuth-connected providers, and stores the key in the vault.
3. **Draft carry-over on provider switch — Minor suggestion, see below.**

## Findings

- **Minor (suggestion, non-blocking)** — `bin/web/nova-setup.js:1824-1833`
  (`selectOpenCodeProvider` keeps `keyDraft`) and 2568-2593: a typed-but-unsaved
  key stays in the (masked) field when the user switches provider, so saving
  would store it under the newly shown provider. This is **pre-existing**
  behavior (the old full rebuild restored `keyDraft` the same way and hid the
  provider name entirely), documented in `GH-335.md` "Limitations", recoverable
  by re-saving, and requires a deliberate save click. Suggested (not required)
  improvement: clear `keyDraft` on user-initiated provider switches only —
  polls no longer rebuild the form, so this would not reintroduce the ticket's
  input-loss defect; the doc's stated rationale conflates the two cases. No
  other findings.

**Evidence gaps:** none material. Supplied runs (red-then-green browser cases,
39 browser tests, 83 unit tests, `quick` exit 0, `full` exit 0 with 4031 tests /
123 modules / no baseline exemption, manifest check, `node --check`) were not
rerun by me and are taken as supplied; the docs-only edits after `full`
(GH-335.md, manifest file list) do not touch verified code paths.

Verdict: PASS
