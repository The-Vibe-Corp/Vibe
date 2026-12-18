# B4 — Setup "Install now" reports success despite a failed install

**Ticket:** B4 — *Setup „Install now“ meldet Erfolg trotz Fehler* (P0, labels bug/feedback; possibly a regression of #335)
**Branch:** `feature/m0p/b4`
**Type:** Bug

ID note: the plain `B4.md` belongs to the older closed B4 (Pi harness agent
directory) and `B4-install-leerer-laufzustand.md` to the second B4 (empty run
state). This third B4 uses a descriptive suffix because the plain file is
occupied, following the convention in
[`docs/features/README.md`](README.md). The independent reviews are
[`../reviews/B4-review-4.md`](../reviews/B4-review-4.md) and
[`../reviews/B4-review-5.md`](../reviews/B4-review-5.md), continuing the
existing B4 review rounds.

## Outcome

The OpenCode step of the setup assistant now treats the exit code of the
install command as the single source of truth. A command that exits non-zero
(no longer a wrapped HTTP success) shows an error alert with a human cause —
for example *Installation fehlgeschlagen (Exit 1): Keine Schreibrechte auf
/usr/local.* — plus the filled *Originalmeldung*/*Original message* with the raw
installer output, and never *Installation abgeschlossen.*/*Installation
completed.* or a green step. The step additionally offers a user-local
variant, *Lokal installieren (nach ~/.local)*/*Install locally (to ~/.local)*,
which runs `npm install -g @opencode/cli --prefix ~/.local` (expanded to
`<HOME>/.local` in the argv) behind the same
consent dialog and turns the installed indicator green on success.

## What changed

### Backend (`src/vibe/vibe_setup_opencode.py`, `src/vibe/vibe_harness.py`, `src/vibe/vibe_web.py`)

- **Exit code decides.** `_run_install()` is the shared install path for both
  variants: only `code == 0` is a `_success` answer (`already` only selects
  the "bereits installiert" message and can never turn a non-zero exit into
  success); any other exit code raises
  `SetupOpenCodeError(500, "install_failed", …, output)` instead of wrapping
  the failure in `ok: true`. On empty installer output the failure message
  itself becomes the original text, so *Original message* is never empty.
- **Human cause.** `_install_failure_message()` derives the message from the
  exit code and the installer output; permission-style failures
  (`eacces|permission denied|cannot write|schreibrecht|schreibzugriff`) name the
  unwritable target path taken from the npm output (`npm error path …` or a
  `/usr/local…` path), so the user sees *Keine Schreibrechte auf <path>.*
- **Original output travels.** `SetupOpenCodeError` carries `output`;
  `vibe_web.H._error()` accepts an `extra` mapping and `_post_setup_opencode`
  adds it as a top-level `output` field of the error JSON. The text is the
  harness output after `_short` (200 characters, whitespace collapsed) and the
  action's `OUTPUT_LIMIT` = 4000 cap, redacted as before.
- **User-local variant.** New action `install_local` (registered in
  `_ACTIONS`, consent and npm check first) calls the new
  `vibe_harness.install_local()`, which fixes the prefix server-side to
  `~/.local` (`LOCAL_PREFIX`, `os.path.expanduser`) — callers never supply a
  path. `setup_plan()`/`install()` gained an optional `npm_prefix` (merged
  with B3) appended as `--prefix <dir>`; the argv remains built only
  inside the harness (B18).

### Frontend (`bin/web/nova-setup.js`)

- **No success on failure.** `installOpenCode()`/`installOpenCodeLocal()` only
  set the feedback kind `install` when the answer is `ok`; an `ok: false`
  answer becomes an error feedback that keeps `answer.output`, and
  `openCodeFeedbackNode()` renders it as the alert plus the
  *Originalmeldung*/*Original message* details block next to it.
- **Local button.** The install section in state A now shows *Jetzt
  installieren* and *Lokal installieren (nach ~/.local)*
  (`data-nv-opencode-install-local`); each opens its own consent dialog
  (`install_local` posts `action: 'install_local', consent: true`). A local
  success reports *Lokale Installation abgeschlossen.*/*Local installation
  completed.*
- All new visible texts are registered in German (source strings) and English
  in `VIBE_I18N.extend`.

### Documentation

- This record, the living setup section in
  [`current/ui-shell.md`](current/ui-shell.md), the index entry in
  [`README.md`](README.md), and the `aenderungen` entry in
  `docs/import-manifest.json` (size/SHA-256 of the four changed program files
  refreshed).

### Tests (written by the tester; the coder changed no tests)

- `tests/unit/test_setup_opencode.py` — non-zero exit raises `install_failed`
  with exit code, human permission cause and carried original output;
  `install_local` conveys the `.local` prefix to the installer and succeeds;
  `install_local` without consent runs no installer.
- `tests/unit/test_setup_opencode_api.py` — the fake npm now fails with
  EACCES/exit 13 on a marker and succeeds on `--prefix` (argv logged); failed
  install answers HTTP ≥ 400 with cause and original output and the following
  GET stays in state A; the local variant posts a real
  `--prefix …/.local` argv and moves the next GET to state D.
- `tests/browser/test_setup_ui.py` — new `FailedInstallUITest` (restricted
  `PATH`, fake `opencode` binary removed/restored so npm actually runs): a
  failed global install shows neither *Installation abgeschlossen.* nor a
  green installed dot, but the human cause and a filled *Originalmeldung*;
  the local-variant click then installs and turns the dot `data-state="ok"`
  with backend state D and `--prefix` + `.local` in the npm argv log.

## Decisions

- **HTTP error, not a 200 failure payload.** Every domain failure of this
  module (`consent_required`, `npm_missing`, …) already uses
  `SetupOpenCodeError` → `_error`, and `openCodePost` already branches on
  `ok === false`, so the error path reuses the existing transport; `_success`
  stays reserved for real success. Status 500 reflects "the requested install
  did not complete", the stable code is `install_failed`.
- **The prefix is server-fixed.** `install_local` exposes no path argument
  (same no-caller-arguments rule as B18); `~/.local` is expanded on the
  server, which keeps the command list inside the harness plan.
- **Consent covers both variants.** The local button opens the same style of
  consent dialog, so neither variant runs an installer without an explicit
  *Zustimmen*.
- **Green means installed, not "state F".** Success of the local variant is
  asserted as the installed indicator `data-state="ok"` plus backend state D;
  access/model configuration is a separate concern.

## Verification

- Red before the fix (tester): `tests.unit.test_setup_opencode` +
  `test_setup_opencode_api` — 69 tests, 4 failures + 1 error; the API failure
  showed the bug shape (`200 … "ok": true … "message": "Installation
  fehlgeschlagen (Exit 13)."`) and the browser case found
  *Installation abgeschlossen.* next to *Nicht installiert*.
- After the fix: `python3 -m unittest tests.unit.test_setup_opencode
  tests.unit.test_setup_opencode_api -v` — 69 tests OK;
  `python3 -m unittest tests.browser.test_setup_ui.FailedInstallUITest -v` —
  1 test OK; regressions `tests.unit.test_harness` (72 OK) and
  `tests.browser.test_setup_ui` (40 OK).
- Independent review round 4 — `Verdict: PASS` (0 Critical/High/Medium,
  8 Minor). The accepted minors were fixed test-first: non-zero exit checked
  before `already`, empty-output fallback so the original is never empty, the
  path regex unanchored for collapsed output, the local consent flag reset on
  step change, exact `~/.local` prefix assertions plus a harness argv case,
  and one-sentence mentions in the user docs. Red first: 5 subTest failures;
  green after: `tests.unit.test_setup_opencode` + `test_setup_opencode_api` +
  `test_harness` — 145 tests OK.
- Code janitor pass over the package files: 8 behavior-preserving fixes
  (docstrings/comments, `_require_install_access` dedup, `if error.output`,
  feedback kind for `install_local`), all focused suites plus the 40 browser
  tests and `test_core_cleanup` green, `ruff format`/`ruff check` clean.
- Independent review round 5 (focused re-review of those follow-ups) —
  `Verdict: PASS` (0 Critical/High/Medium, 4 Minor: documentation polish, one
  manifest bookkeeping entry, one residual test gap).
- `bash scripts/verify.sh quick` — exit 0 (manifest, syntax, no secrets).
- Authorized full run `bash scripts/verify.sh full --tests tests/unit
  --env head_of_vibe` — 4073 tests, 121/123 modules:
  `tests.unit.test_bazzite_starter` is the committed baseline failure
  (`xdg-open` missing), and `tests.unit.test_core_cleanup` caught a ruff
  formatting finding in the changed `vibe_setup_opencode.py` (line 993). The
  formatting was applied (`ruff format --check src/vibe` — 56 files clean,
  `test_core_cleanup` 2 OK) and rechecked with focused checks; per the
  verification policy no second full run was spent on a formatting-only
  change. The unflagged `verify.sh full` exits 6 in this worktree because the
  runner-owned `.vibe/project.env` has no `VERIFY_TESTS` (known issue in
  `docs/known-issues.md`).

## Limitations

- The installed indicator turns green after a successful local install even
  without a `PATH` entry: the probe resolves `<HOME>/.local/bin` directly
  (B3). Agent runs and CLI invocations still depend on `PATH`: the setup
  process prepends only the detected user prefix, so a local install that
  ran while the global prefix was writable leaves `~/.local/bin` out of
  the server `PATH`. `~/.local/bin` normally holds the Vibe launcher and
  is therefore usually on `PATH`.
- The error output shown as *Original message* is capped by the harness
  (`_short`, 200 characters, whitespace collapsed) under the action's
  `OUTPUT_LIMIT` (4000) and passes the same redaction as the success path;
  real npm wording varies, so the human cause is derived by pattern
  (permission keywords plus target path). Path tokens of 32 or more
  characters are replaced by the existing secret redaction before extraction,
  so a very long target path can appear as `[entfernt]` in the cause; the
  ticket's `/usr/local` target (26 characters) is unaffected.
- The browser acceptance runs in German (the English *Installation
  completed.* absence is asserted within it); the `--prefix` argv is proven
  against the fake npm rather than a real registry install.
