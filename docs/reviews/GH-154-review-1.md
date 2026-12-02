# GH-154 review — round 1

## Scope & evidence

Reviewed the change set against start commit `a0f50d6` in `feature/m0p/gh-154`,
including the untracked `docs/features/GH-154.md`. The tracked changes are in
`bin/vibe`, `bin/vibe_gates.py`, `bin/vibe_github.py`, `bin/vibe_storage.py`,
and `docs/import-manifest.json`; the delivery record is the one untracked file.
`git diff --check a0f50d6` produced no output.

The new parser at `bin/vibe_storage.py:590-618` follows the specified
`vibe_gates.py` behavior. In the three targeted modules, the parser bodies are
removed; the two public names are one-line aliases, and the relevant internal
call sites use `vibe_storage.read_env_file` directly. The aliases preserve the
observed callers at `tests/unit/test_project_management.py:416` and
`bin/vibe-web.py:945`.

The reported syntax, focused-test, manifest, behavior-script, and
full-verification results are recorded in `docs/features/GH-154.md:58-82` and
were also supplied with the review assignment. I did not rerun those checks; no
raw check logs were available here. The repository test sources include existing
project-management and GitHub configuration coverage, but do not themselves
demonstrate every parser edge case listed in the delivery record.

**Finding counts:** Critical 0, High 0, Medium 1, Minor 0.

## Findings

### Required fixes

- **Medium — The "only one implementation" criterion is not met across the
  repository.** `bin/vibe_sandbox.py:181-194` still defines a separate
  `read_env_file(path)` parser, and `bin/vibe_sandbox.py:355` calls it for
  `.vibe/project.env`. It is a distinct implementation with its own parsing
  behavior, not an alias to `vibe_storage.read_env_file`. This also means
  different project features can continue interpreting the same env file
  differently. The delivery record identifies `vibe_packages.read_env` as the
  remaining copy (`docs/features/GH-154.md:35-40`) but does not account for this
  additional same-named reader. Either extend the authorized scope and migrate
  the sandbox reader, or explicitly narrow the acceptance criterion and
  document this reader as an out-of-scope exception.

## Ticket acceptance criteria

- **Only one implementation of `read_env_file`: FAIL.** The new shared
  implementation is at `bin/vibe_storage.py:590`; the separate sandbox
  implementation remains at `bin/vibe_sandbox.py:181-194`.
- **The targeted old duplicate bodies are removed: PASS, with compatibility
  aliases.** `bin/vibe:403` and `bin/vibe_gates.py:116` alias the shared
  function rather than retaining parser bodies. The private GitHub parser is
  removed; `read_config` calls the shared function at `bin/vibe_github.py:449`.
  These aliases preserve the callers cited above and remain consistent with
  having one implementation for the targeted readers.
- **All targeted call sites use the shared function: PASS.** Direct calls appear
  in `bin/vibe:406,1825,2258-2259`, `bin/vibe_gates.py:201-203`, and
  `bin/vibe_github.py:449`; the web caller still uses the compatibility alias.
- **No other files changed: PASS with the governing project-rule exception.**
  The change set includes the required GH-154 delivery record and the
  import-manifest update, in addition to the four program files. These
  documentation/evidence changes are required by the applicable
  project/runner instructions and manifest check, despite the ticket's narrower
  "no documentation" rule.
- **No syntax error: PASS (reported, not independently rerun).**
  `docs/features/GH-154.md:60` records `python3 scripts/check-syntax.py` as OK.
- **Specified parser behavior: PASS (reported, not independently rerun).** The
  implementation at `bin/vibe_storage.py:599-617` matches the requested
  operations. The delivery record reports checks for the listed cases, values
  containing `=`, lines without `=`, and missing/unreadable files
  (`docs/features/GH-154.md:62-66`).

## Residual risks

- The prior `vibe_github` differences are resolved in favor of the requested
  `vibe_gates` reference: `export ` is supported; all `OSError`s return `{}`;
  and an empty key is no longer discarded. The known consumers in
  `bin/vibe_github.py:450-472` read named uppercase settings, and the inspected
  GitHub test fixtures use such keys. No concrete regression in those consumers
  was found.
- The targeted `bin/vibe` reader's uppercase-key regex difference is also
  intentionally resolved in favor of the reference parser. The documented
  shipped template checks and existing project-management tests provide evidence
  for ordinary template keys; the additional edge-case checks are reported as an
  independent script, not checked in as repository tests.
- The sandbox reader noted in the required finding remains a concrete source of
  parsing divergence until the scope or acceptance criterion is clarified.

Verdict: CHANGES REQUIRED
