# Review report — GH-379 (web project template)

**Repo:** `/home/nutzer/vibe-workspace/_logs/worktrees/vibe-GH-379-9g4_tvfo` (branch `feature/m0p/gh-379`, working tree, start commit 469b114)
**Reviewed:** `templates/web/{index.html,server.js,package.json,test/server.test.js}`, `docs/import-manifest.json`, `tests/unit/test_project_management.py:1783-1825`, `docs/features/GH-379.md`, and the surrounding code (`src/vibe/vibe_cli.py:1107-1199`, `src/vibe/vibe_projects.py:335-369`, `bin/web/nova-setup.js:257-317`).

**Verification limits:** this subagent had no shell tool (read-only: read/grep/glob only), so I could not rerun the unittest, `npm test`, or `check-import-manifest.py`, and could not recompute SHA-256 values. I verified what is verifiable statically, cross-checked against the reported runs, and explicitly flag what rests on supplied evidence only.

## Acceptance

| Criterion | Result | Evidence |
| --- | --- | --- |
| Description and generated files agree | PASS | `bin/web/nova-setup.js:262` (DE) and `:4863` (EN) promise "server and static files"; a web project now gets `index.html`, `server.js`, `package.json`, `test/server.test.js` (`tests/unit/test_project_management.py:1795-1808`). |
| A test checks the template's files | PASS | `tests/unit/test_project_management.py:1783-1825` creates a real project via `vibe new … web`, asserts the file set, name substitution, `package.json` scripts, `createServer`, and a non-empty template test. Red-first failure and green run were supplied. |

## Findings

### Blockers

None.

### Medium

None.

### Low

1. **Manifest change record omits the changed test file.** `docs/import-manifest.json:5-12` lists the four templates, `docs/features/GH-379.md` and the manifest itself, but not `tests/unit/test_project_management.py` (change at `tests/unit/test_project_management.py:1783-1825`). Other records do list their test files, e.g. `docs/import-manifest.json:134-137` (GH-360). No functional impact: `tests` is not in the manifest scopes (`docs/import-manifest.json:4041-4054`), so `check-import-manifest.py` cannot catch it. Suggest adding the path to the `dateien` list.

2. **Feature doc defers the quick result to a not-yet-existing review file.** `docs/features/GH-379.md:65` says `bash scripts/verify.sh quick` → "see `docs/reviews/GH-379-review-1.md`"; that file does not exist in the worktree (glob returns nothing) and the observed result (exit 0, manifest/syntax/no-secrets OK) is not stated. Suggest stating the result inline and linking the review once it is saved.

3. **Security-relevant server behavior has no automated test; the doc wording overstates coverage.** `templates/web/test/server.test.js:59-67` covers only `GET /` (200 + title) and one 404. The 405 handling (`templates/web/server.js:109-113`), traversal/dotfile rejection (`:57-68`) and symlink-escape rejection (`:82-86`) are untested. `docs/features/GH-379.md:70-71` says "the serving behaviour … is proven by the template's own npm test", which is broader than what that test proves (only basic GET/404). Suggest one extra case each (405, `/%2e%2e/…` → 404, `/.vibe/project.env` → 404) and narrower wording. Not blocking: the acceptance only requires a file-set test, and the E2E checked `.vibe/project.env` → 404.

4. **`{{NAME}}` is interpolated unescaped into HTML.** `templates/web/index.html:6,45`. `vibe new` restricts names to `[a-z0-9][a-z0-9_-]*` (`src/vibe/vibe_cli.py:1155`), but `vibe init` does not (`src/vibe/vibe_cli.py:1107-1116`) and passes the given name through `copy_tree`'s raw replace (`src/vibe/vibe_projects.py:350`). A directory name containing HTML would land verbatim in the start page. Low impact (local page, user-controlled input), but escaping the name or restricting it would be cheap.

5. **The template test can hang instead of failing.** `templates/web/test/server.test.js:68-71`: if the child exited before the `finally` block (e.g. a crash after startup makes `fetch` throw), `once(child, "exit")` waits for an event that already fired. Suggest `if (child.exitCode === null) await once(child, "exit");` and a per-test timeout.

6. **IPv6 `HOST` produces an invalid logged URL.** `templates/web/server.js:151-155` brackets only `"::"`/`"0.0.0.0"` (as `localhost`); `HOST=::1` logs `http://::1:PORT` instead of `http://[::1]:PORT`. Cosmetic; the test only uses `127.0.0.1`.

