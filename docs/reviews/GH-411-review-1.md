# Independent review report — GH-411

**Scope:** complete working tree of `vibe-GH-411-ayz2ni9q` (branch `feature/m0p/gh-411`) compared against the package start state, using the provided start-state copy at `../vibe-GH-411-ayz2ni9q-baseline` (this session has no shell tool, so no `git diff`/test execution was possible; each changed file/region was compared by reading both versions).

## Required checks

| Check | Result | Evidence |
|---|---|---|
| `platform.sudo` in `/api/setup/security` (C1) | PASS | `src/vibe/vibe_web.py:2272` `platform["sudo"] = bool(vibe_distro.sudo_available())`; `vibe_distro` already imported (`:33`); the value is returned for GET and POST because both go through `_setup_security_view` (`:2343`, `:2434`, `:2453`). New test at `tests/unit/test_setup_security.py:519-552` patches `sudo_available` and asserts identity of the bool. |
| `linux_no_bwrap` panel: only-sandbox line, sudo/no-admin line, unconditional `data-nv-sandbox-no-admin` (title + 3 paragraphs) (C2) | PASS | `bin/web/nova-setup.js:3352` (only-sandbox), `:3365-3368` (`data-nv-sandbox-sudo`, branches on `platform.sudo === false`), `:3369-3375` (block outside any condition, title + exactly 3 `<p>`). `nvSecurityPlatform` forwards `sudo` (`:546-547`, `:553`). |
| Install guide unchanged (C2) | PASS | `nova-setup.js:3354-3363` vs baseline `:3349-3358`: title, instruction, distro line, command block identical. |
| `securityUnavailable` without Docker/Podman/WSL recommendation (C4) | PASS in substance; see note 1 | `nova-setup.js:3337-3345` replaces `Nutze Docker, Podman oder WSL.` with the only-sandbox sentence and the Windows/WSL + macOS sentence. |
| Server remediation analogous (C5) | PASS | `src/vibe/vibe_web.py:2274-2284`; the old per-OS `Docker/Podman/WSL` texts are gone (baseline `:2277-2288`). |
| Hint `security_no_sandbox` in frontend and server (C6) | PASS | `src/vibe/vibe_setup.py:369`; `bin/web/nova-setup.js:78`; EN/DE at `:5258`/`:5690`. Message `Auf diesem System ist keine Sandbox verfügbar.` unchanged (`vibe_setup.py:368`). |
| Header warning label (C7) | PASS, logic unchanged | `bin/web/nova-core-shell.js:216` uses `Keine Sandbox aktiv – Agenten ohne Schreibgrenze`; EN/DE entries `:110`/`:115`. `NV.applySandboxWarning` (`:136-149`) is byte-identical to baseline `:134-147`, i.e. visibility is still `consent && !active`. |
| Docs + new `docs/features/GH-411.md` (C3) | PASS | `docs/handbuch.md:180-181,187`; `docs/INSTALLATION.md:99`; `docs/features/current/security-sandbox.md:74-89`; `docs/features/README.md:170`; `docs/features/GH-411.md` (English, correct links). |
| "Not just a test environment" statement | PASS | UI DE/EN `nova-setup.js:3374` / `:5256`; `handbuch.md:180`; `INSTALLATION.md:99`; `security-sandbox.md:82-83`; `GH-411.md:65-68`. Wording matches the actual cause (no write boundary because bubblewrap is missing). |
| i18n coverage DE+EN for all new `tr()` keys | PASS | Every new literal key has an EN entry (`nova-setup.js:5249-5258`, `nova-core-shell.js:110`) and a DE entry (`:5681-5690`, `:115`). No old string is reused as a new key. |
| Only the tester changed tests | Content PASS; authorship not verifiable | The four test files are the only ones that reference GH-411 (`test_i18n_coverage.py:379`, `test_setup_security_ui.py`, `test_ui_language_consistency.py:938`, `test_setup_security.py:519`). All observed changes are additive/strengthening: the contract-shape test only adds `sudo` assertions (`test_setup_security.py:703-705` vs baseline `:665-668`), the browser test still asserts Docker/Podman/WSL appear and additionally asserts the old recommendation is absent (`test_setup_security_ui.py:1224-1229`), and no existing assertion was removed. |
| Consent/warning logic unchanged | PASS | JS consent block identical (`nova-setup.js:3400-3421` vs baseline `:3384-3405`); `consent_required` expression identical (`vibe_web.py:2332`); `_security_probe` consent branches identical (`vibe_setup.py:355-394`). |
| `platform_state()` unchanged | PASS | `src/vibe/vibe_sandbox.py:680-709` identical to baseline `:680-709`. |
| No secrets/placeholders introduced | PASS | No `TODO`/`FIXME`/placeholder in the changed regions (the only `TODO` in `vibe_web.py:3524` is pre-existing, baseline `:3528`); no credentials or tokens in the new texts/docs. |
| `docs/import-manifest.json` updated | Structurally PASS; hashes not recomputable here | New `aenderungen` entry `docs/import-manifest.json:3-23` lists exactly the 14 files of the changeset. Recorded byte counts are consistent with the observed deltas: nova-setup.js 282691→288562 (+5871), nova-core-shell.js 38471→38737 (+266), vibe_setup.py 31606→31638 (+32), vibe_web.py 201775→201607 (−168) (`:3745-3747,3845-3847,4160-4162,4215-4217` vs baseline `:3724-3726,3824-3826,4139-4141,4194-4196`). The +21-line offset after the new entry matches the entry's size, and `stand`/`scopes` are unchanged as in the baseline. |
| Docker/Podman consistency in `docs/grenzen.md`, `docs/betrieb.md` | No contradiction | `betrieb.md` only describes bubblewrap (`:213-220`). `grenzen.md:58-59` says WSL2/Docker are needed on Windows for `tmux`/`flock` of agent runs — that is about the runtime environment, not a sandbox backend, and does not contradict "not used as a sandbox". `INSTALLATION.md:11` likewise lists Docker/Podman as optional general prerequisites. Historical records (`docs/features/GH-291.md:61`, `F6.md`) keep the old wording, which is the documented convention for historical records. |

