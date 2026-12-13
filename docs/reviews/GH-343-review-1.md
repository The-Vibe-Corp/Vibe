# Review Report — GH-343 (vibe assistant in onboarding), Round 1

**Scope reviewed:** Full change set in `/var/log/custom/vibe/worktrees/vibe-GH-343-gapljxdh` (branch `feature/korbat/gh-343`) against start commit `ad9a5a9`: 11 modified files (`bin/web/nova-demo.js`, `bin/web/nova-glossary.js`, `bin/web/nova.css`, `scripts/verify_engine.py`, `tests/browser/test_demo_ui.py`, `tests/browser/test_glossary_errors_ui.py`, `tests/unit/test_glossary_i18n.py`, `tests/unit/test_verify_script.py`, `docs/features/current/ui-shell.md`, `docs/handbuch.md`, `docs/import-manifest.json`) plus the new untracked `docs/features/GH-343.md`. `git status --short` shows nothing else — the declared change set is complete. All findings below are from my own file reads and git diffs; all test/check results are **supplied by the coordinator** (I am read-only and ran no tests).

## Satisfied criteria (shared evidence)

**"Shown and explained" in the guided tutorial — implemented as scoped.**
The sixth tour station (`bin/web/nova-demo.js:55-60`) on `#/settings` explains the floating chat, its function, the global vibe agent, and the visibility condition. "Shown" is genuine, not a mock: the preview (`nvDemoTourAssistantPreview`, `nova-demo.js:330-345`) reuses the real launcher's exact markup and classes (`nv-chat-launcher`, `nv-chat-launcher-icon` 💬, `nv-chat-launcher-text`, label `tr('Assistent')` — identical to `nova-chat.js:170-173`). "Explained" is layered: station text, the new glossary term `assistant` (`nova-glossary.js`, DE + EN definition/label), and the disabled-state tooltip `NV_DEMO_TOUR_ASSISTANT_LOCKED`. The documented scope decision (demo tour = the onboarding tutorial; `nova-chat.js` = the vibe assistant) matches the codebase reality (GH-295 tour, GH-278/323 chat with `vibe`-role gating).

**Disabled without agent, real open with agent.**
`nvDemoTourAssistantAvailable()` (`nova-demo.js:310-313`) reads `NV.chat.available()` (defined `nova-chat.js:1075`); the click handler re-guards, then calls `NV.chat.open()` (`nova-chat.js:1093` → `chatOpen(false)`, itself availability-guarded at `nova-chat.js:776`). The disabled state is re-derived on every reveal (`nova-demo.js:399-400`), which correctly handles the asynchronous availability boot (`nova-chat.js:1100`).

**No model/POST calls on open.**
`chatOpen(false)` only sets state and issues GET `/api/chat` (`chatLoad`, `nova-chat.js:477-488`) and GET `/api/questions` (`chatRefreshQuestions`, `nova-chat.js:624-630`). The with-agent browser test additionally asserts zero POSTs to `/api/chat` across the session (`tests/browser/test_demo_ui.py`, `test_tour_station_preview_opens_the_real_assistant`).

**Language handling, DE/EN, 390 px, no JS errors.**
All four new strings are registered in both `en` and `de` extend blocks (`nova-demo.js:597-607, 644-654`); `setAttrTx` translates the title/aria-label keys, both of which exist in the dictionaries. `vibe:langchange` rebuilds the tour and re-reveals the current station (`nova-demo.js:554-558`), so the preview label re-translates. `.nv-tour-assistant` (`nova.css`) keeps the pill inside the tour card; the 390×844 overflow test now walks all six stations in DE and EN with no-overflow assertions. Every new test ends with `assert_clean_page()` (pageerror listener). Station 6 readiness works via the existing settings-view check (`nvDemoStepReady`, `nova-demo.js:457`); `assert_station(6)` does assert preview visibility (line 350).

**Glossary consistency.**
The 16-term contract is updated coherently in `nova-glossary.js`, `test_glossary_i18n.py` (TERMS, DEFINITIONS, LABELS, docstrings), and `test_glossary_errors_ui.py` (16 labels, `assistant` added to the definition spot-checks). `NV.term(key)` renders `span[data-nv-term=key]` (`nova-widgets.js:1068`), matching the test selectors. No leftover "five stations"/"15 terms" references anywhere in the repo.

