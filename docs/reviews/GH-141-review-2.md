# Focused re-review — post-review correction in GH-141 (round 2)

**Scope of the correction under review** (all read-only):
1. `bin/web/i18n.js` — `DICTS.en` gained four entries: `"Projekt abheften": "Unpin project"`, `"Projekt anheften": "Pin project"`, `"Animationen: an": "Animations: on"`, `"Animationen: aus": "Animations: off"`.
2. `docs/import-manifest.json` — `bin/web/i18n.js` entry updated to `bytes: 161205`, `sha256: 1c544d95ef41e8c8d91fc679b5eb6cf73401fe3a7581c84537fa5afdcd7ac68c`.
3. `tests/unit/test_i18n_coverage.py` — added `setAttrTx`/`setAttrTxVars` literal-key audit (`_set_attr_tx_keys`, `test_every_set_attr_tx_key_has_an_english_entry`) plus an assertion in the collection test.
4. `docs/features/GH-141.md` — records the correction and now references the saved review file.
5. Delivery/review docs — reference to the saved review file.

## Verification performed against the correction

- **i18n.js entries:** confirmed present in the English dictionary block (lines 1129–1132 of the current file, closing brace at 1133). Values are English (`Unpin project`, `Pin project`, `Animations: on`, `Animations: off`); keys are distinct from all pre-existing entries (e.g. agent-level `Anpinnen`/`Loslösen`), so no duplicate keys were introduced. Usage consistency: `bin/web/nova-home.js:93` supplies the pin aria-label via ternary literals, and `bin/web/nova-core.js:124` selects the animation key — both now resolvable, matching the red-before/green-after audit story.
- **Manifest:** post-correction entry read back shows `bytes: 161205` and `sha256: 1c544d95ef41e8c8d91fc679b5eb6cf73401fe3a7581c84537fa5afdcd7ac68c` — exactly the value recorded in the correction. No mismatch found (recomputing the hash in-session was not possible; the supplied post-correction `check-import-manifest.py` → OK is the evidence).
- **Test:** the new audit is additive; the module now exposes 3 tests (collection + literal `tr()` coverage + new `setAttrTx` coverage), and the gallery module still exposes 5 tests. The focused totals reconcile (3 + 5 = 8 focused tests OK after correction). No existing assertion was weakened or removed.
- **Docs:** `docs/features/GH-141.md` Review section now links [`GH-141-review-1.md`](GH-141-review-1.md) and records the correction; the saved report ends with the plain-text final line `Verdict: PASS`.

## Findings on the correction

- No new scope: the correction is confined to the four missing English dictionary entries, the manifest refresh, the additive test, and the delivery-record update; no PNGs changed and no behavior beyond English attribute labels changed.
- No weakened test: the new `setAttrTx` audit only adds coverage (red before, green after with the four entries).
- No manifest mismatch: post-correction manifest values read back and consistent with the correction record; supplied post-correction check returned OK.
- Minor documentation note: `docs/features/GH-141.md` still showed the pre-correction focused-run line ("Ran 7 tests … OK") in its Verification section while its Review section reported the post-correction "8/8 focused tests OK" — wording-level inconsistency, no behavioral impact. Coordinator corrected the wording afterwards.

## Verification limits

- Git/shell commands were denied during this session, so no fresh `git diff` or test execution was possible; the correction was verified by read-back of the affected files and by the supplied post-correction evidence.

## Verdict

Verdict: PASS
