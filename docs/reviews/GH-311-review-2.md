## Focused re-review — GH-311 (round 2)

**Change set inspected:** `git diff 272903f` plus untracked `docs/features/GH-311.md`. The documented doc-only delta covers `docs/INSTALLATION.md`, `docs/handbuch.md`, `docs/baseline.md`, `docs/betrieb.md`, `docs/features/current/costs-diagnostics.md`, `docs/features/current/ui-shell.md`, `docs/features/README.md`, `docs/features/GH-311.md`, and `docs/import-manifest.json`. No production code or tests were modified in this round; the GH-311 manifest entry lists the tracked changed files plus the new ticket evidence doc, and the package evidence notes the documentation correction.

**Supplied verification evidence (not run by this review):** `bash scripts/verify.sh quick` exit 0; `bash scripts/verify.sh package` exit 0 (142 manifest files OK, syntax OK, secrets OK); prior `bash scripts/verify.sh full` in this package `BASELINE-OK` (4720 tests, 116/126 modules passed, 10 baseline-accepted failures).

### Round-1 blocker — resolved

The single blocker (living docs describing Java as an optional `vibe doctor` check and old German CLI markers) is fixed across all affected living docs:

- `docs/INSTALLATION.md:113` — optional group now cites free disk space only; adds the English CLI default (`OK`/`FAIL`/`HINT`, failed optional → `HINT`), `--lang de` localizing only entry labels and hints, and the dashboard's active-UI-language localization with German `Hinweis` tag and `HINW`/`FEHL` pills (`HINT`/`FAIL` in English).
- `docs/handbuch.md:219` — removes Java from the optional group, states that environment-view entries are localized in the active UI language with `HINW`/`FEHL` (`HINT`/`FAIL` in English), and describes the English CLI default with `--lang de` limited to entry texts while heading, status words, and usage stay English.
- `docs/features/current/costs-diagnostics.md:59-80` — lists only general doctor checks, explicitly excludes Android/KVM/container/Java and per-agent/per-project sandbox rows, documents `doctor_entries(lang)`, `doctor_fresh` `--lang` forwarding, `GET /api/doctor` UI-language forwarding, and replaces the Java example with free disk space for the optional `HINW`/`HINT` pill.
- `docs/features/current/ui-shell.md:288-296` — states entries cover only general Vibe requirements and are served in the active UI language, with English CLI default and `--lang de` localizing only entry labels and hints.
- `docs/baseline.md:114` — Java/Android row now marked project-specific and no longer part of `vibe doctor` since GH-311.
- `docs/betrieb.md:147-149` — stale `cryptography` wording corrected to encrypting new GitHub tokens, consistent with `docs/handbuch.md:605-608`.
- `docs/features/README.md:235` and new `docs/features/GH-311.md` — index entry and outcome/verification record added consistently.

**Cross-check against implementation (no new inaccuracies found):** `src/vibe/vibe_cli.py:2663-2672` (`doctor_entries(lang="en")` default), `:3133-3183` (`doctor_fresh` forwards `--lang`), `:3186-3237` (`cmd_doctor` prints English `Environment`, `Usage: vibe doctor [--json]`, `OK`/`FAIL`/`HINT`, `Installation`/`Source`; `--lang de` affects only entry text), `src/vibe/vibe_web.py:2567` (active UI language to `doctor_fresh`) and `:2730-2763` (`/api/guides` `lang` to `doctor_entries`), `bin/web/nova-setup.js:195-224,417,495-501` (localized labels, `Hinweis` tag for optional failures) and `bin/web/nova-evals.js:916,1067-1068,1131-1132` (`HINW`/`FEHL` and `HINT`/`FAIL` pills). No living doc still presents Java as a doctor check or `HINW` as a CLI status word; historical ticket-evidence docs were left intact appropriately.

No Critical, High, or Medium findings remain. Optional suggestions from round 1 need not be addressed.

Verdict: PASS
