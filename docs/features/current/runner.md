# Runner and package flow

Status: current as of 2026-12-03 (vibe 0.20.0, repository state). Authority: [SPEC.md](../../../SPEC.md).
History: see the ticket records linked at the end.

The runner takes one package at a time through preflight, isolated execution,
verification, review, and integration. Handoff and closure are separate steps.

## Preflight

- The project is the root of a Git repository, `HEAD` is not detached, and the
  working tree is clean; a deliberate reattach may relax the clean-tree check.
- A tester and a reviewer are configured and their agent files exist.
- `VERIFY_PACKAGE` or `VERIFY_FULL` in `.vibe/project.env` is a real command,
  not empty or `TODO`, and `VERIFY_TESTS` contains valid non-empty test specs
  (whitespace-separated directories or specs, not a shell command). A missing
  or invalid `VERIFY_TESTS` is a mandatory finding (`GH-397`).
- Findings stop the start or become a question, depending on the selected mode.
- The dirty-tree finding lists the uncommitted paths in plain language without
  Git status codes (`Arbeitsbaum ist nicht leer. Diese Dateien sind noch nicht
  committet:` / `Working tree is not empty. These files are not committed
  yet:`); when the uncommitted files are exactly root `README.md` and/or
  `SPEC.md`, it uses assistant-specific wording (two files, or singular for
  one). The assist question preselects `Agent behebt die Befunde` (0-based
  `default_option` index 2) when the dirty tree is the sole finding, otherwise
  no option is preselected.
- When a finding starts with `TESTER` or `REVIEWER`, the assist question adds
  one line linking directly to Agents & Teams (`[Agenten & Teams](#/agents)` in
  German, `[Agents & Teams](#/agents)` in English); the finding strings, run
  output, and CLI stay plain text (`GH-372`). When a verification configuration
  finding is present (`VERIFY_PACKAGE`/`VERIFY_FULL` or `VERIFY_TESTS`), the
  assist question adds a direct link to the project settings
  (`#/project/<name>/settings`, `GH-397`).

## Worktree and transport

- Each package runs in its own worktree under `$VIBE_RUNTIME/worktrees` on a
  branch from `PACKAGE_BASE`; the default pattern is `feature/<owner>/<id>`.
  `PACKAGE_BRANCH_PATTERN` comes from `.vibe/project.env` and is configurable
  in the project settings UI while GitHub is enabled (`GH-360`). A reconnect
  reuses a registered worktree and branch.
- The `GIT_*` identity keys (`GIT_AUTHOR_NAME`, `GIT_COMMITTER_NAME`,
  `GIT_AUTHOR_EMAIL`, `GIT_COMMITTER_EMAIL`) are read from `.vibe/project.env`
  through the runner's `set -a` sourcing and exported to its git subprocesses,
  so merge commits carry the configured identity (`GH-360`).
- A writable, ephemeral baseline of the package start state sits next to the
  worktree (`<worktree>-baseline`). It is built with `git archive` from the
  committed base (registered `base_commit` on reconnect), so it contains no
  `.git`, no `.vibe`, and no untracked or ignored files. The agent's private
  server sandbox mounts it writable; nothing is committed there. It is scratch
  space only: results and commits belong in the package branch. It is not
  registered as a worktree and is deleted with the worktree at package end.
- `.vibe/project.env` is copied read-only (`0444`) and never written back;
  `TICKET-<ID>.json` is the visible runtime ticket copy.
- The integration project `P` is read-only in the agent, private-server, and
  package-verification sandboxes. Only the worktree and baseline are writable;
  from `P/.git` just `objects`, `refs`, `logs`, and the worktree Git directory
  are bound, so commits work while `config`, `hooks`, and `info` stay
  read-only. Runner-side Git calls disable project hooks and the user's global
  configuration, and a changed `P/.git/config` blocks the merge.
- Package verification (`VERIFY_PACKAGE`) runs against the worktree with `P`
  read-only, so tests cannot change the integration checkout. Final
  verification on `P` keeps `P` writable explicitly.
- `AGENTS.md` is copied as a working note unless the project copy has
  uncommitted changes; then the package uses the committed version.

## Gate

The gate reads `TICKET-<ID>.json` and requires:

