# GH-151 — Independent test agent report

Ticket: GH-151, branch `feature/korbat/gh-151`, start commit `390d1fd`.
The test agent did not modify repository files; its probe and logs were kept
outside the worktree.

## Existing coverage and gap

`tests/unit/test_github.py` already covers the token roundtrip, separate
project entries, path hashing, encrypted storage, corrupt JSON, a tampered
payload, permissions, and the legacy global token. The report identified
three gaps relevant to this ticket:

- No test asserted the version-2 payload format (`version`, 16-byte salt,
  12-byte nonce, GCM tag in `chiffrat`, no `mac`).
- No test decrypted a genuine version-1 payload produced by the start commit.
- The existing tamper test replaces the first character of the longest string
  field with `X`/`Y`. That is invalid hex, so it exercises the hex parser rather
  than GCM tag verification.

The ticket explicitly forbids test changes, so these gaps were covered by an
external probe instead of committed tests. The probe loads the start-commit
implementation from `git show 390d1fd:bin/vibe_github.py` and therefore
creates a real version-1 payload.

## Red phase (before implementation)

- `python3 -m unittest tests.unit.test_github.ProjectTokenStoreTest -v`
  → 11 tests, OK.
- `python3 -m unittest tests.unit.test_github -v`
  → 143 tests, OK.
- `bash scripts/verify.sh quick` → exit 0.
- `bash scripts/verify.sh package` → exit 0.
- Probe against the start state → 18 green, 3 required failures, 1 notice,
  exit 1. The failures were exactly: new payload reports `version 1`, an
  unknown version is interpreted as version 1, and a saved file carries
  `version 1`.
- Control run with an out-of-repository reference implementation
  (AES-GCM plus the version-1 branch) → 22/22 green and the complete
  `test_github` suite 143/143, showing the probe is not over-strict and the
  existing suite has no hidden version-1 format assumption.

## Final state

- `python3 /dev/shm/vibe-sandbox-997/gh151-probe/probe_gh151.py`
  → 22/22 green, exit 0. It checks version-2 format and exact roundtrip
  including Unicode; a genuine version-1 payload with Unicode; tampering with
  ciphertext/tag, salt, nonce, truncation, and `mac`; versions 0/3/-1 and a
  missing version; missing fields, non-dict payloads, and broken hex; the file
  path (read v1, save v2, flip one bit → empty string); and the retained
  legacy helpers.
- `python3 -m unittest tests.unit.test_github.ProjectTokenStoreTest -v`
  → 11/11 OK.
- `python3 -m unittest tests.unit.test_github -v` → 143/143 OK.
- `bash scripts/verify.sh quick` → exit 0 after the manifest update.
- `bash scripts/verify.sh package` → exit 0.
- `bash scripts/verify.sh full` (no flags) → exit 0, `BASELINE-OK`:

```text
Gesamt: 2905 Tests, 80/83 Module bestanden, 3 fehlgeschlagen
Fehlgeschlagene Module: tests.unit.test_private_server, tests.unit.test_project_guide, tests.unit.test_sandbox
BASELINE-OK: bekannte fehlgeschlagene Module:
  tests.unit.test_private_server
  tests.unit.test_project_guide
  tests.unit.test_sandbox
VERIFY_RESULT: mode=full tests=2905 failed_modules=3 baseline_ok=1 env=pi-aarch64-py3.14-namespaces
OK: Prüfung 'full' erfolgreich. (Exit 0)
```

The three failures match the committed baseline entries for the environment;
there was no new failure signature and no exit 7. They are sandbox, bwrap, and
namespace environment cases and do not touch token crypto or GitHub routing.
`tests.unit.test_github` passed 143/143 inside the full run.
