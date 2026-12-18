# Review round 1 — GH-369 (coordinator record)

> Provenance: the round-1 reviewer's verbatim report was not persisted to this
> repository when it was issued; this file is a coordinator record of that
> review's verdict and finding list, reconstructed from the review
> conversation. Finding numbers F9 and F10 could not be mapped back
> reliably. The complete, verbatim round-2 report covering the final state is
> `GH-369-review-2.md`.

## Verdict and findings

Round 1 returned **CHANGES REQUIRED** with two essential findings and nine
minor ones:

- **F1 (essential):** the verification section of `docs/features/GH-369.md`
  had to record the actual final evidence instead of a placeholder.
- **F2 (essential):** the feature change was missing from the living feature
  documentation `docs/features/current/ui-shell.md`.
- **F3–F11 (minor):** baseline record (`docs/baseline.md`), the
  `restart_required` contract (`not fresh AND required entry missing`),
  `_doctor_json` validation of non-empty doctor-contract arrays, detection
  gating in `vibe_setup.update()` (only `skip`/`sync`), the
  `run_command` keyword-only `stdin`/`isolate_group` contract with
  `DEVNULL` and process-group kill, the frontend re-check/refresh sequencing
  and 5 s poll decoupling with the new banner condition, the bash-only
  boundary documentation, wording fixes, and a code comment (F11).

## Resolution status at round 2

All findings above were addressed in round 2 and re-verified by the
independent round-2 reviewer, except F9/F10, which the round-2 reviewer could
not map from the available material (recorded as "not verifiable" there). The
round-2 review of the final state returned PASS.

Verdict: CHANGES REQUIRED
