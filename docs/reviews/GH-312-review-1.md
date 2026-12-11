# GH-312 review 1

**Ticket:** GH-312 — Vibe onboarding requires too many components
**Branch:** `feature/m0p/gh-312`
**Starting commit:** `2d1c3b1`
**Review basis:** complete working-tree diff of this package (8 modified files
plus the new `docs/features/GH-312.md`), the ticket file, and the observed check
output. This environment provides no separate reviewer agent, so the
coordinating agent performed the review against the full diff.

## What the change does

| Ticket item | Resolution |
|---|---|
| 1. `verify_files` / `sudo dnf install -y verify_files` | Doctor entry removed from `src/vibe/vibe_cli.py`; no remediation is emitted anymore. |
| 2. `!Acceptance files + checksums` | Same entry as 1 (label/hint); removed together. |
| 3. `!inside the container` / `distrobox enter android-dev` | `container` doctor entry removed. |
| 4. `!adb` / `platform-tools` | `adb` doctor entry removed; the sibling `android` CLI entry (same Android SDK environment) is removed as well. |
| 5. `/dev/kvm` | Doctor entry removed. |
| 6. `ANDROID_HOME set` | Doctor entry removed. |
| 7. `cryptography` missing, required for the key vault | New required doctor entry `cryptography`, based on `vibe_github.AESGCM is not None`, with the existing user-facing hint and the remedy `python3 -m pip install cryptography`. |

The DE/EN label maps in `bin/web/nova-setup.js` were aligned with the new
stable key set, and the grouping fixture in
`tests/unit/test_setup_systemcheck.py` was updated accordingly.

## Correctness and scope

- **Removal is complete.** A repository-wide search finds no remaining
  `verify_files`, `ANDROID_HOME`/`android_home`, `/dev/kvm`, `platform-tools`
  or `distrobox enter` references in the onboarding path, tests, or living
  documentation (Android sandbox device bindings are a different feature and
  remain untouched).
- **No dead code.** `run`, `getpass`, `shlex` and `in_container` are still used
  elsewhere in `vibe_cli.py`; only the doctor blocks were removed.
- **The new entry is observable.** A real read-only `doctor_entries()` run in
  this environment lists `cryptography` as `required` and OK, together with the
  remaining entries; it raises no exception.
- **Grouping stays key-based.** The frontend never derives a group from the
  translated label. The updated DE/EN maps cover exactly the keys the backend
  can emit, with identical placeholders.
- **Android projects are not weakened.** Their requirements live in the
  project template and sandbox device bindings, not in the general doctor.
- **Documentation matches.** `docs/INSTALLATION.md`, `docs/handbuch.md`,
  `docs/betrieb.md` and `docs/features/current/costs-diagnostics.md` no longer
  advertise KVM/Android/container/acceptance-file checks and name the
  `cryptography` row instead.

## Checks observed

- `ruff check src/vibe/vibe_cli.py tests/unit/test_setup_systemcheck.py` — OK
- `python3 -m unittest tests.unit.test_setup_systemcheck -v` — 10 tests OK
- `bash scripts/verify.sh quick` — exit 0
- `bash scripts/verify.sh package` — exit 0
- `bash scripts/verify.sh full` (final state) — exit 0, `BASELINE-OK`:
  `VERIFY_RESULT: mode=full tests=3932 failed_modules=5 baseline_ok=1 env=head_of_vibe`,
  117/122 modules passed. The five failing modules are committed
  `head_of_vibe` entries (test_bazzite_starter, test_install_lifecycle,
  test_private_server, test_run_autostop, test_sandbox).
- Two earlier exploratory full runs showed additional port/timing flakes in
  `test_costs` and `test_output_view_api`. Both modules passed standalone and
  in the final full run; no code change was made for them.

## Findings

- **Critical/High/Medium:** none.
- **Optional:** the `cryptography` remedy uses `pip`. On immutable systems pip
  may need a Toolbx/Distrobox container or the distribution package; the
  hint names the missing Python package and the error is explicit, so this is
  acceptable and documented.

Verdict: PASS
