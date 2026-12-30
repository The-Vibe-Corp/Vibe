# Verification and checks

Status: current as of 2026-12-29 (vibe 0.20.0, repository state). Authority: [SPEC.md](../../../SPEC.md).
History: see the ticket records linked at the end.

Project verification runs in an isolated temporary environment. Checks are
configured per project in `.vibe/project.env`; agents may run them but must not
replace the configured gate commands.

## Entry point and modes

- `bash scripts/verify.sh quick|package|full` is the single interface. The
  script checks for `python3` and `exec`s `scripts/verify_engine.py`, which owns
  all logic (`AP7-Korbat`).
- `quick` runs `VERIFY_QUICK`. In this repository that is
  `scripts/check-import-manifest.py`, `scripts/check-syntax.py`, and
  `scripts/check-no-secrets.py`.
- `package` runs `quick` and then `VERIFY_PACKAGE_TESTS` when configured. A
  missing test structure is an error, not a pass.
- `full` runs the unit tests from `VERIFY_TESTS` through
  `scripts/run-tests-parallel.py` and compares failures with the baseline.
  Only `full` uses a baseline.
- `VERIFY_PACKAGE` and `VERIFY_FULL` are wrapper commands used by the runner,
  not additional command variables read by the engine.

## Isolation and guards

- A dedicated temporary directory holds `HOME`, `VIBE`, `TMPDIR`, and the XDG
  directories. Dedicated free ports are provided for the dashboard, opencode,
  tests, and the check itself.
- An inherited `TMUX` is removed and `TMUX_TMPDIR` points into the temporary
  directory, so a test cannot stop the caller's tmux server.
- A self-path guard rejects a `VERIFY_QUICK` token that resolves to
  `verify.sh`, `verify.py`, or `verify_engine.py`. The depth guard rejects
  `VIBE_VERIFY_DEPTH >= 2`. Both end with exit 3.
- The shell boundary reads `~/.bashrc` only when the file exists
  (`if [ -f ~/.bashrc ]; then source ~/.bashrc; fi;`), so a fresh `HOME`
  without `.bashrc` produces no `bash: ... No such file or directory` line in
  the check log.

## Baseline and exit codes

- `tests/verify-baseline.json` currently sets `min_tests` to 2500 and the
  environment `pi-aarch64-py3.14-namespaces`. A lower `min_tests` is rejected.
- Exit 0 means green, or `BASELINE-OK` when remaining failures match recorded
  signatures. Exit 3 is a configuration error, 6 missing test proof, and 7 a
  failure not accepted by the baseline. Exit 4 means a required tool is missing
  and 5 an unevaluable check command.
- Baseline comparisons, updates, and exceptions are described in
  `docs/verification-baselines.md`.

## Project settings: check commands

The project's settings tab has a **Verifikation** section with four entries:
the three check commands (`VERIFY_QUICK`, `VERIFY_PACKAGE`, `VERIFY_FULL`)
and `VERIFY_TESTS` ("Testverzeichnisse" / "Test suites"). Each row shows the
status, the current value, and an **Edit** ("Bearbeiten") button that opens
the shared edit sidebar with the corresponding editor. `VERIFY_TESTS` holds
whitespace-separated test directories or specs for `full` mode (for example
`tests/unit tests/browser`), run through `scripts/run-tests-parallel.py`; it
is not a shell command or wrapper. Saving normalizes `VERIFY_TESTS` to
whitespace-separated specs and preserves other lines and comments in
`.vibe/project.env`.

A project type without a check template (for example `generic`) is named in
the section's type row with a hint to enter the commands manually, and that
row carries the same jump button directly beside the hint; a detected project
type keeps its type-and-source line without a jump button there. The project
overview and the missing-package warning in the settings also offer a jump
action (`verify-goto`): it scrolls the verification section to the top of the
viewport and opens the Quick check editor.

`VERIFY_TESTS` is mandatory: a missing, empty, whitespace-only, or `TODO`
value makes the verification configuration incomplete. The warning box in
the section lists the affected items directly. A missing package command keeps
its jump action (`verify-goto`) to the Quick check editor; a missing tests
entry has its own button that scrolls to the verification section and opens
the `VERIFY_TESTS` editor. The project overview shows "Verfügbar" ("Available")
only when both the package command and `VERIFY_TESTS` are valid. A run cannot
start with an incomplete verification configuration, and `full` still exits 6
when `VERIFY_TESTS` is absent.

Preflight reports a missing or invalid `VERIFY_TESTS` as a mandatory finding in
German and English (`vibe_packages.preflight_errors`). When a verification
configuration finding is present, the preflight assist question adds a direct
link to the project settings (`#/project/<name>/settings`). New shipped project
templates are unchanged and still carry only the three command placeholders;
new projects without `VERIFY_TESTS` show the mandatory warning until it is
configured, because test specs are project-specific.

The section is rendered only after the project data has loaded, so the jump
waits for it to appear instead of relying on a fixed delay. Check-command
editors keep the save button label `Prüfbefehl speichern` / `Save check
command` so it is not confused with other save buttons behind the modal editor
(`GH-418`). The `VERIFY_TESTS` editor instead labels its save button
`Testsuiten speichern` / `Save test suites` because that row holds test
directories or specs rather than a shell command (`GH-462`).

## Placeholder check commands

A check command is a placeholder when it is non-empty after trimming and
contains the exact, case-sensitive marker `TODO` (`is_placeholder()` in
`vibe_verify_scripts.py`). `npm run todo:check` and a no-op such as `true`
remain valid commands.

