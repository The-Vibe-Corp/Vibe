# Review Report — GH-334 (Round 1)

**Reviewed change set** (vs. start `c87013e`, branch `feature/korbat/gh-334`): `scripts/setup-vibe.py`, `tests/unit/test_setup_vibe.py`, `docs/features/README.md`, `docs/features/current/install-release.md`, `docs/import-manifest.json`, plus untracked `docs/features/GH-334.md`. The complete set was established via `git status --short` and `git diff c87013e` and fully inspected; no other modified or untracked files exist. Report language per project rule is English.

## Findings per checkpoint

**1. Ticket requirement met, no circumvention — PASS.**
`install_commands` (setup-vibe.py:1059–1096) builds `npm install -g @opencode/cli` (line 1093) and the pi command (line 1095) as bare argument lists without the privilege prefix, including `prefix=None`. System-package commands keep the prefix (dnf/apt line 1091, winget line 1076). No hidden sudo: the only remaining `sudo` in the file is `privilege_prefix` (line 1056) and pre-existing message texts; no `shell=` anywhere. Cross-surface check confirms no other path reinstates the bug: harness install (`src/vibe/vibe_harness.py:247–250`) and the official-install hints (setup-vibe.py:259, 492) are unprefixed npm, and guide cards map only system packages (`src/vibe/vibe_guides.py:46–62`). The docstring's "niemals eine Shellzeile" still holds.

**2. Behavior of adjacent paths — PASS, one documented trade-off.**
- *System packages/Windows/immutable:* unchanged. Windows `privilege_prefix` always returns `[]` (line 1050–1051), so the new `prefix is not None` gate (line 1072) is behaviorally inert; immutable hosts early-return `[]` (lines 1068–1069) exactly as before.
- *No duplicates/losses with rights:* opencode/pi have `packages: {}` (lines 841, 855), so they can never enter the manager branch — no duplication possible; `node` is manager-only.
- *No false "no rights":* the display fallback (lines 2599–2602) and the `no_privileges` execution message (lines 2674–2676) now trigger only when nothing can be installed (system-only, no rights) — matching the old contract; `install_commands(info, ["git"], None) == []` is asserted in the existing test (test_setup_vibe.py:427).
- *Command loss in the mixed no-sudo case:* when system packages and npm tools are both missing without root/sudo, system-package commands are omitted from display and execution (npm-only list is non-empty, so no fallback and no note). The user still sees missing tools in the report and the final `incomplete` message with exit 2 (lines 2809–2817). This is honestly documented in GH-334.md "Limitations" and install-release.md — see Minor suggestion below.
- *npm prefix semantics:* `npm install -g` can still fail (EACCES) when the global prefix is root-owned; the code reports the failure and exits 2. The docs make no false success claim — see Minor suggestion below.

**3. Tests behavioral and not weakened — PASS.**
Only one existing assertion changed (test_setup_vibe.py:393–397) and it encodes exactly the intended behavior change, with an explanatory comment; all other existing tests are untouched (lines 362, 370, 379, 422–427, 429–438, 454–464 verified unchanged). New cases cover the core fix, pi, `prefix=None`, Windows, and — behaviorally, through `main()` — both the consent and `--install-deps` paths, asserting the executed command list and the printed output (`assertNotIn("sudo npm install", ...)`, test lines 1069–1112). Both new expectation sets would fail on `c87013e` (old code prefixed npm and returned `[]` for `prefix=None`), consistent with the documented red run. Supplied results: focused run 48 tests OK, `verify.sh package` exit 0, `verify.sh full` exit 0 (4036 tests, 123/123 modules). I did not rerun checks (read-only review); manifest hash consistency rests on the supplied `check-import-manifest.py` pass (135 files), which deterministically verifies size/SHA-256 — I could not recompute the hash myself (shell restricted to git).

**4. Docs and manifest — PASS.**
GH-334.md is proportional and accurate; its "Decisions" section matches the actual `main()` logic (fallback reachability, note semantics), and the limitation is stated honestly. README list entry and install-release.md text are correct. The manifest gained a consistent `aenderungen` entry (self-listing matches established convention, e.g. GH-297/GH-320) and an updated files-array entry for setup-vibe.py (121146 bytes, sha `92e59af4…`).

**5. Other risks — none found.** The Windows gating and the reordered early returns are semantically neutral; `install_commands` has no callers outside setup-vibe.py and the tests.

## Blockers

None.

## Non-blocking suggestions (optional)

1. **Minor (suggestion):** In the no-sudo mixed case, the omitted system-package commands are silent (no note, no copyable command). Consider one output line naming the skipped packages; the trade-off is already documented (GH-334.md:47–50), so this is polish only.
2. **Minor (suggestion):** GH-334.md/install-release.md could note that a root-owned global npm prefix (EACCES) is an environment-level exception the setup then reports as a failed command.
3. **Minor (suggestion, coverage):** No CLI-level test with `has_sudo=False` (prefix `None`) exercising the changed display composition, and no direct immutable+npm case; both are low-risk because `install_commands` is directly unit-tested for `None` and the immutable early return predates this change. The manifest `grund` also omits the changed test file that some recent entries name under "Tests:" — cosmetic convention variance.

Verdict: PASS
