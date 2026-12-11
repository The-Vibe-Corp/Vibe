# Focused Re-Review — GH-294 (round 2)

## Summary

All five Medium findings from round 1 are **resolved**, each with both implementation and test evidence. The optional suggestions S1/S2/S5 were also addressed; S4 was explicitly accepted with justification. No new Critical/High/Medium issue was introduced by the corrections. Shell/git execution was denied in the review role, so it verified by reading code and tests and by reading the Trillium note; supplied check outputs were not independently rerun.

Finding status: F1 resolved · F2 resolved · F3 resolved · F4 resolved · F5 resolved.

## Finding-by-finding verification

**F1 — Stale `error_class` on successful runs: RESOLVED.**
`src/vibe/vibe_runner.py:4477-4484` computes `final_class`; `summary.error_class` is now assigned only on terminal paths — quota/auth stop (`:4495-4499`) and exhausted retries (`:4510-4511`) — not on a retryable intermediate error. Successful packages clear the state in the `outcome == "finished"` branch of `_package_run_attempts` (`:4008-4012`, function at `:3940`), which is reached when `state.package_done == 1` (set at `:2922` by `_finish_compose`). Final `register_finish` calls still pass `summary.error_class`/`error_detail` (`:4609-4610,4671-4672,4686-4687,4716-4717,4732-4733,4743-4744`), so terminal failures remain persisted. Tests: `tests/unit/test_error_keys_backend.py:270-297` (retryable error leaves summary class empty) and `:299-339` (AST check that the success branch clears both fields).

**F2 — No real data path for the original message: RESOLVED.**
Backend: `src/vibe/vibe_services.py:107-121` defines `run_log_tail` (40 lines, 8000-char cap, bounded read; `tail()` reads last 60000 bytes at `:95-101`); `result_info.run` now includes `log_tail` (`:386-396`); `src/vibe/vibe_web.py:1813-1826` returns `state`, `exit_code`, `error_class`, `error_detail`, `note`, and `log_tail`. Frontend: `nova-project.js:149-154`, `nova-project-actions.js:717-724`, and `nova-core-shell.js:419-426` pass `raw: log_tail || note`. `nova-errors.js:234` creates the copy button only when `sanitized` is non-empty, and `:166-200,238-244` returns `Promise<boolean>` and toasts success only on a real copy (failure is surfaced). The detail block is likewise conditional on content (`:249-255`). Tests: `test_error_keys_backend.py:200-224` (40-line/8000-char bound over real HTTP), `:406-437` (`result_info.run.log_tail`), and browser `test_glossary_errors_ui.py:639-643` (no copy button/detail without raw text) and `:730-755` (hero shows sanitized log tail from the real route).

**F3 — Missing German Trillium page: RESOLVED.**
Note `H5cyqp42niWa` was read via Trillium: "GH-294 — Begriffshilfe und verständliche Fehlermeldungen", in German, with realized scope, error-class/handling description, a "Bedienung" how-to, verification and links. Indexed at `docs/trilium-index.md:107`; delivery record updated at `docs/features/GH-294.md:103,150-151`.

**F4 — 390×844 wrapping not exercised: RESOLVED.**
New case `tests/browser/test_glossary_errors_ui.py:646-694` runs at 390×844 with touch emulation in German, injects `quota`/`network` cards, and asserts document `scrollWidth ≤ 391`, card `scrollWidth ≤ clientWidth + 1`, hint wraps (`range.getClientRects().length > 1`), and every action button right-edge ≤ 391 and width ≤ card width. Delivery record corrected at `docs/features/GH-294.md:130-134`.

**F5 — Incomplete sanitizer: RESOLVED.**
`bin/web/nova-errors.js:71-99` now redacts GitHub `gh[pousr]_`/`github_pat_`, GitLab `glpat-`, AWS `AKIA…` plus `aws_secret_access_key`, Google `AIza…`, Slack `xox…`, Stripe `sk_live_`/`rk_live_`, JWTs (`eyJ…`), and the `x-goog-api-key`/`x-access-token`/`x-api-token` headers, in addition to the prior Bearer/`sk-`/query patterns. Test `tests/browser/test_glossary_errors_ui.py:580-644` supplies all nine realistic token formats plus header and AWS-secret assignment cases and asserts none survive in the sanitized string or the rendered detail area, with `[entfernt]` present.

## Optional suggestions

- S1/S2: action test now asserts exact hashes (`#/project/TERM/output` for network/other, `#/project/TERM/work` for signal) and distinguishes `POST /api/run` from `/api/run-state` (`test_glossary_errors_ui.py:529-578`); signal no longer calls `nvErrorRetry` (`nova-errors.js:155-164,225`), and its action label is "Arbeitsbereich öffnen" (`:42`).
- S5: copy failure is surfaced (`nova-errors.js:238-244`), with DE/EN keys at `:311,349`.
- S3 (round-1 minor): `/api/run-state` now exposes `state` and `exit_code` (`vibe_web.py:1816-1817`).
- S4 (`role="alert"`): intentionally retained with rationale at `docs/features/GH-294.md:113-115`. Not blocking.

## Verification limits

Shell/git were denied, so the reviewer did not rerun `git diff`, `verify.sh`, or the unit/browser suites; it relied on the supplied evidence (29 unit OK, 15 browser OK, `quick` exit 0, earlier full `BASELINE-OK`) and corroborated it by reading the current code and tests. Trillium was read only; no files were edited.

Verdict: PASS
