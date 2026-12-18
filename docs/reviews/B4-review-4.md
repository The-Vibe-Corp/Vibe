# Review report B4 (round 4) — Setup "Install now" reports success despite a failed install

**Package:** B4 · **Branch:** `feature/m0p/b4` (per ticket/handoff) · **Starting point:** `ed244ec`
**Method:** read-only review. In this session no shell/git tool is available, so I could not run `git status`/`git diff` or any test; I compared every changed file with the package-start copy at `/home/vibe/vibe-workspace/_logs/worktrees/vibe-B4-vhkfrwaf-baseline` and read the ticket, `SPEC.md`, `AGENTS.md`, and the supplied evidence.

**Summary:** Critical 0 · High 0 · Medium 0 · Minor 8. No acceptance criterion is violated in the delivered code paths; the remaining points are documentation, test-strength, and edge-case polish.

## Findings

### Critical
None.

### High
None.

### Medium
None.

### Minor

1. **`already` is checked before the exit code.** `src/vibe/vibe_setup_opencode.py:969-979` treats `result.get("already")` as success before looking at `code`. Today `vibe_harness.install()` sets `already` only together with `code: 0` (`src/vibe/vibe_harness.py:275-282`), so no live false-success path exists; but if an installer ever returns `{"already": True, "code": 13}` (injected dep, future harness), the action would answer `ok: true` with "OpenCode ist bereits installiert." despite a non-zero exit. Recommend checking `code != 0` first (or `already and code == 0`).

2. **A failed install with empty installer output yields no "Originalmeldung".** `src/vibe/vibe_setup_opencode.py:968-978` passes `output` (possibly `""`); `src/vibe/vibe_web.py:2657` then omits the field, and `bin/web/nova-setup.js:1582-1588, 2545-2550` renders the details block only for non-empty text. The message would be "Installation fehlgeschlagen (Exit N)." with no original. Real npm failures print output, so impact is low; a fallback (`output or message`) would make the acceptance criterion unconditional. Related: when an installer returns a non-dict, `code` is `None` and the message reads "Exit None" (`vibe_setup_opencode.py:965-977`).

3. **Effective original-output limit is 200, not 4000; the `npm error path` regex cannot match in production.** `vibe_harness._short` (limit 200, whitespace collapsed, `src/vibe/vibe_harness.py:38,288`) already truncates the installer output before `_run_install` applies `OUTPUT_LIMIT = 4000`. `docs/features/B4-install-erfolg-trotz-fehler.md:43-44` therefore claims a 4000-char cap that does not exist. Because the harness output is one line, `INSTALL_PATH_RE` (`^npm error path`, `vibe_setup_opencode.py:65`) can never match production output; only the `/usr/local…` fallback (`:66,:941`) names a path. The ticket's EACCES-on-/usr/local case works, but a permission failure on another path reports "Keine Schreibrechte" without the target.

4. **AK3 depends on `~/.local/bin` already being on `PATH`, and the limitation text contradicts itself.** `vibe_harness.install_local` (`vibe_harness.py:294-309`) installs to `~/.local/bin`, but nothing adds that directory to `PATH`; the probe resolves only `PATH` (`install`, `:283-290`). The browser/API tests simulate a PATH-visible binary (`tests/unit/test_setup_opencode_api.py:153-154`, `tests/browser/test_setup_ui.py:2475`). The delivery record admits this but says "the step's installed indicator turns green" while the probe can report missing (`docs/features/B4-install-erfolg-trotz-fehler.md:139-142`) — if the probe reports missing, `openCodeStatusValues` sets the dot to `bad` (`bin/web/nova-setup.js:1506`), never green. Non-blocking because Vibe's own launcher lives in `~/.local/bin` (`docs/features/F6.md:161`), so that directory is normally on `PATH`; still, the sentence should say "stays red", and the panel gives no hint when it bites.

5. **Prefix proof is weaker than the tests claim.** `tests/unit/test_setup_opencode.py:602-641` documents that the local variant "conveys the user directory (.local) to the injected installer", but `conveyed` is true whenever the injected `install_local` recorder was called (`:629-634`) — it proves the local dependency was used, not the prefix. `tests/unit/test_setup_opencode_api.py:537-543` only asserts `prefix.endswith(".local")`, which an unexpanded literal `"~/.local"` would also satisfy; no test pins `$HOME/.local`. `tests/unit/test_harness.py` has no case for `setup_plan(prefix=…)`/`install_local`. Recommend `assertEqual(str(self.home / ".local"), prefix)` plus one harness-level argv test.

6. **Local consent flag survives a tab switch.** `bin/web/nova-setup.js:902-903` declares `installLocalConsentOpen`; `selectStep` resets only `installConsentOpen` (`:4437-4444`). Leaving the OpenCode step with the local dialog open and returning shows the dialog again.

7. **Three documentation statements do not match the tree.**
   - `docs/features/README.md:249`: "B4.md has two such follow-ups; each links from an appended section in the plain file" — only this third package is appended to `B4.md` (`docs/features/B4.md:203-218`); `B4-install-leerer-laufzustand.md` has no section there.
   - `docs/features/B4.md:216-217`: "rounds 1–3 belong to the earlier B4-install-leerer-laufzustand package" — rounds 1–2 belong to the Pi-harness B4 (`docs/reviews/B4-review-1.md:1-6`, `B4.md:174-182`); only round 3 belongs to install-leerer (`docs/reviews/B4-review-3.md:1-3`).
   - `docs/features/current/ui-shell.md:63-64`: "raw installer output" — it is redacted and truncated (`vibe_setup_opencode.py:120-130, 968`).