- `state` = `done`, a non-empty `test` field, and a commit present in the
  repository (or a package already merged into the base);
- `docs/features/<ID>.md` and the newest `docs/reviews/<ID>-review*.md` with
  `Verdict: PASS`;
- a clean package working copy.

## Failure handling

- Quota and authentication failures always stop the run immediately. The
  former global `vibe limits stop|continue` setting was removed; a legacy
  `<state>/limits.json` is ignored and cannot change run behaviour (GH-99).
- The error classification (`AUTH_PATTERNS` in `src/vibe/vibe_packages.py`)
  recognises the harness message `Reconnect OpenCode Console to continue.`
  (any case, with or without a `[Fehler]` prefix) plus `invalid token` and
  `login required` as class `auth`. A classified `auth` error breaks the
  package loop after the first attempt with the block reason
  `Anmeldung/Autorisierung bei <package> fehlgeschlagen; der Lauf hält
  sofort an.` — no `Wiederhole …` line and no second attempt (GH-374). A bare
  generic "reconnect" without credential wording stays `other`/`network` and
  keeps the existing retry behaviour.
- Network and other tool failures are retried up to `MAX_RETRIES`.
- Gate repair rounds are limited by `GATE_REPAIR_ROUNDS`; an exhausted budget
  blocks or skips the package instead of looping forever.
- A failed `vibe_sandbox.py --remove-state` at the end of a continued session
  is written to the run log (`Sandbox-Zustand nicht entfernt: ...`) and does
  not abort the run; cleanup stays best effort.

## Agent process lifecycle

- The running agent is one `AgentProcess` instance (process handle, PID, process
  group, and the signal-reentry flag). The agent starts in its own session, so
  a stop ends the whole group.
- `stop()` sends SIGTERM, waits `AGENT_TERM_WAIT_SECONDS` (1 s), then SIGKILL.
  While the PID is not yet assigned it falls back to the running handle and the
  direct children. The private opencode server is stopped separately.
- SIGTERM/SIGHUP/SIGINT during a run log `ABBRUCH`, finish the live run record,
  stop server and agent group, and exit with the signal-specific code
  (`SIGNAL_EXIT_BASE + signal number`).
- Expected stream/process failures (`OSError`, `ValueError`,
  `subprocess.SubprocessError`) stop server and agent group, are logged as
  `Agenten-Streamfehler: ...`, and still propagate.
- Unexpected exceptions in that path are not cleaned up locally by the narrow
  handler; they still propagate and are stopped by the run-level `finally`
  (`_stop_agent_and_server`). This is the ticket-intended narrowing of the
  former broad safety net.
- `run_agent_in` only orchestrates command building, log opening, spawn, and
  stream collection; the log handle is closed on a failed spawn as well. A
  failed start returns `COMMAND_NOT_FOUND_EXIT` (127).

## Integration

The runner selects one remote adaptor per package. Local projects and GitHub
projects follow the same lifecycle: update the feature branch from the remote
integration state, run the gates, publish the accepted branch, fast-forward
the integration checkout, and remove the worktree, branch, and baseline.

- Local projects keep a bare remote at
  `$VIBE_DATA/git/<project-key>/<project-key>.git`; `VIBE_DATA` defaults to
  `<workspace>/_data`. The runner sets `origin` to that path once, seeds a
  missing base branch from `HEAD`, and never overwrites a divergent base. A
  missing bare repository or base branch is recreated on the next run. Remote
  preparation also establishes clone-equivalent tracking for the base branch
  (`remote.origin.fetch`, `branch.<base>.remote/merge`, and symbolic
  `origin/HEAD`) without touching a foreign origin. Existing local projects
  gain this on the next package, or explicitly with
  `vibe remote-clone <project|path> [--base <branch>]`; no migration is needed.
- Before `remote-ff-pull` fast-forwards the integration checkout it compares
  the incoming change set with staged and unstaged changes. If an incoming file
  is dirty, the fast-forward is refused with the affected paths and HEAD,
  worktree, and index stay untouched; dirty files outside the incoming set do
  not block the update.
