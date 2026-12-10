# Independent Review — GH-284 "Vibe Assistant"

## Summary

The supplied change set implements the orchestrator's decision precisely: every harness job gets a compact German capability hint prepended to the unchanged user text. The hint covers the `vibe ask` question contract (`--option`, `--runtime`, `--wait`, question card with option buttons, exit code 3, autonomous mode) and the UI-navigation contract (`[Label](#/route)` links with a route overview). The hint is passed only to the process, never persisted in the session file, and is repeated on follow-up jobs with `--session`; the process form (`_command`) is unchanged. Tests exercise observable argv/session-file behavior rather than implementation details, and no prior assertion was improperly weakened. Documentation and manifest are consistent, and the required German Trillium page exists.

Finding counts: **Critical 0 · High 0 · Medium 0 · Minor 1 (optional suggestion)**.

## Scope

Reviewed revision: branch `feature/m0p/gh-284`, supplied starting commit `53b65ed`; the complete four-file change set was read in full and compared against the adjacent `…-baseline` copies:

- `src/vibe/vibe_chat.py` — added `_CAPABILITY_HINT` / `_capability_hint()` (`:500-519`), prepended at `:564-569`; `_command` (`:522-539`) byte-identical to baseline.
- `tests/unit/test_chat.py` — five new cases plus `hint_of()` helper (`:565-578`, `:661-796`) and one adapted existing assertion (`:652-655`).
- `docs/features/current/support-chat.md` — agent-job section (`:49-68`) and GH-284 history (`:133-136`).
- `docs/import-manifest.json` — GH-284 entry (`:2-10`) and updated byte count/SHA-256 for `src/vibe/vibe_chat.py` (`:2938-2942`).

Also read: `TICKET-GH-284.json`, root `AGENTS.md`, `SPEC.md`, `docs/features/README.md`, and the German Trillium note `EQc0kNUpeeMi`. Supporting accuracy checks: `src/vibe/vibe_cli.py:2245-2256,2281,2290-2293,2315`, `src/vibe/vibe_cli_usage.py:27-32`, `src/vibe/vibe_runner.py:430-439,3197-3206`, `bin/web/nova-core-shell.js:9-32`, `bin/web/nova-chat.js:634-674,876-908`, `bin/web/nova-project.js:21-22`, `tests/unit/test_run_control.py:3240-3262`, `tests/unit/test_core_cleanup.py:114-136`, `tests/verify-baseline.json`.

## Acceptance criteria and evidence