## Minor observations (non-blocking)

1. **Literal contract wording vs. WSL**: C4 says "securityUnavailable ohne Docker/Podman/WSL-Empfehlung", but `nova-setup.js:3343` (and `vibe_web.py:2281-2283`) still mention WSL. It is not a sandbox substitute recommendation: it says Vibe can run in WSL and bubblewrap can be installed there. This is consistent with the ticket's intent, the docs (`handbuch.md:181`) and the contracted test (`test_setup_security_ui.py:1227-1229`), so I do not treat it as a blocker.
2. **`sudo` detection is presence-based**: `vibe_distro.sudo_available()` returns true when the `sudo` binary exists or the process is root (`vibe_distro.py:144-164`, unchanged). An account with `sudo` installed but no sudoers rights therefore sees the generic line `Der Befehl braucht Administratorrechte (sudo).` instead of the no-admin line. The unconditional no-admin block still explains the practical consequences. This follows C1 and the pre-existing helper, so it is a limitation, not a defect of this package.
3. **`other` platform**: the consolidated remediation (`vibe_web.py:2279-2284`) now names Windows/WSL and macOS even for unknown systems; the old branch pointed to "Linux with bubblewrap". This is recorded as a limitation in `GH-411.md:98-100`.
4. **Dead translation entries**: the old hint/recommendation strings remain unused in `bin/web/i18n-en-2.js:699` and `i18n-de-2.js:655`. Harmless, and those files are not part of this changeset.

## Limitations of this review

- No shell/command tool was available in this session: I could not execute `git diff`, the unit/browser suites, `bash scripts/verify.sh quick`, or `scripts/check-import-manifest.py`. I relied on content comparison against the baseline copy; the supplied green results are tester/orchestrator evidence, not my own.
- SHA-256 values in the manifest could not be recomputed (no file access from the Code Mode runtime); only their structure and the byte-count arithmetic were verified.
- Authorship of the test-file changes cannot be established from file content alone.

No correctness, contract, i18n, documentation, or hygiene blocker was found in the working tree.

Verdict: PASS