- In local mode the runner publishes the accepted branch only after all gates
  pass: `github-complete` pushes the branch and fast-forwards the bare base,
  then `remote-ff-pull` fast-forwards the integration checkout. Divergence
  blocks the package instead of creating a merge commit. The worktree, branch,
  and baseline are then removed.
- GitHub mode delegates to the existing PR flow: `github-pull` fetches and
  fast-forwards before the package, `github-complete` pushes and opens a PR,
  and `ensure-mergeable` merges the base into the package branch with one
  repair round. The behaviour and exit codes are unchanged.
- With `GITHUB_AUTO_MERGE=1` the runner squash-merges the approved PR; without
  it the package becomes `waiting-merge` and the owner closes it with
  `vibe package close`.
- The runner validates evidence and updates the store; closure is not implied by a successful agent turn.
- Final verification (`VERIFY_FULL`) runs on the clean integration tree after the package loop. On success it finalizes every closed package: the ticket proof is synced to `done`, the worktree and branch are removed, the registry entry is dropped, and the package is cleared from `.vibe/tmp/closed-pending.json`.
- A failed final verification still records the run as `failed` with class `verify` and the verification exit code, but it no longer blocks packages that are already merged. Those packages are finalized like the success path (ticket `done`, worktree and branch cleaned up, registry and pending marker cleared) and reported as `Geschlossen: <ID>` under the `Prüfung fehlgeschlagen (Exit-Code <rc>) — Arbeit integriert.` header. Only a failed ticket-proof sync records a block instead of pretending closure.
- At run start (after registering the run and before package selection), a normal run repairs legacy `blocked` tickets left by earlier failed final verification: packages in `.vibe/tmp/closed-pending.json` whose ticket is still `blocked` and whose worktree is still registered in the runtime worktree registry are added to the run's closed packages and finalized through the normal path, without starting an agent session. A package named as the explicit resume target is skipped by this recovery so it reaches the agent loop.
- Because the `closed-pending` marker is only written after a successful merge, recovered packages carry that verified merge into cleanup: a squash-merged branch that `git branch -d` refuses is removed with `git branch -D` without a warning. The other cleanup guards remain: branches checked out in another worktree are skipped and unmerged branches outside this verified path are not force-deleted.
- Blocked packages from failures before merge keep their worktree and baseline for diagnosis.

## Autonomous mode

In autonomous mode questions are impossible; mode switches and skipped packages
are recorded as autonomous decisions.

## Discrepancy note

AP05.md's branch pattern and `TICKETS.md` gate are historical; the worktree, ticket-file, and review rules above are current.

## Entry points

- CLI: `vibe run`, `vibe attach`, `vibe logs`, `vibe stop`, `vibe pause`,
  `vibe runs`, `vibe autonomous on|off|status`, `vibe package close`.
- Script: `bin/vibe-run.sh`. HTTP: `/api/run`, `/api/questions`, `/api/autonomous`.

## Records

- [AP4-Korbat](../AP4-Korbat.md) — GitHub project completion; [AP05](../AP05.md) — clean package handling
- [AP10](../AP10.md) — gate settings; [B3-wartet-auf-merge](../B3-wartet-auf-merge.md) — waiting after merge
- [B5](../B5.md) — closing on conflict; [B6-statusmarken](../B6-statusmarken.md) — status markers
- [B9](../B9.md) — repairing blocked packages; [F4](../F4.md) — stop after current package
- [F22](../F22.md) — questions on failed preflight; [F27](../F27.md) — resume despite changes; [GH-58](../GH-58.md) — autonomous setting honored
- [V-022](../V-022.md) — Git order rule; [V-023](../V-023.md) — merged packages recognized; [V-027](../V-027.md) — former limit behavior (removed by GH-99)
- [GH-99](../GH-99.md) — package-owned sessions and costs; run-behaviour removal
- [GH-199](../GH-199.md) — writable baseline; [GH-202](../GH-202.md) — read-only project and targeted Git writes
- [GH-237](../GH-237.md) — agent process lifecycle encapsulated in `AgentProcess`
- [GH-239](../GH-239.md) — configuration loading, merging and validation split into testable functions
- [GH-241](../GH-241.md) — remaining broad exceptions narrowed, cleanup failures logged, named exit/stream constants
- [GH-374](../GH-374.md) — auth error stops after one attempt, clear error card
