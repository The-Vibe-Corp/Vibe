# Review GH-339 — "Vibe agent in onboarding" (Round 1)

**Change set reviewed:** Worktree `/var/log/custom/vibe/worktrees/vibe-GH-339-ao1jfppf`, branch `feature/korbat/gh-339`, base `67758fb`. Inspected via `git status --short` and `git diff 67758fb`: 24 modified files plus 4 new files (`docs/features/GH-339.md`, `src/vibe/vibe_setup_vibe_agent.py`, `tests/unit/test_setup_vibe_agent.py`, `tests/browser/test_setup_vibe_agent_ui.py`) — matches the declared scope; no unrelated changes found. New files were read in full; changed regions of modified files were inspected via diffs and targeted reads of the surrounding code (`vibe_setup.py`, `vibe_agent_rules.py`, `vibe_agents.py`, `vibe_projects.py`, `vibe_guides.py`, `vibe_web.py`). Tool note: the file-read tool ignored line offsets for several large files, so long unchanged regions were covered by diff/grep instead; this did not leave a material evidence gap — all changed code was seen.

## Satisfied criteria (shared evidence)

- **AC1 — Mandatory step after provider connection; first agent created and set as default.** `vibe_setup.py:37` inserts `vibe_agent` between `opencode` and `security`; `_vibe_agent_probe` (`vibe_setup.py:304-331`) is read-only and reports `done`/`vibe_agent_ready` only when a global agent holds the `vibe` role **and** has a model. `vibe_setup_vibe_agent.create()` (`src/vibe/vibe_setup_vibe_agent.py:129-191`) writes the global agent and assigns the role via `agent_role_set(name, "vibe")`; the previous role holder keeps its file (verified by `test_a_new_agent_takes_over_the_single_vibe_role`). Role-based detection is consistent with the spec rule against hard-coded agent names.
- **AC2 — Model selection no longer required in the OpenCode step; optional list, collapsed by default.** `vibe_setup_opencode.state()` drops the former state E (`vibe_setup_opencode.py:790-798`); a connected provider yields F/`ready`. `nova-setup.js` wraps the model table in `openCodeModelSection` (toggle with `aria-expanded`, section `hidden` until opened); state F now also keeps provider explorer, key form and vault management (compensates capabilities that previously lived in the removed E state — reasonable, minimal). Browser tests assert collapsed-by-default, visible toggle, selectable rows, no "Wähle ein Modell" blocker.
- **AC3 — Order name → model → prompt; prompt available after model choice.** Panel renders name, model buttons (only usable models), then the prompt textarea, disabled until a model is chosen and prefilled from an editable template (`chooseVibeAgentModel`, `nova-setup.js`); browser test verifies DOM order, disabled→enabled transition, editability, and that creation stores the entered prompt. No model/network call (fake `opencode run` log asserted absent).
- **AC4 — Technical fields hidden and system-set.** Server fixes `mode: primary`, `perm: voll`, `task allow_all` (`vibe_setup_vibe_agent.py:170-177`); the UI renders no mode/permissions/task controls (browser test counts exactly 2 inputs and asserts zero technical selectors). F32 check: `task: allow` (policy "all") is explicitly not an F32 violation (F32.md decision 5 and Grenzen), and a `primary` agent cannot be invoked as a subagent anyway; `agent_role_set`'s invariant only rejects custom self-grants — no conflict.

## Correctness / security / compatibility

- Validation runs entirely before the first write (`invalid_name`, `model_missing`, `model_not_usable`, `invalid_model`, `name_exists`); `NAME_RE` is anchored (`vibe_projects.py:49`), so no path traversal; `agent_write(create=True)` re-guards existence (TOCTOU) and `agent_validate` runs before writing. Rejection tests assert zero files written and empty roles.
- GET is read-only and runs no model call (unit test asserts unchanged files and empty run log); `_send` sets `Cache-Control: no-store` (`vibe_web.py:1626`), supporting the "uncached" claim. Token requirement tested for GET and POST; no secrets in responses.
- Backwards compatibility: old five-step progress file loads with `vibe_agent` open and finish blocked (new test); `POST /api/setup` skip for `vibe_agent` works (new test); `select_model` action retained; remaining `E` references (`vibe_guides.py:400` in `("E","F")`) still work; `_selected_model_default` already derived from the vibe agent. No breakage found.

## Supplied test results (supplied, not re-run by me)

- `bash scripts/verify.sh full`: I verified the log `/dev/shm/.../gh339-full-2.log` contains `VERIFY_RESULT: mode=full tests=4005 failed_modules=0` and includes `tests.unit.test_setup_vibe_agent`, `test_setup`, `test_setup_opencode`. Focused unit (133 OK), browser (80 OK, one transient `RemoteDisconnected` passed on retry), screenshot (2 OK), quick/package (exit 0, 135 manifest files) were supplied by the orchestrator.
- Test integrity: no weakened assertions found. The E→F and five→six-step expectation changes are the ticketed behavior change, replaced with stronger checks (F with empty `model.selected`; six-tab order with `vibe_agent` at position 3). i18n parity is covered by the generic parity tests plus the new bilingual test. Red-run evidence documented in `GH-339.md`.
- Documentation: `GH-339.md`, `ui-shell.md`, `handbuch.md`, `INSTALLATION.md`, `OPENCODE.md`, `baseline.md` and the manifest (entry + refreshed sizes/SHA-256; `PACKAGE_FILES` in `scripts/setup-vibe.py`, `test_install_lifecycle.py`, `test_setup_vibe.py`) are accurate and consistent; both regenerated screenshots show the six-tab rail (visually confirmed).

## Blockers

None.

## Suggestions (optional, non-blocking)

1. **Minor** — `bin/web/nova-setup.js:1-2`: the header comment still says "fünf Schritte"; the assistant now has six. Update the comment for future readers.
2. **Minor** — `bin/web/nova-setup.js:2058-2070`: the `overall === 'E'` panel branch is now unreachable (server no longer emits E). Harmless dead code; can be removed or kept deliberately for protocol stability.
3. **Minor** — `vibe_setup_vibe_agent.py:178-182`: the write is two operations (agent file, then role). If `agent_role_set` fails after the file was written (e.g., `ConcurrentChangeError` on `profiles.json` under the threaded server), the response is a generic 500 "could not be created" while the agent file exists, and a retry with the same name yields `name_exists`. This matches the existing agent save path (`vibe_web.py:3596`/`3606`) and is recoverable, so it is not a defect blocker.
4. **Minor** — Server-side empty-prompt fallback writes the German default text regardless of UI language; in EN the UI prefills the translated template, so this only affects script callers sending an empty prompt. The JS comment ("derselbe Gedanke") describes this accurately; optionally clarify in `GH-339.md`.

**Material evidence gaps:** none.

Verdict: PASS
