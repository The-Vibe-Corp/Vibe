# Review Report — GH-207 "Bump version number" (Round 1)

**Change set reviewed:** worktree `vibe-GH-207-l5s3gdaz`, branch `feature/korbat/gh-207`, HEAD `a6118b3` (starting commit), 17 modified + 1 untracked paths, exactly matching the supplied change set description. Full diff (`git diff`) inspected per file; `docs/features/GH-207.md` read in full.

**Methods and evidence gaps:** Full suites were not re-run by me (this reviewer's shell is restricted to read-only git commands); all check outputs (manifest check, quick, full/BASELINE-OK, 23 focused tests) are **supplied results**, treated as such. I independently verified the hash, content, test couplings, baseline wording, and doc consistency by direct inspection, and computed the SHA-256 myself (pure-JS implementation validated against the standard `abc` test vector). No material evidence gaps.

## Satisfied criteria

- **Version bump correctness (VERSION, manifest):** `VERSION` is exactly `0.20.0\n` (7 bytes). Independently computed SHA-256 `8da6a2ee5c36bb2770de645cbcd689209f5935b380d68729e107d0250a633b53` matches the manifest entry exactly, and the old value corresponds to `0.18.0\n` — both old and new manifest bytes/hash entries are correct. The diff touches only two manifest locations: the VERSION hash line and the new `aenderungen` record, so `version`, `stand`, `quelle`, `hinweis`, and `scopes` are unchanged as claimed. The new record is newest-first, structurally identical to sibling records, and dated 2026-12-05. JSON validity is implied by the supplied `check-import-manifest.py` run (`OK: 103 files`) — that script exits 1 on `JSONDecodeError` — and the diff is a clean structural edit.
- **No new/changed tests:** the diff contains no test files. Repository coupling was verified at the source: `test_repository_ships_a_concrete_version_file` (test_install_lifecycle.py:196) only asserts `^\d+\.\d+\.\d+$` against the real `VERSION`; the only manifest coupling is `RepositoryManifestTest::test_repository_matches_committed_manifest`, which runs the checksum script. All other `0.18.0`/`0.19.0` occurrences in tests are fixture kit versions the tests write themselves — not hardcodes of the repository version. "It should be possible to bump manually without failing existing tests" is supported by the supplied quick (exit 0) and full (exit 0, BASELINE-OK, 3036 tests) runs.
- **Manual bump documented and reproducible:** new `## Version bump` section in `docs/features/current/install-release.md` describes exactly the steps taken in this change set (x.y.z value, refresh bytes/sha256, add `aenderungen` record, quick/full stay green). Anchor `#version-bump` in GH-207.md resolves correctly.
- **Doc integrity:** all 12 `docs/features/current/*.md` status lines now read `vibe 0.20.0` (glob confirms exactly 12 such files — none missed); `handbuch.md`, `betrieb.md` (header + release archive example), and `grenzen.md` updated. No residual `0.18.0` remains in any current doc. Dated records (`checkliste.md`, `abnahme-bazzite.md`), historical feature docs (`V-018`, `V-020`, `GH-122`), and `docs/reviews/**` correctly retain `0.18.0` and were not falsified. No production code changed.
- **GH-207.md claims match evidence:** every claim cross-checked — VERSION content/bytes, manifest scope of change, the four baseline modules wording, named focused tests all exist (`test_source_version_is_used_and_no_commit_is_invented` test_release.py:107, `test_health_identifies_vibe_and_instance_without_secrets` test_web_api_security.py:181, plus the two repository tests). `tests/verify-baseline.json` under the configured `VERIFY_ENV=pi-aarch64-py3.14-namespaces` lists exactly `test_code_quality`, `test_private_server`, `test_sandbox`, `test_project_guide`, and `VERIFY_QUICK` is exactly manifest + syntax + secrets — the BASELINE-OK and quick-mode descriptions in the evidence doc are accurate. `docs/known-issues.md` documents the code-quality findings and the nested-bwrap skip as cited.

## Blockers

None.

## Suggestions (non-blocking)

- **[Suggestion]** `scripts/check-import-manifest.py:79` does not treat `aenderungen` as a required key, so the gate cannot fail if a future bump omits the change record that `docs/features/current/install-release.md` documents as a step. The current record is present and correct; consider extending the script's required keys or adding a check in a future ticket if the convention should be machine-enforced.

Verdict: PASS