- Saving an empty value or a placeholder in the settings editor is rejected
  inline with: "Dieser Befehl prüft nichts (Platzhalter). Bitte einen echten
  Test- oder Build-Befehl eintragen." (English: "This command checks nothing
  (placeholder). Enter a real test or build command.").
- The verification section shows a placeholder alert with a "Zum Feld
  VERIFY_…" ("Go to field VERIFY_…") button for the first affected level in
  the order quick, package, full. The button opens that level's editor
  directly. The existing package-missing alert is shown only when neither
  `VERIFY_PACKAGE` nor `VERIFY_FULL` is set; a placeholder on either of those
  levels hides it. A quick-only placeholder still shows the missing-package
  alert.
- The package check passes only when `VERIFY_PACKAGE` or `VERIFY_FULL` is set
  and neither of the two is a placeholder.
- `preflight_errors()` rejects each placeholder level, including
  `VERIFY_QUICK`, with `<KEY> (.vibe/project.env): Dieser Befehl prüft nichts
  (Platzhalter). Bitte einen echten Test- oder Build-Befehl eintragen.`
  (English equivalent with the same wording). The presence error for a
  missing package/full command remains unchanged when both are unset.
- `POST /api/run` checks the configured commands before starting a run and
  returns HTTP 400 with error code `verify_placeholder` naming the first
  placeholder level (order quick, package, full), instead of
  `verify_not_configured`.

## Checks in the dashboard

The project view starts manual checks from **More actions**: **Check**
(`POST /api/verify` with `mode=quick`) and **Full check** (`mode=full`). A
successful start keeps the start toast, switches to the **Output** tab, and
shows the check result card above the agent log and its phases. The card
displays the check state (`idle`, `running`, `passed`, `failed`), the origin
(`Automatic run check` / `Manual check`), the mode, the command, the exact
exit code, start and finish timestamps, and the check log. A failed check
(non-zero exit code) is highlighted with the danger styling; the log is
collapsed to the last 12 lines by default and can be expanded or shortened.
The card polls `GET /api/verify?name=<project>` every two seconds, including
after a terminal state, so a subsequent run (for example a full check after a
quick check) becomes visible without reloading.

The runner's automatic final check (`VERIFY_FULL` at the end of a run) writes
the same state file as the manual check, with `source="auto"` and
`mode="full"`. It marks the state `running` before starting, replaces the
check log with the current final check, and records `passed` or `failed` with
the exact exit code and finish timestamp afterwards. A run whose final check
passed therefore shows **Passed** with exit code 0, timestamps and the check
log in **Output** immediately, without a manual click; a failed final check
(including a missing `VERIFY_FULL`, exit code 3) shows **Failed** immediately.
The card labels the origin so automatic and manual results are not confused.

The API returns `{"ok": true, "verify": {...}}` with `state`, `mode`,
`source` (`manual`, `auto`, or empty while idle), `exit_code` (null while
idle or running), ISO-8601 UTC timestamps `started_at` and `finished_at`,
`command`, `log` (including the command line, at most 200,000 characters),
and `log_truncated`. A successful `POST /api/verify` includes the same
`verify` object alongside the unchanged `ok` and `message` fields; an invalid
mode or failed start keeps the existing error response and launches nothing.
Missing or corrupt state files return the empty `idle` shape; a legacy state
file without `source` outside `idle` is reported as `manual`. The state is
persisted next to the check log as `<runtime>/<run-key>.verify.json`; a
background watcher records the process exit code and checks a run identifier
before updating, so a new run is never overwritten by an older one. The demo
project remains rejected for `POST`.

## Browser tests

Browser tests live under `tests/browser/` and run separately from the `full`
mode, typically through `scripts/run-tests-parallel.py --dir tests/browser`.
They are not part of the unit-test baseline comparison.

## Discrepancy note

Some historical records name `scripts/verify.py` as the entry point; it is now
a compatibility shim that delegates to `scripts/verify_engine.py`.

## Entry points

- CLI: `bash scripts/verify.sh quick|package|full`, with options such as
  `--project`, `--tests`, `--jobs`, `--timeout`, `--baseline`, `--env`,
  `--min-tests`, and `--write-baseline`.
- Checks: `scripts/check-import-manifest.py`, `scripts/check-syntax.py`,
  `scripts/check-no-secrets.py`; runner: `scripts/run-tests-parallel.py`.
- Files: `<project>/.vibe/project.env`, `tests/verify-baseline.json`.

## Records

- [AP5-Korbat](../AP5-Korbat.md) — clean artifacts and improve checks
- [AP6-Korbat](../AP6-Korbat.md) — unit-test hygiene cleanup
- [AP7-Korbat](../AP7-Korbat.md) — rework `verify.sh` logic
- [B15](../B15.md) — "Go to check commands" scrolls to the verification section and opens the check command editor
- [B17](../B17.md) — verification must not touch the running instance
- [GH-46](../GH-46.md) — fix the new testing logic
- [GH-80](../GH-80.md) — integration-branch test regression
- [GH-397](../GH-397.md) — `VERIFY_TESTS` editable and mandatory in verification settings + preflight
- [GH-416](../GH-416.md) — template-less project types get a manual-entry hint with the jump button beside it
- [GH-421](../GH-421.md) — consistent end state after a failed final
  verification: check failed, work integrated
- [GH-422](../GH-422.md) — reject TODO placeholders as check commands with a direct link to the field
- [V-001](../V-001.md) — capture and secure the unchanged inventory
- [V-002](../V-002.md) — secure development and test environment
- [verify-tmux-isolation](../verify-tmux-isolation.md) — caller's tmux stays untouched
