# Independent review — GH-416

**Ticket:** GH-416 (bug, medium) — confusing "unknown project type" message for `generic` in the project settings
**Package worktree:** `/home/nutzer/vibe-workspace/_logs/worktrees/vibe-GH-416-uml5p2x1` (branch `feature/m0p/gh-416`)
**Start state:** `28e6d81`
**Comparison basis:** the worktree files versus the same files in the ephemeral start-state copy `...-baseline`, plus grep across the worktree. The integration checkout `/home/nutzer/projects/vibe` was not inspected.

## Scope and method

Reviewed all files of the change set: `bin/web/nova-project-verify.js`, `tests/browser/test_verify_scripts_ui.py`, `tests/unit/test_i18n_coverage.py`, `docs/features/GH-416.md`, `docs/features/current/verification.md`, `docs/features/README.md`, `docs/import-manifest.json`. `TICKET-GH-416.json` is runtime state and was excluded. I read both versions of each file and compared them section by section, checked the `detect()` semantics and the service fallback, and grepped for orphaned keys. I did not execute any test or gate.

## Check table

| Check | Result | Evidence |
|---|---|---|
| C1 wording, `{{type}}`, EN/DE, no orphan key | PASS | `bin/web/nova-project-verify.js:340-341` uses the exact ticket sentence with `{type: detected}`; `en` at `:424-425` ("For type {{type}} there is no check template – please enter commands manually."), `de` identity at `:494-495`. The old key exists nowhere in production code (grep: only test assertions and docs). No English text in the `de` block, no German text in the `en` value. |
| C2 link adjacent, same handler, alert unchanged | PASS | Button is a sibling right after the span in the same container: `nova-project-verify.js:342-344` (same `on: {click: nvpVerifyGoto}` as the alert button at `:357-358`), container `:352-353`. Alert box `:354-359` is byte-for-byte the same text/logic as baseline `:344-349`. Test checks real DOM adjacency via `previousSibling`: `tests/browser/test_verify_scripts_ui.py:397-419`, and the alert box at `:421-440`. |
| C3 detected type unchanged; detect semantics; error fallback | PASS | `detect()` ignores `TYPE=generic`/`rebuild` and returns `generic`/`unknown` without markers (`src/vibe/vibe_verify_scripts.py:204-227`); the detected-type branch is unchanged (`nova-project-verify.js:346-351`, no button). Error fallback (`src/vibe/vibe_services.py:253-262`) yields `detected_type: ""`/`source: "unknown"`, so the row now names `generic` (`nova-project-verify.js:335`); still readable because the error text is rendered below (`:368`) — see M2. |
| C4 test quality | PASS | Only insertions: browser file grows 330→507 lines, the two new cases are `test_verify_scripts_ui.py:328-452` and `:454-503`; unit test `test_i18n_coverage.py:478-514`; all pre-existing content (lines 1-327 / 1-477) is identical to the baseline, no assertion weakened or removed. Cases are organised by feature in the existing files, derive from the ticket (type named, template/manual wording, adjacency, handler effect, alert intact, no button for a detected type, i18n key replacement) and are not redundant. Red run evidence shows the intended causes (old key still in `en`, missing container/old visible text). |
| C5 documentation | PASS | `docs/features/GH-416.md:1-52` is English, proportional, links correctly to `current/verification.md`; no work history. Living doc updated at `docs/features/current/verification.md:53-61`; index entry `docs/features/README.md:151`. Manifest: new `aenderungen` entry `docs/import-manifest.json:3-16` lists all seven changed files with a factual reason; the file entry `:3862-3866` changes only `bytes` (24409→24958) and `sha256`, neighbouring entries and all top-level fields are untouched (`scopes` at `:4420-4433`). The hash itself was not recomputed by me (see Limitations). |
| C6 scope drift, secrets, conventions | PASS | No unrelated file, no CSS change (`bin/web/nova.css` untouched; `.nv-row` already provides flex/wrap/gap at `nova.css:545`), no gate or baseline change, no placeholder/secret beyond the intended `{{type}}` i18n placeholder. Node building via `el()` only (no `innerHTML` in the file), German source texts as keys. |
| C7 orchestrator decisions | PASS | The type row is intentionally independent of the warning flag (`nova-project-verify.js:337` branches only on `detected_source`), the alert keeps its own button. `test_verification_section_edits_and_clears_the_warning` only waits for the alert to disappear (`test_verify_scripts_ui.py:59-62`) and makes no claim about the type row, so it creates no inconsistent UI state. The row stays factually true for `generic` ("no template"), but the imperative becomes stale after commands are saved — see M1. Not a blocker: the ticket asks for wording plus adjacent link, not for hiding the row. |
| Open point: editor hint | PASS (follow-up) | `nova-project-verify.js:136-137` still says "Unbekannter Projekttyp: Es gibt keinen Vorschlag…". It is a different message in a different view, was not quoted by the ticket, and was explicitly outside the implementation contract. Correctly separated follow-up, not a GH-416 blocker (see M3). |

## Findings

### Critical / serious
None.

### Minor suggestions
- **M1 (C7) — stale imperative in the type row.** After all check commands are saved, the package warning disappears but the row keeps saying "bitte Befehle manuell eintragen" (`nova-project-verify.js:337-341`). Acceptable under the orchestrator's decision, but a wording that stays true once commands exist (e.g. "Für den Typ {{type}} gibt es keine Prüf-Vorlage; Befehle werden manuell gepflegt.") would age better.
- **M2 (C3) — error fallback names `generic`.** When `verify_scripts.view()` fails, `detected_type` is empty (`vibe_services.py:254`) and the frontend default turns that into "Für den Typ generic …" (`nova-project-verify.js:335`). The actual error follows right below, so it stays readable, but the row asserts a type that was never detected.
- **M3 (open point) — editor hint.** Recommend a follow-up ticket to align the editor's "Unbekannter Projekttyp…" hint (`nova-project-verify.js:136-137`) with the new wording, since the PO's path leads into that editor.
- **M4 (C5, optional) — doc consistency.** `docs/features/current/verification.md`'s records list (`:83-94`) does not link GH-416, and `docs/features/GH-416.md:41` defers the `verify.sh quick` run to the tester although the quick run was already green; both are stylistic, consistent with existing practice.

## Limitations

- I executed no tests, gates, or shell commands. This runtime has no filesystem or process access (a `file://` fetch is rejected), so I could not run `git diff`/`git status`, could not hash files, and could not enumerate uncommitted files. I relied on the supplied `git status`/numstat evidence for the completeness of the change set.
- Consequently, the manifest `bytes`/`sha256` for `bin/web/nova-project-verify.js` were **not** recomputed by me; I verified only structural consistency (+549 bytes over baseline, unchanged neighbour entries, single declaration) and adopt the supplied `check-import-manifest.py` OK result as evidence.
- The red/green test runs and the `verify.sh quick` result are taken from the supplied evidence; I checked the test code and the production code they exercise, not the runs themselves.
- My baseline comparison is a manual read of both file versions, not a tool-generated diff.

Verdict: PASS