7. **Dotfile guarantee has a symlink edge case.** `templates/web/server.js:62` blocks dot segments in the request path, and `:82-86` only enforces containment in the root. A symlink inside the project pointing at `.vibe/project.env` would be served, so the claim "`.git`, `.vibe` stay unexposed" (`docs/features/GH-379.md:29-30`) holds only for direct paths. Requires an in-project symlink; low impact.

8. **No `.gitignore` for `node_modules/` in the web template.** `templates/web` ships no `.gitignore`; `ensure_gitignore` adds only `.vibe/` (`src/vibe/vibe_projects.py:364-369`), while `templates/web/AGENTS.md:5` tells agents not to commit `node_modules`. A template `.gitignore` with `node_modules/` would close that gap.

9. **Pre-existing wording, not introduced here:** `templates/web/AGENTS.md:5` offers `npm ci`, but the template ships no `package-lock.json` (`templates/web/package.json`), so `npm ci` would fail; `AGENTS.md:3` points to `VERIFY_QUICK/VERIFY_FULL`, which remain `echo TODO` (`templates/web/.vibe/project.env:4-6`, acknowledged at `docs/features/GH-379.md:73-75`).

## Checks that passed

- **Description/file agreement:** the `web` type description (`bin/web/nova-setup.js:262`, EN `:4863`) is now truthful; the first-package template's "Die Startseite lädt ohne Serverfehler" (`bin/web/nova-setup.js:285`) is satisfied by the shipped `index.html` + `server.js`. Decision A is explicitly allowed by the ticket ("… oder die Beschreibung wird ehrlich angepasst").
- **server.js correctness/safety (code review):** decode-once then split rejects encoded `..`, `%2f`, NUL and backslash (`:50-68`); `realpath` before serving rejects symlink escapes (`:76-86`); only regular files are streamed (`:87-90`); GET/HEAD only, HEAD ends after headers (`:97-113`); `PORT` validated (default 8080, `PORT=0` works), `HOST` defaults to `127.0.0.1` (`:11-15`); SIGINT/SIGTERM close connections and exit, with an unref'd 5 s fallback (`:157-167`); zero npm dependencies.
- **Test quality:** the new test is hermetic (same isolated env fixture as its neighbours, `tests/unit/test_project_management.py:1663-1683`), does not touch the running instance, and is a pure insertion — baseline file has 1968 lines, worktree 2012 (+44), with `test_cmd_init…` shifted from `:1783` to `:1827` and no other edits. It pins the produced file set, name substitution, scripts contract and non-empty template test. No existing assertion was weakened.
- **Manifest:** structural comparison against the baseline manifest (4024 → 4057 lines) shows exactly +33 lines = one 13-line `aenderungen` entry (`docs/import-manifest.json:3-15`) + four 5-line file entries (`:3938-3957`), nothing else. The `templates/web/AGENTS.md` (622 bytes, `250c63…`) and `.vibe/project.env` (347 bytes, `84b60e…`) entries are identical to the baseline. I independently recomputed the byte length of `templates/web/package.json` from its content: 220 bytes with trailing newline, matching the manifest (`:3944`). The remaining hashes rest on the reported `check-import-manifest.py` run (`OK: 141 Dateien`), which I could not rerun.
- **Scope discipline:** `bin/web/nova-setup.js` is untouched — its manifest entry (257091 bytes, `f00eb408…`) is identical in baseline and worktree, and line 262 is unchanged. `scripts/verify.sh` is identical, `scripts/verify_engine.py` has the same 957 lines and identical tail, `tests/verify-baseline.json` and `docs/verification-baselines.md` match the baseline line for line. `templates/web/test` contains only `server.test.js`; the worktree root has no stray artifacts.
- **No collateral unit-test breakage (static check):** the only tests globbing `templates/` target `AGENTS.md`/`.vibe/project.env` (`tests/unit/test_project_management.py:424,444,451,1971`, `tests/unit/test_project_agents.py:1187`, `tests/unit/test_documentation_contract.py:461`); none enumerates template files, so the new files cannot break them. `tests/unit/test_onboarding_api.py:40-49` builds its own minimal templates.
- **Feature doc accuracy:** every checkable claim in `docs/features/GH-379.md` (template contents, server behavior, package name rationale at `src/vibe/vibe_cli.py:1155`, test assertions, manifest contents, `echo TODO` limitation) matches the repo. Only the items under Low (forward link, broad "proven" wording) fall short.

Verdict: PASS