| Criterion | Status | Location and evidence |
|---|---|---|
| Agent knows interactive questions with options | PASS | Hint at `vibe_chat.py:501-507` names `vibe ask "Frage" --option "A" --option "B" --runtime <pfad>`, question card with option buttons, `vibe ask --wait <id> --runtime <pfad>`, exit code 3 with the question left open, and autonomous-mode limitation. CLI confirms `--runtime`/`--wait` parsing (`vibe_cli.py:2245-2256`), exit 3 (`:2281,:2315`) and autonomous refusal (`:2290-2293`); chat renders option cards (`nova-chat.js:634-674`). Test `test_prompt_hint_explains_interactive_questions` (`test_chat.py:680-705`) asserts each token, concrete runtime path, exit-3 regex, "autonom" and card wording. |
| Agent knows UI navigation / route overview | PASS | Hint at `vibe_chat.py:508-513` uses `[Label](#/route)` and lists `#/`, `#/project/<name>` with its five tabs, `#/agents`, `#/agents/<name>`, `#/teams`, `#/models`, `#/activity`, `#/evaluations`, `#/settings`. Verified against router (`nova-core-shell.js:9-32`) and project tabs (`nova-project.js:21`). Test `:707-737` asserts all nine routes and Markdown-link syntax. |
| Unchanged user text at prompt end | PASS | `vibe_chat.py:568` passes `_capability_hint(runtime) + "\n\n" + str(prompt)`; `_command` appends it unchanged as the final argv element. Tests `:565-578`, `:652-655`, `:661-678`, `:755-773` assert the prompt ends with the exact user text and that no extra argv element was added. |
| Hint never persisted in session file | PASS | Only `_command` receives the hint; storage calls (`append_message`, `set_opencode_session`) are untouched. Test `:775-796` starts a job, reads `<runtime>/chat/<sid>.json`, asserts hint tokens absent and exactly the original user message stored. |
| Follow-up jobs with `--session` | PASS | `record.get("opencode_session")` still drives `--session` at `vibe_chat.py:567`; `_command` unchanged. Existing test `:739-753` and new test `:755-773` confirm the session ID and the repeated hint. |
| No process-form behavior change | PASS | `argv[:9]` and `--model`/`--session` ordering asserted at `:634-651`; baseline and current `_command` are identical. Only prompt content changed. |
| Test quality / no weakened contract | PASS | New tests inspect the process argv and session JSON (observable behavior), not the helper constant. The one changed assertion (`argv[-1] == "Wie geht das?"` → `argv[-1].rstrip().endswith("Wie geht das?")`, `:652-655`) is required by the prepended hint and still verifies the unchanged user text at the end; `rstrip()` only relaxes trailing whitespace, which no code path adds. Other prior assertions remain intact. Supplied red run: 36 tests, 5 failures exactly for the new "no capability hint" assertions; supplied green run: 36 tests OK. |
| Documentation and manifest | PASS | Living docs updated at `support-chat.md:49-68,133-136` with no contradictions; manifest entry `:2-10` and hash/bytes `:2938-2942` match the changed program file. Supplied `check-import-manifest.py`: OK, 113 files. German Trillium page `EQc0kNUpeeMi` describes scope, technical changes, how-to and evidence. |
| Code quality and verification handling | PASS | Small, single-purpose helper; no new dependencies, no cache, no unrelated refactor. The `verify.sh full` exit 7 finding in `test_core_cleanup` was exactly a `ruff format --check src/vibe` violation; the supplied focused re-run is Exit 0, and the other six red modules are listed in `tests/verify-baseline.json`. No full rerun was performed, consistent with AGENTS.md:29 for a formatting-only fix. |

## Findings

**Required fixes**

None.

**Optional suggestions (non-blocking)**

- **Minor** — `docs/features/GH-284.md` is absent from the reviewed change set, although `AGENTS.md:36` and `docs/features/README.md:3` define `<ID>.md` as the delivery record for each package (compare `docs/features/GH-282.md` and its review at `docs/reviews/GH-282-review-1.md:21`). The Trillium note `EQc0kNUpeeMi` already states the coordinator will create it ("Lieferzettel: wird vom Koordinator als `docs/features/GH-284.md` erstellt"), so this is treated as a planned post-review step rather than a blocker. Recommendation: ensure the file exists at handoff with ticket ID/title, what changed, verification evidence, and a link to `current/support-chat.md`.

## Verification assessment

Supplied (not independently reproduced here): red phase `Ran 36 tests / FAILED (failures=5)`; `python3 -m unittest tests.unit.test_chat -v` → 36 OK; `verify.sh package` → Exit 0; `verify.sh full` → Exit 7, 3529 tests, 6 baselined modules plus `test_core_cleanup` ruff-format finding; after formatting, `ruff format --check src/vibe` → 46 files, Exit 0, manifest check OK, 36 chat tests OK, `verify.sh quick` → Exit 0. No new full run was authorized, which is appropriate for a formatting-only correction.

Limits: this reviewer session had no shell or Git tool (shell permission rejected; no Git tool exposed), so `git status --short` and `git diff 53b65ed` could not be executed. I reviewed the complete contents of every file in the orchestrator-supplied change-set list against the adjacent `…-baseline` copies; unlisted untracked files cannot be ruled out. Manifest SHA-256 was not recomputed. No production systems, real model calls, or paid requests were touched.

## Decision

All acceptance criteria are supported by implementation and test evidence; no Critical, High, or Medium issue remains. Proceed to handoff, with the optional delivery-record suggestion above.

Verdict: PASS