8. **User-facing docs still describe only the global install.** `docs/handbuch.md:144,153-155`, `docs/INSTALLATION.md:89`, `docs/OPENCODE.md:5-13`, and the API inventory `docs/baseline.md:265` (still lists only `install`, `test_request`, `add_key`, `select_key`, `select_model`, `test_auth`) do not mention the new local button/action. The living feature doc was updated, so this is a suggestion, not a rule violation. Cosmetic companion: the error feedback tags every error's original block as kind `install` (`bin/web/nova-setup.js:1638-1644`).

## Acceptance criteria

| AK | Result | Evidence |
| --- | --- | --- |
| Exit code ≠ 0 → no "Installation completed." and no green step | **Met** | `_run_install` raises `SetupOpenCodeError(500,"install_failed")` on non-zero (`vibe_setup_opencode.py:962-980`); `_error` answers `ok:false` (`vibe_web.py:1634-1645, 2650-2658`); `openCodePost` only returns an answer when `ok !== false` (`nova-setup.js:2545-2557, 2581-2601`); browser test asserts the text absent and `data-state="bad"` (`test_setup_ui.py:2535-2539`). No frontend fallback can turn this into success. |
| "Original message" non-empty | **Met for the ticket case** | Error JSON carries top-level `output` (`vibe_web.py:2657`), rendered as the `Originalmeldung` details (`nova-setup.js:1640-1643`); API and browser tests assert EACCES//usr/local content. Caveat: empty installer output produces no original (Minor 2). |
| Clicking the local variant installs and turns the step green | **Met when `~/.local/bin` is on PATH** | Server-fixed argv `npm install -g @opencode/cli --prefix <expanded ~/.local>` (`vibe_harness.py:240-309`); action consent-gated (`vibe_setup_opencode.py:989-993`); API test proves `--prefix …/.local` in the npm argv log and state A→D (`test_setup_opencode_api.py:517-548`); browser test proves the installed dot becomes `data-state="ok"` (`test_setup_ui.py:2553-2574`). PATH caveat: Minor 4. |

The "Soll" item "exit code determines the status" holds: `_success` is returned only for `already` (which the current harness couples with exit 0) or `code == 0`; a post-failure probe never converts the failure into success because `_run_install` ignores `probe`.

## Correctness, security, robustness

- **Prefix cannot come from a caller.** The setup action reads only `consent` from the body; `_post_harness` calls `vibe_harness.install(...)` without a prefix (`vibe_web.py:2595`); `install_local` fixes `LOCAL_PREFIX` server-side (`vibe_harness.py:294-309`). The generic `prefix` parameter of `setup_plan`/`install` is an internal API, not reachable over HTTP.
- **No shell, no injection.** The command remains an argv list (`vibe_harness.py:240-290`); a HOME containing spaces stays one argv element.
- **Redaction.** `output` passes `_short` → `_redact_secrets` before it reaches the error (`vibe_setup_opencode.py:120-130, 968`); `_error` additionally redacts the web token from the message (`vibe_web.py:1641`). No secret is added to logs, argv, or messages.
- **Frontend rendering** of the cause and original uses text nodes (`el`/`pre`), not `innerHTML`; server text cannot inject markup.
- **HTTP error, not a 200 failure payload**, is used consistently with the module's other domain errors; `api()` returns POST error JSON, so the original output survives to the UI (`nova-core-base.js:39-62`).

## Verification-evidence check

- **Counts are internally consistent.** 69 unit/API tests = 54 (`test_setup_opencode.py`: 51 baseline + 3 new) + 15 (`test_setup_opencode_api.py`: 13 + 2). Browser 40 = 7 base + (7 inherited + 10 own) + (7 + 3) + (5, with 7 inherited disabled) + 1 new class. The five new cases explain the red-phase "4 failures + 1 error".
- **No existing test was deleted or renamed.** Method inventories of all three test files are baseline ∪ new, in the same order; the line offsets are constant insert shifts (+121, +25, +77), consistent with insert-only edits. Existing test bodies inspected at the shift boundaries are byte-identical in content.
- **Full run.** `tests.unit.test_bazzite_starter` is indeed in the `head_of_vibe` baseline (`tests/verify-baseline.json:34-40`), so only `test_core_cleanup` (ruff formatting in the changed file) was a new failure; the record states it was fixed and rechecked with focused runs (supplied, not rerun here). `verify.sh full` without flags exiting 6 matches the read-only `.vibe/project.env` having no `VERIFY_TESTS` (confirmed) and the pre-existing known issue (`docs/known-issues.md:86-101`).
- **`quick`/`package` exit 0** is supplied. `quick` includes `scripts/check-import-manifest.py`, which verifies bytes and SHA-256 (`scripts/check-import-manifest.py:116-137`), so a green quick implies the four refreshed program-file entries match. I could not recompute the hashes in this session (no shell), so this rests on the supplied result, not my own observation.

## Documentation and manifest

- The delivery record is substantial and mostly accurate; it is indexed in `docs/features/README.md:219`, the plain `B4.md` was only appended to (older evidence preserved), and the living bullet in `docs/features/current/ui-shell.md:60-71` describes the new behavior. The inaccuracies are the ones in Minor 3, 4, 7 and 8.
- The manifest's B4 `aenderungen` entry lists all twelve changed files and the four program files have `files` entries (`docs/import-manifest.json:4-21, 3407-3410, 3542-3545, 3652-3655, 3702-3705`). Hash/byte correctness could not be independently verified here.

## Scope

The production changes are limited to the install path: shared `_run_install`, the `install_local` action and its dependency, the optional `prefix` in the harness plan/install, the `extra` field in `_error`, and the corresponding UI feedback/button/i18n. No unrelated refactor, dead code, or speculative abstraction was found. Test changes are insert-only additions. The `docs/features/B4.md` append does not overwrite the older package's evidence.

Verdict: PASS
