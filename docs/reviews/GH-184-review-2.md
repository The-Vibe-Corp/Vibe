# GH-184 — Focused Re-Review, Round 2

**Change set inspected** (worktree `vibe-GH-184-ycmho2vl`, branch `feature/korbat/gh-184`, base `ad8d8a1`): modified `bin/vibe_cli.py`, `bin/vibe_runs.py`, `docs/import-manifest.json`, `scripts/setup-vibe.py`, `tests/unit/test_install_lifecycle.py`, `tests/unit/test_setup_vibe.py`; new/untracked `bin/vibe_cli_github.py`, `bin/vibe_cli_run.py`, `bin/vibe_cli_sessions.py`, `docs/features/GH-184.md`, `tests/unit/test_cli_command_layers.py`. Same 11-file set as round 1; no files added or removed.

## Blocker resolution (round 1: unknown GitHub action wrote to stdout)

**Resolved.**

- `bin/vibe_cli_github.py:250-254` — the unknown-action branch in `handle_github` now raises `ValueError` with the verbatim text `Aktion unbekannt: "%s" (status|link|unlink|branches|fetch|pull|push|checkout|test|issues-sync|issues-state|token|pr)`; I verified the string-concatenation produces exactly that message. `cmd_github` (lines 287-294) keeps `except ValueError: sys.exit(str(error))` before the generic `except Exception`, so the message goes to stderr with exit 1. The 0/1 return contract of all service actions (fetch/pull/push/checkout/test/issues-sync/issues-state/token) is intact.
- `tests/unit/test_cli_command_layers.py:720-743` — `GithubHandlerTest.test_unknown_action_raises_the_message_and_cmd_github_exits_with_it` pins `ValueError` (exact message, `out` empty) for `handle_github` and `SystemExit.code == message` (`cli_out` empty) for `cmd_github`. This **strengthens** the round-1 pin; nothing was weakened.
- Process-level parity is supplied evidence (not re-run by me): `vibe github proj gibtesnicht` → exit 1, empty stdout, exact message on stderr; `vibe github` without project unchanged (exit 1, `Projekt fehlt …`). Both match the code paths I read.

## Documentation and manifest

- `docs/import-manifest.json:2226-2230` — `bin/vibe_cli_github.py` now records bytes 9824, sha256 `5cc51b94b75e…` as claimed. File-vs-manifest consistency is covered by the supplied `verify.sh quick` (exit 0) and `test_import_manifest` results; I could not recompute the hash myself (read-only git-only shell in this review) — recorded as supplied, not independently verified.
- `docs/features/GH-184.md` — dispatch count corrected to 45; I counted the table in `bin/vibe_cli.py:2565-2628` and it is exactly 45 entries (the architecture test's separate "42 commands" metric is its own parsed subset and not contradicted). The `vibe.<name>` surface claim (lines 57-59) now lists exactly the six names pinned by `test_architecture_refactor.py:236-247`. The new Limitation (lines 124-128) correctly states the GitHub service helpers moved to `vibe_cli_github` with no `bin/vibe` re-export and no production/test callers. The Round-1 fix section (lines 69-76) and the focused round-1-fix verification (lines 98-104) match the supplied evidence.

## Scope check

Only the four named files carry the round-2 fix; the tracked diffs for `vibe_cli.py`, `vibe_runs.py`, `setup-vibe.py`, and the two test mirrors are unchanged in scope from round 1 (no unknown-action remnants anywhere in `bin/`; `vibe_cli.py` only imports and dispatches `github_cli`).

## Non-blocking (carried over, unchanged)

- Suggestion: `docs/features/GH-208.md:34` still references the removed `_parse_github_cli` — foreign ticket evidence, deliberately left untouched per the round-2 brief. Optional.

No new findings. The package `full` run (exit 0, `BASELINE-OK`, 3069 tests) remains valid per the supplied evidence; the fix is a minimal branch change covered by the focused suites.

Verdict: PASS
