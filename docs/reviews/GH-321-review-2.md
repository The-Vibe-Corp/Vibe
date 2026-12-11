# Focused Re-review — GH-321 (round 2)

## Summary

Round-1 blocking finding **M1 is verified fixed**. No regressions were found in the change set since round 1. Remaining finding counts: Critical 0 / High 0 / Medium 0 / Minor 1 (non-blocking S1, unchanged).

## M1 verification — PASS

- **Trilium note exists and matches the claim.** Read-only Trilium MCP lookup by ID returned note `xW7u9DHWtoT9`, title `GH-321 Subagenten-Rechte pro Agent in der Oberfläche`, type `text`, parent `IjRpjYJTtqam` (the "Features" parent under "vibe"). Content is German and covers: realized scope (wizard/editor control, none/all/custom, eligible global agents, disabled project scope, change-only sends, preset default and B7 preservation, Vibe/F32 limits), a numbered "So benutzt du es" how-to, and verification evidence (12 browser tests, quick/package exit 0, full BASELINE-OK 3952 tests, reference to the round-1 report).
- **Delivery record corrected.** `docs/features/GH-321.md:72-76` now records round 1 as `Verdict: CHANGES REQUIRED`, that M1 was the sole blocker and was resolved by creating the page, and that S1 is deferred as non-blocking; `:86-87` now gives the note ID alongside the German title and parent.
- The round-1 report itself (`docs/reviews/GH-321-review-1.md`, untracked) ends with `Verdict: CHANGES REQUIRED` and lists exactly M1 (Medium) + S1 (Minor), consistent with the delivery record.

## Regression check — PASS

`git diff b7b4d03 --stat` is unchanged from round 1: `nova-agents.js` 141 lines (139+/2-), `agents-models.md` 23+, `import-manifest.json` 12 lines (10+/2-), `test_agents_ui.py` 440 lines (437+/3-). I re-read the full diffs of all four files; they are identical to the round-1 content, so the previously verified contract areas remain intact: wizard modes/payload forms (`nova-agents.js:75-133,545,617-627,650-655`), editor prefill/change-only sends/project scope/raw mode (`:778-822,929-949,1134-1140`), browser assertions, manifest entry and refreshed hash fields (`docs/import-manifest.json:2954-2961,3022-3029`), and living docs. New untracked files are only the delivery record and the round-1 review — no source or test changes.

## Remaining optional suggestion (non-blocking, unchanged from round 1)

**S1** — Add a browser case for the Vibe-agent self-exclusion UI (`nova-agents.js:93-100,782-784`) and the custom-with-no-selection save path. Server-side F32 remains covered by existing unit tests. No behavior defect observed; it does not block handoff.

## Verification limits

Tests and `verify.sh` were not executed by me (read-only review); their results are carried from the supplied evidence and round 1, and the test file is unchanged. Manifest SHA-256/byte values were not independently recomputed (hashing commands unavailable in this session) and are likewise unchanged from round 1.

Verdict: PASS