**Test quality — no weakened checks.**
The existing tour tests were strengthened, not relaxed: they now verify six stations, assert the next button is enabled before each click (so a truncated tour fails instead of silently skipping), and the prev-check follows the new station count. `setUp` clears stale `profiles.json`/`vibe-agent.md` so availability cannot leak between cases; the agent fixture uses the role mapping (`{"rollen": {"vibe-agent": "vibe"}}`), consistent with the project's roles-not-names rule. The no-agent test proves the disabled state end-to-end: tooltip text, no faked chat panel inside the station, `NV.chat.available()` false, a programmatic click leaving chat state and `hidden` untouched. The glossary contract change (15→16) is the legitimate contract extension, not a loosening.

**`verify_engine.py` marker fix — factually correct, adequately tested, justified.**
`src/vibe/vibe_sandbox.py:1258-1261` sets `VIBE_SANDBOX_ACTIVE=1` via `--setenv` for every sandboxed process, and `tests/unit/env_support.py:98-115` plus `docs/known-issues.md:33-46` document the nested-bwrap skip that depends on it. `prepare_environment()` unconditionally popped every `VIBE_*` key (`verify_engine.py:336`), so checks run inside the Vibe sandbox lost the marker and nested bwrap cases failed instead of skipping — a genuine pre-existing verification defect. The fix preserves only the inherited value (no fabrication when absent, `verify_engine.py:366-369`) and re-applies it after the `environment.update()` block so it is not clobbered. **Gate semantics are not altered:** all other instance paths (`VIBE`, `VIBE_UI_PORT`, `XDG_*`, …) remain stripped and freshly set; the skip still fires only when the caller truly runs sandboxed. `VerifySandboxMarkerTest` covers both directions (marker reaches the check; caller's `VIBE`/port do not) with a documented red-before/green-after. The file correctly appears in the manifest change note without a bytes/SHA-256 record (only historical AP7 change notes reference it; no hash-record entry — consistent). Properly documented in `GH-343.md` as an independent, localized defect.

**Docs and manifest.**
`ui-shell.md` gains a feature-organized "Demo project and guided tour" section dated today, including the no-model-call guarantee and ticket links; `handbuch.md` correctly updates five→six stations with an accurate description; `import-manifest.json` has a complete GH-343 note with updated bytes/SHA-256 for the three web files. Scope is proportionate — no unrelated changes anywhere in the diff.

## Full exit 7 assessment (non-blocking)

The confirmatory full run (supplied: exit 7, 3982 tests, 120/122 modules) failed only on `tests.unit.test_output_view_api` (GH-305 pagination flake: green in isolation, reproduces on the unchanged baseline copy, production file untouched by this package) and `tests.unit.test_ticket_feedback_processing` (OSError ENOTEMPTY during TemporaryDirectory cleanup under parallel load: green isolated and repeated, module untouched). Both are evidenced as load flakes absent from all GH-343 modules, documented with signatures in `GH-343.md`; no baseline entry was added (correct — baselining flaky unit tests would mask real regressions), and repeating `full` on unchanged inputs is prohibited by the project rules. This matches the accepted GH-322 precedent. Blocking would require evidence that does not exist to gather under the rules; every module containing GH-343 code or tests is green. **Acceptable for this package.**

## Minor suggestions (non-blocking)

1. **Suggestion — stale disabled preview while idling on station 6** (`nova-demo.js:315-345`): if the chat availability boot resolves while the user already sits on station 6, the preview stays disabled until the next prev/next reveal. Self-healing via navigation and acknowledged in the code comment; a tiny `NV.chat` change-notification hook could make it live, but that would expand the change surface for no criterion. Do not fix in this package.
2. **Suggestion — redundant `aria-disabled` alongside native `disabled`** (`nova-demo.js:318-327`): harmless duplication; the CSS and the test helper deliberately cover both, so leaving it is fine.

## Evidence notes

- Material gaps: none within my read-only scope. Manifest SHA-256 correctness was not independently recomputed (shell restricted to git); it rests on the supplied `verify.sh quick` exit 0 (134 manifest files validated), which is the configured check for exactly that.
- All test/check outcomes cited are supplied observations; they are detailed, internally consistent (counts, signatures, baseline reproductions), and I found no claim in `GH-343.md` contradicted by the code I read.

**Summary:** The change set fully implements the ticket under the documented scope decision, with real-feature evidence at every layer, strengthened tests, a correctly scoped and tested verification-engine repair, and coherent documentation. No Critical, High, or Medium findings remain; the two minor suggestions are optional.

Verdict: PASS
