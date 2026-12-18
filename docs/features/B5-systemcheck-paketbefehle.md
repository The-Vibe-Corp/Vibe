# B5 — System-check package commands come from a per-check mapping

Status: Completed (2026-12-18; reviews `docs/reviews/B5-review-4.md` and
`docs/reviews/B5-review-5.md`, both `Verdict: PASS`)
Ticket: B5 (bug) — system check offers package commands built from internal
check keys
Note on the ID: the older, closed B5 record ("package close workflow on merge
conflict") remains under [`B5.md`](B5.md); this record belongs to the new B5
under the reused ID.

## Problem

The packages transition card built its commands from the missing check keys
as if every key were a package name. Internal keys such as `harness` and
`opencode_version` therefore appeared in `sudo dnf install -y harness …`
lines, and `cryptography` was offered as a system package although the system
check doctor detail already recommended pip. Card and doctor disagreed.

## Cause

`vibe_guides.package_commands()` had no mapping from check keys to system
packages or Python packages and no knowledge of the doctor entries. It fell
back to passing the check key to the platform package manager, and it did not
tell the user when a command could not run without sudo or when there was no
package command at all.

## Solution

- `src/vibe/vibe_guides.py`
  - `_PACKAGE_MAP` maps tool keys (git, tmux, flock, curl, bwrap, npm and
    `python3`) to their system package names; the selected platform picks
    the package manager.
  - `_PYTHON_PACKAGES` maps `cryptography` to pip, never to the system
    package manager.
  - Internal check keys use the `remediation` and `label` of their doctor
    entry; without a remediation the entry has no command, no packages, and a
    note pointing to the doctor check row.
  - On immutable hosts, system packages produce no command (`container: true`)
    and a note pointing to Toolbx/Distrobox; Python packages (`cryptography`)
    still get their pip command and internal keys their doctor remediation.
  - Each entry carries an optional `note`; notes follow the requested card
    language (`de`/`en`, unknown falls back to `de`). Without sudo, package
    manager commands remain visible with a clear note, and Python packages use
    the user-local pip variant with a note. The "without sudo" note is attached
    only to commands that actually need `sudo` (never to `brew`/`winget`).
  - `card()` passes `doctor_entries` and the card language through and sets the
    card-level `privilege_note` only when at least one displayed command
    contains `sudo` (otherwise `""`), so a user-local pip command is not
    presented as needing administrator rights.
- `src/vibe/vibe_distro.py`
  - `sudo_available()` checks only whether sudo is available (binary present
    or process is root on Linux; true outside Linux). It never runs sudo.
  - `pip_install_command(package, sudo=None)` builds
    `python3 -m pip install [--user] <package>`.
- `src/vibe/vibe_cli.py`: the `cryptography` doctor remediation calls
  `pip_install_command()`, so the doctor detail and the transition card name
  the same command.
- `bin/web/nova-setup.js`: renders the optional `note` field of a command
  entry; older payloads without `note` render unchanged.

## Verification

- Coverage: `python3 -m unittest tests.unit.test_guides tests.unit.test_setup_systemcheck`
  checks the mapping per key/platform (no package manager line contains an
  internal key, `cryptography` is pip — also on immutable hosts, where only
  system packages have no command — notes in German and English) and that
  doctor detail and transition card produce the same `cryptography` command;
  `tests/browser/test_guides_ui.py` covers the rendered note in the setup UI.
- `python3 -m unittest tests.unit.test_guides tests.unit.test_setup_systemcheck`
  → 67 tests OK.
- `python3 -m unittest tests.unit.test_core_cleanup` → 2 tests OK.
- `ruff format --check src/vibe` → 56 files already formatted.
- `python3 scripts/check-import-manifest.py` → 137 files OK.
- `bash scripts/verify.sh quick` → exit 0.
- Browser case
  `tests.browser.test_guides_ui.GuideCardTests.test_packages_card_keeps_remaining_error_after_recheck`
  → 1 test OK.
- Full run: bare `bash scripts/verify.sh full` → exit 6 (read-only
  `.vibe/project.env` without `VERIFY_TESTS`, documented in
  `docs/known-issues.md`). Authorized substitute
  `bash scripts/verify.sh full --tests tests/unit` → 4084 tests, 121/123
  modules, exit 7 with two failures: `test_bazzite_starter` (reproduced
  identically on the baseline, pre-existing) and `test_core_cleanup` (green on
  the baseline, fixed afterwards). Final authorized run
  `bash scripts/verify.sh full --tests tests/unit --env head_of_vibe` (the
  invocation documented in `docs/features/GH-360.md`) → 4086 tests, 121/123
  modules, `BASELINE-OK` for the two known baseline modules
  (`test_bazzite_starter`, `test_run_autostop`), exit 0.

## Limitations

- `sudo_available()` is a presence check; it does not test whether the
  current user may actually use sudo. Commands are suggestions shown in the
  card and are never executed by Vibe.
- `pip install --user` remains an explicit user-run command; distribution
  policies (for example externally managed Python environments) are left to
  the user's environment and the doctor check result.
- Command labels come from the German doctor check entries (only `note`
  follows the card language), so the English card can show German labels — a
  known localization gap, unchanged by this package.
